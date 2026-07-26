"""Common platform resolution and preflight services for UAS runs."""
from __future__ import annotations

import json
from typing import Any

from Home.Data import DatasetRole
from Home.UAS.Platforms.errors import PlatformCapabilityError
from Home.UAS.Platforms.registry import resolve_platform


def _overlay_documents(request) -> tuple[dict[str, Any], ...]:
    bundle = request.data_bundle
    if bundle is None:
        return ()
    descriptors = {item.descriptor.key: item.descriptor for item in bundle.resolved.datasets}
    documents = []
    for binding in bundle.bindings:
        descriptor = descriptors[binding.key]
        if descriptor.role is not DatasetRole.SUPPLEMENT:
            continue
        if descriptor.schema != "calibration-overlay-v1":
            continue
        candidates = sorted(binding.path.glob("*.json")) if binding.path.is_dir() else [binding.path]
        for path in candidates:
            document = json.loads(path.read_text(encoding="utf-8"))
            if document.get("schema_version") == "calibration-overlay-v1":
                documents.append(document)
    return tuple(documents)


def resolve_request_platform(request, *, instantiate: bool = False):
    config = request.uas
    if config is None:
        raise ValueError("UAS configuration is required")
    overlays = _overlay_documents(request)
    resolved = resolve_platform(
        vehicle_type=config.vehicle_type, dynamics=config.dynamics,
        platform_id=config.platform_id, model_id=config.model_id,
        instantiate=instantiate, parameter_overlays=overlays,
    )
    if resolved.definition.platform_id == "crazyflie_2_1_public_v1":
        bundle = request.data_bundle
        if bundle is None:
            raise PlatformCapabilityError(resolved.definition.platform_id, "runtime_data_authority", ("uas-platform-parameters base", "explicit calibration overlay"))
        authority = [
            item.descriptor for item in bundle.resolved.datasets
            if item.descriptor.key.domain == "uas-platform-parameters"
            and item.descriptor.role is DatasetRole.RUNTIME_AUTHORITY
        ]
        if len(authority) != 1 or authority[0].coverage.get("platform_id") != resolved.definition.platform_id:
            raise PlatformCapabilityError(resolved.definition.platform_id, "runtime_data_authority", ("matching platform parameter authority",))
        missing = resolved.parameters.calibration_required if resolved.parameters else ()
        if missing:
            raise PlatformCapabilityError(resolved.definition.platform_id, "electric_quadrotor", missing)
    return resolved
