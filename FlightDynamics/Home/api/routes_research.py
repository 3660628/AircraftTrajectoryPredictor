"""Research and full-state HTTP transport routes."""

from __future__ import annotations

from fastapi import APIRouter, Body, Query
from fastapi.responses import FileResponse, JSONResponse

from Home.api.jobs import JobNotFoundError, SerialJobManager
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
from Home.Persistence.full_state import FullStateRepository
from Home.UAS.Platforms.registry import get_data_card, get_model_card


def full_state_response(
    manager: SerialJobManager,
    repository: FullStateRepository,
    job_id: str,
    *,
    offset: int,
    limit: int,
) -> JSONResponse:
    page = repository.page(manager.full_state_path(job_id), offset=offset, limit=limit)
    return JSONResponse(content=page.payload(), headers={"ETag": page.etag})


def full_state_download_response(manager: SerialJobManager, job_id: str) -> FileResponse:
    path = manager.full_state_path(job_id)
    return FileResponse(
        path,
        filename=f"{job_id}-uas-state.jsonl",
        media_type="application/x-ndjson",
    )


def build_research_router(
    manager: SerialJobManager, full_state_repository: FullStateRepository
) -> APIRouter:
    router = APIRouter(prefix="/api/v2")

    @router.get("/data/catalog", tags=["research-data"])
    def data_catalog(domain: str | None = None, role: str | None = None):
        items = [descriptor_payload(item) for item in research_catalog().list(domain)]
        if role:
            items = [item for item in items if item["role"] == role]
        return {"items": items}

    @router.get("/data/catalog/{key:path}", tags=["research-data"])
    def data_detail(key: str):
        return descriptor_payload(research_catalog().get(parse_key(key)))

    @router.post("/data/selections/validate", tags=["research-data"])
    def selection_validate(body: dict = Body(...)):
        return validate_selection(body)

    @router.get("/models/capabilities", tags=["research-models"])
    def models():
        return {"items": model_capabilities()}

    @router.get("/platforms", tags=["uas-platforms"])
    def platforms():
        return {"items": platform_list()}

    @router.get("/platforms/{platform_id}", tags=["uas-platforms"])
    def platform(platform_id: str):
        try:
            return platform_detail(platform_id)
        except ValueError as exc:
            raise JobNotFoundError("platform not found") from exc

    @router.get("/platforms/{platform_id}/compatible-data", tags=["uas-platforms"])
    def platform_data(platform_id: str):
        try:
            return compatible_platform_data(platform_id)
        except ValueError as exc:
            raise JobNotFoundError("platform not found") from exc

    @router.get("/models/{model_id}/card", tags=["research-models"])
    def model_card(model_id: str):
        item = next((item for item in model_capabilities() if item["model_id"] == model_id), None)
        if item is None:
            raise JobNotFoundError("model not found")
        if item["vehicle_family"] == "uas":
            return get_model_card(model_id)
        return {
            **item,
            "claims": ["implementation capability only"],
            "limitations": [
                "No certification claim",
                "Reality accuracy requires independent observations",
            ],
        }

    @router.get("/cards/data/{family}", tags=["research-data"])
    def data_card(family: str):
        if family == "uas":
            return get_data_card(family)
        if family != "commercial":
            raise JobNotFoundError("data card not found")
        return {
            "family": family,
            "datasets": [descriptor_payload(item) for item in research_catalog().list()],
            "limitations": [
                "Licensed BADA payloads are never redistributed",
                "Catalog metadata is not observational evidence",
            ],
        }

    @router.get("/simulations/{job_id}/manifest", tags=["research-runs"])
    def manifest(job_id: str):
        return manager.manifest(job_id)

    @router.get("/simulations/{job_id}/vv-report", tags=["research-runs"])
    def report(job_id: str):
        return manager.report(job_id)

    @router.get("/vv/reports", tags=["research-runs"])
    def reports():
        items = []
        jobs, _ = manager.list(limit=200)
        for job in jobs:
            if job.state.value == "succeeded":
                items.append(manager.report(job.id))
        return {"items": items}

    @router.get("/simulations/{job_id}/full-state", tags=["uas"])
    def full_state(
        job_id: str,
        offset: int = Query(0, ge=0),
        limit: int = Query(500, ge=1, le=2000),
    ):
        return full_state_response(
            manager, full_state_repository, job_id, offset=offset, limit=limit
        )

    @router.get("/simulations/{job_id}/full-state/download", tags=["uas"])
    def full_state_download(job_id: str):
        return full_state_download_response(manager, job_id)

    @router.get("/simulations/{job_id}/commercial-canonical/download", tags=["commercial"])
    def commercial_download(job_id: str):
        output = manager.result(job_id)
        artifact = next(
            (item for item in output.artifacts if item.name.endswith(".commercial-canonical.json")),
            None,
        )
        if artifact is None:
            raise JobNotFoundError("canonical artifact not found")
        path, name, media_type = manager.artifact(job_id, artifact.id)
        return FileResponse(path, filename=name, media_type=media_type)

    return router
