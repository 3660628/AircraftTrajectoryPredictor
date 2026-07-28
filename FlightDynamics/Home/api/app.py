"""FastAPI application factory; binds only to loopback through the CLI."""

from __future__ import annotations

import hmac
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from Home import __version__
from Home.api.jobs import JobConflictError, JobNotFoundError, SerialJobManager
from Home.api.routes_research import build_research_router
from Home.api.routes_v1 import build_v1_router
from Home.api.schemas import ErrorBody, ErrorResponse
from Home.api.service import LegacySimulationService, SimulationService, default_artifact_root
from Home.exceptions import DataConfigurationError, DataLoadError, RouteResolutionError
from Home.Persistence.full_state import ArtifactCorruptError, FullStateRepository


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
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )
    _install_error_handlers(app)
    app.include_router(build_v1_router(service, manager))
    app.include_router(build_research_router(manager, FullStateRepository()))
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

    @app.exception_handler(ArtifactCorruptError)
    def artifact_corrupt(_request: Request, _exc: ArtifactCorruptError) -> JSONResponse:
        return response(500, "artifact_corrupt", "full-state artifact is corrupt")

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
