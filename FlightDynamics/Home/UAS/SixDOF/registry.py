"""Trusted model registry: API strings never select dynamic imports."""

from dataclasses import dataclass
from typing import Callable

from Home.UAS.vehicles import FixedWing3DOF

from .parameters import load_builtin
from .rigid_body import RigidBodyParameters


@dataclass(frozen=True, slots=True)
class SixDOFModel:
    model_id: str
    rigid_body: RigidBodyParameters


def _point_mass_v1():
    return FixedWing3DOF()


def _six_dof_v1(model_id="research_fixed_wing_v1"):
    p = load_builtin(model_id)
    return SixDOFModel(
        model_id, RigidBodyParameters(p.parameters["mass_kg"], p.parameters["inertia_body_kg_m2"])
    )


_FACTORIES: dict[str, Callable] = {"point_mass_v1": _point_mass_v1, "six_dof_v1": _six_dof_v1}


def create_model(dynamics, **kwargs):
    try:
        factory = _FACTORIES[dynamics]
    except KeyError as exc:
        raise ValueError(f"unsupported dynamics: {dynamics}") from exc
    return factory(**kwargs)


def registered_dynamics():
    return tuple(_FACTORIES)
