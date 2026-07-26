"""Deterministic wind fields and wind-triangle calculations."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol, Sequence

Knots2MetersPerSecond = 0.514444444
MetersPerSecond2Knots = 1.94384449


@dataclass(frozen=True)
class Wind:
    """Wind direction uses the meteorological convention: direction *from*."""

    windSpeedMetersPerSecond: float = 0.0
    windDirectionDegrees: float = 0.0

    def __post_init__(self) -> None:
        if self.windSpeedMetersPerSecond < 0.0:
            raise ValueError("wind speed must be non-negative")
        if not 0.0 <= self.windDirectionDegrees <= 360.0:
            raise ValueError("wind direction must be in [0, 360]")

    @property
    def directionToDegrees(self) -> float:
        return (self.windDirectionDegrees + 180.0) % 360.0

    def componentsMetersPerSecond(self) -> tuple[float, float]:
        """Return east and north velocity components."""
        angle = math.radians(self.directionToDegrees)
        return (self.windSpeedMetersPerSecond * math.sin(angle),
                self.windSpeedMetersPerSecond * math.cos(angle))


class WindField(Protocol):
    def windAt(self, altitudeMeters: float, latitudeDegrees: float = 0.0,
               longitudeDegrees: float = 0.0, elapsedTimeSeconds: float = 0.0) -> Wind: ...


class StillAirWindField:
    def windAt(self, altitudeMeters: float, latitudeDegrees: float = 0.0,
               longitudeDegrees: float = 0.0, elapsedTimeSeconds: float = 0.0) -> Wind:
        return Wind()


class ConstantWindField:
    def __init__(self, wind: Wind):
        if not isinstance(wind, Wind):
            raise TypeError("wind must be a Wind")
        self.wind = wind

    def windAt(self, altitudeMeters: float, latitudeDegrees: float = 0.0,
               longitudeDegrees: float = 0.0, elapsedTimeSeconds: float = 0.0) -> Wind:
        return self.wind


class LayeredWindField:
    """Piecewise-constant winds selected by increasing layer base altitude."""

    def __init__(self, layers: Sequence[tuple[float, Wind]]):
        if not layers:
            raise ValueError("at least one wind layer is required")
        self.layers = tuple(sorted(layers, key=lambda item: item[0]))
        if self.layers[0][0] > 0.0:
            raise ValueError("the first wind layer must start at or below zero metres")
        if any(not isinstance(wind, Wind) for _, wind in self.layers):
            raise TypeError("each layer value must be a Wind")

    def windAt(self, altitudeMeters: float, latitudeDegrees: float = 0.0,
               longitudeDegrees: float = 0.0, elapsedTimeSeconds: float = 0.0) -> Wind:
        selected = self.layers[0][1]
        for baseAltitudeMeters, wind in self.layers:
            if altitudeMeters < baseAltitudeMeters:
                break
            selected = wind
        return selected


@dataclass(frozen=True)
class WindTriangleResult:
    """Explicit air/ground velocity solution in the local ENU frame."""

    trueAirSpeedMetersPerSecond: float
    groundSpeedMetersPerSecond: float
    airHeadingDegrees: float
    commandedGroundTrackDegrees: float | None
    resultingGroundTrackDegrees: float
    windCorrectionAngleDegrees: float
    groundVelocityEastMetersPerSecond: float
    groundVelocityNorthMetersPerSecond: float

    @property
    def headingDegrees(self) -> float:
        """Deprecated compatibility alias for ``airHeadingDegrees``."""
        return self.airHeadingDegrees

    @property
    def groundTrackDegrees(self) -> float:
        """Deprecated compatibility alias for ``resultingGroundTrackDegrees``."""
        return self.resultingGroundTrackDegrees


class GroundSpeed:
    def __init__(self, wind: Wind):
        if not isinstance(wind, Wind):
            raise TypeError("wind must be a Wind")
        self.wind = wind

    def solveForTrack(self, TasMetersPerSecond: float, trackDegrees: float) -> WindTriangleResult:
        """Solve heading and along-track ground speed required to hold a track."""
        if TasMetersPerSecond <= 0.0:
            raise ValueError("TAS must be positive when solving a track")
        track = math.radians(trackDegrees % 360.0)
        windEast, windNorth = self.wind.componentsMetersPerSecond()
        alongWind = windEast * math.sin(track) + windNorth * math.cos(track)
        crossWind = windEast * math.cos(track) - windNorth * math.sin(track)
        ratio = -crossWind / TasMetersPerSecond
        if abs(ratio) > 1.0:
            raise ValueError("requested track is unreachable in the current crosswind")
        correction = math.asin(ratio)
        heading = (trackDegrees + math.degrees(correction)) % 360.0
        groundSpeed = TasMetersPerSecond * math.cos(correction) + alongWind
        if groundSpeed <= 0.0:
            raise ValueError("requested track has no positive along-track ground speed")
        ground_east = groundSpeed * math.sin(track)
        ground_north = groundSpeed * math.cos(track)
        return WindTriangleResult(
            TasMetersPerSecond, groundSpeed, heading, trackDegrees % 360.0,
            trackDegrees % 360.0, math.degrees(correction), ground_east, ground_north)

    def solve(self, TasMetersPerSecond: float, headingDegrees: float) -> WindTriangleResult:
        if TasMetersPerSecond < 0.0:
            raise ValueError("TAS must be non-negative")
        heading = math.radians(headingDegrees % 360.0)
        east = TasMetersPerSecond * math.sin(heading)
        north = TasMetersPerSecond * math.cos(heading)
        windEast, windNorth = self.wind.componentsMetersPerSecond()
        east += windEast
        north += windNorth
        speed = math.hypot(east, north)
        track = math.degrees(math.atan2(east, north)) % 360.0
        correction = math.degrees(math.atan2(math.sin(math.radians(track-headingDegrees)),
                                              math.cos(math.radians(track-headingDegrees))))
        return WindTriangleResult(
            TasMetersPerSecond, speed, headingDegrees % 360.0, None, track,
            correction, east, north)

    def computeGroundSpeedMetersPerSecond(self, TasMetersPerSecond, velocityAzimuthDegrees):
        return self.solve(TasMetersPerSecond, velocityAzimuthDegrees).groundSpeedMetersPerSecond

    def computeGroundSpeedAngleDegrees(self, TasMetersPerSecond, velocityAzimuthDegrees):
        return self.solve(TasMetersPerSecond, velocityAzimuthDegrees).groundTrackDegrees
