from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from Home.Data.spatial import SpatialReference


@dataclass(frozen=True, slots=True)
class ObstacleBase:
    obstacle_id: str
    spatial_reference: SpatialReference
    height_m: float | None
    height_confidence: float | None = None
    valid_from: datetime | None = None
    valid_until: datetime | None = None

    def __post_init__(self):
        self.spatial_reference.require_runtime_authority("obstacles")
        if self.height_m is None:
            raise ValueError("unknown obstacle height cannot default to zero")


@dataclass(frozen=True, slots=True)
class BuildingFootprint(ObstacleBase):
    footprint_lon_lat: tuple[tuple[float, float], ...] = ()


@dataclass(frozen=True, slots=True)
class AviationPoint(ObstacleBase):
    longitude_deg: float = 0
    latitude_deg: float = 0


@dataclass(frozen=True, slots=True)
class CylinderObstacle(ObstacleBase):
    longitude_deg: float = 0
    latitude_deg: float = 0
    radius_m: float = 1


@dataclass(frozen=True, slots=True)
class AABBObstacle(ObstacleBase):
    minimum_lon_lat: tuple[float, float] = (0, 0)
    maximum_lon_lat: tuple[float, float] = (0, 0)


@dataclass(frozen=True, slots=True)
class LinearObstacle(ObstacleBase):
    points_lon_lat: tuple[tuple[float, float], ...] = ()
    width_m: float = 1
