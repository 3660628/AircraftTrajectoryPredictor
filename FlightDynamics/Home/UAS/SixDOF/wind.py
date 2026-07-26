"""Frozen stochastic wind processes advanced only after accepted ticks."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

import numpy as np


def _noise(seed, process_id, index):
    digest = hashlib.sha256(f"{seed}:{process_id}:{index}".encode()).digest()
    return np.random.default_rng(int.from_bytes(digest[:16], "big")).normal(size=3)


@dataclass(slots=True)
class FrozenGaussMarkovWind:
    mean_enu_mps: tuple[float, float, float] = (0, 0, 0)
    sigma_mps: tuple[float, float, float] = (0, 0, 0)
    time_constant_s: float = 10.0
    seed: int = 0
    state_enu_mps: tuple[float, float, float] = (0, 0, 0)
    accepted_index: int = 0
    process_id: str = "gauss-markov"

    def sample(self, position_enu_m=None, time_s=None):
        del position_enu_m, time_s
        return tuple(np.asarray(self.mean_enu_mps) + np.asarray(self.state_enu_mps))

    def checkpoint(self):
        return self.state_enu_mps, self.accepted_index

    def rollback(self, checkpoint):
        self.state_enu_mps, self.accepted_index = checkpoint

    def commit(self, dt_s):
        if self.time_constant_s <= 0:
            raise ValueError("time_constant_s must be positive")
        decay = np.exp(-dt_s / self.time_constant_s)
        innovation = (
            np.sqrt(max(0.0, 1.0 - decay * decay))
            * np.asarray(self.sigma_mps)
            * _noise(self.seed, self.process_id, self.accepted_index)
        )
        self.state_enu_mps = tuple(decay * np.asarray(self.state_enu_mps) + innovation)
        self.accepted_index += 1


@dataclass(slots=True)
class DrydenWind(FrozenGaussMarkovWind):
    process_id: str = "dryden"


@dataclass(slots=True)
class VonKarmanWind(FrozenGaussMarkovWind):
    process_id: str = "von-karman"
