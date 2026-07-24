"""Waypoint mission and direct-to guidance."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .core import ControlCommand, EnvironmentSample, Vector3, VehicleState


@dataclass(slots=True)
class WaypointMission:
    waypoints_enu_m: tuple[Vector3, ...]
    acceptance_radius_m: float = 5.0
    _current_index: int = field(default=0, init=False, repr=False)

    def __post_init__(self) -> None:
        if (
            not self.waypoints_enu_m
            or self.acceptance_radius_m <= 0
            or not math.isfinite(self.acceptance_radius_m)
        ):
            raise ValueError("mission requires waypoints and positive radius")

    @property
    def current_target(self) -> Vector3 | None:
        if self._current_index >= len(self.waypoints_enu_m):
            return None
        return self.waypoints_enu_m[self._current_index]

    @property
    def reached_waypoint_count(self) -> int:
        return self._current_index

    def complete(self, state: VehicleState) -> bool:
        self.advance_segment(state.position_enu_m, state.position_enu_m)
        return self._current_index >= len(self.waypoints_enu_m)

    def advance_segment(self, start: Vector3, end: Vector3) -> None:
        """Advance through waypoint acceptance spheres in path order."""
        minimum_t = 0.0
        while self._current_index < len(self.waypoints_enu_m):
            interval = _segment_sphere_interval(
                start, end, self.waypoints_enu_m[self._current_index], self.acceptance_radius_m
            )
            if interval is None or interval[1] < minimum_t:
                return
            minimum_t = max(minimum_t, interval[0])
            self._current_index += 1


@dataclass(frozen=True, slots=True)
class DirectToGuidance:
    target_enu_m: Vector3
    speed_mps: float
    throttle: float = 0.6

    def command(self, state: VehicleState, environment: EnvironmentSample) -> ControlCommand:
        return _command_to(self.target_enu_m, self.speed_mps, self.throttle, state)


@dataclass(frozen=True, slots=True)
class WaypointGuidance:
    mission: WaypointMission
    speed_mps: float
    throttle: float = 0.6

    def command(self, state: VehicleState, environment: EnvironmentSample) -> ControlCommand:
        target = self.mission.current_target
        if target is None:
            return ControlCommand(0.0, 0.0, 0.0, 0.0)
        return _command_to(target, self.speed_mps, self.throttle, state)


def _command_to(target: Vector3, speed: float, throttle: float, state: VehicleState) -> ControlCommand:
    delta = target - state.position_enu_m
    return ControlCommand(
        math.atan2(delta.north, delta.east),
        speed,
        max(-speed, min(speed, delta.up)),
        throttle,
    )


def _segment_sphere_interval(
    start: Vector3, end: Vector3, center: Vector3, radius: float
) -> tuple[float, float] | None:
    direction = end - start
    offset = start - center
    a = direction.norm**2
    c = offset.norm**2 - radius**2
    if a == 0:
        return (0.0, 1.0) if c <= 0 else None
    b = 2.0 * (
        offset.east * direction.east
        + offset.north * direction.north
        + offset.up * direction.up
    )
    discriminant = b * b - 4.0 * a * c
    if discriminant < 0:
        return None
    root = math.sqrt(discriminant)
    low = max(0.0, (-b - root) / (2.0 * a))
    high = min(1.0, (-b + root) / (2.0 * a))
    return (low, high) if low <= high else None
