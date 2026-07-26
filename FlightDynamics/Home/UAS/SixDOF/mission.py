"""Mission-level state machine and kinematic guidance targets."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

import numpy as np


class MissionPhase(StrEnum):
    TAKEOFF = "takeoff"
    CRUISE = "cruise"
    RETURN = "return"
    LANDING = "landing"
    COMPLETE = "complete"
    FAILURE = "failure"


@dataclass(frozen=True, slots=True)
class GuidanceTarget:
    position_enu_m: tuple[float, float, float]
    velocity_enu_mps: tuple[float, float, float]
    heading_rad: float
    airspeed_mps: float
    phase: MissionPhase
    waypoint_index: int


@dataclass(frozen=True, slots=True)
class MissionCheckpoint:
    phase: MissionPhase
    waypoint_index: int
    previous_position_enu_m: tuple[float, float, float] | None


@dataclass(slots=True)
class MissionManager:
    waypoints: tuple[tuple[float, float, float], ...]
    cruise_speed_mps: float = 12.0
    acceptance_radius_m: float = 2.0
    takeoff_altitude_m: float = 10.0
    home_enu_m: tuple[float, float, float] = (0.0, 0.0, 0.0)
    phase: MissionPhase = MissionPhase.TAKEOFF
    waypoint_index: int = 0
    previous_position_enu_m: tuple[float, float, float] | None = None

    def __post_init__(self) -> None:
        if not self.waypoints:
            raise ValueError("mission requires at least one waypoint")
        if self.cruise_speed_mps <= 0 or self.acceptance_radius_m <= 0:
            raise ValueError("mission speed and acceptance radius must be positive")
        self.waypoints = tuple(tuple(float(x) for x in point) for point in self.waypoints)

    @property
    def complete(self) -> bool:
        return self.phase is MissionPhase.COMPLETE

    def checkpoint(self) -> MissionCheckpoint:
        return MissionCheckpoint(self.phase, self.waypoint_index, self.previous_position_enu_m)

    def rollback(self, checkpoint: MissionCheckpoint) -> None:
        self.phase = checkpoint.phase
        self.waypoint_index = checkpoint.waypoint_index
        self.previous_position_enu_m = checkpoint.previous_position_enu_m

    def fail(self) -> None:
        self.phase = MissionPhase.FAILURE

    def request_return(self) -> None:
        if self.phase not in {MissionPhase.COMPLETE, MissionPhase.FAILURE}:
            self.phase = MissionPhase.RETURN

    def update(self, position_enu_m) -> GuidanceTarget:
        p = tuple(float(x) for x in position_enu_m)
        if self.phase is MissionPhase.TAKEOFF and p[2] >= self.takeoff_altitude_m:
            self.phase = MissionPhase.CRUISE
        target = self._target_position()
        if self.phase in {MissionPhase.CRUISE, MissionPhase.RETURN} and self._crossed(p, target):
            if self.phase is MissionPhase.CRUISE and self.waypoint_index + 1 < len(self.waypoints):
                self.waypoint_index += 1
            elif self.phase is MissionPhase.CRUISE:
                self.phase = MissionPhase.RETURN
            elif self.phase is MissionPhase.RETURN:
                self.phase = MissionPhase.LANDING
            target = self._target_position()
        if (
            self.phase is MissionPhase.LANDING
            and np.linalg.norm(np.asarray(p) - self.home_enu_m) <= self.acceptance_radius_m
        ):
            self.phase = MissionPhase.COMPLETE
        self.previous_position_enu_m = p
        return self.guidance_target(p)

    def guidance_target(self, position_enu_m) -> GuidanceTarget:
        target = np.asarray(self._target_position(), float)
        delta = target - np.asarray(position_enu_m, float)
        distance = float(np.linalg.norm(delta))
        velocity = delta / distance * self.cruise_speed_mps if distance > 1e-12 else np.zeros(3)
        if self.phase is MissionPhase.TAKEOFF:
            velocity[2] = max(2.0, velocity[2])
        if self.phase is MissionPhase.LANDING:
            velocity[2] = min(-1.0, velocity[2])
        heading = (
            math.atan2(float(velocity[1]), float(velocity[0]))
            if np.linalg.norm(velocity[:2])
            else 0.0
        )
        return GuidanceTarget(
            tuple(target),
            tuple(velocity),
            heading,
            self.cruise_speed_mps,
            self.phase,
            self.waypoint_index,
        )

    def _target_position(self):
        if self.phase is MissionPhase.TAKEOFF:
            return (
                self.home_enu_m[0],
                self.home_enu_m[1],
                max(self.takeoff_altitude_m, self.waypoints[0][2]),
            )
        if self.phase is MissionPhase.CRUISE:
            return self.waypoints[self.waypoint_index]
        if self.phase is MissionPhase.RETURN:
            return (
                self.home_enu_m[0],
                self.home_enu_m[1],
                max(self.takeoff_altitude_m, self.home_enu_m[2]),
            )
        return self.home_enu_m

    def _crossed(self, current, target) -> bool:
        target_v = np.asarray(target, float)
        current_v = np.asarray(current, float)
        if np.linalg.norm(current_v - target_v) <= self.acceptance_radius_m:
            return True
        if self.previous_position_enu_m is None:
            return False
        previous = np.asarray(self.previous_position_enu_m, float)
        segment = current_v - previous
        length2 = float(segment @ segment)
        if length2 <= 1e-15:
            return False
        fraction = max(0.0, min(1.0, float((target_v - previous) @ segment / length2)))
        closest = previous + fraction * segment
        return np.linalg.norm(closest - target_v) <= self.acceptance_radius_m
