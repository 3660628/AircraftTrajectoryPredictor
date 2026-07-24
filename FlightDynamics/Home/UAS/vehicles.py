"""Small fixed-wing and multirotor point-mass 3DOF reference models."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from .contracts import VehicleStep
from .core import ControlCommand, EnvironmentSample, Vector3, VehicleState, finite


@dataclass(frozen=True, slots=True)
class FixedWing3DOF:
    cruise_power_w: float = 120.0
    min_airspeed_mps: float = 8.0
    max_airspeed_mps: float = 35.0
    max_climb_rate_mps: float = 5.0

    def __post_init__(self) -> None:
        for n in ("cruise_power_w", "min_airspeed_mps", "max_airspeed_mps", "max_climb_rate_mps"):
            finite(n, getattr(self, n))
        if (
            self.cruise_power_w < 0
            or self.min_airspeed_mps <= 0
            or self.max_airspeed_mps < self.min_airspeed_mps
            or self.max_climb_rate_mps <= 0
        ):
            raise ValueError("invalid fixed-wing parameters")

    def step(
        self,
        state: VehicleState,
        command: ControlCommand,
        environment: EnvironmentSample,
        dt_s: float,
    ) -> VehicleStep:
        if not math.isfinite(dt_s) or dt_s <= 0:
            raise ValueError("dt_s must be positive")
        if not self.min_airspeed_mps <= command.speed_mps <= self.max_airspeed_mps:
            raise ValueError("fixed-wing airspeed outside envelope")
        climb = max(-self.max_climb_rate_mps, min(self.max_climb_rate_mps, command.climb_rate_mps))
        horizontal = math.sqrt(max(0, command.speed_mps**2 - climb**2))
        air = Vector3(
            horizontal * math.cos(command.course_rad),
            horizontal * math.sin(command.course_rad),
            climb,
        )
        ground = air + environment.wind_enu_mps
        candidate = replace(
            state,
            time_s=state.time_s + dt_s,
            position_enu_m=state.position_enu_m + ground.scaled(dt_s),
            velocity_enu_mps=ground,
        )
        power = self.cruise_power_w * (
            0.35 + 0.65 * command.throttle
        ) + state.mass_kg * 9.80665 * max(0, climb)
        return VehicleStep(candidate, power)


@dataclass(frozen=True, slots=True)
class Multirotor3DOF:
    hover_power_w: float = 180.0
    max_speed_mps: float = 20.0
    max_climb_rate_mps: float = 6.0

    def __post_init__(self) -> None:
        if self.hover_power_w <= 0 or self.max_speed_mps <= 0 or self.max_climb_rate_mps <= 0:
            raise ValueError("invalid multirotor parameters")

    def step(
        self,
        state: VehicleState,
        command: ControlCommand,
        environment: EnvironmentSample,
        dt_s: float,
    ) -> VehicleStep:
        if not math.isfinite(dt_s) or dt_s <= 0:
            raise ValueError("dt_s must be positive")
        if (
            command.speed_mps > self.max_speed_mps
            or abs(command.climb_rate_mps) > self.max_climb_rate_mps
        ):
            raise ValueError("multirotor command outside envelope")
        air = Vector3(
            command.speed_mps * math.cos(command.course_rad),
            command.speed_mps * math.sin(command.course_rad),
            command.climb_rate_mps,
        )
        ground = air + environment.wind_enu_mps
        candidate = replace(
            state,
            time_s=state.time_s + dt_s,
            position_enu_m=state.position_enu_m + ground.scaled(dt_s),
            velocity_enu_mps=ground,
        )
        ratio = ground.norm / self.max_speed_mps
        return VehicleStep(candidate, self.hover_power_w * (1 + 0.5 * ratio * ratio))
