"""Research fixed-wing coefficient and multirotor drag models."""

import math
from dataclasses import dataclass, field
from enum import StrEnum

import numpy as np

from .rigid_body import BodyLoads


class BoundaryMode(StrEnum):
    ERROR = "error"
    CLAMP = "clamp"


@dataclass(frozen=True, slots=True)
class CoefficientTable:
    x: tuple[float, ...]
    values: tuple[float, ...]
    boundary: BoundaryMode = BoundaryMode.ERROR

    def evaluate(self, value):
        if (
            len(self.x) != len(self.values)
            or len(self.x) < 2
            or any(b <= a for a, b in zip(self.x, self.x[1:]))
        ):
            raise ValueError("invalid coefficient table")
        if value < self.x[0] or value > self.x[-1]:
            if self.boundary is BoundaryMode.ERROR:
                raise ValueError("coefficient query outside table")
            value = max(self.x[0], min(self.x[-1], value))
        return float(np.interp(value, self.x, self.values))


@dataclass(frozen=True, slots=True)
class FixedWingAerodynamics:
    area_m2: float
    span_m: float
    chord_m: float
    coefficients: dict[str, float]
    tables: dict[str, CoefficientTable] = field(default_factory=dict)

    def loads(self, air_velocity_frd_mps, body_rates_frd_radps, controls, density_kg_m3):
        u, v, w = np.asarray(air_velocity_frd_mps, float)
        speed = float(np.linalg.norm([u, v, w]))
        if speed < 1e-9:
            return BodyLoads()
        alpha = math.atan2(w, u)
        beta = math.asin(max(-1, min(1, v / speed)))
        p, q, r = body_rates_frd_radps
        de, da, dr = controls
        c = self.coefficients

        def coef(name, linear):
            return self.tables[name].evaluate(alpha) if name in self.tables else linear

        CL = coef(
            "CL",
            c.get("CL0", 0)
            + c.get("CL_alpha", 0) * alpha
            + c.get("CL_q", 0) * q * self.chord_m / (2 * speed)
            + c.get("CL_de", 0) * de,
        )
        CD = coef("CD", c.get("CD0", 0) + c.get("CD_alpha2", 0) * alpha * alpha)
        CY = (
            c.get("CY_beta", 0) * beta
            + c.get("CY_p", 0) * p * self.span_m / (2 * speed)
            + c.get("CY_r", 0) * r * self.span_m / (2 * speed)
            + c.get("CY_da", 0) * da
            + c.get("CY_dr", 0) * dr
        )
        Cl = (
            c.get("Cl_beta", 0) * beta
            + c.get("Cl_p", 0) * p * self.span_m / (2 * speed)
            + c.get("Cl_da", 0) * da
            + c.get("Cl_dr", 0) * dr
        )
        Cm = (
            c.get("Cm0", 0)
            + c.get("Cm_alpha", 0) * alpha
            + c.get("Cm_q", 0) * q * self.chord_m / (2 * speed)
            + c.get("Cm_de", 0) * de
        )
        Cn = (
            c.get("Cn_beta", 0) * beta
            + c.get("Cn_r", 0) * r * self.span_m / (2 * speed)
            + c.get("Cn_da", 0) * da
            + c.get("Cn_dr", 0) * dr
        )
        dyn = 0.5 * density_kg_m3 * speed**2
        lift = dyn * self.area_m2 * CL
        drag = dyn * self.area_m2 * CD
        side = dyn * self.area_m2 * CY
        force = (
            -drag * math.cos(alpha) + lift * math.sin(alpha),
            side,
            -drag * math.sin(alpha) - lift * math.cos(alpha),
        )
        return BodyLoads(
            force,
            (
                dyn * self.area_m2 * self.span_m * Cl,
                dyn * self.area_m2 * self.chord_m * Cm,
                dyn * self.area_m2 * self.span_m * Cn,
            ),
        )


@dataclass(frozen=True, slots=True)
class MultirotorBodyDrag:
    area_frd_m2: tuple[float, float, float]
    drag_coefficients: tuple[float, float, float]

    def loads(self, air_velocity_frd_mps, density_kg_m3):
        v = np.asarray(air_velocity_frd_mps, float)
        force = (
            -0.5
            * density_kg_m3
            * np.asarray(self.area_frd_m2)
            * np.asarray(self.drag_coefficients)
            * v
            * np.abs(v)
        )
        return BodyLoads(tuple(force), (0, 0, 0))
