"""Unified continuous terminal-event detection and priority selection."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from .collision import swept_collision
from .frames import quaternion_slerp

EVENT_PRIORITY = {
    "numerical_failure": 0,
    "collision": 1,
    "battery_limit": 2,
    "energy": 3,  # legacy internal event name
    "energy_depleted": 3,
    "low_battery": 3,
    "geofence": 4,
    "mission_complete": 5,
    "max_time": 6,
}


@dataclass(frozen=True, slots=True)
class SafetyEvent:
    kind: str
    time_s: float
    fraction: float
    terminal: bool = True
    details: tuple[tuple[str, object], ...] = ()


def select_event(candidates):
    candidates = tuple(candidates)
    if not candidates:
        return None
    earliest = min(event.fraction for event in candidates)
    simultaneous = [event for event in candidates if abs(event.fraction - earliest) <= 1e-9]
    return min(simultaneous, key=lambda event: EVENT_PRIORITY[event.kind])


@dataclass(frozen=True, slots=True)
class EventDetector:
    obstacles: tuple[object, ...] = ()
    vehicle_bounds: object | None = None
    geofence_min: tuple[float, float, float] | None = None
    geofence_max: tuple[float, float, float] | None = None
    max_time_s: float = math.inf
    energy_min_charge_c: float | None = None
    tolerance_s: float = 1e-6
    max_iterations: int = 50

    def candidates(self, start, end, *, mission_complete=False):
        dt = end.time_s - start.time_s
        events = []
        finite = np.all(
            np.isfinite(
                (
                    end.time_s,
                    *end.position_enu_m,
                    *end.velocity_ground_enu_mps,
                    *end.quaternion_body_to_enu_wxyz,
                    *end.body_rates_frd_radps,
                )
            )
        )
        if not finite:
            events.append(SafetyEvent("numerical_failure", start.time_s, 0.0))
        if self.vehicle_bounds is not None:
            for obstacle in self.obstacles:
                hit = swept_collision(
                    start.position_enu_m, end.position_enu_m, self.vehicle_bounds, obstacle
                )
                if hit:
                    events.append(
                        SafetyEvent("collision", start.time_s + dt * hit.fraction, hit.fraction)
                    )
        if self.energy_min_charge_c is not None:
            threshold = self.energy_min_charge_c
            if start.battery_charge_c <= threshold:
                kind = "energy_depleted" if start.battery_charge_c <= 0 else "low_battery"
                events.append(SafetyEvent(kind, start.time_s, 0.0))
            elif end.battery_charge_c <= threshold:
                fraction = (start.battery_charge_c - threshold) / max(
                    start.battery_charge_c - end.battery_charge_c, 1e-15
                )
                kind = "energy_depleted" if threshold == 0 else "low_battery"
                events.append(SafetyEvent(kind, start.time_s + dt * fraction, fraction))
        if self.geofence_min is not None:
            low, high = np.asarray(self.geofence_min), np.asarray(self.geofence_max)
            a, b = np.asarray(start.position_enu_m), np.asarray(end.position_enu_m)
            for i in range(3):
                if b[i] < low[i] <= a[i]:
                    f = (a[i] - low[i]) / max(a[i] - b[i], 1e-15)
                    events.append(SafetyEvent("geofence", start.time_s + dt * f, f))
                elif b[i] > high[i] >= a[i]:
                    f = (high[i] - a[i]) / max(b[i] - a[i], 1e-15)
                    events.append(SafetyEvent("geofence", start.time_s + dt * f, f))
        if mission_complete:
            events.append(SafetyEvent("mission_complete", end.time_s, 1.0))
        if end.time_s >= self.max_time_s:
            f = max(0.0, min(1.0, (self.max_time_s - start.time_s) / max(dt, 1e-15)))
            events.append(SafetyEvent("max_time", self.max_time_s, f))
        return tuple(events)

    def locate(self, start, dt_s, propagate, predicate, kind):
        low, high = 0.0, dt_s
        for _ in range(self.max_iterations):
            if high - low <= self.tolerance_s:
                break
            mid = (low + high) / 2
            if predicate(propagate(mid)):
                high = mid
            else:
                low = mid
        return SafetyEvent(kind, start.time_s + high, high / dt_s)


def interpolate_terminal(start, end, event):
    f = max(0.0, min(1.0, event.fraction))

    def mix(a, b):
        return tuple((1 - f) * np.asarray(a) + f * np.asarray(b))

    return replace(
        end,
        time_s=event.time_s,
        position_enu_m=mix(start.position_enu_m, end.position_enu_m),
        velocity_ground_enu_mps=mix(start.velocity_ground_enu_mps, end.velocity_ground_enu_mps),
        quaternion_body_to_enu_wxyz=tuple(
            quaternion_slerp(start.quaternion_body_to_enu_wxyz, end.quaternion_body_to_enu_wxyz, f)
        ),
        body_rates_frd_radps=mix(start.body_rates_frd_radps, end.body_rates_frd_radps),
        battery_charge_c=(1 - f) * start.battery_charge_c + f * end.battery_charge_c,
    )
