from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from Home.api.app import create_app
from Home.api.schemas import (
    Artifact,
    CatalogItem,
    RouteSuggestionResponse,
    RouteValidationResponse,
    SimulationOutput,
    SimulationSummary,
)

pytestmark = pytest.mark.api

class FakeSimulationService:
    def catalog(self, kind):
        if kind not in {"airports", "aircraft"}:
            raise ValueError("unsupported catalog kind")
        return [CatalogItem(code="A320", name="Airbus A320")]

    def validate_route(self, route):
        return RouteValidationResponse(valid=True, normalized_route=route.upper())

    def suggest_route(self, request):
        return RouteSuggestionResponse(
            route=f"ADEP/{request.departure.upper()}-ADES/{request.destination.upper()}",
            source="fake",
        )

    def simulate(self, request, artifact_dir: Path):
        artifact_dir.mkdir(parents=True, exist_ok=True)
        artifact = artifact_dir / "trajectory.kml"
        artifact.write_text("<kml/>")
        artifact_id = artifact.name.encode().hex()
        return SimulationOutput(
            summary=SimulationSummary(
                elapsed_time_seconds=10,
                distance_meters=1000,
                initial_mass_kg=request.mass_kg,
                final_mass_kg=request.mass_kg - 10,
                flight_type="domestic",
                sample_count=0,
            ),
            artifacts=[
                Artifact(
                    id=artifact_id,
                    name=artifact.name,
                    media_type="application/vnd.google-earth.kml+xml",
                    size_bytes=artifact.stat().st_size,
                )
            ],
        )


def client(tmp_path):
    app = create_app(service=FakeSimulationService(), artifact_root=tmp_path)
    api = TestClient(app)
    api.headers["X-ATP-Session-Token"] = app.state.session_token
    return api


def wait_for_job(api, job_id):
    for _ in range(100):
        response = api.get(f"/api/v1/simulations/{job_id}")
        if response.json()["state"] not in {"queued", "running", "cancelling"}:
            return response.json()
        time.sleep(0.01)
    raise AssertionError("job did not finish")


def test_openapi_contract_has_phase_three_operations(tmp_path):
    api = client(tmp_path)
    document = api.get("/api/v1/openapi.json").json()
    expected = {
        "/api/v1/health",
        "/api/v1/config",
        "/api/v1/catalog/{kind}",
        "/api/v1/routes/validate",
        "/api/v1/routes/suggest",
        "/api/v1/simulations",
        "/api/v1/batches",
        "/api/v1/simulations/{job_id}",
        "/api/v1/simulations/{job_id}/result",
        "/api/v1/simulations/{job_id}/cancel",
        "/api/v1/history",
        "/api/v1/comparisons",
        "/api/v1/simulations/{job_id}/artifacts/{artifact_id}",
    }
    assert expected <= document["paths"].keys()
    assert document["info"]["title"] == "Aircraft Trajectory Predictor API"
    schemas = document["components"]["schemas"]
    simulation_schema = schemas.get("SimulationRequest") or schemas["SimulationRequest-Input"]
    assert simulation_schema["additionalProperties"] is False


def test_openapi_snapshot_preserves_paths_status_models_and_tags(tmp_path):
    document = client(tmp_path).get("/api/v1/openapi.json").json()
    snapshot = {
        path: {
            method: {
                "operationId": operation["operationId"],
                "tags": operation.get("tags", []),
                "statuses": sorted(operation["responses"]),
                "request": operation.get("requestBody", {})
                .get("content", {})
                .get("application/json", {})
                .get("schema"),
                "response": operation["responses"]
                .get("200", operation["responses"].get("202", {}))
                .get("content", {})
                .get("application/json", {})
                .get("schema"),
            }
            for method, operation in path_item.items()
            if method in {"get", "post", "delete"}
        }
        for path, path_item in document["paths"].items()
    }
    expected = json.loads(
        (Path(__file__).with_name("snapshots") / "openapi-operations-v1.json").read_text()
    )
    assert snapshot == expected


def test_lifespan_closes_manager_and_service(tmp_path):
    class CloseableService(FakeSimulationService):
        closed = False

        def close(self):
            self.closed = True

    service = CloseableService()
    app = create_app(service=service, artifact_root=tmp_path)
    with TestClient(app):
        pass
    assert service.closed
    assert app.state.job_manager._closed


def test_health_config_catalog_and_routes(tmp_path):
    api = client(tmp_path)
    assert api.get("/api/v1/health").json()["status"] == "ok"
    config = api.get("/api/v1/config").json()
    assert config["host"] == "127.0.0.1"
    assert config["execution_mode"] == "serial"
    assert api.get("/api/v1/catalog/aircraft").json()["items"][0]["code"] == "A320"
    assert api.post("/api/v1/routes/validate", json={"route": "abc"}).json()["valid"]
    suggested = api.post(
        "/api/v1/routes/suggest",
        json={"departure": "lfbo", "destination": "lfpo", "flight_level": 310},
    )
    assert suggested.json()["route"] == "ADEP/LFBO-ADES/LFPO"


def test_simulation_lifecycle_history_comparison_and_artifact(tmp_path):
    api = client(tmp_path)
    payload = {"route": "ADEP/LFBO-ADES/LFPO"}
    first = api.post("/api/v1/simulations", json=payload)
    second = api.post("/api/v1/simulations", json=payload)
    assert first.status_code == 202
    first_id, second_id = first.json()["id"], second.json()["id"]
    assert wait_for_job(api, first_id)["state"] == "succeeded"
    assert wait_for_job(api, second_id)["state"] == "succeeded"
    result = api.get(f"/api/v1/simulations/{first_id}/result")
    assert result.json()["summary"]["distance_meters"] == 1000
    artifact_id = result.json()["artifacts"][0]["id"]
    download = api.get(f"/api/v1/simulations/{first_id}/artifacts/{artifact_id}")
    assert download.content == b"<kml/>"
    assert len(api.get("/api/v1/history").json()["jobs"]) == 2
    comparison = api.post("/api/v1/comparisons", json={"simulation_ids": [first_id, second_id]})
    assert len(comparison.json()["entries"]) == 2
    assert api.delete(f"/api/v1/simulations/{first_id}").status_code == 204
    assert api.get(f"/api/v1/simulations/{first_id}").status_code == 404


def test_errors_do_not_disclose_local_paths(tmp_path):
    class FailingService(FakeSimulationService):
        def simulate(self, request, artifact_dir):
            raise RuntimeError(f"secret at {artifact_dir}")

    app = create_app(service=FailingService(), artifact_root=tmp_path)
    api = TestClient(app, headers={"X-ATP-Session-Token": app.state.session_token})
    job_id = api.post("/api/v1/simulations", json={"route": "ABC"}).json()["id"]
    job = wait_for_job(api, job_id)
    assert job["state"] == "failed"
    assert str(tmp_path) not in job["error"]["message"]
    assert job["error"]["message"] == "simulation failed"


def test_request_validation_is_strict(tmp_path):
    api = client(tmp_path)
    response = api.post("/api/v1/simulations", json={"route": "ABC", "unknown": 1})
    assert response.status_code == 422


def test_rejects_untrusted_host_and_missing_token(tmp_path):
    app = create_app(service=FakeSimulationService(), artifact_root=tmp_path)
    api = TestClient(app)
    assert api.get("/api/v1/health", headers={"Host": "attacker.example"}).status_code == 400
    assert api.get("/api/v1/health").status_code == 200
    assert api.get("/api/v1/history").status_code == 401
    assert api.post("/api/v1/simulations", json={"route": "ABC"}).status_code == 401


def test_valid_ui_session_token_allows_sensitive_request(tmp_path):
    app = create_app(service=FakeSimulationService(), artifact_root=tmp_path)
    api = TestClient(app)
    response = api.post(
        "/api/v1/simulations",
        headers={"X-ATP-Session-Token": app.state.session_token},
        json={"route": "ABC"},
    )
    assert response.status_code == 202


def test_default_app_serves_packaged_react_ui(tmp_path):
    from importlib.resources import files
    static = files("Home").joinpath("static")
    assert static.joinpath("index.html").is_file()
    app = create_app(service=FakeSimulationService(), artifact_root=tmp_path)
    with TestClient(app) as api:
        response = api.get("/")
        assert response.status_code == 200
        assert '<div id="root"></div>' in response.text
