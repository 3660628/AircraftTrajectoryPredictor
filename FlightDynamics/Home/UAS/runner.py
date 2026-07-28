"""Unified deterministic fixed-step UAS runner."""

from __future__ import annotations

import math
from dataclasses import dataclass

from Home.Simulation.cancellation import CancellationToken

from .contracts import Energy, Environment, Guidance, Mission, VehicleModel
from .core import VehicleState
from .safety import BoxGeofence, Corridor, CylinderObstacle
from .SixDOF.types import TerminationReason


@dataclass(frozen=True, slots=True)
class RunnerConfig:
    dt_s: float
    max_duration_s: float
    low_battery_soc: float | None = 0.1
    low_battery_charge_c: float | None = None

    def __post_init__(self) -> None:
        if (
            not math.isfinite(self.dt_s)
            or self.dt_s <= 0
            or not math.isfinite(self.max_duration_s)
            or self.max_duration_s < 0
        ):
            raise ValueError("invalid runner timing")
        if self.low_battery_soc is not None and not 0 <= self.low_battery_soc <= 1:
            raise ValueError("low_battery_soc must be in [0, 1]")
        if self.low_battery_charge_c is not None and (
            not math.isfinite(self.low_battery_charge_c) or self.low_battery_charge_c < 0
        ):
            raise ValueError("low_battery_charge_c must be non-negative")
        if self.low_battery_soc is not None and self.low_battery_charge_c is not None:
            raise ValueError("low battery SOC and charge thresholds are mutually exclusive")


@dataclass(frozen=True, slots=True)
class UASResult:
    states: tuple[VehicleState, ...]
    termination_reason: TerminationReason
    message: str = ""

    @property
    def final_state(self) -> VehicleState:
        return self.states[-1]


@dataclass(slots=True)
class UASRunner:
    vehicle: VehicleModel
    guidance: Guidance
    mission: Mission
    energy: Energy
    environment: Environment
    geofence: BoxGeofence | None = None
    corridor: Corridor | None = None
    obstacles: tuple[CylinderObstacle, ...] = ()

    def run(
        self,
        initial: VehicleState,
        config: RunnerConfig,
        cancellation_token: CancellationToken | None = None,
    ) -> UASResult:
        states = [initial]
        state = initial
        deadline = initial.time_s + config.max_duration_s
        threshold = (
            config.low_battery_charge_c
            if config.low_battery_charge_c is not None
            else (config.low_battery_soc or 0.0) * self.energy.capacity_c
        )
        while True:
            if cancellation_token is not None:
                cancellation_token.raise_if_cancelled()
            if state.battery.charge_c <= 0:
                return UASResult(tuple(states), TerminationReason.ENERGY_DEPLETED)
            if state.battery.charge_c <= threshold:
                return UASResult(tuple(states), TerminationReason.LOW_BATTERY)
            if self.mission.complete(state):
                return UASResult(tuple(states), TerminationReason.MISSION_COMPLETE)
            remaining = deadline - state.time_s
            if remaining <= 1e-12:
                return UASResult(tuple(states), TerminationReason.MAX_DURATION)
            dt = min(config.dt_s, remaining)
            try:
                env = self.environment.sample(state.position_enu_m, state.time_s)
                step = self.vehicle.step(state, self.guidance.command(state, env), env, dt)
                current = self.energy.current_a(step.state.battery, step.power_w)
                crossing_dt = (state.battery.charge_c - threshold) / current if current > 0 else math.inf
                accepted_dt = min(dt, max(0.0, crossing_dt))
                advanced = self.vehicle.step(
                    state, self.guidance.command(state, env), env, accepted_dt
                ) if accepted_dt < dt else step
                candidate = self.energy.draw(advanced.state, advanced.power_w, accepted_dt)
            except ValueError as exc:
                reason = (
                    TerminationReason.BATTERY_LIMIT
                    if "battery" in str(exc) or "power" in str(exc) or "voltage" in str(exc)
                    else TerminationReason.MODEL_ERROR
                )
                return UASResult(tuple(states), reason, str(exc))
            if candidate.battery.charge_c <= threshold:
                states.append(candidate)
                reason = (
                    TerminationReason.ENERGY_DEPLETED
                    if threshold == 0
                    else TerminationReason.LOW_BATTERY
                )
                return UASResult(tuple(states), reason)
            if candidate.position_enu_m.up <= env.terrain_elevation_m:
                return UASResult(tuple(states), TerminationReason.TERRAIN_COLLISION)
            if any(
                o.intersects_segment(state.position_enu_m, candidate.position_enu_m)
                for o in self.obstacles
            ):
                return UASResult(tuple(states), TerminationReason.OBSTACLE_COLLISION)
            if self.geofence and not self.geofence.contains(candidate.position_enu_m):
                return UASResult(tuple(states), TerminationReason.GEOFENCE_VIOLATION)
            if self.corridor and not self.corridor.contains(candidate.position_enu_m):
                return UASResult(tuple(states), TerminationReason.CORRIDOR_VIOLATION)
            advance = getattr(self.mission, "advance_segment", None)
            if advance is not None:
                advance(state.position_enu_m, candidate.position_enu_m)
            state = candidate
            states.append(state)
