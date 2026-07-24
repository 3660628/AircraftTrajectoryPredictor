"""Corridor, geofence, obstacle and swept-segment collision checks."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .core import Vector3


def segment_point_distance(a: Vector3, b: Vector3, p: Vector3) -> float:
    d = b - a
    length2 = d.norm**2
    if length2 == 0:
        return (p - a).norm
    q = p - a
    t = max(0.0, min(1.0, (q.east * d.east + q.north * d.north + q.up * d.up) / length2))
    return (p - (a + d.scaled(t))).norm


@dataclass(frozen=True, slots=True)
class CylinderObstacle:
    center_enu_m: Vector3
    radius_m: float
    min_up_m: float
    max_up_m: float

    def __post_init__(self) -> None:
        if self.radius_m <= 0 or self.max_up_m < self.min_up_m:
            raise ValueError("invalid cylinder obstacle")

    def intersects_segment(self, a: Vector3, b: Vector3) -> bool:
        horizontal = self._horizontal_interval(a, b)
        vertical = self._vertical_interval(a, b)
        return (
            horizontal is not None
            and vertical is not None
            and max(horizontal[0], vertical[0]) <= min(horizontal[1], vertical[1])
        )

    def _horizontal_interval(self, a: Vector3, b: Vector3) -> tuple[float, float] | None:
        x = a.east - self.center_enu_m.east
        y = a.north - self.center_enu_m.north
        dx, dy = b.east - a.east, b.north - a.north
        quadratic = dx * dx + dy * dy
        constant = x * x + y * y - self.radius_m * self.radius_m
        if quadratic == 0:
            return (0.0, 1.0) if constant <= 0 else None
        linear = 2.0 * (x * dx + y * dy)
        discriminant = linear * linear - 4.0 * quadratic * constant
        if discriminant < 0:
            return None
        root = math.sqrt(discriminant)
        low = max(0.0, (-linear - root) / (2.0 * quadratic))
        high = min(1.0, (-linear + root) / (2.0 * quadratic))
        return (low, high) if low <= high else None

    def _vertical_interval(self, a: Vector3, b: Vector3) -> tuple[float, float] | None:
        dz = b.up - a.up
        if dz == 0:
            return (0.0, 1.0) if self.min_up_m <= a.up <= self.max_up_m else None
        first = (self.min_up_m - a.up) / dz
        second = (self.max_up_m - a.up) / dz
        low, high = max(0.0, min(first, second)), min(1.0, max(first, second))
        return (low, high) if low <= high else None



@dataclass(frozen=True, slots=True)
class BoxGeofence:
    min_enu_m: Vector3
    max_enu_m: Vector3

    def __post_init__(self) -> None:
        if any(
            a > b
            for a, b in zip(
                (self.min_enu_m.east, self.min_enu_m.north, self.min_enu_m.up),
                (self.max_enu_m.east, self.max_enu_m.north, self.max_enu_m.up),
            )
        ):
            raise ValueError("invalid geofence bounds")

    def contains(self, p: Vector3) -> bool:
        return (
            self.min_enu_m.east <= p.east <= self.max_enu_m.east
            and self.min_enu_m.north <= p.north <= self.max_enu_m.north
            and self.min_enu_m.up <= p.up <= self.max_enu_m.up
        )


@dataclass(frozen=True, slots=True)
class Corridor:
    centerline_enu_m: tuple[Vector3, ...]
    radius_m: float

    def __post_init__(self) -> None:
        if len(self.centerline_enu_m) < 2 or self.radius_m <= 0:
            raise ValueError("corridor requires a polyline and positive radius")

    def contains(self, p: Vector3) -> bool:
        return (
            min(
                segment_point_distance(a, b, p)
                for a, b in zip(self.centerline_enu_m, self.centerline_enu_m[1:])
            )
            <= self.radius_m
        )
