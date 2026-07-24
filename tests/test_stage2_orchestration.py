from __future__ import annotations

import json
import sqlite3
from dataclasses import replace

import pytest
from Home.Guidance.SimulationResultFile import SimulationResult, TrajectorySample
from Home.Persistence import SQLiteRunRepository
from Home.Scenarios import Scenario, ScenarioRepository, ScenarioValidationError
from Home.Simulation import BatchRunner, SimulationRequest, SimulationRunner
from Home.Simulation.exporters import ExporterUnavailableError, default_exporter_registry


def result(completed=True):
    return SimulationResult(completed, "domestic", 10.0, 1000.0, 62000.0, 61990.0,
        samples=(TrajectorySample("A", 0.0, 43.0, 1.0, 100.0, 80.0, 75.0, 20.0),
                 TrajectorySample("B", 10.0, 44.0, 2.0, 200.0, 90.0, 85.0, 25.0)),
        warnings=("synthetic",), terminationReason="completed" if completed else "stopped")


def test_scenario_v1_roundtrip_and_validation(tmp_path):
    scenario = Scenario("demo", "ADEP/LFBO/32R-TOU-ADES/LFPO/02", exports=("json",))
    repository = ScenarioRepository(tmp_path)
    path = repository.save(scenario)
    assert repository.load(path) == scenario
    assert repository.list() == (path,)
    with pytest.raises(ScenarioValidationError, match="version"):
        Scenario.from_dict({"version": 2, "name": "x", "route": "y", "simulation": {}})


def test_runner_creates_isolated_run_manifest_and_exports(tmp_path):
    database = SQLiteRunRepository(tmp_path / "runs.sqlite")
    runner = SimulationRunner(repository=database, compute=lambda _: result())
    request = SimulationRequest("route", output_root=tmp_path / "runs", run_id="job-1",
                                exporters=("json", "csv", "geojson", "kml", "xlsx"))
    run = runner.run(request)
    assert run.completed and run.directory.name == "job-1"
    assert {item.exporter for item in run.artifacts} == {"json", "csv", "geojson", "kml", "xlsx"}
    manifest = json.loads((run.directory / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "completed"
    assert all(len(item["sha256"]) == 64 for item in manifest["artifacts"])
    geojson = json.loads((run.directory / "trajectory.geojson").read_text(encoding="utf-8"))
    assert geojson["features"][0]["geometry"]["coordinates"][1] == [2.0, 44.0, 200.0]
    with sqlite3.connect(database.path) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert connection.execute("SELECT status FROM runs").fetchone()[0] == "completed"
        assert connection.execute("SELECT count(*) FROM artifacts").fetchone()[0] == 5
        assert connection.execute("SELECT count(*) FROM warnings").fetchone()[0] == 1


def test_batch_retries_serially_and_resumes_completed_run(tmp_path):
    calls = []
    def flaky(request):
        calls.append(request.run_id)
        if len(calls) == 1:
            raise RuntimeError("transient")
        return result()
    repository = SQLiteRunRepository(tmp_path / "runs.sqlite")
    request = SimulationRequest("route", output_root=tmp_path / "runs", run_id="batch-a",
                                exporters=("json",))
    batch = BatchRunner(SimulationRunner(repository=repository, compute=flaky), retries=1)
    item = batch.run([request])[0]
    assert item.attempts == 2 and item.run.completed
    assert calls == ["batch-a", "batch-a-retry-2"]
    completed = replace(request, run_id="batch-a-retry-2")
    skipped = batch.run([completed])[0]
    assert skipped.skipped and skipped.attempts == 0


def test_registry_lists_optional_parquet_without_importing_it(tmp_path):
    registry = default_exporter_registry()
    assert set(("csv", "json", "geojson", "kml", "xlsx", "parquet")) <= set(registry.names())
    exporter = registry.create("parquet")
    try:
        import pyarrow  # noqa: F401
    except ImportError:
        from Home.Simulation.models import ExportContext
        request = SimulationRequest("route", output_root=tmp_path)
        with pytest.raises(ExporterUnavailableError, match="pyarrow"):
            exporter.export(ExportContext("x", tmp_path, request, result()), tmp_path / "x.parquet")


@pytest.mark.skipif(__import__("os").name != "posix", reason="POSIX permission semantics")
def test_run_artifacts_manifest_and_sqlite_are_private(tmp_path):
    import stat

    database = SQLiteRunRepository(tmp_path / "runs.sqlite")
    run = SimulationRunner(repository=database, compute=lambda _: result()).run(
        SimulationRequest(
            "route", output_root=tmp_path / "runs", run_id="private", exporters=("json",)
        )
    )
    assert stat.S_IMODE((tmp_path / "runs").stat().st_mode) == 0o700
    assert stat.S_IMODE(run.directory.stat().st_mode) == 0o700
    assert stat.S_IMODE((run.directory / "trajectory.json").stat().st_mode) == 0o600
    assert stat.S_IMODE((run.directory / "manifest.json").stat().st_mode) == 0o600
    assert stat.S_IMODE(database.path.stat().st_mode) == 0o600


@pytest.mark.skipif(__import__("os").name != "posix", reason="POSIX permission semantics")
def test_explicit_world_writable_storage_is_rejected(tmp_path):
    unsafe = tmp_path / "unsafe"
    unsafe.mkdir(mode=0o777)
    unsafe.chmod(0o777)
    with pytest.raises(PermissionError, match="writable by other users"):
        SimulationRunner(compute=lambda _: result()).run(
            SimulationRequest("route", output_root=unsafe, run_id="unsafe")
        )


def test_cli_uas_scenario_propagates_family_config_and_seed(tmp_path, monkeypatch):
    from argparse import Namespace
    from types import SimpleNamespace

    from Home import cli
    scenario_path = tmp_path / "uas.json"
    scenario_path.write_text(json.dumps({"version": 1, "name": "cli-uas", "simulation": {"vehicle_family": "uas", "seed": 17, "uas": {"vehicle_type": "multirotor", "waypoints": [{"east_m": 1, "north_m": 0, "up_m": 20}]}}, "exports": []}))
    captured = {}
    def fake_run(self, request):
        captured["request"] = request
        return SimpleNamespace(completed=True, directory=tmp_path / "run")
    monkeypatch.setattr("Home.Simulation.SimulationRunner.run", fake_run)
    args = Namespace(route="unused", aircraft="A320", flight_level=310, cruise_mach=.78, mass_kg=62000, time_step=1, initial_altitude_m=None, initial_speed_mps=None, bada_dir=None, output_dir=tmp_path / "out", scenario=scenario_path, exporters=None, database=None, run_id=None)
    cli.run(args)
    request = captured["request"]
    assert request.vehicle_family == "uas" and request.uas.vehicle_type == "multirotor"
    assert request.seed == 17 and request.route == ""


@pytest.mark.parametrize("key,value", [("flight_level", 9), ("flight_level", 601), ("cruise_mach", 1.5), ("time_step_seconds", 61), ("initial_altitude_m", -1001), ("initial_speed_mps", 0)])
def test_scenario_python_and_json_schema_reject_same_numeric_bounds(key, value):
    from pathlib import Path
    payload = {"version": 1, "name": "bounds", "route": "ABC", "simulation": {key: value}}
    with pytest.raises(ScenarioValidationError):
        Scenario.from_dict(payload)
    schema = json.loads((Path(__file__).parents[1] / "FlightDynamics/Home/Scenarios/schema/scenario-v1.schema.json").read_text())
    contract = schema["$defs"]["commercial"]["properties"][key]
    violates = (
        ("minimum" in contract and value < contract["minimum"])
        or ("exclusiveMinimum" in contract and value <= contract["exclusiveMinimum"])
        or ("maximum" in contract and value > contract["maximum"])
        or ("exclusiveMaximum" in contract and value >= contract["exclusiveMaximum"])
    )
    assert violates
