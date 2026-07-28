from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from Home.api.app import create_app
from Home.api.schemas import SimulationRequest as ApiRequest
from Home.Persistence.full_state import FullStateRepository
from Home.Simulation import SimulationRequest as DomainRequest
from Home.Simulation import SimulationRunner, UASConfig, UASPoint
from pydantic import ValidationError

pytestmark = pytest.mark.api


def _payload(**uas_changes):
    uas = {
        "vehicle_type": "multirotor",
        "dynamics": "six_dof_v1",
        "integration_step_seconds": 0.01,
        "output_hz": 10,
        "waypoints": [{"east_m": 10, "north_m": 0, "up_m": 20}],
    }
    uas.update(uas_changes)
    return {"vehicle_family": "uas", "time_step_seconds": 0.01, "uas": uas}


def _domain_uas(**changes):
    values = {
        "vehicle_type": "multirotor",
        "dynamics": "six_dof_v1",
        "waypoints": (UASPoint(10, 0, 20),),
        "max_duration_s": 1.0,
    }
    values.update(changes)
    return UASConfig(**values)


def test_pydantic_rejects_non_divisible_output_rate():
    with pytest.raises(ValidationError, match="output_hz.*divide base_hz"):
        ApiRequest.model_validate(_payload(output_hz=30))


def test_http_rejects_non_divisible_output_rate_with_422(tmp_path):
    token = "test-token"
    with TestClient(
        create_app(artifact_root=tmp_path, session_token=token),
        headers={"X-ATP-Session-Token": token},
    ) as api:
        response = api.post("/api/v1/uas/simulations", json=_payload(output_hz=30))
    assert response.status_code == 422
    assert response.json()["error"] == {
        "code": "invalid_request", "message": "request is invalid"
    }


def test_point_mass_rejects_sixdof_time_fields():
    with pytest.raises(ValidationError, match="six_dof_v1"):
        ApiRequest.model_validate(
            _payload(dynamics="point_mass_v1", integration_step_seconds=0.01)
        )


def test_api_manifest_contract_matches_fullstate_timestamps(tmp_path):
    request = DomainRequest(
        vehicle_family="uas",
        time_step_seconds=1.0,
        output_root=tmp_path,
        run_id="sixdof-time",
        exporters=("uas-state-jsonl",),
        uas=_domain_uas(integration_step_seconds=0.01, output_hz=20),
    )
    run = SimulationRunner().run(request)
    manifest = json.loads((run.directory / "manifest.json").read_text())
    time_contract = manifest["context"]["numericalSettings"]["sixDofTimeContract"]
    assert time_contract == {
        "requestedIntegrationStepSeconds": 0.01,
        "effectiveIntegrationStepSeconds": 0.01,
        "outputHz": 20,
        "baseHz": 100,
        "maxTicks": 100,
    }
    assert run.result.fullStateSamples == ()
    artifact_path = run.directory / "trajectory.uas-state.jsonl"
    page = FullStateRepository().page(artifact_path, offset=0, limit=1_000)

    assert page.metadata["record_type"] == "metadata"
    assert page.items
    timestamps = [sample["time_s"] for sample in page.items]
    effective_step = time_contract["effectiveIntegrationStepSeconds"]
    expected_timestamps = [
        tick * effective_step
        for tick in range(1, time_contract["maxTicks"] + 1)
    ]
    assert timestamps == pytest.approx(expected_timestamps)
    assert page.total == time_contract["maxTicks"]
    assert page.total == len(page.items)
    assert page.next_offset is None
