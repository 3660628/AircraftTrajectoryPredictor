"""Near-surface ENU winds, independent from pressure-level commercial weather."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np


@dataclass(frozen=True, slots=True)
class NearSurfaceWindSample:
    u_east_mps: float
    v_north_mps: float
    w_up_mps: float
    height_agl_m: float = 10.0
    gust_enu_mps: tuple[float, float, float] = (0, 0, 0)
    uncertainty_mps: float | None = None
    valid_time: datetime | None = None
    terrain_source_id: str | None = None

    def __post_init__(self):
        if self.height_agl_m < 0:
            raise ValueError("wind height must be AGL and non-negative")

    @property
    def mean_enu_mps(self):
        return (self.u_east_mps, self.v_north_mps, self.w_up_mps)


class NearSurfaceWindDataset:
    def __init__(self, samples):
        self.samples = tuple(samples)
        if not self.samples:
            raise ValueError("near-surface wind dataset is empty")

    def sample(self, position_enu_m, time_s):
        return self.samples[0]


class CompositeNearSurfaceWind:
    def __init__(self, background, observation_correction=(0, 0, 0)):
        self.background = background
        self.correction = np.asarray(observation_correction, float)

    def value(self, position_enu_m, time_s, gust_state):
        mean = np.asarray(self.background.sample(position_enu_m, time_s).mean_enu_mps)
        return tuple(mean + self.correction + np.asarray(gust_state, float))
