"""Immutable contracts for atomic simulation steps."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class Termination(str, Enum):
    COMPLETED = "completed"
    ROUTE_COMPLETE = "route-complete"
    AIRCRAFT_TERMINATED = "aircraft-terminated"
    FUEL_EXHAUSTED = "fuel-exhausted"
    ENVELOPE_VIOLATION = "envelope-violation"


@dataclass(frozen=True)
class Event:
    kind: str
    elapsed_time_seconds: float
    terminal: bool = False
    details: Mapping[str, Any] = field(default_factory=dict)

    @property
    def event_id(self) -> str:
        return self.kind


@dataclass(frozen=True)
class StepInput:
    elapsed_time_seconds: float
    requested_dt: float
    latitude_degrees: float
    longitude_degrees: float
    altitude_meters: float
    true_air_speed_mps: float
    mass_kg: float
    phase: str
    target_true_air_speed_mps: float | None = None
    target_altitude_meters: float | None = None
    target_track_degrees: float | None = None
    pressure_altitude_geopotential_meters: float | None = None

    def __post_init__(self) -> None:
        values = (self.elapsed_time_seconds, self.requested_dt, self.latitude_degrees,
                  self.longitude_degrees, self.altitude_meters,
                  self.true_air_speed_mps, self.mass_kg)
        if not all(math.isfinite(value) for value in values):
            raise ValueError("step input values must be finite")
        if (self.pressure_altitude_geopotential_meters is not None
                and not math.isfinite(self.pressure_altitude_geopotential_meters)):
            raise ValueError("pressure altitude must be finite")
        if self.requested_dt <= 0.0:
            raise ValueError("requested_dt must be positive")


@dataclass(frozen=True)
class StepDiagnostics:
    effective_dt: float
    requested_dt: float
    forces_newtons: Mapping[str, float] = field(default_factory=dict)
    events: tuple[Event, ...] = ()
    pressure_altitude_geopotential_meters: float | None = None


@dataclass(frozen=True)
class StepProposal:
    step_input: StepInput
    effective_dt: float
    delta_ground_distance_m: float
    altitude_meters: float
    true_air_speed_mps: float
    mass_kg: float
    phase: str
    terminal: bool = False
    termination: Termination | None = None
    diagnostics: StepDiagnostics | None = None
    pressure_altitude_geopotential_meters: float | None = None

    def validate(self) -> None:
        values = (self.effective_dt, self.delta_ground_distance_m, self.altitude_meters,
                  self.true_air_speed_mps, self.mass_kg)
        if not all(math.isfinite(value) for value in values):
            raise ValueError("step proposal values must be finite")
        if not 0.0 < self.effective_dt <= self.step_input.requested_dt + 1.0e-9:
            raise ValueError("effective_dt must be positive and bounded by requested_dt")
        if self.delta_ground_distance_m < -1.0e-9:
            raise ValueError("step distance must be non-negative")
        if (self.pressure_altitude_geopotential_meters is not None
                and not math.isfinite(self.pressure_altitude_geopotential_meters)):
            raise ValueError("proposal pressure altitude must be finite")
        if self.mass_kg <= 0.0:
            raise ValueError("step mass must be positive")
