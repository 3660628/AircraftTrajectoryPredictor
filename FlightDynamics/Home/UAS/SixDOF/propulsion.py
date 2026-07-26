"""Side-effect-free DC motor, ESC and mapped rotor physics."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

import numpy as np

from .rigid_body import BodyLoads


class MapBoundaryMode(StrEnum):
    ERROR = "error"
    CLAMP = "clamp"


class PropellerMapEnvelopeError(ValueError):
    def __init__(self, rpm: float, advance_ratio: float):
        self.rpm = float(rpm)
        self.advance_ratio = float(advance_ratio)
        super().__init__(f"propeller map query outside envelope: rpm={rpm}, J={advance_ratio}")


@dataclass(frozen=True, slots=True)
class MapQuery:
    requested_rpm: float
    requested_advance_ratio: float
    evaluated_rpm: float
    evaluated_advance_ratio: float
    violated: bool
    boundary: MapBoundaryMode


@dataclass(frozen=True, slots=True)
class DCMotor:
    resistance_ohm: float
    inductance_h: float
    torque_constant_nm_a: float
    back_emf_v_per_radps: float
    inertia_kg_m2: float
    viscous_nm_per_radps: float = 0

    def derivatives(self, voltage_v, current_a, speed_radps, load_torque_nm):
        return (
            (voltage_v - self.resistance_ohm * current_a - self.back_emf_v_per_radps * speed_radps)
            / self.inductance_h,
            (self.torque_constant_nm_a * current_a - load_torque_nm - self.viscous_nm_per_radps * speed_radps)
            / self.inertia_kg_m2,
        )


@dataclass(frozen=True, slots=True)
class ESCOutput:
    requested_duty: float
    actual_duty: float
    motor_voltage_v: float
    requested_current_a: float
    actual_current_a: float
    current_limited: bool


@dataclass(frozen=True, slots=True)
class ESC:
    max_current_a: float
    efficiency: float = 1.0
    deadband: float = 0.0
    voltage_drop_v: float = 0.0

    def output(self, command, bus_voltage_v, current_a):
        requested = max(0.0, min(1.0, float(command)))
        duty = 0.0 if requested <= self.deadband else (requested - self.deadband) / (1 - self.deadband)
        requested_current = max(0.0, duty * float(current_a) / max(self.efficiency, 1e-12))
        actual_current = min(requested_current, self.max_current_a)
        limited = actual_current < requested_current
        if limited and requested_current > 0:
            duty *= actual_current / requested_current
        voltage = max(0.0, duty * max(0.0, bus_voltage_v - self.voltage_drop_v) * self.efficiency)
        return ESCOutput(requested, duty, voltage, requested_current, actual_current, limited)

    def voltage(self, command, bus_voltage_v):
        return self.output(command, bus_voltage_v, 0.0).motor_voltage_v


@dataclass(frozen=True, slots=True)
class PropellerMap2D:
    diameter_m: float
    rpm_axis: tuple[float, ...]
    advance_ratio_axis: tuple[float, ...]
    ct: tuple[tuple[float, ...], ...]
    cq: tuple[tuple[float, ...], ...]
    boundary: MapBoundaryMode = MapBoundaryMode.ERROR

    def __post_init__(self):
        shape = (len(self.rpm_axis), len(self.advance_ratio_axis))
        if (self.diameter_m <= 0 or len(self.rpm_axis) < 2 or len(self.advance_ratio_axis) < 2
            or any(b <= a for a, b in zip(self.rpm_axis, self.rpm_axis[1:]))
            or any(b <= a for a, b in zip(self.advance_ratio_axis, self.advance_ratio_axis[1:]))
            or np.asarray(self.ct).shape != shape or np.asarray(self.cq).shape != shape):
            raise ValueError("invalid two-dimensional propeller map")

    def coefficients(self, rpm, advance_ratio):
        requested_rpm, requested_j = float(rpm), float(advance_ratio)
        violated = not (self.rpm_axis[0] <= requested_rpm <= self.rpm_axis[-1] and self.advance_ratio_axis[0] <= requested_j <= self.advance_ratio_axis[-1])
        if violated and self.boundary is MapBoundaryMode.ERROR:
            raise PropellerMapEnvelopeError(requested_rpm, requested_j)
        rpm = max(self.rpm_axis[0], min(self.rpm_axis[-1], requested_rpm))
        advance_ratio = max(self.advance_ratio_axis[0], min(self.advance_ratio_axis[-1], requested_j))
        i = min(np.searchsorted(self.rpm_axis, rpm, side="right") - 1, len(self.rpm_axis) - 2)
        j = min(np.searchsorted(self.advance_ratio_axis, advance_ratio, side="right") - 1, len(self.advance_ratio_axis) - 2)
        i, j = max(0, i), max(0, j)
        ar = (rpm - self.rpm_axis[i]) / (self.rpm_axis[i + 1] - self.rpm_axis[i])
        aj = (advance_ratio - self.advance_ratio_axis[j]) / (self.advance_ratio_axis[j + 1] - self.advance_ratio_axis[j])
        def bilinear(table):
            a = np.asarray(table, float)
            return float((1-ar)*(1-aj)*a[i,j] + ar*(1-aj)*a[i+1,j] + (1-ar)*aj*a[i,j+1] + ar*aj*a[i+1,j+1])
        query = MapQuery(requested_rpm, requested_j, rpm, advance_ratio, violated, self.boundary)
        return bilinear(self.ct), bilinear(self.cq), query

    def loads(self, speed_radps, axial_velocity_mps, density_kg_m3):
        n = abs(float(speed_radps)) / (2 * math.pi)
        if n < 1e-12:
            return 0.0, 0.0, MapQuery(0, 0, 0, 0, False, self.boundary)
        rpm = n * 60
        advance_ratio = float(axial_velocity_mps) / (n * self.diameter_m)
        ct, cq, query = self.coefficients(rpm, advance_ratio)
        return (ct * density_kg_m3 * n*n * self.diameter_m**4, cq * density_kg_m3 * n*n * self.diameter_m**5, query)


@dataclass(frozen=True, slots=True)
class PropellerMap:
    diameter_m: float
    advance_ratio: tuple[float, ...]
    ct: tuple[float, ...]
    cq: tuple[float, ...]
    boundary: str = "clamp"

    def coefficients(self, j):
        if j < self.advance_ratio[0] or j > self.advance_ratio[-1]:
            if self.boundary == "error":
                raise ValueError("advance ratio outside propeller map")
            j = max(self.advance_ratio[0], min(self.advance_ratio[-1], j))
        return float(np.interp(j, self.advance_ratio, self.ct)), float(np.interp(j, self.advance_ratio, self.cq))

    def loads(self, speed_radps, axial_velocity_mps, density_kg_m3):
        n = abs(speed_radps) / (2 * math.pi)
        if n < 1e-9:
            return 0.0, 0.0
        ct, cq = self.coefficients(axial_velocity_mps / (n * self.diameter_m))
        return ct*density_kg_m3*n*n*self.diameter_m**4, cq*density_kg_m3*n*n*self.diameter_m**5


@dataclass(frozen=True, slots=True)
class RotorAssembly:
    axis_frd: tuple[float, float, float]
    position_frd_m: tuple[float, float, float]
    rotation_direction: int
    propeller: object

    def loads(self, speed_radps, axial_velocity_mps, density_kg_m3, thrust_multiplier=1.0):
        axis = np.asarray(self.axis_frd, float)
        axis /= np.linalg.norm(axis)
        result = self.propeller.loads(speed_radps, axial_velocity_mps, density_kg_m3)
        thrust, torque = result[:2]
        thrust *= thrust_multiplier
        torque *= thrust_multiplier
        force = axis * thrust
        moment = np.cross(self.position_frd_m, force) - self.rotation_direction * axis * torque
        return BodyLoads(tuple(force), tuple(moment)), (result[2] if len(result) > 2 else None), thrust, torque


def aggregate_rotor_loads(rotors, speeds, air_velocity_frd, density):
    total = BodyLoads()
    for rotor, speed in zip(rotors, speeds, strict=True):
        total += rotor.loads(speed, -float(np.dot(air_velocity_frd, rotor.axis_frd)), density)[0]
    return total
