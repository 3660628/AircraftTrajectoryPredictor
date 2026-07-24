"""Structured simulation output independent of file exporters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class TrajectorySample:
    name: str
    elapsedTimeSeconds: float
    latitudeDegrees: float
    longitudeDegrees: float
    altitudeMeters: float
    trueAirSpeedMetersPerSecond: float | None = None
    groundSpeedMetersPerSecond: float | None = None
    groundTrackDegrees: float | None = None


@dataclass(frozen=True)
class SimulationResult:
    completed: bool
    flightType: str
    elapsedTimeSeconds: float
    distanceMeters: float
    initialMassKilograms: float
    finalMassKilograms: float
    samples: tuple[TrajectorySample, ...] = field(default_factory=tuple)
    constraintEvaluations: tuple[Any, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)
    terminationReason: str | None = None
    artifacts: tuple[str, ...] = field(default_factory=tuple)
