"""Strict causal loading of civil replay windows and nominal-horizon truth."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .adsbiq import ADSBiqError, load_normalized_adsbiq
from .flight_segments import (
    ELIGIBILITY_SCHEMA_VERSION,
    SEGMENT_SCHEMA_VERSION,
    SPLIT_SCHEMA_VERSION,
    WINDOW_SCHEMA_VERSION,
)

EARTH_RADIUS_M = 6_371_008.8


class CivilWindowError(ADSBiqError):
    """Raised when a replay window or its provenance cannot be trusted."""


@dataclass(frozen=True, slots=True)
class VerifiedNormalizedSnapshot:
    """Run-scoped verified normalized artifact; never retained in a path cache."""

    artifact: Path
    metadata: dict[str, Any]
    parquet: Any
    tracks_digest: str
    identity: tuple[int, int, int, int]


@dataclass(frozen=True, slots=True)
class CivilObservation:
    timestamp: datetime
    latitude_deg: float
    longitude_deg: float
    baro_altitude_ft: float
    geom_altitude_ft: float | None
    ground_speed_kt: float
    true_airspeed_kt: float | None
    indicated_airspeed_kt: float | None
    baro_rate_fpm: float
    geom_rate_fpm: float | None
    track_deg: float
    track_rate_deg_s: float | None


@dataclass(frozen=True, slots=True)
class CivilWindowStart:
    window_id: str
    segment_id: str
    aircraft_typecode: str
    nominal_horizon_seconds: int
    phase_label_audit_only: str
    split: str
    t0: CivilObservation
    pre_t0_history: tuple[CivilObservation, ...]
    aircraft_group_id: str = "unknown"
    observation_date: str = "unknown"


@dataclass(frozen=True, slots=True)
class CivilWindowTruth:
    window_id: str
    nominal_timestamp: datetime
    latitude_deg: float
    longitude_deg: float
    baro_altitude_ft: float
    geom_altitude_ft: float | None
    geom_datum_compatible: bool
    ground_speed_kt: float | None
    track_deg: float | None
    bracket_before_timestamp: datetime
    bracket_after_timestamp: datetime
    endpoint_overshoot_seconds: float


@dataclass(frozen=True, slots=True)
class LoadedCivilWindow:
    start: CivilWindowStart
    truth: CivilWindowTruth
    provenance: dict[str, str]


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _finite(value: Any, name: str, *, optional: bool = False) -> float | None:
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise CivilWindowError(f"{name} must be finite")
    return float(value)


def _schema_version(parquet: Any) -> str | None:
    value = (parquet.schema_arrow.metadata or {}).get(b"schema_version")
    return value.decode() if value else None


def _read_one(parquet: Any, column: str, value: str, label: str) -> dict[str, Any]:
    matches = [row for row in parquet.read().to_pylist() if row[column] == value]
    if len(matches) != 1:
        raise CivilWindowError(f"{label} must resolve to exactly one row")
    return matches[0]


def _verify_derived(artifact: Path) -> tuple[dict[str, Any], dict[str, Any], Any, Any]:
    try:
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise CivilWindowError("pyarrow is required for civil replay") from exc
    artifact = artifact.expanduser().resolve(strict=True)
    eligibility_path = artifact / "eligibility.json"
    split_path = artifact / "split-manifest.json"
    segment_path = artifact / "segments.parquet"
    window_path = artifact / "window-index.parquet"
    for path in (eligibility_path, split_path, segment_path, window_path):
        if not path.is_file():
            raise CivilWindowError("civil segment artifact is incomplete")
    eligibility = json.loads(eligibility_path.read_text())
    split = json.loads(split_path.read_text())
    if eligibility.get("schemaVersion") != ELIGIBILITY_SCHEMA_VERSION:
        raise CivilWindowError("unsupported eligibility schema")
    if split.get("schemaVersion") != SPLIT_SCHEMA_VERSION:
        raise CivilWindowError("unsupported split schema")
    config = eligibility.get("config")
    if (
        not isinstance(config, dict)
        or eligibility.get("configDigest") != hashlib.sha256(_canonical(config)).hexdigest()
    ):
        raise CivilWindowError("segmenter config digest mismatch")
    for name in ("segments.parquet", "window-index.parquet", "split-manifest.json"):
        declared = eligibility.get("outputs", {}).get(name, {})
        path = artifact / name
        if declared.get("sha256") != _sha256(path) or declared.get("bytes") != path.stat().st_size:
            raise CivilWindowError(f"{name} digest mismatch")
    claimed_split = split.pop("splitDigest", None)
    actual_split = hashlib.sha256(_canonical(split)).hexdigest()
    split["splitDigest"] = claimed_split
    if claimed_split != actual_split:
        raise CivilWindowError("split manifest digest mismatch")
    segments, windows = pq.ParquetFile(segment_path), pq.ParquetFile(window_path)
    if (
        _schema_version(segments) != SEGMENT_SCHEMA_VERSION
        or _schema_version(windows) != WINDOW_SCHEMA_VERSION
    ):
        raise CivilWindowError("derived Parquet schema mismatch")
    return eligibility, split, segments, windows


def _file_identity(path: Path) -> tuple[int, int, int, int]:
    stat = path.stat()
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)


def build_verified_normalized_snapshot(artifact: Path) -> VerifiedNormalizedSnapshot:
    """Verify one artifact and bind its open Parquet handle to this evaluation run."""
    resolved = artifact.expanduser().resolve(strict=True)
    metadata, parquet = load_normalized_adsbiq(resolved)
    tracks = resolved / "tracks.parquet"
    return VerifiedNormalizedSnapshot(
        artifact=resolved,
        metadata=metadata,
        parquet=parquet,
        tracks_digest=metadata["output"]["sha256"],
        identity=_file_identity(tracks),
    )


def _load_normalized_verified(artifact: Path) -> tuple[dict[str, Any], Any]:
    snapshot = build_verified_normalized_snapshot(artifact)
    return snapshot.metadata, snapshot.parquet


def _observation(row: dict[str, Any]) -> CivilObservation:
    return CivilObservation(
        timestamp=row["timestamp"],
        latitude_deg=_finite(row.get("latitude_deg"), "latitude_deg"),
        longitude_deg=_finite(row.get("longitude_deg"), "longitude_deg"),
        baro_altitude_ft=_finite(row.get("baro_altitude_ft"), "baro_altitude_ft"),
        geom_altitude_ft=_finite(row.get("geom_altitude_ft"), "geom_altitude_ft", optional=True),
        ground_speed_kt=_finite(row.get("ground_speed_kt"), "ground_speed_kt"),
        true_airspeed_kt=_finite(row.get("true_airspeed_kt"), "true_airspeed_kt", optional=True),
        indicated_airspeed_kt=_finite(
            row.get("indicated_airspeed_kt"), "indicated_airspeed_kt", optional=True
        ),
        baro_rate_fpm=_finite(row.get("baro_rate_fpm"), "baro_rate_fpm"),
        geom_rate_fpm=_finite(row.get("geom_rate_fpm"), "geom_rate_fpm", optional=True),
        track_deg=_finite(row.get("track_deg"), "track_deg"),
        track_rate_deg_s=_finite(row.get("track_rate_deg_s"), "track_rate_deg_s", optional=True),
    )


def _spherical_interpolate(
    a: CivilObservation, b: CivilObservation, fraction: float
) -> tuple[float, float]:
    def vector(lat: float, lon: float) -> tuple[float, float, float]:
        latitude, longitude = math.radians(lat), math.radians(lon)
        return (
            math.cos(latitude) * math.cos(longitude),
            math.cos(latitude) * math.sin(longitude),
            math.sin(latitude),
        )

    av, bv = vector(a.latitude_deg, a.longitude_deg), vector(b.latitude_deg, b.longitude_deg)
    dot = max(-1.0, min(1.0, sum(x * y for x, y in zip(av, bv, strict=True))))
    omega = math.acos(dot)
    if omega < 1e-12:
        v = tuple((1 - fraction) * x + fraction * y for x, y in zip(av, bv, strict=True))
    elif abs(math.pi - omega) < 1e-8:
        raise CivilWindowError("antipodal truth bracket is ambiguous")
    else:
        scale = math.sin(omega)
        left, right = math.sin((1 - fraction) * omega) / scale, math.sin(fraction * omega) / scale
        v = tuple(left * x + right * y for x, y in zip(av, bv, strict=True))
    norm = math.sqrt(sum(x * x for x in v))
    x, y, z = (x / norm for x in v)
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


def _angle_interpolate(a: float, b: float, fraction: float) -> float:
    delta = (b - a + 180.0) % 360.0 - 180.0
    return (a + fraction * delta) % 360.0


def load_civil_window(
    normalized_artifact: Path | dict[str, Path],
    segment_artifact: Path,
    window_id: str,
    *,
    prehistory_seconds: float = 0.0,
    _normalized_rows: tuple[dict[str, Any], ...] | None = None,
    _normalized_rows_by_group: dict[str, tuple[dict[str, Any], ...]] | None = None,
    _derived_verified: tuple[dict[str, Any], dict[str, Any], Any, Any] | None = None,
    _segment_rows_by_id: dict[str, dict[str, Any]] | None = None,
    _window_rows_by_id: dict[str, dict[str, Any]] | None = None,
    _normalized_snapshots_by_key: dict[str, VerifiedNormalizedSnapshot] | None = None,
) -> LoadedCivilWindow:
    """Load one window while preserving a hard input/truth information boundary."""
    if prehistory_seconds < 0 or not math.isfinite(prehistory_seconds):
        raise CivilWindowError("prehistory_seconds must be finite and non-negative")
    eligibility, split, segments, windows = (
        _derived_verified
        if _derived_verified is not None
        else _verify_derived(segment_artifact)
    )
    source_inventory = {
        entry["contentKey"]: entry
        for entry in eligibility.get("inputInventory", {}).get("artifacts", [])
    }
    window = (
        _window_rows_by_id.get(window_id)
        if _window_rows_by_id is not None
        else _read_one(windows, "window_id", window_id, "window_id")
    )
    if window is None:
        raise CivilWindowError("window_id must resolve to exactly one row")
    artifact_key = window.get("artifact_content_key")
    mapping = (
        normalized_artifact
        if isinstance(normalized_artifact, dict)
        else {normalized_artifact.resolve().name: normalized_artifact}
    )
    if set(mapping) != set(source_inventory) or artifact_key not in mapping:
        raise CivilWindowError(
            "normalized content-key mapping does not match allowlisted inventory"
        )
    selected_artifact = mapping[artifact_key].expanduser().resolve(strict=True)
    if selected_artifact.name != artifact_key:
        raise CivilWindowError("normalized mapping path/content key mismatch")
    snapshot = (
        _normalized_snapshots_by_key[artifact_key]
        if _normalized_snapshots_by_key is not None
        else build_verified_normalized_snapshot(selected_artifact)
    )
    if snapshot.artifact != selected_artifact:
        raise CivilWindowError("normalized snapshot path identity mismatch")
    if snapshot.identity != _file_identity(selected_artifact / "tracks.parquet"):
        raise CivilWindowError("normalized tracks changed after verification")
    normalized_meta, normalized = snapshot.metadata, snapshot.parquet
    declared = source_inventory[artifact_key]
    if declared.get("tracksSha256") != snapshot.tracks_digest:
        raise CivilWindowError("normalized tracks provenance mismatch")
    if declared.get("rawSha256") != normalized_meta.get("raw", {}).get("sha256"):
        raise CivilWindowError("raw source provenance mismatch")
    segment = (
        _segment_rows_by_id.get(window["segment_id"])
        if _segment_rows_by_id is not None
        else _read_one(segments, "segment_id", window["segment_id"], "segment_id")
    )
    if segment is None:
        raise CivilWindowError("segment_id must resolve to exactly one row")
    for field in (
        "artifact_content_key",
        "segment_id",
        "aircraft_group_id",
        "observation_date",
        "aircraft_typecode",
    ):
        if window[field] != segment[field]:
            raise CivilWindowError(f"window/segment {field} mismatch")
    assignments = {
        member: name for name, members in split.get("members", {}).items() for member in members
    }
    split_name = assignments.get(segment["segment_id"])
    if split_name is None:
        raise CivilWindowError("segment is absent from split manifest")
    rows = []
    lower = window["start_timestamp"] - timedelta(seconds=prehistory_seconds)
    source_rows = (
        _normalized_rows_by_group.get(window["aircraft_group_id"], ())
        if _normalized_rows_by_group is not None
        else _normalized_rows
    )
    if source_rows is None:
        collected = []
        for batch in normalized.iter_batches(columns=normalized.schema_arrow.names):
            collected.extend(batch.to_pylist())
        source_rows = tuple(collected)
    for row in source_rows:
        if row["aircraft_group_id"] != window["aircraft_group_id"]:
            continue
        if not (segment["start_ordinal"] <= row["row_ordinal"] <= segment["end_ordinal"]):
            continue
        if lower <= row["timestamp"] <= window["end_timestamp"]:
            rows.append(row)
    rows.sort(key=lambda row: (row["timestamp"], row["row_ordinal"]))
    if not rows:
        raise CivilWindowError("window observations are unavailable")
    authoritative: list[dict[str, Any]] = []
    for row in rows:
        if authoritative and authoritative[-1]["timestamp"] == row["timestamp"]:
            authoritative[-1] = row
        else:
            authoritative.append(row)
    rows = authoritative
    for row in rows:
        if row.get("quality_flags") or "privacy_gap" in (row.get("transport_annotations") or []):
            raise CivilWindowError("window crosses quality or privacy boundary")
    t0_rows = [row for row in rows if row["row_ordinal"] == window["start_ordinal"]]
    if len(t0_rows) != 1 or t0_rows[0]["timestamp"] != window["start_timestamp"]:
        raise CivilWindowError("window start row mismatch")
    t0_row = t0_rows[0]
    t0 = _observation(t0_row)
    history_values = []
    for row in rows:
        if row["timestamp"] >= t0.timestamp:
            continue
        try:
            history_values.append(_observation(row))
        except CivilWindowError:
            # Prehistory is optional and may begin before a complete sparse state exists.
            continue
    history = tuple(history_values)
    nominal = t0.timestamp + timedelta(seconds=window["horizon_seconds"])
    before = [row for row in rows if row["timestamp"] <= nominal]
    after = [row for row in rows if row["timestamp"] >= nominal]
    if not before or not after:
        raise CivilWindowError("nominal truth is not bracketed")
    left_row, right_row = before[-1], after[0]
    left, right = _observation(left_row), _observation(right_row)
    gap_limit = float(eligibility["config"]["max_window_gap_seconds"])
    gap = (right.timestamp - left.timestamp).total_seconds()
    if gap > gap_limit:
        raise CivilWindowError("truth interpolation crosses a continuity gap")
    fraction = 0.0 if gap == 0 else (nominal - left.timestamp).total_seconds() / gap
    lat, lon = _spherical_interpolate(left, right, fraction)

    def linear(x: float, y: float) -> float:
        return x + fraction * (y - x)

    geom_ok = (normalized_meta.get("geomDatum") == "WGS84" and left.geom_altitude_ft is not None and right.geom_altitude_ft is not None)
    truth = CivilWindowTruth(
        window_id=window_id,
        nominal_timestamp=nominal,
        latitude_deg=lat,
        longitude_deg=lon,
        baro_altitude_ft=linear(left.baro_altitude_ft, right.baro_altitude_ft),
        geom_altitude_ft=linear(left.geom_altitude_ft, right.geom_altitude_ft) if geom_ok else None,
        geom_datum_compatible=geom_ok,
        ground_speed_kt=linear(left.ground_speed_kt, right.ground_speed_kt),
        track_deg=_angle_interpolate(left.track_deg, right.track_deg, fraction),
        bracket_before_timestamp=left.timestamp,
        bracket_after_timestamp=right.timestamp,
        endpoint_overshoot_seconds=(window["end_timestamp"] - nominal).total_seconds(),
    )
    start = CivilWindowStart(
        window_id=window_id,
        segment_id=window["segment_id"],
        aircraft_typecode=window["aircraft_typecode"],
        nominal_horizon_seconds=window["horizon_seconds"],
        phase_label_audit_only=window["phase"],
        split=split_name,
        t0=t0,
        pre_t0_history=history,
        aircraft_group_id=window["aircraft_group_id"],
        observation_date=str(window["observation_date"]),
    )
    return LoadedCivilWindow(
        start,
        truth,
        {
            "normalized": declared["tracksSha256"],
            "normalized_content_key": artifact_key,
            "segments": eligibility["outputs"]["segments.parquet"]["sha256"],
            "windows": eligibility["outputs"]["window-index.parquet"]["sha256"],
            "split": split["splitDigest"],
            "segmenter_config": eligibility["configDigest"],
        },
    )


__all__ = [
    "CivilObservation",
    "VerifiedNormalizedSnapshot",
    "build_verified_normalized_snapshot",
    "CivilWindowError",
    "CivilWindowStart",
    "CivilWindowTruth",
    "LoadedCivilWindow",
    "load_civil_window",
]
