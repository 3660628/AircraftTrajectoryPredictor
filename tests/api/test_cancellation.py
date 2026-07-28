from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from Home.api.app import create_app
from Home.api.schemas import Artifact, SimulationOutput, SimulationSummary
from Home.Simulation.cancellation import SimulationCancelled

from .test_api_contract import FakeSimulationService, wait_for_job

pytestmark = pytest.mark.api


class BlockingService(FakeSimulationService):
    def __init__(self, *, fail_after_cancel: bool = False) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self.fail_after_cancel = fail_after_cancel

    def simulate(self, request, artifact_dir: Path, cancellation_token=None):
        artifact_dir.mkdir(parents=True, exist_ok=True)
        partial = artifact_dir / "partial.bin"
        partial.write_bytes(b"partial")
        self.started.set()
        while not self.release.wait(0.005):
            if cancellation_token is not None and cancellation_token.is_cancelled:
                if self.fail_after_cancel:
                    raise RuntimeError("real failure won cancellation race")
                cancellation_token.raise_if_cancelled()
        if cancellation_token is not None:
            cancellation_token.raise_if_cancelled()
        return SimulationOutput(
            summary=SimulationSummary(
                elapsed_time_seconds=1, distance_meters=1, initial_mass_kg=request.mass_kg,
                final_mass_kg=request.mass_kg, flight_type="test", sample_count=0,
            ),
            artifacts=[Artifact(id=partial.name.encode().hex(), name=partial.name, size_bytes=7)],
        )


def api_for(service, tmp_path):
    app = create_app(service=service, artifact_root=tmp_path)
    return app, TestClient(app, headers={"X-ATP-Session-Token": app.state.session_token})


def test_running_cancel_is_cooperative_idempotent_and_removes_partial_artifacts(tmp_path):
    service = BlockingService()
    app, api = api_for(service, tmp_path)
    job_id = api.post("/api/v1/simulations", json={"route": "ABC"}).json()["id"]
    assert service.started.wait(1)
    first = api.post(f"/api/v1/simulations/{job_id}/cancel")
    second = api.post(f"/api/v1/simulations/{job_id}/cancel")
    assert first.json()["state"] in {"cancelling", "cancelled"}
    assert second.status_code == 200
    assert wait_for_job(api, job_id)["state"] == "cancelled"
    assert not (tmp_path / job_id / "run").exists()
    assert (tmp_path / job_id / "job.json").is_file()
    app.state.job_manager.close()


def test_queued_cancel_prevents_next_task_start(tmp_path):
    service = BlockingService()
    app, api = api_for(service, tmp_path)
    first = api.post("/api/v1/simulations", json={"route": "ABC"}).json()["id"]
    assert service.started.wait(1)
    second = api.post("/api/v1/simulations", json={"route": "DEF"}).json()["id"]
    assert api.post(f"/api/v1/simulations/{second}/cancel").json()["state"] == "cancelled"
    service.release.set()
    assert wait_for_job(api, first)["state"] == "succeeded"
    assert api.get(f"/api/v1/simulations/{second}").json()["state"] == "cancelled"
    app.state.job_manager.close()


def test_real_error_is_not_hidden_by_concurrent_cancel(tmp_path):
    service = BlockingService(fail_after_cancel=True)
    app, api = api_for(service, tmp_path)
    job_id = api.post("/api/v1/simulations", json={"route": "ABC"}).json()["id"]
    assert service.started.wait(1)
    api.post(f"/api/v1/simulations/{job_id}/cancel")
    job = wait_for_job(api, job_id)
    assert job["state"] == "failed"
    assert job["error"]["code"] == "simulation_failed"
    app.state.job_manager.close()


def test_close_interrupts_running_job_with_bounded_exit(tmp_path):
    service = BlockingService()
    app, api = api_for(service, tmp_path)
    job_id = api.post("/api/v1/simulations", json={"route": "ABC"}).json()["id"]
    assert service.started.wait(1)
    started = time.monotonic()
    app.state.job_manager.close()
    assert time.monotonic() - started < 2
    assert api.get(f"/api/v1/simulations/{job_id}").json()["state"] == "interrupted"


def test_token_raises_typed_exception():
    from Home.Simulation import CancellationToken

    token = CancellationToken()
    token.cancel()
    with pytest.raises(SimulationCancelled):
        token.raise_if_cancelled()
