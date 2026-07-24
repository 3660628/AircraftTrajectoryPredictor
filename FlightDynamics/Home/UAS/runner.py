"""Unified deterministic fixed-step UAS runner."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from .contracts import Energy, Environment, Guidance, Mission, VehicleModel
from .core import VehicleState
from .safety import BoxGeofence, Corridor, CylinderObstacle


class TerminationReason(str, Enum):
    MISSION_COMPLETE = "mission_complete"
    MAX_DURATION = "max_duration"
    ENERGY_DEPLETED = "energy_depleted"
    BATTERY_LIMIT = "battery_limit"
    TERRAIN_COLLISION = "terrain_collision"
    OBSTACLE_COLLISION = "obstacle_collision"
    GEOFENCE_VIOLATION = "geofence_violation"
    CORRIDOR_VIOLATION = "corridor_violation"
    MODEL_ERROR = "model_error"


@dataclass(frozen=True, slots=True)
class RunnerConfig:
    dt_s: float
    max_duration_s: float

    def __post_init__(self) -> None:
        if (
            not math.isfinite(self.dt_s)
            or self.dt_s <= 0
            or not math.isfinite(self.max_duration_s)
            or self.max_duration_s < 0
        ):
            raise ValueError("invalid runner timing")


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

    def run(self, initial: VehicleState, config: RunnerConfig) -> UASResult:
        states = [initial]
        state = initial
        deadline = initial.time_s + config.max_duration_s
        while True:
            if self.mission.complete(state):
                return UASResult(tuple(states), TerminationReason.MISSION_COMPLETE)
            if state.battery.charge_c <= 0:
                return UASResult(tuple(states), TerminationReason.ENERGY_DEPLETED)
            remaining = deadline - state.time_s
            if remaining <= 1e-12:
                return UASResult(tuple(states), TerminationReason.MAX_DURATION)
            dt = min(config.dt_s, remaining)
            try:
                env = self.environment.sample(state.position_enu_m, state.time_s)
                step = self.vehicle.step(state, self.guidance.command(state, env), env, dt)
                candidate = self.energy.draw(step.state, step.power_w, dt)
            except ValueError as exc:
                reason = (
                    TerminationReason.BATTERY_LIMIT
                    if "battery" in str(exc) or "power" in str(exc) or "voltage" in str(exc)
                    else TerminationReason.MODEL_ERROR
                )
                return UASResult(tuple(states), reason, str(exc))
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
