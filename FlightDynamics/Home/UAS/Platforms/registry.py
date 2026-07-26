"""Static allowlist: untrusted strings can only select known factories."""

from __future__ import annotations

import json
from importlib.resources import files
from typing import Callable

from Home.UAS.SixDOF.registry import create_model

from .model import (
    EvidenceStatus,
    EvidenceVerdict,
    PlatformDefinition,
    ResolvedPlatform,
    canonical_digest,
)
from .parameters import load_parameter_package


def _definition(
    platform_id, name, vehicle_type, dynamics, model_id, capabilities, experimental, implementation
):
    return PlatformDefinition(
        platform_id,
        name,
        "uas",
        vehicle_type,
        dynamics,
        model_id,
        capabilities,
        experimental,
        implementation,
        EvidenceStatus(runnable=EvidenceVerdict.PASS),
        f"data/{platform_id}.model-card.json",
        "data/uas.data-card.json",
        f"data/{platform_id}.platform.json",
    )


_DEFINITIONS = {
    "uas-point-mass-v1": _definition(
        "uas-point-mass-v1",
        "UAS point-mass",
        "any",
        "point_mass_v1",
        None,
        ("trajectory", "energy"),
        False,
        "point_mass_v1",
    ),
    "research_fixed_wing_v1": _definition(
        "research_fixed_wing_v1",
        "Research fixed-wing six-DOF",
        "fixed-wing",
        "six_dof_v1",
        "research_fixed_wing_v1",
        ("trajectory", "attitude", "energy", "sensors"),
        True,
        "six_dof_v1",
    ),
    "research_quadrotor_v1": _definition(
        "research_quadrotor_v1",
        "Research quadrotor six-DOF",
        "multirotor",
        "six_dof_v1",
        "research_quadrotor_v1",
        ("trajectory", "attitude", "energy", "sensors"),
        True,
        "six_dof_v1",
    ),
    "crazyflie_2_1_public_v1": _definition(
        "crazyflie_2_1_public_v1",
        "Crazyflie 2.1 public research model",
        "multirotor",
        "six_dof_v1",
        "crazyflie_2_1_public_v1",
        ("trajectory", "attitude", "energy", "sensors"),
        True,
        "six_dof_v1",
    ),
}

_FACTORIES: dict[str, Callable[[PlatformDefinition], object | None]] = {
    "uas-point-mass-v1": lambda definition: create_model(definition.dynamics),
    "research_fixed_wing_v1": lambda definition: create_model(
        definition.dynamics, model_id=definition.model_id
    ),
    "research_quadrotor_v1": lambda definition: create_model(
        definition.dynamics, model_id=definition.model_id
    ),
    "crazyflie_2_1_public_v1": lambda definition: create_model(
        definition.dynamics, model_id=definition.model_id
    ),
}
_DEFAULTS = {
    ("fixed-wing", "point_mass_v1"): "uas-point-mass-v1",
    ("multirotor", "point_mass_v1"): "uas-point-mass-v1",
    ("fixed-wing", "six_dof_v1"): "research_fixed_wing_v1",
    ("multirotor", "six_dof_v1"): "research_quadrotor_v1",
}


def _document(name: str) -> dict:
    return json.loads(files(__package__).joinpath(name).read_text(encoding="utf-8"))


def get_platform(platform_id: str) -> PlatformDefinition:
    try:
        return _DEFINITIONS[platform_id]
    except KeyError as exc:
        raise ValueError(f"unknown platform_id: {platform_id}") from exc


def resolve_platform(
    *,
    vehicle_type: str,
    dynamics: str,
    platform_id: str | None = None,
    model_id: str | None = None,
    instantiate: bool = False,
    parameter_overlays=(),
) -> ResolvedPlatform:
    selected = platform_id or model_id or _DEFAULTS.get((vehicle_type, dynamics))
    if selected is None:
        raise ValueError("no compatible registered platform")
    definition = get_platform(selected)
    if definition.vehicle_type not in {"any", vehicle_type} or definition.dynamics != dynamics:
        raise ValueError(f"platform {selected} is incompatible with {vehicle_type}/{dynamics}")
    if model_id is not None and definition.model_id != model_id:
        raise ValueError("model_id does not match platform_id")
    platform = _document(definition.platform_artifact)
    model_card = _document(definition.model_card)
    data_card = _document(definition.data_card)
    parameters = (
        load_parameter_package(selected, parameter_overlays)
        if selected == "crazyflie_2_1_public_v1"
        else None
    )
    model = _FACTORIES[selected](definition) if instantiate else None
    return ResolvedPlatform(
        definition,
        model,
        parameters.digest
        if parameters is not None
        else canonical_digest(platform.get("model", {})),
        canonical_digest(model_card),
        canonical_digest(data_card),
        canonical_digest(platform),
        parameters,
        parameters.digest if parameters is not None else None,
        tuple(canonical_digest(overlay) for overlay in parameter_overlays),
    )


def capabilities() -> tuple[dict, ...]:
    output = []
    for platform_id in sorted(_DEFINITIONS):
        definition = _DEFINITIONS[platform_id]
        resolved = resolve_platform(
            vehicle_type="fixed-wing"
            if definition.vehicle_type == "any"
            else definition.vehicle_type,
            dynamics=definition.dynamics,
            platform_id=platform_id,
        )
        parameter_set = resolved.parameters
        values = {
            key: key in definition.capabilities
            for key in ("trajectory", "attitude", "energy", "sensors")
        }
        evidence = definition.evidence.to_dict()
        if parameter_set is not None:
            required = set(parameter_set.calibration_required)
            values["energy"] &= not any(
                key.startswith(("battery.", "propulsion.motor.")) for key in required
            )
            values["sensors"] &= not any(key.startswith("sensors.") for key in required)
            values["attitude"] &= not any(
                key.startswith(("controller.", "rigid_body.center_of_mass")) for key in required
            )
            if required:
                evidence.update(
                    {
                        "model_consistency": "insufficient",
                        "external_consistency": "insufficient",
                        "observational": "insufficient",
                        "reality_accuracy": "insufficient",
                    }
                )
        output.append(
            {
                "model_id": definition.platform_id,
                "platform_id": definition.platform_id,
                "name": definition.name,
                "vehicle_family": definition.vehicle_family,
                "vehicle_type": definition.vehicle_type,
                "dynamics": definition.dynamics,
                "capabilities": values,
                "experimental": definition.experimental,
                "implementation": definition.implementation,
                "evidence_status": evidence,
                "model_digest": resolved.model_digest,
                "model_card_digest": resolved.model_card_digest,
                "data_card_digest": resolved.data_card_digest,
                "platform_digest": resolved.platform_digest,
                "parameter_digest": resolved.parameter_digest,
                "parameter_coverage": dict(parameter_set.coverage)
                if parameter_set is not None
                else None,
                "model_card_url": f"/api/v2/models/{definition.platform_id}/card",
                "data_card_url": "/api/v2/cards/data/uas",
            }
        )
    return tuple(output)


def get_model_card(platform_id: str) -> dict:
    definition = get_platform(platform_id)
    card = _document(definition.model_card)
    if platform_id == "crazyflie_2_1_public_v1":
        missing = load_parameter_package(platform_id).calibration_required
        claims = dict(card["claims"])
        if missing:
            claims.update(
                {
                    "model_consistency": "insufficient",
                    "external_consistency": "insufficient",
                    "observational": "insufficient",
                    "reality_accuracy": "insufficient",
                }
            )
        card = {
            **card,
            "claims": claims,
            "limitations": [
                "Research use only; no certification claim.",
                "Runnable or model consistency does not establish reality accuracy.",
                f"{len(missing)} parameters require explicit calibration; limitations are derived from parameter coverage.",
            ],
        }
    return {**card, "digest": canonical_digest(card)}


def get_data_card(family: str) -> dict:
    if family != "uas":
        raise ValueError("unknown platform data card")
    card = _document("data/uas.data-card.json")
    return {**card, "digest": canonical_digest(card)}
