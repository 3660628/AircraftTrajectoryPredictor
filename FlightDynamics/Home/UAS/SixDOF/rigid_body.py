"""Newton-Euler rigid-body equations for ENU translation and FRD loads."""

from dataclasses import dataclass

import numpy as np

from .frames import quaternion_multiply, rotate_body_to_enu


@dataclass(frozen=True, slots=True)
class RigidBodyParameters:
    mass_kg: float
    inertia_body_kg_m2: tuple
    gravity_mps2: float = 9.80665

    def __post_init__(self):
        m = float(self.mass_kg)
        inertia = np.asarray(self.inertia_body_kg_m2, float)
        if (
            not np.isfinite(m)
            or m <= 0
            or inertia.shape != (3, 3)
            or not np.all(np.isfinite(inertia))
            or not np.allclose(inertia, inertia.T)
            or np.min(np.linalg.eigvalsh(inertia)) <= 0
        ):
            raise ValueError("mass must be positive and inertia symmetric positive definite")
        object.__setattr__(
            self, "inertia_body_kg_m2", tuple(tuple(float(x) for x in row) for row in inertia)
        )


@dataclass(frozen=True, slots=True)
class BodyLoads:
    force_frd_n: tuple[float, float, float] = (0, 0, 0)
    moment_frd_nm: tuple[float, float, float] = (0, 0, 0)

    def translated(self, application_point_frd_m):
        return BodyLoads(
            self.force_frd_n,
            tuple(
                np.asarray(self.moment_frd_nm)
                + np.cross(np.asarray(application_point_frd_m), np.asarray(self.force_frd_n))
            ),
        )

    def __add__(self, o):
        return BodyLoads(
            tuple(np.asarray(self.force_frd_n) + o.force_frd_n),
            tuple(np.asarray(self.moment_frd_nm) + o.moment_frd_nm),
        )


def rigid_body_derivative(state, loads, parameters):
    m = parameters.mass_kg
    inertia = np.asarray(parameters.inertia_body_kg_m2)
    omega = np.asarray(state.body_rates_frd_radps)
    q = np.asarray(state.quaternion_body_to_enu_wxyz)
    acceleration = rotate_body_to_enu(q, loads.force_frd_n) / m + np.array(
        [0, 0, -parameters.gravity_mps2]
    )
    omega_dot = np.linalg.solve(
        inertia, np.asarray(loads.moment_frd_nm) - np.cross(omega, inertia @ omega)
    )
    qdot = 0.5 * quaternion_multiply(q, np.array([0, *omega]))
    return tuple(state.velocity_ground_enu_mps), tuple(acceleration), tuple(qdot), tuple(omega_dot)
