"""Reproducible inputs shared by a simulation run."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping


def _validate_finite(value: Any, path: str = "numericalSettings") -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{path} contains NaN or infinity")
    if isinstance(value, Mapping):
        for key, item in value.items():
            _validate_finite(item, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _validate_finite(item, f"{path}[{index}]")


@dataclass(frozen=True)
class SimulationContext:
    startTimeUtc: datetime
    seed: int = 0
    datum: str = "WGS84"
    numericalSettings: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if (
            self.startTimeUtc.tzinfo is None
            or self.startTimeUtc.utcoffset() != timezone.utc.utcoffset(None)
        ):
            raise ValueError("startTimeUtc must be timezone-aware UTC")
        if not isinstance(self.seed, int) or isinstance(self.seed, bool):
            raise TypeError("seed must be an integer")
        if not self.datum.strip():
            raise ValueError("datum must not be empty")
        settings = dict(self.numericalSettings)
        _validate_finite(settings)
        object.__setattr__(self, "startTimeUtc", self.startTimeUtc.astimezone(timezone.utc))
        object.__setattr__(self, "numericalSettings", MappingProxyType(settings))

    def toDict(self) -> dict[str, Any]:
        return {
            "startTimeUtc": self.startTimeUtc.isoformat().replace("+00:00", "Z"),
            "seed": self.seed,
            "datum": self.datum,
            "numericalSettings": dict(self.numericalSettings),
        }
