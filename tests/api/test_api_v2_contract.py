from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient
from Home.api.app import create_app
from Home.api.schemas import Artifact, SimulationOutput, SimulationSummary

from .test_api_contract import FakeSimulationService


class ResearchService(FakeSimulationService):
    def simulate(self, request, artifact_dir: Path):
        artifact_dir.mkdir(parents=True, exist_ok=True)
        manifest = artifact_dir / "manifest.json"
        manifest.write_text('{"schemaVersion":"2.0.0","runId":"test"}\n')
        state = artifact_dir / "trajectory.uas-state.jsonl"
        state.write_text('{"record_type":"metadata","schema_version":"six_dof_state_v1","units":{"time":"s"},"frames":{"position":"local-ENU"}}\n{"time_s":0,"position_enu_m":[0,0,0]}\n')
        artifacts = [Artifact(id=x.name.encode().hex(), name=x.name, media_type="application/json", size_bytes=x.stat().st_size) for x in (manifest, state)]
        return SimulationOutput(summary=SimulationSummary(elapsed_time_seconds=1,distance_meters=1,initial_mass_kg=2,final_mass_kg=2,flight_type="uas-fixed-wing-six-dof",sample_count=0), artifacts=artifacts)


def test_v2_catalog_models_and_selection_are_real(tmp_path):
    app = create_app(service=ResearchService(), artifact_root=tmp_path)
    api = TestClient(app, headers={"X-ATP-Session-Token": app.state.session_token})
    catalog = api.get("/api/v2/data/catalog").json()["items"]
    assert catalog and all(not str(item.get("uri", "")).startswith("/") for item in catalog)
    key = catalog[0]["key"]
    encoded = ":".join(key.values())
    assert api.get(f"/api/v2/data/catalog/{encoded}").json()["content_digest"] == catalog[0]["content_digest"]
    selected = {"domains":[{"domain":key["domain"],"keys":[key],"merge_policy":"exclusive"}]}
    assert api.post("/api/v2/data/selections/validate", json=selected).json()["valid"]
    models = api.get("/api/v2/models/capabilities").json()["items"]
    assert any(item["model_id"] == "research_fixed_wing_v1" for item in models)


def test_v2_run_manifest_report_pagination_and_token(tmp_path):
    app = create_app(service=ResearchService(), artifact_root=tmp_path)
    public = TestClient(app)
    assert public.get("/api/v2/models/capabilities").status_code == 401
    api = TestClient(app, headers={"X-ATP-Session-Token": app.state.session_token})
    body={"vehicle_family":"uas","uas":{"vehicle_type":"fixed-wing","waypoints":[{"east_m":1,"north_m":0,"up_m":20}],"dynamics":"six_dof_v1"}}
    job_id=api.post("/api/v1/simulations",json=body).json()["id"]
    for _ in range(100):
        if api.get(f"/api/v1/simulations/{job_id}").json()["state"] == "succeeded":
            break
        time.sleep(.01)
    assert api.get(f"/api/v2/simulations/{job_id}/manifest").json()["schemaVersion"] == "2.0.0"
    report=api.get(f"/api/v2/simulations/{job_id}/vv-report").json()
    assert report["claims"]["reality_accuracy"] is False
    response=api.get(f"/api/v2/simulations/{job_id}/full-state?offset=0&limit=1")
    page=response.json()
    assert page["total"] == 1 and page["items"][0]["time_s"] == 0
    assert response.headers["etag"].startswith('"sha256-')
    assert api.get(f"/api/v2/simulations/{job_id}/full-state/download").status_code == 200
