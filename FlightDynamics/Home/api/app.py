"""FastAPI application factory; binds only to loopback through the CLI."""

from __future__ import annotations

import hmac
import json
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Body, FastAPI, Query, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from Home import __version__
from Home.api.jobs import JobConflictError, JobNotFoundError, SerialJobManager
from Home.api.research import catalog as research_catalog
from Home.api.research import (
    compatible_platform_data,
    descriptor_payload,
    model_capabilities,
    parse_key,
    platform_detail,
    platform_list,
    validate_selection,
)
from Home.api.schemas import (
    BatchRequest,
    BatchResponse,
    CatalogResponse,
    ComparisonEntry,
    ComparisonRequest,
    ComparisonResponse,
    ConfigResponse,
    ErrorBody,
    ErrorResponse,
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
from Home.api.service import LegacySimulationService, SimulationService, default_artifact_root
from Home.BadaAircraftPerformance.BadaAircraftDatabaseFile import BADA_DIRECTORY_ENV
from Home.exceptions import DataConfigurationError, DataLoadError, RouteResolutionError
from Home.OutputFiles import OUTPUT_DIRECTORY_ENV
from Home.UAS.Platforms.registry import get_data_card, get_model_card


def create_app(
    *,
    service: SimulationService | None = None,
    artifact_root: Path | None = None,
    static_dir: Path | None = None,
    session_token: str | None = None,
) -> FastAPI:
    service = service or LegacySimulationService()
    token = session_token or secrets.token_urlsafe(32)
    manager = SerialJobManager(
        service, artifact_root or default_artifact_root(), explicit_root=artifact_root is not None
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        manager.close()
        close = getattr(service, "close", None)
        if close is not None:
            close()

    app = FastAPI(
        title="Aircraft Trajectory Predictor API",
        version=__version__,
        docs_url="/api/v1/docs",
        openapi_url="/api/v1/openapi.json",
        lifespan=lifespan,
        separate_input_output_schemas=False,
    )
    app.state.simulation_service = service
    app.state.job_manager = manager
    app.state.session_token = token
    app.add_middleware(_SessionTokenMiddleware, token=token)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
    _install_error_handlers(app)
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
        "/uas/simulations", response_model=JobResponse,
        status_code=status.HTTP_202_ACCEPTED, tags=["uas"],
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
    def history() -> JobListResponse:
        return JobListResponse(jobs=manager.list())

    @router.get("/simulations/{job_id}", response_model=JobResponse, tags=["simulations"])
    def simulation_status(job_id: str) -> JobResponse:
        return manager.get(job_id)

    @router.get(
        "/simulations/{job_id}/result", response_model=SimulationOutput, tags=["simulations"]
    )
    def simulation_result(job_id: str) -> SimulationOutput:
        return manager.result(job_id)

    @router.post("/simulations/{job_id}/cancel", response_model=JobResponse, tags=["simulations"])
    def cancel_simulation(job_id: str) -> JobResponse:
        return manager.cancel(job_id)

    @router.delete(
        "/simulations/{job_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["simulations"]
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

    v2 = APIRouter(prefix="/api/v2")

    @v2.get("/data/catalog", tags=["research-data"])
    def data_catalog(domain: str | None = None, role: str | None = None):
        items = [descriptor_payload(item) for item in research_catalog().list(domain)]
        if role:
            items = [item for item in items if item["role"] == role]
        return {"items": items}

    @v2.get("/data/catalog/{key:path}", tags=["research-data"])
    def data_detail(key: str):
        return descriptor_payload(research_catalog().get(parse_key(key)))

    @v2.post("/data/selections/validate", tags=["research-data"])
    def selection_validate(body: dict = Body(...)):
        return validate_selection(body)

    @v2.get("/models/capabilities", tags=["research-models"])
    def models(): return {"items": model_capabilities()}

    @v2.get("/platforms", tags=["uas-platforms"])
    def platforms(): return {"items": platform_list()}

    @v2.get("/platforms/{platform_id}", tags=["uas-platforms"])
    def platform(platform_id: str):
        try:
            return platform_detail(platform_id)
        except ValueError as exc:
            raise JobNotFoundError("platform not found") from exc

    @v2.get("/platforms/{platform_id}/compatible-data", tags=["uas-platforms"])
    def platform_data(platform_id: str):
        try:
            return compatible_platform_data(platform_id)
        except ValueError as exc:
            raise JobNotFoundError("platform not found") from exc

    @v2.get("/models/{model_id}/card", tags=["research-models"])
    def model_card(model_id: str):
        item = next((x for x in model_capabilities() if x["model_id"] == model_id), None)
        if item is None:
            raise JobNotFoundError("model not found")
        if item["vehicle_family"] == "uas":
            return get_model_card(model_id)
        return {**item, "claims": ["implementation capability only"], "limitations": ["No certification claim", "Reality accuracy requires independent observations"]}

    @v2.get("/cards/data/{family}", tags=["research-data"])
    def data_card(family: str):
        if family == "uas":
            return get_data_card(family)
        if family != "commercial":
            raise JobNotFoundError("data card not found")
        return {"family": family, "datasets": [descriptor_payload(x) for x in research_catalog().list()], "limitations": ["Licensed BADA payloads are never redistributed", "Catalog metadata is not observational evidence"]}

    @v2.get("/simulations/{job_id}/manifest", tags=["research-runs"])
    def manifest(job_id: str): return manager.manifest(job_id)

    @v2.get("/simulations/{job_id}/vv-report", tags=["research-runs"])
    def report(job_id: str): return manager.report(job_id)

    @v2.get("/vv/reports", tags=["research-runs"])
    def reports():
        items = []
        for job in manager.list():
            if job.state.value == "succeeded":
                items.append(manager.report(job.id))
        return {"items": items}

    @v2.get("/simulations/{job_id}/full-state", tags=["uas"])
    def full_state(job_id: str, offset: int = Query(0, ge=0), limit: int = Query(500, ge=1, le=2000)):
        path = manager.full_state_path(job_id)
        lines = path.read_text(encoding="utf-8").splitlines()
        metadata = json.loads(lines[0])
        values = [json.loads(x) for x in lines[1:]]
        items = values[offset:offset + limit]
        following = offset + len(items)
        return {**metadata, "items": items, "offset": offset, "limit": limit, "total": len(values), "next_offset": following if following < len(values) else None}

    @v2.get("/simulations/{job_id}/full-state/download", tags=["uas"])
    def full_state_download(job_id: str):
        path = manager.full_state_path(job_id)
        return FileResponse(path, filename=f"{job_id}-uas-state.jsonl", media_type="application/x-ndjson")

    @v2.get("/simulations/{job_id}/commercial-canonical/download", tags=["commercial"])
    def commercial_download(job_id: str):
        output = manager.result(job_id)
        artifact = next((x for x in output.artifacts if x.name.endswith(".commercial-canonical.json")), None)
        if artifact is None:
            raise JobNotFoundError("canonical artifact not found")
        path, name, media_type = manager.artifact(job_id, artifact.id)
        return FileResponse(path, filename=name, media_type=media_type)

    app.include_router(router)
    app.include_router(v2)
    distribution = (static_dir or Path(__file__).resolve().parents[1] / "static").resolve()
    if distribution.is_dir() and (distribution / "index.html").is_file():
        app.mount("/", StaticFiles(directory=distribution, html=True), name="web")
    return app


class _SessionTokenMiddleware(BaseHTTPMiddleware):
    """Require the process-local bearer token for sensitive API operations."""

    def __init__(self, app, *, token: str):
        super().__init__(app)
        self._token = token

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if _requires_session_token(path, request.method):
            supplied = request.headers.get("X-ATP-Session-Token", "")
            if not hmac.compare_digest(supplied, self._token):
                return JSONResponse(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    content={"error": {"code": "unauthorized", "message": "session token required"}},
                )
        return await call_next(request)


def _requires_session_token(path: str, method: str) -> bool:
    if not path.startswith(("/api/v1/", "/api/v2/")):
        return False
    return path not in {"/api/v1/health", "/api/v1/config"} or method.upper() not in {"GET", "HEAD"}


def _install_error_handlers(app: FastAPI) -> None:
    def response(status_code: int, code: str, message: str) -> JSONResponse:
        payload = ErrorResponse(error=ErrorBody(code=code, message=message))
        return JSONResponse(status_code=status_code, content=payload.model_dump(mode="json"))

    @app.exception_handler(JobNotFoundError)
    def not_found(_request: Request, _exc: JobNotFoundError) -> JSONResponse:
        return response(404, "not_found", "requested resource was not found")

    @app.exception_handler(JobConflictError)
    def conflict(_request: Request, exc: JobConflictError) -> JSONResponse:
        return response(409, "invalid_job_state", str(exc))

    @app.exception_handler(RouteResolutionError)
    def route_error(_request: Request, _exc: RouteResolutionError) -> JSONResponse:
        return response(422, "route_resolution_failed", "route could not be resolved safely")

    def data_error(_request: Request, _exc: Exception) -> JSONResponse:
        return response(503, "data_unavailable", "required local data is unavailable")

    app.add_exception_handler(DataConfigurationError, data_error)
    app.add_exception_handler(DataLoadError, data_error)

    @app.exception_handler(RequestValidationError)
    def validation_error(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return response(422, "invalid_request", "request is invalid")

    @app.exception_handler(ValueError)
    def value_error(_request: Request, exc: ValueError) -> JSONResponse:
        message = str(exc) if str(exc) in {"unsupported catalog kind"} else "request is invalid"
        return response(422, "invalid_request", message)
