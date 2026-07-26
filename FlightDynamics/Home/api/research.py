"""Read-only research workbench contracts backed by registered project data."""
from __future__ import annotations

import json
from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import Any

from Home.Data import (
    DataCatalog,
    DatasetKey,
    DatasetResolver,
    builtin_environment_descriptors,
    data_selection_from_dict,
)
from Home.Data.errors import DataError
from Home.Data.manifest import canonical_digest
from Home.UAS.Platforms.registry import capabilities as platform_capabilities

PROJECT_ROOT = Path(__file__).resolve().parents[3]
MODEL_CARDS = {
    "commercial-legacy": ("Commercial legacy BADA point mass", "commercial", "point_mass", False, "legacy"),
    "commercial-corrected": ("Commercial corrected BADA kernel", "commercial", "point_mass", True, "corrected"),
    "research_fixed_wing_v1": ("Research fixed-wing six-DOF", "uas", "six_dof_v1", True, "six_dof_v1"),
    "research_quadrotor_v1": ("Research quadrotor six-DOF", "uas", "six_dof_v1", True, "six_dof_v1"),
    "uas-point-mass-v1": ("UAS point-mass", "uas", "point_mass_v1", False, "point_mass_v1"),
}


def catalog() -> DataCatalog:
    return DataCatalog(builtin_environment_descriptors(PROJECT_ROOT))


def plain(value: Any) -> Any:
    if is_dataclass(value):
        value = {field.name: getattr(value, field.name) for field in fields(value)}
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if hasattr(value, "value"):
        return value.value
    return value


def descriptor_payload(value) -> dict[str, Any]:
    result = plain(value)
    result["uri"] = value.uri if value.uri and not Path(value.uri).is_absolute() else None
    return result


def parse_key(value: str) -> DatasetKey:
    parts = value.split(":")
    if len(parts) != 4:
        raise ValueError("invalid dataset key")
    return DatasetKey(*parts)


def validate_selection(value: dict[str, Any]) -> dict[str, Any]:
    try:
        selection = data_selection_from_dict(value)
        bundle = DatasetResolver(catalog()).resolve(selection)
        return {"valid": True, "bundle_digest": bundle.digest, "conflicts": [], "warnings": []}
    except (DataError, TypeError, ValueError, KeyError) as exc:
        return {"valid": False, "bundle_digest": None, "conflicts": [str(exc)], "warnings": []}


def model_capabilities() -> list[dict[str, Any]]:
    items = [dict(item) for item in platform_capabilities()]
    for model_id, (name, family, dynamics, experimental, implementation) in MODEL_CARDS.items():
        if family == "uas":
            continue
        items.append({
            "model_id": model_id, "name": name, "vehicle_family": family, "dynamics": dynamics,
            "capabilities": {"trajectory": True, "attitude": False, "energy": False, "sensors": False},
            "experimental": experimental, "implementation": implementation,
            "evidence_status": {"runnable": "pass", "formula": "not_run", "model_consistency": "pass", "external_consistency": "not_run", "observational": "insufficient", "reality_accuracy": "insufficient"},
            "model_card_url": f"/api/v2/models/{model_id}/card", "data_card_url": "/api/v2/cards/data/commercial",
        })
    return sorted(items, key=lambda item: item["model_id"])


def implementation_status(request) -> dict[str, Any]:
    if request.vehicle_family == "commercial":
        implementation = request.physics.mode if request.physics else "legacy"
        experimental = implementation != "legacy"
        bada = "pass"
    else:
        implementation = request.uas.dynamics
        experimental = implementation == "six_dof_v1"
        bada = "not_run"
    return {"implementation": implementation, "experimental": experimental, "ground_truth": False,
            "runnable": "pass", "bada_consistency": bada, "external_consistency": "not_run", "reality_accuracy": "insufficient"}


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def vv_report(job_id: str, request, manifest: dict[str, Any] | None) -> dict[str, Any]:
    status = implementation_status(request)
    layers = {
        "runnable": {"verdict": "pass", "summary": "Run completed and artifacts were persisted."},
        "formula": {"verdict": "not_run", "summary": "No per-run formula suite was executed."},
        "bada_tables": {"verdict": status["bada_consistency"], "summary": "Commercial BADA consistency only; not reality accuracy."},
        "convergence": {"verdict": "not_run", "summary": "No per-run refinement study was executed."},
        "cross_model": {"verdict": "not_run", "summary": "No independent model comparison was executed."},
        "observational": {"verdict": "insufficient", "summary": "No independent held-out observations are attached."},
    }
    return {"id": job_id, "schema_version": 1, "classification": "verification-and-validation / non-certification", "layers": layers,
            "limitations": ["Research use only; no certification claim.", "Runnable and model consistency do not establish reality accuracy."],
            "claims": {"bada_model_consistency": status["bada_consistency"] == "pass", "numerical_convergence": False, "reality_accuracy": False},
            "default_policy": {"legacy_v1": "legacy", "scenario_v2_commercial": "legacy", "research_profile": status["implementation"]},
            "manifest_digest": canonical_digest(manifest) if manifest else None}


def platform_list() -> list[dict[str, Any]]:
    return [dict(item) for item in platform_capabilities()]


def platform_detail(platform_id: str) -> dict[str, Any]:
    from Home.UAS.Platforms.registry import get_platform
    definition = get_platform(platform_id)
    item = next(item for item in platform_list() if item["platform_id"] == platform_id)
    return {**item, "definition": plain(definition)}


def compatible_platform_data(platform_id: str) -> dict[str, Any]:
    platform_detail(platform_id)
    items = [
        descriptor_payload(item) for item in catalog().list()
        if item.coverage.get("platform_id") in {None, platform_id}
        and item.key.domain.startswith("uas-")
    ]
    return {"platform_id": platform_id, "items": items}
