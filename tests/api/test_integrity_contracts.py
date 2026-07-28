from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from Home.api.app import create_app
from Home.api.cli import _available_port
from Home.Guidance.SimulationResultFile import SimulationResult
from Home.Research import SimulationContext
from Home.Scenarios import ScenarioRepository
from Home.Simulation import SimulationRequest, SimulationRunner

from .test_api_contract import FakeSimulationService, wait_for_job

pytestmark = pytest.mark.api


def _result(*, completed=True, termination="completed"):
    return SimulationResult(completed, "test", 1.0, 2.0, 3.0, 2.0, terminationReason=termination)


def test_runner_writes_versioned_reproducibility_manifest(tmp_path):
    context = SimulationContext(
        datetime(2026, 7, 25, tzinfo=timezone.utc),
        seed=42,
        numericalSettings={"timeStepSeconds": 0.5},
    )
    run = SimulationRunner(compute=lambda _request: _result()).run(
        SimulationRequest(
            "route",
            output_root=tmp_path,
            run_id="manifest-test",
            exporters=("json",),
            context=context,
        )
    )
    manifest = json.loads((run.directory / "manifest.json").read_text())
    assert manifest["schemaVersion"] == "3.0.0"
    assert manifest["runId"] == "manifest-test"
    assert manifest["context"]["seed"] == 42
    assert manifest["termination"] == "completed"
    assert manifest["dependencies"]["runtime"]["python"]
    assert manifest["artifacts"][0]["sha256"] == run.artifacts[0].sha256


def test_runner_rejects_non_finite_json_output(tmp_path):
    bad = SimulationResult(True, "test", float("nan"), 2.0, 3.0, 2.0)
    with pytest.raises(ValueError, match="NaN"):
        SimulationRunner(compute=lambda _request: bad).run(
            SimulationRequest("route", output_root=tmp_path, run_id="bad-json", exporters=("json",))
        )


def test_scenario_repository_rejects_escape_and_nan(tmp_path):
    repository = ScenarioRepository(tmp_path)
    with pytest.raises(ValueError, match="escapes"):
        repository.load("../outside.json")
    path = tmp_path / "bad.json"
    path.write_text('{"version":1,"name":"bad","route":"x","simulation":{"mass_kg":NaN}}')
    with pytest.raises(ValueError, match="invalid JSON constant"):
        repository.load("bad")


def test_v1_batch_stable_validation_and_static_dist(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<h1>app</h1>")
    app = create_app(
        service=FakeSimulationService(), artifact_root=tmp_path / "artifacts", static_dir=dist
    )
    with TestClient(app) as api:
        api.headers["X-ATP-Session-Token"] = app.state.session_token
        assert api.get("/").text == "<h1>app</h1>"
        assert api.get("/api/health").status_code == 404
        response = api.post(
            "/api/v1/batches",
            json={"simulations": [{"route": "ADEP/LFBO-ADES/LFPO"}, {"route": "ABC"}]},
        )
        assert response.status_code == 202
        jobs = response.json()["jobs"]
        assert len(jobs) == 2
        assert all(wait_for_job(api, item["id"])["state"] == "succeeded" for item in jobs)
        invalid = api.post("/api/v1/simulations", json={"route": "ABC", "unknown": 1})
        assert invalid.json() == {
            "error": {"code": "invalid_request", "message": "request is invalid"}
        }


def test_cli_can_select_an_available_loopback_port():
    port = _available_port("127.0.0.1")
    assert 0 < port < 65536
