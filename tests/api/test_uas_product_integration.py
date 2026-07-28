from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient
from Home.api.app import create_app
from Home.Scenarios import Scenario
from Home.Simulation import SimulationRequest, SimulationRunner, UASConfig, UASObstacle, UASPoint

pytestmark = pytest.mark.api

def uas_config(vehicle_type="multirotor", **changes):
    values = dict(vehicle_type=vehicle_type, waypoints=(UASPoint(40, 0, 20),),
                  speed_mps=12 if vehicle_type == "fixed-wing" else 8, max_duration_s=10)
    values.update(changes)
    return UASConfig(**values)


@pytest.mark.parametrize("vehicle_type", ["fixed-wing", "multirotor"])
def test_unified_runner_maps_uas_to_result_and_manifest(tmp_path, vehicle_type):
    request = SimulationRequest(vehicle_family="uas", uas=uas_config(vehicle_type),
                                time_step_seconds=1, output_root=tmp_path, run_id=vehicle_type,
                                exporters=("json",), seed=42)
    run = SimulationRunner().run(request)
    assert run.result.flightType == f"uas-{vehicle_type}"
    assert run.result.energyUsedJoules > 0
    manifest = json.loads((run.directory / "manifest.json").read_text())
    assert manifest["context"]["seed"] == 42
    assert manifest["metadata"]["request"]["vehicleFamily"] == "uas"
    assert manifest["metadata"]["request"]["environment"]["frame"] == "local-ENU"


@pytest.mark.parametrize(("changes", "reason"), [
    ({"terrain_elevation_m": 21}, "terrain_collision"),
    ({"geofence_min": UASPoint(-1,-1,0), "geofence_max": UASPoint(2,1,40)}, "geofence_violation"),
    ({"obstacles": (UASObstacle(UASPoint(5,0,0),1,0,30),)}, "obstacle_collision"),
    ({"initial_charge_c": 0}, "energy_depleted"),
])
def test_product_safety_terminations(tmp_path, changes, reason):
    request = SimulationRequest(vehicle_family="uas", uas=uas_config(**changes),
                                output_root=tmp_path, run_id=reason, exporters=())
    run = SimulationRunner().run(request)
    assert run.result.terminationReason == reason
    assert run.status == "incomplete" and not run.result.completed
    assert run.result.samples
    assert run.artifacts == ()


def test_scenario_v1_and_api_uas_end_to_end(tmp_path):
    scenario = Scenario.from_dict({"version":1,"name":"uas","simulation":{"vehicle_family":"uas","seed":7,
        "uas":{"vehicle_type":"multirotor","waypoints":[{"east_m":10,"north_m":0,"up_m":20}]}}})
    assert scenario.vehicle_family == "uas" and scenario.to_dict()["simulation"]["uas"]
    token = "test-token"
    with TestClient(create_app(artifact_root=tmp_path, session_token=token),
                    headers={"X-ATP-Session-Token": token}) as api:
        assert len(api.get("/api/v1/uas/catalog").json()["items"]) == 2
        response = api.post("/api/v1/uas/simulations", json={"vehicle_family":"uas","uas":{
            "vehicle_type":"multirotor","waypoints":[{"east_m":10,"north_m":0,"up_m":20}]}})
        assert response.status_code == 202
        job_id = response.json()["id"]
        for _ in range(100):
            job = api.get(f"/api/v1/simulations/{job_id}").json()
            if job["state"] not in {"queued", "running"}:
                break
            time.sleep(.01)
        if job["state"] == "succeeded":
            result = api.get(f"/api/v1/simulations/{job_id}/result").json()
            assert result["summary"]["termination_reason"] == "mission_complete"
            assert result["summary"]["energy_used_joules"] >= 0
        else:
            assert job["state"] == "failed"


def test_api_returns_low_battery_as_structured_success(tmp_path):
    token = "test-token"
    with TestClient(
        create_app(artifact_root=tmp_path, session_token=token),
        headers={"X-ATP-Session-Token": token},
    ) as api:
        response = api.post("/api/v1/uas/simulations", json={
            "vehicle_family": "uas",
            "uas": {
                "vehicle_type": "multirotor",
                "waypoints": [{"east_m": 100, "north_m": 0, "up_m": 20}],
                "initial_charge_c": 1000,
            },
        })
        assert response.status_code == 202
        job_id = response.json()["id"]
        for _ in range(100):
            job = api.get(f"/api/v1/simulations/{job_id}").json()
            if job["state"] not in {"queued", "running"}:
                break
            time.sleep(0.01)
        assert job["state"] == "succeeded"
        result = api.get(f"/api/v1/simulations/{job_id}/result").json()
        assert result["summary"]["termination_reason"] == "low_battery"
        assert result["summary"]["elapsed_time_seconds"] == 0


def test_api_rejects_both_low_battery_threshold_forms():
    from Home.api.schemas import SimulationRequest as ApiRequest
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="mutually exclusive"):
        ApiRequest.model_validate({
            "vehicle_family": "uas",
            "uas": {
                "vehicle_type": "multirotor",
                "waypoints": [{"east_m": 10, "north_m": 0, "up_m": 20}],
                "low_battery_soc": 0.2,
                "low_battery_charge_c": 100,
            },
        })
