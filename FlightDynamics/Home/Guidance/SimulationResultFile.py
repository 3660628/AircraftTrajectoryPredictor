"""Structured simulation output independent of file exporters."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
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
    commandedGroundTrackDegrees: float | None = None
    resultingGroundTrackDegrees: float | None = None
    airHeadingDegrees: float | None = None
    sampleId: str = ""
    headingDegrees: float | None = None
    windSpeedMetersPerSecond: float | None = None
    windDirectionDegrees: float | None = None
    effectiveDeltaTimeSeconds: float = 0.0
    massKilograms: float | None = None
    phase: str | None = None
    thrustNewtons: float | None = None
    dragNewtons: float | None = None
    liftNewtons: float | None = None
    events: tuple[Any, ...] = field(default_factory=tuple)
    eventIds: tuple[str, ...] = field(default_factory=tuple)
    terminationReason: str | None = None
    stateSequenceNumber: int | None = None
    kernelImplementation: str | None = None
    pressureAltitudeGeopotentialMeters: float | None = None
    gravityMetersPerSquareSecond: float | None = None
    loadFactor: float | None = None
    flightPathAngleEvaluationDegrees: float | None = None
    diagnosticEvaluationPoint: str | None = None

    def __post_init__(self) -> None:
        if not self.sampleId:
            identity = [
                self.name,
                float(self.elapsedTimeSeconds),
                float(self.latitudeDegrees),
                float(self.longitudeDegrees),
            ]
            payload = json.dumps(identity, ensure_ascii=False, separators=(",", ":"))
            object.__setattr__(
                self,
                "sampleId",
                "trajectory-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20],
            )

    @property
    def trackDegrees(self) -> float | None:
        return self.groundTrackDegrees


TrackSample = TrajectorySample
ProfileSample = TrajectorySample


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
    context: Any | None = None
    energyUsedJoules: float | None = None
    finalBatteryStateOfCharge: float | None = None
    fullStateSamples: tuple[Any, ...] = field(default_factory=tuple)
    fullStateArtifact: Path | None = None
    stateRetentionPolicy: str | None = None
    integrationTickCount: int | None = None
    outputSampleCount: int | None = None

    @property
    def trackSamples(self) -> tuple[TrajectorySample, ...]:
        return self.samples

    @property
    def profileSamples(self) -> tuple[TrajectorySample, ...]:
        return self.samples
