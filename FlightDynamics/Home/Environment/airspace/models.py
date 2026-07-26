from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from Home.Data.spatial import SpatialReference


class PressureModel(StrEnum):
    ISA = "ISA"


@dataclass(frozen=True, slots=True)
class VerticalLimit:
    value: float
    reference: str
    unit: str = "m"

    def __post_init__(self):
        if self.reference not in {"SFC", "AGL", "MSL", "FL"}:
            raise ValueError("unknown vertical reference")
        if self.unit not in {"m", "ft", "FL"}:
            raise ValueError("unknown vertical unit")

    def msl_m(self, terrain_msl_m=None, pressure_model=None):
        value_m = self.value * (0.3048 if self.unit == "ft" else 1.0)
        if self.reference == "SFC":
            if terrain_msl_m is None:
                raise ValueError("SFC requires terrain")
            return terrain_msl_m
        if self.reference == "AGL":
            if terrain_msl_m is None:
                raise ValueError("AGL requires terrain")
            return terrain_msl_m + value_m
        if self.reference == "FL":
            if pressure_model is None:
                raise ValueError("FL requires explicit pressure model")
            return self.value * 100 * 0.3048
        return value_m


@dataclass(frozen=True, slots=True)
class AirspaceVolume:
    airspace_id: str
    polygons: tuple[tuple[tuple[tuple[float, float], ...], ...], ...]
    lower: VerticalLimit
    upper: VerticalLimit
    allowed: bool
    spatial_reference: SpatialReference
    valid_from: datetime | None = None
    valid_until: datetime | None = None

    def __post_init__(self):
        self.spatial_reference.require_runtime_authority("airspace")

    def valid_at(self, when):
        return (self.valid_from is None or when >= self.valid_from) and (
            self.valid_until is None or when <= self.valid_until
        )
