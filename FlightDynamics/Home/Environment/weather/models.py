"""Canonical in-memory model for regular four-dimensional wind grids."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Mapping

import numpy as np


@dataclass(frozen=True)
class WeatherDataset:
    """CF-normalized winds on ``time x pressure x latitude x longitude`` axes.

    Time is seconds from ``referenceTime`` (or an arbitrary simulation epoch), pressure is
    pascals, and wind components are metres per second toward east/north.
    """

    timeSeconds: np.ndarray
    pressurePascals: np.ndarray
    latitudeDegrees: np.ndarray
    longitudeDegrees: np.ndarray
    uMetersPerSecond: np.ndarray
    vMetersPerSecond: np.ndarray
    referenceTime: datetime | None = None
    datasetKey: Mapping[str, str] | None = None
    parentDigest: str | None = None
    importerRecipe: str | None = None
    importerVersion: str | None = None

    def __post_init__(self) -> None:
        axes = tuple(
            np.asarray(axis, dtype=float)
            for axis in (
                self.timeSeconds,
                self.pressurePascals,
                self.latitudeDegrees,
                self.longitudeDegrees,
            )
        )
        u = np.asarray(self.uMetersPerSecond, dtype=float)
        v = np.asarray(self.vMetersPerSecond, dtype=float)
        expected = tuple(len(axis) for axis in axes)
        if any(axis.ndim != 1 or len(axis) == 0 for axis in axes):
            raise ValueError("weather coordinates must be non-empty one-dimensional arrays")
        if u.shape != expected or v.shape != expected:
            raise ValueError(f"wind arrays must have shape {expected}")
        if any(not np.all(np.isfinite(axis)) for axis in axes):
            raise ValueError("weather coordinates must be finite")
        if any(not np.all(np.diff(axis) > 0.0) for axis in axes):
            raise ValueError("normalized weather coordinates must be strictly increasing")
        if np.any(axes[1] <= 0.0):
            raise ValueError("pressure coordinates must be positive")
        for name, value in zip(
            ("timeSeconds", "pressurePascals", "latitudeDegrees", "longitudeDegrees"), axes
        ):
            object.__setattr__(self, name, value)
        object.__setattr__(self, "uMetersPerSecond", u)
        object.__setattr__(self, "vMetersPerSecond", v)
