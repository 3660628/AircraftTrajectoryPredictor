"""Version 1 HTTP routes."""

from __future__ import annotations

import os

from fastapi import APIRouter, Query, status
from fastapi.responses import FileResponse, Response

from Home import __version__
from Home.api.jobs import SerialJobManager
from Home.api.schemas import (
    BatchRequest,
    BatchResponse,
    CatalogResponse,
    ComparisonEntry,
    ComparisonRequest,
    ComparisonResponse,
    ConfigResponse,
    HealthResponse,
    JobListResponse,
    JobResponse,
    RouteRequest,
    RouteSuggestionRequest,
    RouteSuggestionResponse,
    RouteValidationResponse,
    SimulationOutput,
    SimulationRequest,
)
from Home.api.service import SimulationService
from Home.BadaAircraftPerformance.BadaAircraftDatabaseFile import BADA_DIRECTORY_ENV
from Home.OutputFiles import OUTPUT_DIRECTORY_ENV


def build_v1_router(service: SimulationService, manager: SerialJobManager) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/health", response_model=HealthResponse, tags=["system"])
    def health() -> HealthResponse:
        return HealthResponse(version=__version__)

    @router.get("/config", response_model=ConfigResponse, tags=["system"])
    def config() -> ConfigResponse:
        return ConfigResponse(
            bada_configured=bool(os.environ.get(BADA_DIRECTORY_ENV)),
            output_root_configured=bool(os.environ.get(OUTPUT_DIRECTORY_ENV)),
        )

    @router.get("/catalog/{kind}", response_model=CatalogResponse, tags=["catalog"])
    def catalog(kind: str) -> CatalogResponse:
        return CatalogResponse(kind=kind, items=service.catalog(kind))

    @router.get("/uas/catalog", response_model=CatalogResponse, tags=["uas"])
    def uas_catalog() -> CatalogResponse:
        return CatalogResponse(kind="uas", items=service.catalog("uas"))

    @router.post("/routes/validate", response_model=RouteValidationResponse, tags=["routes"])
    def validate_route(body: RouteRequest) -> RouteValidationResponse:
        return service.validate_route(body.route)

    @router.post("/routes/suggest", response_model=RouteSuggestionResponse, tags=["routes"])
    def suggest_route(body: RouteSuggestionRequest) -> RouteSuggestionResponse:
        return service.suggest_route(body)

    @router.post(
        "/simulations",
        response_model=JobResponse,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["simulations"],
    )
    def create_simulation(body: SimulationRequest) -> JobResponse:
        return manager.submit(body)

    @router.post(
        "/uas/simulations",
        response_model=JobResponse,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["uas"],
    )
    def create_uas_simulation(body: SimulationRequest) -> JobResponse:
        if body.vehicle_family != "uas":
            raise ValueError("UAS endpoint requires vehicle_family=uas")
        return manager.submit(body)

    @router.post(
        "/batches",
        response_model=BatchResponse,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["simulations"],
    )
    def create_batch(body: BatchRequest) -> BatchResponse:
        return BatchResponse(jobs=[manager.submit(item) for item in body.simulations])

    @router.get("/simulations", response_model=JobListResponse, tags=["simulations"])
    @router.get("/history", response_model=JobListResponse, tags=["history"])
    def history(
        cursor: str | None = Query(default=None, max_length=1024),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> JobListResponse:
        jobs, next_cursor = manager.list(limit=limit, cursor=cursor)
        return JobListResponse(jobs=jobs, next_cursor=next_cursor)

    @router.get("/simulations/{job_id}", response_model=JobResponse, tags=["simulations"])
    def simulation_status(job_id: str) -> JobResponse:
        return manager.get(job_id)

    @router.get(
        "/simulations/{job_id}/result",
        response_model=SimulationOutput,
        tags=["simulations"],
    )
    def simulation_result(job_id: str) -> SimulationOutput:
        return manager.result(job_id)

    @router.post(
        "/simulations/{job_id}/cancel", response_model=JobResponse, tags=["simulations"]
    )
    def cancel_simulation(job_id: str) -> JobResponse:
        return manager.cancel(job_id)

    @router.delete(
        "/simulations/{job_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["simulations"],
    )
    def delete_simulation(job_id: str) -> Response:
        manager.delete(job_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.post("/comparisons", response_model=ComparisonResponse, tags=["comparison"])
    def compare(body: ComparisonRequest) -> ComparisonResponse:
        return ComparisonResponse(
            entries=[
                ComparisonEntry(simulation_id=job_id, summary=manager.result(job_id).summary)
                for job_id in body.simulation_ids
            ]
        )

    @router.get(
        "/simulations/{job_id}/artifacts/{artifact_id}",
        tags=["artifacts"],
        responses={200: {"content": {"application/octet-stream": {}}}},
    )
    def download_artifact(job_id: str, artifact_id: str) -> FileResponse:
        path, name, media_type = manager.artifact(job_id, artifact_id)
        return FileResponse(path, filename=name, media_type=media_type)

    return router
