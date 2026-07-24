"""Immutable SI-domain primitives for research and teaching UAS simulations."""

from __future__ import annotations

import math
from dataclasses import dataclass


def finite(name: str, value: float) -> None:
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")


@dataclass(frozen=True, slots=True)
class Vector3:
    """Local ENU vector; position is metres, velocity is metres/second."""

    east: float
    north: float
    up: float

    def __post_init__(self) -> None:
        for name, value in (("east", self.east), ("north", self.north), ("up", self.up)):
            finite(name, value)

    def __add__(self, other: "Vector3") -> "Vector3":
        return Vector3(self.east + other.east, self.north + other.north, self.up + other.up)

    def __sub__(self, other: "Vector3") -> "Vector3":
        return Vector3(self.east - other.east, self.north - other.north, self.up - other.up)

    def scaled(self, factor: float) -> "Vector3":
        finite("factor", factor)
        return Vector3(self.east * factor, self.north * factor, self.up * factor)

    @property
    def norm(self) -> float:
        return math.sqrt(self.east**2 + self.north**2 + self.up**2)


@dataclass(frozen=True, slots=True)
class BatteryState:
    charge_c: float
    temperature_k: float = 298.15

    def __post_init__(self) -> None:
        finite("charge_c", self.charge_c)
        finite("temperature_k", self.temperature_k)
        if self.charge_c < 0 or self.temperature_k <= 0:
            raise ValueError("charge_c must be non-negative and temperature_k positive")


@dataclass(frozen=True, slots=True)
class VehicleState:
    time_s: float
    position_enu_m: Vector3
    velocity_enu_mps: Vector3
    mass_kg: float
    battery: BatteryState

    def __post_init__(self) -> None:
        finite("time_s", self.time_s)
        finite("mass_kg", self.mass_kg)
        if self.time_s < 0 or self.mass_kg <= 0:
            raise ValueError("time_s must be non-negative and mass_kg positive")


@dataclass(frozen=True, slots=True)
class ControlCommand:
    course_rad: float
    speed_mps: float
    climb_rate_mps: float = 0.0
    throttle: float = 0.5

    def __post_init__(self) -> None:
        for name, value in (
            ("course_rad", self.course_rad),
            ("speed_mps", self.speed_mps),
            ("climb_rate_mps", self.climb_rate_mps),
            ("throttle", self.throttle),
        ):
            finite(name, value)
        if self.speed_mps < 0 or not 0 <= self.throttle <= 1:
            raise ValueError("speed_mps must be non-negative and throttle in [0, 1]")


@dataclass(frozen=True, slots=True)
class EnvironmentSample:
    wind_enu_mps: Vector3
    air_density_kg_m3: float
    terrain_elevation_m: float

    def __post_init__(self) -> None:
        finite("air_density_kg_m3", self.air_density_kg_m3)
        finite("terrain_elevation_m", self.terrain_elevation_m)
        if self.air_density_kg_m3 <= 0:
            raise ValueError("air_density_kg_m3 must be positive")
