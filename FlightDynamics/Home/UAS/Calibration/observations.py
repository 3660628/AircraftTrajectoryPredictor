"""Strict telemetry contracts, leakage-safe splits, and deterministic alignment."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Callable, Mapping

import numpy as np

CHANNELS = frozenset(
    {
        "gnss",
        "imu",
        "rpm",
        "current",
        "voltage",
        "thrust",
        "torque",
        "duty",
        "temperature",
        "attitude",
        "quaternion",
        "barometer",
        "setpoint",
        "wind",
    }
)
SPLITS = ("identification", "development", "release")
IDENTITY_KEYS = (
    "source_dataset",
    "platform_id",
    "hardware_config",
    "battery_id",
    "propeller_id",
    "experiment_day",
    "flight_id",
    "run_id",
    "raw_parent_digest",
)
QUALITY_BITS = frozenset(
    {"good", "valid", "saturated", "dropout", "interpolated", "clock_uncertain", "sensor_fault"}
)


@dataclass(frozen=True, slots=True)
class SensorCalibration:
    calibration_id: str
    offset: tuple[float, ...]
    bias: tuple[float, ...]
    scale: tuple[float, ...]
    uncertainty: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class Observation:
    experiment_id: str
    flight_id: str
    channel: str
    time_s: float
    values: tuple[float, ...]
    time_basis: str
    frame: str
    calibration_id: str
    quality: str | int
    fields: tuple[str, ...] = ()
    units: tuple[str, ...] = ()
    sample_rate_hz: float = 1.0
    clock_accuracy_s: float = 0.0
    uncertainty: tuple[float, ...] = ()
    saturated: bool = False
    dropout: bool = False

    def __post_init__(self):
        n = len(self.values)
        if self.channel not in CHANNELS or n == 0 or not np.isfinite(self.time_s):
            raise ValueError("invalid observation")
        if (
            not all(np.isfinite(self.values))
            or self.sample_rate_hz <= 0
            or self.clock_accuracy_s < 0
        ):
            raise ValueError("invalid observation")
        if self.fields and (len(self.fields) != n or len(set(self.fields)) != n):
            raise ValueError("fields must uniquely define every value")
        if self.units and len(self.units) != n:
            raise ValueError("units must define every value")
        if self.uncertainty and (
            len(self.uncertainty) != n or any(x < 0 for x in self.uncertainty)
        ):
            raise ValueError("invalid uncertainty")
        if not self.time_basis or not self.frame or not self.calibration_id:
            raise ValueError("observation metadata is required")
        if isinstance(self.quality, str) and self.quality not in QUALITY_BITS:
            raise ValueError("unknown quality bitflag")
        if isinstance(self.quality, int) and not 0 <= self.quality < 64:
            raise ValueError("invalid quality bitmask")
        if self.channel == "quaternion" and n != 4:
            raise ValueError("quaternion requires four dimensions")


@dataclass(frozen=True, slots=True)
class DatasetIdentity:
    source_dataset: str
    platform_id: str
    hardware_config: str
    battery_id: str
    propeller_id: str
    experiment_day: str
    flight_id: str
    run_id: str
    raw_parent_digest: str
    derived_from: str | None = None
    split: str | None = None
    vehicle_id: str | None = None
    defect_id: str | None = None
    session_id: str | None = None

    def __post_init__(self):
        if any(not getattr(self, key) for key in IDENTITY_KEYS):
            raise ValueError("all dataset identity group keys are required")
        if len(self.raw_parent_digest) != 64 or any(
            c not in "0123456789abcdef" for c in self.raw_parent_digest
        ):
            raise ValueError("raw_parent_digest must be sha256")
        if self.split is not None and self.split not in SPLITS:
            raise ValueError("invalid split")


@dataclass(frozen=True, slots=True)
class SplitManifest:
    assignments: Mapping[str, str]
    digest: str
    frozen: bool = True

    @classmethod
    def create(cls, datasets, *, seed=0, fractions=(0.6, 0.2, 0.2)):
        rows = tuple(datasets)
        if (
            len(fractions) != 3
            or not np.isclose(sum(fractions), 1)
            or any(x <= 0 for x in fractions)
        ):
            raise ValueError("three positive split fractions must sum to one")
        roots = sorted({row.raw_parent_digest for row in rows})
        if len(roots) < 3:
            raise ValueError("three independent raw groups are required")
        shuffled = np.random.default_rng(seed).permutation(roots)
        cuts = (
            max(1, int(round(len(roots) * fractions[0]))),
            max(2, int(round(len(roots) * sum(fractions[:2])))),
        )
        cuts = (min(cuts[0], len(roots) - 2), min(cuts[1], len(roots) - 1))
        root_split = {
            root: SPLITS[0 if i < cuts[0] else 1 if i < cuts[1] else 2]
            for i, root in enumerate(shuffled)
        }
        assignments = {row.source_dataset: root_split[row.raw_parent_digest] for row in rows}
        for row in rows:
            if (
                row.derived_from
                and row.derived_from in assignments
                and assignments[row.source_dataset] != assignments[row.derived_from]
            ):
                raise ValueError("derived datasets must inherit their parent split")
        validate_split_leakage(rows, assignments)
        payload = json.dumps(
            dict(sorted(assignments.items())), sort_keys=True, separators=(",", ":")
        )
        return cls(assignments, hashlib.sha256(payload.encode()).hexdigest())

    def fit_view(self, datasets):
        return tuple(
            row for row in datasets if self.assignments[row.source_dataset] == "identification"
        )

    def development_view(self, datasets):
        return tuple(
            row for row in datasets if self.assignments[row.source_dataset] == "development"
        )

    def release_view(self, datasets):
        return tuple(row for row in datasets if self.assignments[row.source_dataset] == "release")


def validate_split_leakage(datasets, assignments):
    rows = tuple(datasets)
    for key in (
        "raw_parent_digest",
        "run_id",
        "vehicle_id",
        "battery_id",
        "propeller_id",
        "defect_id",
        "session_id",
        "flight_id",
    ):
        seen = {}
        for row in rows:
            split = assignments[row.source_dataset]
            value = getattr(row, key)
            if value is None:
                continue
            if value in seen and seen[value] != split:
                raise ValueError(f"{key} leaks across splits")
            seen[value] = split


def fit_identification_only(callback: Callable, split: SplitManifest, datasets, *args, **kwargs):
    """Call a transform/fit callback with identification data only; release is unreachable."""
    return callback(split.fit_view(datasets), *args, **kwargs)


def group_holdout(observations, fraction=0.25, seed=0, unit="experiment_group"):
    rows = tuple(observations)
    if unit not in {"experiment_group", "entire_flight"} or not 0 < fraction < 1:
        raise ValueError("invalid group holdout configuration")
    key = (
        (lambda row: row.experiment_id)
        if unit == "experiment_group"
        else (lambda row: row.flight_id)
    )
    groups = sorted({key(row) for row in rows})
    if len(groups) < 2:
        raise ValueError("at least two independent groups are required")
    shuffled = np.random.default_rng(seed).permutation(groups)
    count = max(1, min(len(groups) - 1, int(round(len(groups) * fraction))))
    held = set(shuffled[:count])
    return (
        tuple(x for x in rows if key(x) not in held),
        tuple(x for x in rows if key(x) in held),
        tuple(sorted(held)),
    )


def estimate_clock_model(reference_s, observed_s, *, split):
    if split != "identification":
        raise ValueError("clock offset/drift/latency may only be estimated on identification")
    x, y = np.asarray(observed_s, float), np.asarray(reference_s, float)
    if x.shape != y.shape or x.size < 2:
        raise ValueError("clock estimation requires paired samples")
    slope, offset = np.polyfit(x, y, 1)
    residual = y - (slope * x + offset)
    return {
        "offset_s": float(offset),
        "drift": float(slope - 1),
        "latency_s": float(np.median(residual)),
        "uncertainty_s": float(np.std(residual)),
    }


def _slerp(a, b, fraction):
    a, b = np.asarray(a, float), np.asarray(b, float)
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    dot = float(np.dot(a, b))
    if dot < 0:
        b, dot = -b, -dot
    if dot > 0.9995:
        q = a + fraction * (b - a)
        return q / np.linalg.norm(q)
    angle = np.arccos(np.clip(dot, -1, 1))
    return (np.sin((1 - fraction) * angle) * a + np.sin(fraction * angle) * b) / np.sin(angle)


def align_observations(
    reference_times_s,
    observations,
    *,
    max_gap_s,
    method="linear",
    clock_model=None,
    return_uncertainty=False,
):
    if method not in {"linear", "nearest", "zoh", "slerp"} or max_gap_s <= 0:
        raise ValueError("invalid alignment configuration")
    rows = sorted(observations, key=lambda row: row.time_s)
    if not rows:
        return ()
    drift = 0.0 if clock_model is None else float(clock_model.get("drift", 0))
    offset = (
        0.0
        if clock_model is None
        else float(clock_model.get("offset_s", 0)) + float(clock_model.get("latency_s", 0))
    )
    times = np.asarray([row.time_s * (1 + drift) + offset for row in rows])
    values = np.asarray([row.values for row in rows], float)
    uncertainties = np.asarray([row.uncertainty or (0.0,) * len(row.values) for row in rows], float)
    result = []
    for target in map(float, reference_times_s):
        right = int(np.searchsorted(times, target))
        left = right - 1
        if target < times[0] or target > times[-1]:
            result.append(None)
            continue
        nearest = int(np.argmin(abs(times - target)))
        if abs(times[nearest] - target) > max_gap_s:
            result.append(None)
            continue
        if method == "nearest":
            value, unc = values[nearest], uncertainties[nearest]
        elif method == "zoh":
            if left < 0 or target - times[left] > max_gap_s:
                result.append(None)
                continue
            value, unc = values[left], uncertainties[left]
        else:
            if left < 0 or right >= len(times) or times[right] - times[left] > max_gap_s:
                result.append(None)
                continue
            f = (target - times[left]) / (times[right] - times[left])
            value = (
                _slerp(values[left], values[right], f)
                if method == "slerp"
                else values[left] + f * (values[right] - values[left])
            )
            unc = np.sqrt(((1 - f) * uncertainties[left]) ** 2 + (f * uncertainties[right]) ** 2)
        packed = tuple(map(float, value))
        result.append((packed, tuple(map(float, unc))) if return_uncertainty else packed)
    return tuple(result)
