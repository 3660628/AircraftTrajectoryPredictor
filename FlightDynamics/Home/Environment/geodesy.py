"""High-accuracy WGS84 geodetic, ECEF and local ENU transformations."""

from __future__ import annotations

import math
from dataclasses import dataclass

WGS84_A_M = 6378137.0
WGS84_F = 1.0 / 298.257223563
WGS84_E2 = WGS84_F * (2.0 - WGS84_F)


def geodetic_to_ecef(latitude_deg: float, longitude_deg: float, ellipsoid_height_m: float):
    lat, lon = math.radians(latitude_deg), math.radians(longitude_deg)
    n = WGS84_A_M / math.sqrt(1.0 - WGS84_E2 * math.sin(lat) ** 2)
    return (
        (n + ellipsoid_height_m) * math.cos(lat) * math.cos(lon),
        (n + ellipsoid_height_m) * math.cos(lat) * math.sin(lon),
        (n * (1.0 - WGS84_E2) + ellipsoid_height_m) * math.sin(lat),
    )


def ecef_to_geodetic(x_m: float, y_m: float, z_m: float):
    p = math.hypot(x_m, y_m)
    if p < 1e-9:
        lat = math.copysign(math.pi / 2, z_m)
        return math.degrees(lat), 0.0, abs(z_m) - WGS84_A_M * (1.0 - WGS84_F)
    lon = math.atan2(y_m, x_m)
    lat = math.atan2(z_m, p * (1.0 - WGS84_E2))
    for _ in range(10):
        n = WGS84_A_M / math.sqrt(1.0 - WGS84_E2 * math.sin(lat) ** 2)
        h = p / math.cos(lat) - n
        next_lat = math.atan2(z_m, p * (1.0 - WGS84_E2 * n / (n + h)))
        if abs(next_lat - lat) < 1e-14:
            lat = next_lat
            break
        lat = next_lat
    n = WGS84_A_M / math.sqrt(1.0 - WGS84_E2 * math.sin(lat) ** 2)
    h = p / math.cos(lat) - n
    return math.degrees(lat), ((math.degrees(lon) + 180.0) % 360.0) - 180.0, h


@dataclass(frozen=True, slots=True)
class ScenarioAnchor:
    latitude_deg: float
    longitude_deg: float
    orthometric_height_m: float = 0.0
    geoid_offset_m: float = 0.0
    horizontal_datum: str = "WGS84"
    vertical_datum: str = "EGM96"

    def __post_init__(self):
        values = (
            self.latitude_deg,
            self.longitude_deg,
            self.orthometric_height_m,
            self.geoid_offset_m,
        )
        if not all(math.isfinite(value) for value in values):
            raise ValueError("anchor coordinates and heights must be finite")
        if self.horizontal_datum != "WGS84":
            raise ValueError("only the WGS84 horizontal datum is supported")
        if not self.vertical_datum:
            raise ValueError("anchor vertical datum must be explicit")
        if not -90 <= self.latitude_deg <= 90:
            raise ValueError("anchor latitude out of range")
        if not -180 <= self.longitude_deg <= 180:
            raise ValueError("anchor longitude out of range")

    @property
    def ellipsoid_height_m(self):
        return self.orthometric_height_m + self.geoid_offset_m

    def enu_to_geodetic(self, east_m: float, north_m: float, up_m: float):
        x0, y0, z0 = geodetic_to_ecef(
            self.latitude_deg, self.longitude_deg, self.ellipsoid_height_m
        )
        lat, lon = map(math.radians, (self.latitude_deg, self.longitude_deg))
        x = (
            x0
            - math.sin(lon) * east_m
            - math.sin(lat) * math.cos(lon) * north_m
            + math.cos(lat) * math.cos(lon) * up_m
        )
        y = (
            y0
            + math.cos(lon) * east_m
            - math.sin(lat) * math.sin(lon) * north_m
            + math.cos(lat) * math.sin(lon) * up_m
        )
        z = z0 + math.cos(lat) * north_m + math.sin(lat) * up_m
        return ecef_to_geodetic(x, y, z)

    def geodetic_to_enu(self, latitude_deg: float, longitude_deg: float, ellipsoid_height_m: float):
        x, y, z = geodetic_to_ecef(latitude_deg, longitude_deg, ellipsoid_height_m)
        x0, y0, z0 = geodetic_to_ecef(
            self.latitude_deg, self.longitude_deg, self.ellipsoid_height_m
        )
        dx, dy, dz = x - x0, y - y0, z - z0
        lat, lon = map(math.radians, (self.latitude_deg, self.longitude_deg))
        return (
            -math.sin(lon) * dx + math.cos(lon) * dy,
            -math.sin(lat) * math.cos(lon) * dx
            - math.sin(lat) * math.sin(lon) * dy
            + math.cos(lat) * dz,
            math.cos(lat) * math.cos(lon) * dx
            + math.cos(lat) * math.sin(lon) * dy
            + math.sin(lat) * dz,
        )

    def enu_to_wgs84(self, east_m: float, north_m: float, up_m: float):
        lat, lon, ellipsoid_h = self.enu_to_geodetic(east_m, north_m, up_m)
        return lat, lon, ellipsoid_h - self.geoid_offset_m
