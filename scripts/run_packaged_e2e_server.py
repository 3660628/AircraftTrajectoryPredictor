"""Serve the packaged FastAPI application for Playwright lifecycle tests."""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn
from Home.api.app import create_app
from Home.api.schemas import (
    Artifact,
    CatalogItem,
    RouteSuggestionResponse,
    RouteValidationResponse,
    SimulationOutput,
    SimulationSummary,
)
from Home.Simulation.cancellation import CancellationToken


class E2ESimulationService:
    def catalog(self, kind: str):
        return [CatalogItem(code="A320", name="Airbus A320")] if kind == "aircraft" else []

    def validate_route(self, route: str):
        return RouteValidationResponse(valid=True, normalized_route=route)

    def suggest_route(self, request):
        return RouteSuggestionResponse(
            route=f"ADEP/{request.departure}-ADES/{request.destination}", source="e2e"
        )

    def simulate(
        self, request, artifact_dir: Path, cancellation_token: CancellationToken | None = None
    ):
        artifact_dir.mkdir(parents=True, exist_ok=True)
        if request.route == "CANCEL-ME":
            assert cancellation_token is not None
            import time
            for _ in range(3000):
                cancellation_token.raise_if_cancelled()
                time.sleep(0.01)
        artifact = artifact_dir / "trajectory.json"
        artifact.write_text('{"trajectory":"ok"}\n', encoding="utf-8")
        return SimulationOutput(
            summary=SimulationSummary(
                elapsed_time_seconds=1,
                distance_meters=1000,
                initial_mass_kg=request.mass_kg,
                final_mass_kg=request.mass_kg - 1,
                flight_type="e2e",
                sample_count=0,
            ),
            artifacts=[
                Artifact(
                    id=artifact.name.encode().hex(),
                    name=artifact.name,
                    media_type="application/json",
                    size_bytes=artifact.stat().st_size,
                )
            ],
        )


if __name__ == "__main__":
    token = os.environ.get("ATP_E2E_TOKEN", "packaged-e2e-token")
    root = Path.cwd() / "test-results" / "packaged-api-runs"
    root.mkdir(parents=True, exist_ok=True)
    uvicorn.run(
        create_app(service=E2ESimulationService(), artifact_root=root, session_token=token),
        host="127.0.0.1",
        port=8000,
        log_level="warning",
    )
