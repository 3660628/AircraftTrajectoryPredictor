"""Explicit spatial metadata for safety-critical runtime datasets."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal


@dataclass(frozen=True, slots=True)
class SpatialReference:
    horizontal_crs: str
    axis_order: tuple[str, str] = ("longitude", "latitude")
    longitude_convention: Literal["-180..180", "0..360"] = "-180..180"
    vertical_reference: Literal["ellipsoidal", "orthometric", "pressure", "unknown"] = "unknown"
    vertical_crs: str | None = None
    geoid_model: str | None = None
    unit: str = "m"
    epoch: float | None = None
    horizontal_accuracy_m: float | None = None
    vertical_accuracy_m: float | None = None
    nodata: float | None = None
    resolution: tuple[float, float] | None = None
    bbox: tuple[float, float, float, float] | None = None
    time_coverage: tuple[datetime | None, datetime | None] | None = None

    def __post_init__(self) -> None:
        if not self.horizontal_crs.strip() or self.horizontal_crs.lower() == "unknown":
            raise ValueError("horizontal CRS must be explicit")
        if set(self.axis_order) != {"longitude", "latitude"}:
            raise ValueError("axis_order must explicitly contain longitude and latitude")
        if self.unit not in {"m", "ft", "degree"}:
            raise ValueError(f"unsupported spatial unit: {self.unit}")
        if self.vertical_reference == "unknown":
            if self.vertical_crs is not None or self.geoid_model is not None:
                raise ValueError("unknown vertical reference cannot claim a datum")
        elif self.vertical_reference == "orthometric" and not (
            self.vertical_crs or self.geoid_model
        ):
            raise ValueError("orthometric data requires vertical CRS or geoid model")
        if self.bbox is not None and (
            len(self.bbox) != 4 or self.bbox[0] > self.bbox[2] or self.bbox[1] > self.bbox[3]
        ):
            raise ValueError("invalid spatial bounding box")

    def require_runtime_authority(self, domain: str) -> None:
        if domain in {"terrain", "obstacles", "airspace"} and self.vertical_reference == "unknown":
            raise ValueError(f"{domain} runtime authority requires a known vertical datum")
