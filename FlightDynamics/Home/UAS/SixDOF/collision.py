"""Continuous swept collision primitives and conservative vehicle bounds."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True, slots=True)
class VehicleBounds:
    sphere_radius_m: float
    capsule_half_length_m: float = 0.0

    @classmethod
    def fixed_wing(cls, span_m=2.0, length_m=1.5):
        return cls(max(0.15, span_m * 0.18), max(0.0, length_m * 0.5))

    @classmethod
    def rotorcraft(cls, rotor_radius_m=0.25, arm_m=0.3):
        return cls(max(0.1, rotor_radius_m + arm_m), 0.0)


@dataclass(frozen=True, slots=True)
class Terrain:
    elevation_m: float = 0.0


@dataclass(frozen=True, slots=True)
class Cylinder:
    center_enu_m: tuple[float, float, float]
    radius_m: float
    min_up_m: float
    max_up_m: float


@dataclass(frozen=True, slots=True)
class AABB:
    minimum_enu_m: tuple[float, float, float]
    maximum_enu_m: tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class Sphere:
    center_enu_m: tuple[float, float, float]
    radius_m: float


@dataclass(frozen=True, slots=True)
class Capsule:
    start_enu_m: tuple[float, float, float]
    end_enu_m: tuple[float, float, float]
    radius_m: float


@dataclass(frozen=True, slots=True)
class CollisionHit:
    fraction: float
    obstacle: object


def swept_collision(start, end, bounds: VehicleBounds, obstacle) -> CollisionHit | None:
    a, b = np.asarray(start, float), np.asarray(end, float)
    r = bounds.sphere_radius_m + bounds.capsule_half_length_m
    if isinstance(obstacle, Terrain):
        da, db = a[2] - r - obstacle.elevation_m, b[2] - r - obstacle.elevation_m
        if da <= 0:
            return CollisionHit(0.0, obstacle)
        if db <= 0:
            return CollisionHit(da / max(da - db, 1e-15), obstacle)
        return None
    if isinstance(obstacle, Sphere):
        return _segment_sphere(a, b, obstacle.center_enu_m, r + obstacle.radius_m, obstacle)
    if isinstance(obstacle, Capsule):
        return _segment_capsule(
            a, b, obstacle.start_enu_m, obstacle.end_enu_m, r + obstacle.radius_m, obstacle
        )
    if isinstance(obstacle, Cylinder):
        return _segment_finite_cylinder(a, b, obstacle, r)
    if isinstance(obstacle, AABB):
        low = np.asarray(obstacle.minimum_enu_m) - r
        high = np.asarray(obstacle.maximum_enu_m) + r
        direction = b - a
        enter, leave = 0.0, 1.0
        for i in range(3):
            if abs(direction[i]) < 1e-15:
                if a[i] < low[i] or a[i] > high[i]:
                    return None
            else:
                x, y = (low[i] - a[i]) / direction[i], (high[i] - a[i]) / direction[i]
                enter, leave = max(enter, min(x, y)), min(leave, max(x, y))
                if enter > leave:
                    return None
        return CollisionHit(max(0.0, enter), obstacle)
    raise TypeError("unsupported collision primitive")


def _segment_sphere(a, b, center, radius, obstacle):
    a, b, center = np.asarray(a, float), np.asarray(b, float), np.asarray(center, float)
    d, m = b - a, a - center
    c = float(m @ m - radius * radius)
    if c <= 0:
        return CollisionHit(0.0, obstacle)
    q = float(d @ d)
    if q <= 1e-15:
        return None
    discriminant = float((m @ d) ** 2 - q * c)
    if discriminant < 0:
        return None
    t = (-(m @ d) - np.sqrt(discriminant)) / q
    return CollisionHit(float(t), obstacle) if 0 <= t <= 1 else None


def _closest_segment_parameters(p1, q1, p2, q2):
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a, e, f = float(d1 @ d1), float(d2 @ d2), float(d2 @ r)
    if a <= 1e-15 and e <= 1e-15:
        return 0.0, 0.0
    if a <= 1e-15:
        return 0.0, np.clip(f / e, 0, 1)
    c = float(d1 @ r)
    if e <= 1e-15:
        return np.clip(-c / a, 0, 1), 0.0
    b = float(d1 @ d2)
    den = a * e - b * b
    s = 0.0 if den == 0 else np.clip((b * f - c * e) / den, 0, 1)
    t = (b * s + f) / e
    if t < 0:
        return np.clip(-c / a, 0, 1), 0.0
    if t > 1:
        return np.clip((b - c) / a, 0, 1), 1.0
    return s, t


def _segment_capsule(a, b, c, d, radius, obstacle):
    c, d = np.asarray(c, float), np.asarray(d, float)
    s, t = _closest_segment_parameters(a, b, c, d)
    if np.linalg.norm((a + s * (b - a)) - (c + t * (d - c))) > radius:
        return None
    lo, hi = 0.0, float(s)
    for _ in range(50):
        mid = (lo + hi) / 2
        _, u = _closest_segment_parameters(a, a + mid * (b - a), c, d)
        point = a + mid * (b - a)
        axis = c + u * (d - c)
        if np.linalg.norm(point - axis) <= radius:
            hi = mid
        else:
            lo = mid
    return CollisionHit(hi, obstacle)


def _segment_finite_cylinder(a, b, obstacle, padding):
    center = np.asarray(obstacle.center_enu_m, float)[:2]
    radius = obstacle.radius_m + padding
    zlo, zhi = obstacle.min_up_m - padding, obstacle.max_up_m + padding
    d = b - a
    radial = _segment_sphere(a[:2], b[:2], center, radius, obstacle)
    if radial is None and np.linalg.norm(a[:2] - center) > radius:
        return None
    qa = float(d[:2] @ d[:2])
    m = a[:2] - center
    if qa <= 1e-15:
        rlo, rhi = (0.0, 1.0)
    else:
        disc = float((m @ d[:2]) ** 2 - qa * (m @ m - radius * radius))
        if disc < 0:
            return None
        roots = sorted(((-(m @ d[:2]) - np.sqrt(disc)) / qa, (-(m @ d[:2]) + np.sqrt(disc)) / qa))
        rlo, rhi = max(0, roots[0]), min(1, roots[1])
    if abs(d[2]) <= 1e-15:
        if not zlo <= a[2] <= zhi:
            return None
        zstart, zend = 0.0, 1.0
    else:
        roots = sorted(((zlo - a[2]) / d[2], (zhi - a[2]) / d[2]))
        zstart, zend = max(0, roots[0]), min(1, roots[1])
    enter, leave = max(rlo, zstart), min(rhi, zend)
    return CollisionHit(enter, obstacle) if enter <= leave else None
