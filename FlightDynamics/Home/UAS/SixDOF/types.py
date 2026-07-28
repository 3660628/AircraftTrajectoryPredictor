"""Immutable six-DOF state types (SI, local ENU and body FRD)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

import numpy as np

SCHEMA_VERSION = "six_dof_state_v1"


class TerminationReason(str, Enum):
    MISSION_COMPLETE = "mission_complete"
    MAX_DURATION = "max_duration"
    LOW_BATTERY = "low_battery"
    ENERGY_DEPLETED = "energy_depleted"
    BATTERY_LIMIT = "battery_limit"
    NUMERICAL_FAILURE = "numerical_failure"
    TERRAIN_COLLISION = "terrain_collision"
    OBSTACLE_COLLISION = "obstacle_collision"
    GEOFENCE_VIOLATION = "geofence_violation"
    CORRIDOR_VIOLATION = "corridor_violation"
    MODEL_ERROR = "model_error"


def _tuple(name, value, size):
    a = np.asarray(value, dtype=float)
    if a.shape != (size,) or not np.all(np.isfinite(a)):
        raise ValueError(f"{name} must be a finite vector with shape ({size},)")
    return tuple(float(x) for x in a)


def _scalar(name, value, *, minimum=None):
    value = float(value)
    if not math.isfinite(value) or (minimum is not None and value < minimum):
        raise ValueError(f"invalid {name}")
    return value


@dataclass(frozen=True, slots=True)
class SixDOFState:
    time_s: float
    position_enu_m: tuple[float, float, float]
    velocity_ground_enu_mps: tuple[float, float, float]
    quaternion_body_to_enu_wxyz: tuple[float, float, float, float]
    body_rates_frd_radps: tuple[float, float, float]
    actuator_positions: tuple[float, ...] = ()
    actuator_rates: tuple[float, ...] = ()
    motor_speeds_radps: tuple[float, ...] = ()
    motor_currents_a: tuple[float, ...] = ()
    battery_charge_c: float = 0.0
    battery_rc_voltage_v: float = 0.0
    battery_temperature_k: float = 298.15

    def __post_init__(self):
        object.__setattr__(self, "time_s", _scalar("time_s", self.time_s, minimum=0))
        for n, s in [
            ("position_enu_m", 3),
            ("velocity_ground_enu_mps", 3),
            ("quaternion_body_to_enu_wxyz", 4),
            ("body_rates_frd_radps", 3),
        ]:
            object.__setattr__(self, n, _tuple(n, getattr(self, n), s))
        q = np.asarray(self.quaternion_body_to_enu_wxyz)
        if np.linalg.norm(q) < 1e-12:
            raise ValueError("quaternion norm must be positive")
        for n in ("actuator_positions", "actuator_rates", "motor_speeds_radps", "motor_currents_a"):
            object.__setattr__(self, n, _tuple(n, getattr(self, n), len(getattr(self, n))))
        if len(self.actuator_positions) != len(self.actuator_rates):
            raise ValueError("actuator state sizes differ")
        if len(self.motor_speeds_radps) != len(self.motor_currents_a):
            raise ValueError("motor state sizes differ")
        object.__setattr__(
            self, "battery_charge_c", _scalar("battery_charge_c", self.battery_charge_c)
        )
        object.__setattr__(
            self, "battery_rc_voltage_v", _scalar("battery_rc_voltage_v", self.battery_rc_voltage_v)
        )
        object.__setattr__(
            self,
            "battery_temperature_k",
            _scalar("battery_temperature_k", self.battery_temperature_k, minimum=1e-12),
        )


@dataclass(frozen=True, slots=True)
class StateDerivative:
    position_enu_mps: tuple[float, float, float]
    velocity_enu_mps2: tuple[float, float, float]
    quaternion_wxyz_per_s: tuple[float, float, float, float]
    body_rates_frd_radps2: tuple[float, float, float]
    actuator_positions_per_s: tuple[float, ...] = ()
    actuator_rates_per_s2: tuple[float, ...] = ()
    motor_speeds_radps2: tuple[float, ...] = ()
    motor_currents_aps: tuple[float, ...] = ()
    battery_charge_cps: float = 0.0
    battery_rc_voltage_vps: float = 0.0
    battery_temperature_kps: float = 0.0


@dataclass(frozen=True, slots=True)
class StateLayout:
    actuator_count: int = 0
    motor_count: int = 0
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self):
        if self.schema_version != SCHEMA_VERSION or self.actuator_count < 0 or self.motor_count < 0:
            raise ValueError("unsupported state layout")

    @property
    def size(self):
        return 17 + 2 * self.actuator_count + 2 * self.motor_count

    def pack(self, s):
        if (
            len(s.actuator_positions) != self.actuator_count
            or len(s.motor_speeds_radps) != self.motor_count
        ):
            raise ValueError("state does not match layout")
        out = np.asarray(
            (
                s.time_s,
                *s.position_enu_m,
                *s.velocity_ground_enu_mps,
                *s.quaternion_body_to_enu_wxyz,
                *s.body_rates_frd_radps,
                *s.actuator_positions,
                *s.actuator_rates,
                *s.motor_speeds_radps,
                *s.motor_currents_a,
                s.battery_charge_c,
                s.battery_rc_voltage_v,
                s.battery_temperature_k,
            ),
            float,
        )
        if out.shape != (self.size,) or not np.all(np.isfinite(out)):
            raise ValueError("invalid packed state")
        return out

    def unpack(self, v):
        a = np.asarray(v, float)
        if a.shape != (self.size,) or not np.all(np.isfinite(a)):
            raise ValueError(f"packed state must have shape ({self.size},)")
        i = 0

        def take(n):
            nonlocal i
            x = tuple(a[i : i + n])
            i += n
            return x

        t = float(take(1)[0])
        p = take(3)
        vel = take(3)
        q = take(4)
        rates = take(3)
        ap = take(self.actuator_count)
        ar = take(self.actuator_count)
        ms = take(self.motor_count)
        mi = take(self.motor_count)
        charge, rc, temp = take(3)
        return SixDOFState(t, p, vel, q, rates, ap, ar, ms, mi, charge, rc, temp)

    def pack_derivative(self, d):
        out = np.asarray(
            (
                1.0,
                *d.position_enu_mps,
                *d.velocity_enu_mps2,
                *d.quaternion_wxyz_per_s,
                *d.body_rates_frd_radps2,
                *d.actuator_positions_per_s,
                *d.actuator_rates_per_s2,
                *d.motor_speeds_radps2,
                *d.motor_currents_aps,
                d.battery_charge_cps,
                d.battery_rc_voltage_vps,
                d.battery_temperature_kps,
            ),
            float,
        )
        if out.shape != (self.size,) or not np.all(np.isfinite(out)):
            raise ValueError("derivative does not match layout")
        return out
