"""Deterministic environment and seeded Gauss-Markov gust model."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Protocol

from .core import EnvironmentSample, Vector3, finite


class Terrain(Protocol):
    def elevation(self, east_m: float, north_m: float) -> float: ...


@dataclass(slots=True)
class GaussMarkovGust:
    sigma_mps: float
    correlation_time_s: float
    seed: int = 0
    _rng: random.Random = field(init=False, repr=False)
    _value: Vector3 = field(init=False, repr=False, default=Vector3(0, 0, 0))

    def __post_init__(self) -> None:
        finite("sigma_mps", self.sigma_mps)
        finite("correlation_time_s", self.correlation_time_s)
        if self.sigma_mps < 0 or self.correlation_time_s <= 0:
            raise ValueError("invalid gust parameters")
        self._rng = random.Random(self.seed)

    def step(self, dt_s: float) -> Vector3:
        if not math.isfinite(dt_s) or dt_s <= 0:
            raise ValueError("dt_s must be positive")
        a = math.exp(-dt_s / self.correlation_time_s)
        s = self.sigma_mps * math.sqrt(1 - a * a)
        self._value = Vector3(
            *(
                a * v + s * self._rng.gauss(0, 1)
                for v in (self._value.east, self._value.north, self._value.up)
            )
        )
        return self._value


@dataclass(frozen=True, slots=True)
class StaticEnvironment:
    terrain: Terrain
    wind_enu_mps: Vector3 = Vector3(0, 0, 0)
    air_density_kg_m3: float = 1.225

    def __post_init__(self) -> None:
        finite("air_density_kg_m3", self.air_density_kg_m3)
        if self.air_density_kg_m3 <= 0:
            raise ValueError("density must be positive")

    def sample(self, position_enu_m: Vector3, time_s: float) -> EnvironmentSample:
        finite("time_s", time_s)
        return EnvironmentSample(
            self.wind_enu_mps,
            self.air_density_kg_m3,
            self.terrain.elevation(position_enu_m.east, position_enu_m.north),
        )
