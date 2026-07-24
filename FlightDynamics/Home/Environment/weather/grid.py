"""Regular-grid 4-D wind interpolation."""

from __future__ import annotations

import math
from enum import Enum

import numpy as np

from Home.Environment.GroundSpeedWind import Wind

from .models import WeatherDataset
from .vertical import IsaPressureTransform, VerticalTransform


class BoundaryPolicy(str, Enum):
    ERROR = "error"
    CLAMP = "clamp"


class MissingDataPolicy(str, Enum):
    ERROR = "error"
    NEAREST = "nearest"


def _bracket(axis, value, name, policy):
    if value < axis[0] or value > axis[-1]:
        if policy is BoundaryPolicy.ERROR:
            raise ValueError(f"{name}={value} is outside [{axis[0]}, {axis[-1]}]")
        value = float(np.clip(value, axis[0], axis[-1]))
    upper = int(np.searchsorted(axis, value, side="right"))
    if upper == 0:
        return 0, 0, 0.0
    if upper == len(axis):
        return len(axis) - 1, len(axis) - 1, 0.0
    lower = upper - 1
    return lower, upper, (value - axis[lower]) / (axis[upper] - axis[lower])


class GriddedWindField:
    """WindField-compatible interpolation over time/log-pressure/lat/periodic-lon."""

    def __init__(
        self,
        dataset: WeatherDataset,
        verticalTransform: VerticalTransform | None = None,
        boundaryPolicy: BoundaryPolicy | str = BoundaryPolicy.ERROR,
        missingDataPolicy: MissingDataPolicy | str = MissingDataPolicy.ERROR,
    ):
        self.dataset = dataset
        self.verticalTransform = verticalTransform or IsaPressureTransform()
        self.boundaryPolicy = BoundaryPolicy(boundaryPolicy)
        self.missingDataPolicy = MissingDataPolicy(missingDataPolicy)

    def _longitude_bracket(self, longitude):
        axis = self.dataset.longitudeDegrees
        value = float(longitude) % 360.0
        if len(axis) == 1:
            return 0, 0, 0.0
        extended = np.append(axis, axis[0] + 360.0)
        if value < axis[0]:
            value += 360.0
        upper = int(np.searchsorted(extended, value, side="right"))
        if upper == len(extended):
            upper = len(extended) - 1
        lower = upper - 1
        return (
            lower % len(axis),
            upper % len(axis),
            ((value - extended[lower]) / (extended[upper] - extended[lower])),
        )

    def _component(self, values, brackets):
        weighted = []
        for mask in range(16):
            index = []
            weight = 1.0
            distance = 0.0
            for dimension, (lower, upper, fraction) in enumerate(brackets):
                high = bool(mask & (1 << dimension))
                index.append(upper if high else lower)
                factor = fraction if high else 1.0 - fraction
                weight *= factor
                distance += (1.0 - factor) ** 2
            if weight == 0.0:
                continue
            value = float(values[tuple(index)])
            if math.isfinite(value):
                weighted.append((distance, weight, value))
            elif self.missingDataPolicy is MissingDataPolicy.ERROR:
                raise ValueError("wind interpolation stencil contains missing data")
        if not weighted:
            raise ValueError("wind interpolation stencil contains no finite data")
        if self.missingDataPolicy is MissingDataPolicy.NEAREST and len(weighted) < sum(
            1
            for mask in range(16)
            if all(
                (fraction if mask & (1 << dimension) else 1.0 - fraction) > 0.0
                for dimension, (_, _, fraction) in enumerate(brackets)
            )
        ):
            return min(weighted, key=lambda item: item[0])[2]
        total = sum(item[1] for item in weighted)
        return sum(weight * value for _, weight, value in weighted) / total

    def componentsAt(
        self,
        altitudeMeters: float,
        latitudeDegrees: float = 0.0,
        longitudeDegrees: float = 0.0,
        elapsedTimeSeconds: float = 0.0,
    ) -> tuple[float, float]:
        pressure = self.verticalTransform.pressurePascalsAtAltitude(altitudeMeters)
        brackets = [
            _bracket(
                self.dataset.timeSeconds, float(elapsedTimeSeconds), "time", self.boundaryPolicy
            ),
            _bracket(
                np.log(self.dataset.pressurePascals),
                math.log(pressure),
                "pressure",
                self.boundaryPolicy,
            ),
            _bracket(
                self.dataset.latitudeDegrees,
                float(latitudeDegrees),
                "latitude",
                self.boundaryPolicy,
            ),
            self._longitude_bracket(longitudeDegrees),
        ]
        return (
            self._component(self.dataset.uMetersPerSecond, brackets),
            self._component(self.dataset.vMetersPerSecond, brackets),
        )

    def windAt(
        self,
        altitudeMeters: float,
        latitudeDegrees: float = 0.0,
        longitudeDegrees: float = 0.0,
        elapsedTimeSeconds: float = 0.0,
    ) -> Wind:
        east, north = self.componentsAt(
            altitudeMeters, latitudeDegrees, longitudeDegrees, elapsedTimeSeconds
        )
        speed = math.hypot(east, north)
        direction_to = math.degrees(math.atan2(east, north)) % 360.0
        return Wind(speed, (direction_to + 180.0) % 360.0)
