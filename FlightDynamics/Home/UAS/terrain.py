"""Terrain models in local ENU coordinates."""

from __future__ import annotations

from dataclasses import dataclass

from .core import finite


@dataclass(frozen=True, slots=True)
class FlatTerrain:
    elevation_m: float = 0.0

    def __post_init__(self) -> None:
        finite("elevation_m", self.elevation_m)

    def elevation(self, east_m: float, north_m: float) -> float:
        finite("east_m", east_m)
        finite("north_m", north_m)
        return self.elevation_m


@dataclass(frozen=True, slots=True)
class GridTerrain:
    east_m: tuple[float, ...]
    north_m: tuple[float, ...]
    elevation_m: tuple[tuple[float, ...], ...]

    def __post_init__(self) -> None:
        if len(self.east_m) < 2 or len(self.north_m) < 2:
            raise ValueError("grid needs at least 2x2 samples")
        if any(b <= a for a, b in zip(self.east_m, self.east_m[1:])) or any(
            b <= a for a, b in zip(self.north_m, self.north_m[1:])
        ):
            raise ValueError("grid axes must increase")
        if len(self.elevation_m) != len(self.north_m) or any(
            len(r) != len(self.east_m) for r in self.elevation_m
        ):
            raise ValueError("elevation shape mismatch")
        for v in (*self.east_m, *self.north_m, *(v for row in self.elevation_m for v in row)):
            finite("grid value", v)

    def elevation(self, east_m: float, north_m: float) -> float:
        if (
            not self.east_m[0] <= east_m <= self.east_m[-1]
            or not self.north_m[0] <= north_m <= self.north_m[-1]
        ):
            raise ValueError("position outside terrain grid")
        i = min(
            next((k for k, x in enumerate(self.east_m[1:]) if east_m <= x), len(self.east_m) - 2),
            len(self.east_m) - 2,
        )
        j = min(
            next(
                (k for k, y in enumerate(self.north_m[1:]) if north_m <= y), len(self.north_m) - 2
            ),
            len(self.north_m) - 2,
        )
        tx = (east_m - self.east_m[i]) / (self.east_m[i + 1] - self.east_m[i])
        ty = (north_m - self.north_m[j]) / (self.north_m[j + 1] - self.north_m[j])
        z00, z10 = self.elevation_m[j][i], self.elevation_m[j][i + 1]
        z01, z11 = self.elevation_m[j + 1][i], self.elevation_m[j + 1][i + 1]
        return (1 - ty) * ((1 - tx) * z00 + tx * z10) + ty * ((1 - tx) * z01 + tx * z11)
