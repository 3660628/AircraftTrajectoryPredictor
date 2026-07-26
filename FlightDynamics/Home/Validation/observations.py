"""Observation contracts, cleaning, format probes, and leakage-safe flight holdouts."""

from __future__ import annotations

import csv
import hashlib
import math
import random
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

_ALTITUDE_DATUMS = {"WGS84-ellipsoid", "EGM96-geoid", "mean-sea-level", "pressure-altitude"}
_TIME_BASES = {"UTC", "GPS", "TAI", "relative"}


@dataclass(frozen=True)
class Observation:
    flight_id: str
    timestamp_s: float
    time_basis: str
    latitude_deg: float
    longitude_deg: float
    altitude_m: float
    altitude_datum: str
    wind_east_mps: float | None = None
    wind_north_mps: float | None = None
    wind_uncertainty_mps: float | None = None
    quality_flags: tuple[str, ...] = ()
    source: str = "reference-only"

    def __post_init__(self) -> None:
        values = (self.timestamp_s, self.latitude_deg, self.longitude_deg, self.altitude_m)
        if not self.flight_id.strip() or not all(math.isfinite(value) for value in values):
            raise ValueError("observation identifiers and required values must be finite")
        if self.time_basis not in _TIME_BASES or self.altitude_datum not in _ALTITUDE_DATUMS:
            raise ValueError("time_basis or altitude_datum is unsupported")
        if not -90 <= self.latitude_deg <= 90 or not -180 <= self.longitude_deg <= 180:
            raise ValueError("observation coordinates are outside WGS84 bounds")
        winds = (self.wind_east_mps, self.wind_north_mps, self.wind_uncertainty_mps)
        if any(value is not None and not math.isfinite(value) for value in winds):
            raise ValueError("wind values must be finite when present")
        if self.wind_uncertainty_mps is not None and self.wind_uncertainty_mps < 0:
            raise ValueError("wind uncertainty must be non-negative")


def clean_observations(
    records: Iterable[Observation],
) -> tuple[tuple[Observation, ...], dict[str, object]]:
    """Sort/deduplicate records and report exclusions without claiming accuracy."""
    kept: dict[tuple[str, float], Observation] = {}
    dropped = {"duplicate": 0, "quality_flag": 0}
    for record in records:
        if {"invalid", "corrupt", "suspect-position"} & set(record.quality_flags):
            dropped["quality_flag"] += 1
            continue
        key = (record.flight_id, record.timestamp_s)
        if key in kept:
            dropped["duplicate"] += 1
            continue
        kept[key] = record
    output = tuple(sorted(kept.values(), key=lambda item: (item.flight_id, item.timestamp_s)))
    return output, {
        "input_records": len(kept) + sum(dropped.values()),
        "output_records": len(output),
        "dropped": dropped,
        "classification": "reference-only / not-ground-truth",
        "reality_accuracy_claim": False,
    }


def grouped_holdout(
    records: Iterable[Observation], *, holdout_fraction: float = 0.2, seed: int = 0
) -> tuple[tuple[Observation, ...], tuple[Observation, ...]]:
    """Split whole flights; a flight_id can never leak across train and holdout."""
    items = tuple(records)
    flights = sorted({item.flight_id for item in items})
    if len(flights) < 2 or not 0.0 < holdout_fraction < 1.0:
        raise ValueError("grouped holdout needs at least two flights and a fraction in (0, 1)")
    random.Random(seed).shuffle(flights)
    count = min(len(flights) - 1, max(1, round(len(flights) * holdout_fraction)))
    held = set(flights[:count])
    return tuple(item for item in items if item.flight_id not in held), tuple(
        item for item in items if item.flight_id in held
    )


def probe_reference_format(path: str | Path, *, source_id: str) -> dict[str, object]:
    """Inspect a reference file without embedding restricted rows in the report."""
    source = Path(path)
    data = source.read_bytes()
    suffix = source.suffix.lower()
    report: dict[str, object] = {
        "source_id": source_id,
        "logical_id": source.name,
        "sha256": hashlib.sha256(data).hexdigest(),
        "size_bytes": len(data),
        "classification": "reference-only / not-ground-truth",
        "raw_content_embedded": False,
        "reality_accuracy_claim": False,
    }
    if suffix in {".csv", ".txt"}:
        lines = data.decode("utf-8", errors="replace").splitlines()
        widths = []
        for row in csv.reader(lines[:100]):
            if row:
                widths.append(len(row))
        report.update(
            format="delimited-text",
            sampled_rows=len(widths),
            column_counts=sorted(set(widths)),
            parseable=bool(widths),
            limitations=[
                "format detection only",
                "datum/time basis require source documentation",
                "no calibrated truth labels",
            ],
        )
    else:
        report.update(
            format=suffix.lstrip(".") or "unknown",
            sampled_rows=0,
            parseable=False,
            limitations=["binary or unsupported sample", "no raw data decoded"],
        )
    return report


def observation_to_dict(value: Observation) -> dict[str, object]:
    return asdict(value)
