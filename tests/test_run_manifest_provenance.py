from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import jsonschema
from Home import __version__, __version_source__
from Home.Guidance.SimulationResultFile import SimulationResult
from Home.Research import SimulationContext
from Home.Simulation import SimulationRequest, SimulationRunner
from Home.Simulation.runner import _code_identity


def _result():
    return SimulationResult(True, "test", 1.0, 2.0, 3.0, 2.0, terminationReason="completed")


def test_project_version_has_explicit_authority():
    assert __version__
    assert __version_source__ in {"importlib.metadata", "source-fallback"}
    if __version_source__ == "source-fallback":
        assert "unknown" in __version__


def test_git_unavailable_is_explicit_unknown(monkeypatch):
    def unavailable(*_args, **_kwargs):
        raise FileNotFoundError
    monkeypatch.setattr("Home.Simulation.runner.subprocess.run", unavailable)
    identity = _code_identity()
    assert identity["commit"] == identity["dirty"] == identity["sourceIdentity"] == "unknown"
    assert all(not str(value).startswith("/") for value in identity.values())


def test_run_manifest_v3_validates_and_contains_no_absolute_paths(tmp_path):
    context = SimulationContext(
        datetime(2026, 7, 28, tzinfo=timezone.utc), seed=42,
        numericalSettings={"timeStepSeconds": 0.5},
    )
    run = SimulationRunner(compute=lambda _request: _result()).run(
        SimulationRequest("route", output_root=tmp_path, run_id="provenance", exporters=(), context=context)
    )
    manifest = json.loads((run.directory / "manifest.json").read_text(encoding="utf-8"))
    schema_path = Path(__file__).parents[1] / "FlightDynamics/Home/Research/schema/run-manifest-v3.schema.json"
    jsonschema.validate(manifest, json.loads(schema_path.read_text(encoding="utf-8")))
    assert manifest["schemaVersion"] == "3.0.0"
    assert manifest["code"]["projectVersion"] == __version__
    assert manifest["dependencies"]["build"]["project"] == __version__
    assert manifest["environment"]["crs"] == "EPSG:4326"
    assert manifest["environment"]["verticalDatum"] == "unknown"
    assert str(tmp_path) not in json.dumps(manifest)
