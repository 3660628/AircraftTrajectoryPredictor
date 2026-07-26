"""In-memory terrain grids with bilinear interpolation and deterministic caching."""

from __future__ import annotations

import math
from collections import OrderedDict

import numpy as np

from Home.Data.spatial import SpatialReference

from .models import TerrainSample


class GridTerrainProvider:
    def __init__(
        self,
        values,
        *,
        west_deg,
        south_deg,
        longitude_step_deg,
        latitude_step_deg,
        spatial_reference: SpatialReference,
        source_id="memory-grid",
        cache_size=256,
    ):
        spatial_reference.require_runtime_authority("terrain")
        self.values = np.asarray(values, dtype=float)
        if self.values.ndim != 2 or min(self.values.shape) < 2:
            raise ValueError("terrain grid must be at least 2x2")
        self.west_deg, self.south_deg = west_deg, south_deg
        self.dx, self.dy = longitude_step_deg, latitude_step_deg
        self.spatial_reference, self.source_id = spatial_reference, source_id
        self._cache, self._cache_size = OrderedDict(), cache_size

    def elevation_msl(self, latitude_deg, longitude_deg):
        key = (round(latitude_deg, 10), round(longitude_deg, 10))
        if key in self._cache:
            return self._cache[key]
        x = (longitude_deg - self.west_deg) / self.dx
        y = (latitude_deg - self.south_deg) / self.dy
        i, j = math.floor(x), math.floor(y)
        if i < 0 or j < 0 or i >= self.values.shape[1] - 1 or j >= self.values.shape[0] - 1:
            raise ValueError("terrain query outside coverage")
        block = self.values[j : j + 2, i : i + 2]
        nodata = self.spatial_reference.nodata
        if np.any(~np.isfinite(block)) or (nodata is not None and np.any(block == nodata)):
            raise ValueError("terrain interpolation touches nodata")
        fx, fy = x - i, y - j
        z = float(
            (1 - fy) * ((1 - fx) * block[0, 0] + fx * block[0, 1])
            + fy * ((1 - fx) * block[1, 0] + fx * block[1, 1])
        )
        sample = TerrainSample(z, self.spatial_reference.vertical_accuracy_m, self.source_id)
        self._cache[key] = sample
        while len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)
        return sample

    def elevation(self, east_m, north_m):
        raise TypeError("geodetic terrain provider requires latitude/longitude")


class SyntheticFlatTerrainProvider:
    source_id = "synthetic-flat-legacy-v1"

    def __init__(self, elevation_msl_m=0.0):
        self.elevation_msl_m = float(elevation_msl_m)

    def elevation_msl(self, latitude_deg, longitude_deg):
        return TerrainSample(self.elevation_msl_m, 0.0, self.source_id)

    def elevation(self, east_m, north_m):
        return self.elevation_msl_m
