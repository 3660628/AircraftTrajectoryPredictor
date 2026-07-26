"""Deterministic, bounded-memory civil ADS-B flight segmentation and frozen splits."""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import tempfile
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from statistics import median
from typing import Any

from .adsbiq import SCHEMA_VERSION as INPUT_SCHEMA_VERSION
from .adsbiq import ADSBiqError, load_normalized_adsbiq, normalized_input_inventory

SEGMENT_SCHEMA_VERSION = "civil-flight-segments-v1"
WINDOW_SCHEMA_VERSION = "civil-flight-windows-v1"
ELIGIBILITY_SCHEMA_VERSION = "civil-eligibility-v2"
SPLIT_SCHEMA_VERSION = "civil-split-manifest-v2"
SEGMENTER_VERSION = "3.0.0"
_ALLOWED_TYPES = frozenset({"A318", "A319", "A320", "A321"})
_PHASES = frozenset({"climb", "cruise", "descent"})


@dataclass(frozen=True)
class SegmentationConfig:
    max_gap_seconds: float = 120.0
    max_position_speed_knots: float = 900.0
    phase_enter_fpm: float = 500.0
    phase_exit_fpm: float = 250.0
    phase_min_duration_seconds: float = 60.0
    smoothing_points: int = 5
    max_window_gap_seconds: float = 30.0
    max_track_rate_deg_s: float = 1.0
    horizons_seconds: tuple[int, ...] = (60, 300, 900)
    window_stride_seconds: int = 60
    min_adsb_nic: int = 7
    min_adsb_nac_p: int = 7
    min_adsb_sil: int = 2
    eligible_type_statuses: tuple[str, ...] = ("confirmed", "raw_only")


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _distance_nm(a: dict[str, Any], b: dict[str, Any]) -> float | None:
    if None in (a["latitude_deg"], a["longitude_deg"], b["latitude_deg"], b["longitude_deg"]):
        return None
    p1, p2 = math.radians(a["latitude_deg"]), math.radians(b["latitude_deg"])
    dp = p2 - p1
    dl = math.radians(b["longitude_deg"] - a["longitude_deg"])
    value = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 3440.065 * 2 * math.atan2(math.sqrt(value), math.sqrt(max(0.0, 1 - value)))


def _segment_schema(pa):
    return pa.schema(
        [
            pa.field("segment_id", pa.string(), nullable=False),
            pa.field("artifact_content_key", pa.string(), nullable=False),
            pa.field("aircraft_group_id", pa.string(), nullable=False),
            pa.field("observation_date", pa.date32(), nullable=False),
            pa.field("start_timestamp", pa.timestamp("us", tz="UTC"), nullable=False),
            pa.field("end_timestamp", pa.timestamp("us", tz="UTC"), nullable=False),
            pa.field("start_ordinal", pa.int64(), nullable=False),
            pa.field("end_ordinal", pa.int64(), nullable=False),
            pa.field("row_count", pa.int64(), nullable=False),
            pa.field("aircraft_typecode", pa.string()),
            pa.field("type_resolution_status", pa.string(), nullable=False),
            pa.field("boundary_reason", pa.string(), nullable=False),
            pa.field("phase_durations_seconds", pa.map_(pa.string(), pa.float64()), nullable=False),
        ],
        metadata={
            b"schema_version": SEGMENT_SCHEMA_VERSION.encode(),
            b"vertical_rate": b"feet/minute; barometric rate preferred, geometric used only when barometric unavailable",
            b"altitude_datum": b"barometric pressure altitude only for eligible windows",
        },
    )


def _window_schema(pa):
    return pa.schema(
        [
            pa.field("window_id", pa.string(), nullable=False),
            pa.field("artifact_content_key", pa.string(), nullable=False),
            pa.field("segment_id", pa.string(), nullable=False),
            pa.field("aircraft_group_id", pa.string(), nullable=False),
            pa.field("observation_date", pa.date32(), nullable=False),
            pa.field("aircraft_typecode", pa.string(), nullable=False),
            pa.field("phase", pa.string(), nullable=False),
            pa.field("horizon_seconds", pa.int32(), nullable=False),
            pa.field("start_timestamp", pa.timestamp("us", tz="UTC"), nullable=False),
            pa.field("end_timestamp", pa.timestamp("us", tz="UTC"), nullable=False),
            pa.field("start_ordinal", pa.int64(), nullable=False),
            pa.field("end_ordinal", pa.int64(), nullable=False),
            pa.field("row_count", pa.int32(), nullable=False),
        ],
        metadata={b"schema_version": WINDOW_SCHEMA_VERSION.encode()},
    )


def _explicit_type(
    rows: list[dict[str, Any]], config: SegmentationConfig
) -> tuple[str | None, str]:
    values = {
        str(row["aircraft_typecode"]).strip().upper() for row in rows if row["aircraft_typecode"]
    }
    statuses = {str(row["type_resolution_status"]) for row in rows}
    if len(values) > 1 or len(statuses) > 1:
        return None, "conflict"
    if not values:
        return None, next(iter(statuses), "missing")
    typecode = next(iter(values))
    status = next(iter(statuses), "missing")
    if typecode not in _ALLOWED_TYPES:
        return None, "unsupported"
    return typecode, status


def _smooth(values: list[float | None], width: int) -> list[float | None]:
    radius = width // 2
    result = []
    for index in range(len(values)):
        local = [v for v in values[max(0, index - radius) : index + radius + 1] if v is not None]
        result.append(median(local) if local else None)
    return result


def classify_phases(rows: list[dict[str, Any]], config: SegmentationConfig) -> list[str]:
    """Classify rows without mixing barometric and geometric altitude datums."""
    rates = [
        float(row["baro_rate_fpm"])
        if row["baro_rate_fpm"] is not None
        else (float(row["geom_rate_fpm"]) if row["geom_rate_fpm"] is not None else None)
        for row in rows
    ]
    rates = _smooth(rates, config.smoothing_points)
    provisional: list[str] = []
    state = "level"
    for row, rate in zip(rows, rates, strict=True):
        if row.get("on_ground") is True:
            state = "ground"
        elif rate is None:
            state = "transition"
        elif state == "climb" and rate >= config.phase_exit_fpm:
            pass
        elif state == "descent" and rate <= -config.phase_exit_fpm:
            pass
        elif rate >= config.phase_enter_fpm:
            state = "climb"
        elif rate <= -config.phase_enter_fpm:
            state = "descent"
        else:
            state = "level"
        provisional.append(state)
    # Short climb/descent runs are transition; sustained level airborne is cruise.
    phases = provisional[:]
    index = 0
    while index < len(phases):
        end = index + 1
        while end < len(phases) and phases[end] == phases[index]:
            end += 1
        duration = (rows[end - 1]["timestamp"] - rows[index]["timestamp"]).total_seconds()
        if phases[index] in {"climb", "descent"} and duration < config.phase_min_duration_seconds:
            phases[index:end] = ["transition"] * (end - index)
        elif phases[index] == "level" and duration >= config.phase_min_duration_seconds:
            phases[index:end] = ["cruise"] * (end - index)
        index = end
    return phases


def _quality_ok(row: dict[str, Any], config: SegmentationConfig) -> bool:
    return (
        row["quality_layer"] == "adsb"
        and not row["quality_flags"]
        and row["nic"] is not None
        and row["nic"] >= config.min_adsb_nic
        and row["nac_p"] is not None
        and row["nac_p"] >= config.min_adsb_nac_p
        and row["sil"] is not None
        and row["sil"] >= config.min_adsb_sil
        and all(
            row[field] is not None
            for field in (
                "baro_altitude_ft",
                "ground_speed_kt",
                "track_deg",
                "baro_rate_fpm",
                "latitude_deg",
                "longitude_deg",
            )
        )
        and (
            row["track_rate_deg_s"] is None
            or abs(row["track_rate_deg_s"]) <= config.max_track_rate_deg_s
        )
    )


def _segment_id(
    content_key: str, group: str, day: date, start_ordinal: int, end_ordinal: int
) -> str:
    suffix = hashlib.sha256(
        f"{content_key}|{group}|{day.isoformat()}|{start_ordinal}|{end_ordinal}".encode()
    ).hexdigest()[:16]
    return f"{group}-{day.isoformat()}-{start_ordinal}-{suffix}"


def _window_rows(
    rows: list[dict[str, Any]],
    segment: dict[str, Any],
    phases: list[str],
    config: SegmentationConfig,
    funnel: Counter[tuple[str, int, str]],
):
    result = []
    n = len(rows)
    quality_bad_prefix = [0]
    gap_bad_prefix = [0]
    phase_run_end = [n] * n
    for index, row in enumerate(rows):
        quality_bad_prefix.append(quality_bad_prefix[-1] + (not _quality_ok(row, config)))
        if index:
            gap = (row["timestamp"] - rows[index - 1]["timestamp"]).total_seconds()
            gap_bad_prefix.append(gap_bad_prefix[-1] + (gap > config.max_window_gap_seconds))
    run_start = 0
    while run_start < n:
        run_end = run_start + 1
        while run_end < n and phases[run_end] == phases[run_start]:
            run_end += 1
        phase_run_end[run_start:run_end] = [run_end] * (run_end - run_start)
        run_start = run_end
    timestamps = [row["timestamp"].timestamp() for row in rows]
    for horizon in config.horizons_seconds:
        end = 0
        start = 0
        next_allowed = float("-inf")
        while start < n:
            if timestamps[start] < next_allowed:
                start += 1
                continue
            phase = phases[start]
            funnel[(phase, horizon, "candidate_starts")] += 1
            end = max(end, start + 1)
            target = timestamps[start] + horizon
            while end < n and timestamps[end] < target:
                end += 1
            if end >= n or timestamps[end] - target > config.max_window_gap_seconds:
                funnel[(phase, horizon, "endpoint_unavailable")] += 1
                start += 1
                continue
            funnel[(phase, horizon, "endpoint_available")] += 1
            if phase not in _PHASES or end >= phase_run_end[start]:
                funnel[(phase, horizon, "phase_rejected")] += 1
                start += 1
                continue
            funnel[(phase, horizon, "phase_eligible")] += 1
            if segment["type_resolution_status"] not in config.eligible_type_statuses:
                funnel[(phase, horizon, "type_rejected")] += 1
                start += 1
                continue
            funnel[(phase, horizon, "type_eligible")] += 1
            if quality_bad_prefix[end + 1] != quality_bad_prefix[start]:
                funnel[(phase, horizon, "quality_rejected")] += 1
                start += 1
                continue
            funnel[(phase, horizon, "quality_eligible")] += 1
            if gap_bad_prefix[end] != gap_bad_prefix[start]:
                funnel[(phase, horizon, "continuity_rejected")] += 1
                start += 1
                continue
            funnel[(phase, horizon, "accepted")] += 1
            identity = (
                f"{segment['artifact_content_key']}|{segment['segment_id']}|{horizon}|"
                f"{rows[start]['row_ordinal']}|{rows[end]['row_ordinal']}"
            )
            result.append(
                {
                    "window_id": hashlib.sha256(identity.encode()).hexdigest(),
                    "artifact_content_key": segment["artifact_content_key"],
                    "segment_id": segment["segment_id"],
                    "aircraft_group_id": segment["aircraft_group_id"],
                    "observation_date": segment["observation_date"],
                    "aircraft_typecode": segment["aircraft_typecode"],
                    "phase": phase,
                    "horizon_seconds": horizon,
                    "start_timestamp": rows[start]["timestamp"],
                    "end_timestamp": rows[end]["timestamp"],
                    "start_ordinal": rows[start]["row_ordinal"],
                    "end_ordinal": rows[end]["row_ordinal"],
                    "row_count": end - start + 1,
                }
            )
            next_allowed = timestamps[start] + config.window_stride_seconds
            start += 1
    return result


def _split_manifest(
    segments: list[dict[str, Any]], inventory: dict[str, Any], config_digest: str
) -> dict[str, Any]:
    dates = sorted({segment["observation_date"].isoformat() for segment in segments})
    aircraft_dates: dict[str, set[str]] = {}
    date_aircraft: dict[str, set[str]] = {day: set() for day in dates}
    for segment in segments:
        day = segment["observation_date"].isoformat()
        group = segment["aircraft_group_id"]
        aircraft_dates.setdefault(group, set()).add(day)
        date_aircraft[day].add(group)

    unvisited = set(dates)
    components: list[dict[str, Any]] = []
    while unvisited:
        pending_dates = [min(unvisited)]
        component_dates: set[str] = set()
        component_aircraft: set[str] = set()
        while pending_dates:
            day = pending_dates.pop()
            if day in component_dates:
                continue
            component_dates.add(day)
            unvisited.discard(day)
            for group in date_aircraft[day]:
                if group in component_aircraft:
                    continue
                component_aircraft.add(group)
                pending_dates.extend(aircraft_dates[group] - component_dates)
        components.append(
            {"dates": sorted(component_dates), "aircraft": sorted(component_aircraft)}
        )

    requested = {}
    if dates:
        requested[dates[0]] = "identification"
    if len(dates) > 1:
        requested[dates[1]] = "development"
    if len(dates) > 2:
        requested[dates[-1]] = "release"
    component_splits: list[str] = []
    for component in components:
        desired = {requested.get(day, "development") for day in component["dates"]}
        component_splits.append(next(iter(desired)) if len(desired) == 1 else "development")
    date_split = {
        day: split
        for component, split in zip(components, component_splits, strict=True)
        for day in component["dates"]
    }
    assignments = {
        segment["segment_id"]: date_split[segment["observation_date"].isoformat()]
        for segment in segments
    }
    members = {
        name: sorted(key for key, value in assignments.items() if value == name)
        for name in ("identification", "development", "release")
    }
    frozen = len(dates) >= 3 and all(members.values())
    body = {
        "schemaVersion": SPLIT_SCHEMA_VERSION,
        "status": "frozen" if frozen else "insufficient",
        "mode": "date-aircraft-components",
        "policy": "date-aircraft-bipartite-connected-components-v2",
        "inputInventoryDigest": inventory["inventoryDigest"],
        "segmenterConfigDigest": config_digest,
        "members": members,
        "dateAssignments": date_split,
        "requestedDateRoles": requested,
        "components": [
            {
                "dates": component["dates"],
                "aircraftCount": len(component["aircraft"]),
                "assignedSplit": split,
            }
            for component, split in zip(components, component_splits, strict=True)
        ],
        "crossDateAircraft": {
            group: sorted(group_dates)
            for group, group_dates in sorted(aircraft_dates.items())
            if len(group_dates) > 1
        },
        "constraints": {
            "noCrossSplit": [
                "window",
                "aircraft_group_id",
                "observation_date",
                "segment_id",
                "source",
            ],
            "releaseUsedForThresholdFitting": False,
        },
    }
    body["splitDigest"] = hashlib.sha256(_canonical(body)).hexdigest()
    return body


def _format_funnel(
    funnel: Counter[tuple[str, int, str]], config: SegmentationConfig
) -> dict[str, dict[str, dict[str, int]]]:
    phases = sorted({phase for phase, _, _ in funnel} | _PHASES)
    stages = (
        "candidate_starts",
        "endpoint_unavailable",
        "endpoint_available",
        "phase_rejected",
        "phase_eligible",
        "type_rejected",
        "type_eligible",
        "quality_rejected",
        "quality_eligible",
        "continuity_rejected",
        "accepted",
    )
    return {
        phase: {
            str(horizon): {stage: funnel[(phase, horizon, stage)] for stage in stages}
            for horizon in config.horizons_seconds
        }
        for phase in phases
    }


def build_flight_segments(
    normalized_artifact: Path | Sequence[Path],
    output_root: Path,
    *,
    config: SegmentationConfig | None = None,
    expected_key_fingerprint: str | None = None,
    expected_salt_id: str | None = None,
    normalization_receipt: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build source-scoped segments/windows from one or more normalized artifacts."""
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise ADSBiqError("pyarrow is required for civil flight segmentation") from exc
    config = config or SegmentationConfig()
    artifacts = (
        [normalized_artifact]
        if isinstance(normalized_artifact, Path)
        else list(normalized_artifact)
    )
    if not artifacts:
        raise ADSBiqError("at least one normalized artifact is required")
    resolved = [artifact.expanduser().resolve(strict=True) for artifact in artifacts]
    if len(resolved) > 1:
        inventory = normalized_input_inventory(
            resolved,
            expected_key_fingerprint=expected_key_fingerprint,
            expected_salt_id=expected_salt_id,
            normalization_receipt=normalization_receipt,
        )
    else:
        metadata, _ = load_normalized_adsbiq(resolved[0])
        entry = {
            "contentKey": metadata["contentKey"],
            "source": metadata["source"],
            "sourceRevision": metadata["sourceRevision"],
            "observationDate": metadata["observationDate"],
            "rawSha256": metadata["raw"]["sha256"],
            "tracksSha256": metadata["output"]["sha256"],
        }
        inventory = {"schemaVersion": "adsbiq-normalized-input-set-v1", "artifacts": [entry]}
        inventory["inventoryDigest"] = hashlib.sha256(_canonical(inventory)).hexdigest()
    resolved_by_key = {}
    loaded = []
    required = {
        "aircraft_group_id",
        "timestamp",
        "row_ordinal",
        "is_snapshot",
        "starts_after_removal",
        "aircraft_typecode",
        "type_resolution_status",
        "quality_layer",
        "latitude_deg",
        "longitude_deg",
        "baro_altitude_ft",
        "geom_altitude_ft",
        "on_ground",
        "ground_speed_kt",
        "baro_rate_fpm",
        "geom_rate_fpm",
        "track_deg",
        "track_rate_deg_s",
        "nic",
        "nac_p",
        "sil",
        "observation_date",
        "quality_flags",
    }
    for artifact in resolved:
        metadata, parquet = load_normalized_adsbiq(artifact)
        missing = required - set(parquet.schema_arrow.names)
        if missing:
            raise ADSBiqError(
                "normalized ADSBiq artifact lacks segmentation fields: "
                + ", ".join(sorted(missing))
            )
        resolved_by_key[metadata["contentKey"]] = artifact
        loaded.append((metadata, parquet))
    loaded.sort(key=lambda item: item[0]["contentKey"])
    config_digest = hashlib.sha256(_canonical(asdict(config))).hexdigest()
    content_key = hashlib.sha256(
        _canonical(
            {
                "inventoryDigest": inventory["inventoryDigest"],
                "configDigest": config_digest,
                "sourceDigest": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            }
        )
    ).hexdigest()
    target = output_root / content_key
    if target.exists() and all(
        (target / name).exists()
        for name in (
            "segments.parquet",
            "window-index.parquet",
            "eligibility.json",
            "split-manifest.json",
        )
    ):
        cached = json.loads((target / "eligibility.json").read_text())
        if (
            cached.get("configDigest") != config_digest
            or cached.get("inputInventoryDigest") != inventory["inventoryDigest"]
        ):
            raise ADSBiqError("civil segment cache provenance mismatch")
        for name, output in cached.get("outputs", {}).items():
            path = target / name
            if not path.is_file() or output.get("sha256") != _sha256(path):
                raise ADSBiqError("civil segment cache output digest mismatch")
        return cached
    if target.exists():
        raise ADSBiqError("civil segment target is incomplete")
    output_root.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=f".{content_key}.", dir=output_root))
    segments: list[dict[str, Any]] = []
    windows: list[dict[str, Any]] = []
    reason_counts: Counter[str] = Counter()
    type_counts: Counter[str] = Counter()
    eligible_type_counts: Counter[str] = Counter()
    funnel: Counter[tuple[str, int, str]] = Counter()
    source_counts: dict[str, dict[str, int]] = {}

    for metadata, parquet in loaded:
        artifact_key = metadata["contentKey"]
        before_segments, before_windows = len(segments), len(windows)

        def emit(track: list[dict[str, Any]], boundary: str) -> None:
            if not track:
                return
            aircraft_type, type_status = _explicit_type(track, config)
            type_counts[type_status if aircraft_type is None else aircraft_type] += len(track)
            phases = classify_phases(track, config)
            duration_counts: Counter[str] = Counter()
            for a, b, phase in zip(track, track[1:], phases):
                duration_counts[phase] += max(
                    0, int((b["timestamp"] - a["timestamp"]).total_seconds())
                )
            segment_id = _segment_id(
                artifact_key,
                track[0]["aircraft_group_id"],
                track[0]["observation_date"],
                track[0]["row_ordinal"],
                track[-1]["row_ordinal"],
            )
            segment = {
                "segment_id": segment_id,
                "artifact_content_key": artifact_key,
                "aircraft_group_id": track[0]["aircraft_group_id"],
                "observation_date": track[0]["observation_date"],
                "start_timestamp": track[0]["timestamp"],
                "end_timestamp": track[-1]["timestamp"],
                "start_ordinal": track[0]["row_ordinal"],
                "end_ordinal": track[-1]["row_ordinal"],
                "row_count": len(track),
                "aircraft_typecode": aircraft_type,
                "type_resolution_status": type_status,
                "boundary_reason": boundary,
                "phase_durations_seconds": dict(sorted(duration_counts.items())),
            }
            segments.append(segment)
            segment_windows = _window_rows(track, segment, phases, config, funnel)
            windows.extend(segment_windows)
            if segment_windows and aircraft_type:
                eligible_type_counts[aircraft_type] += len(segment_windows)

        current_group = None
        track: list[dict[str, Any]] = []
        pending: dict[str, Any] | None = None
        boundary = "aircraft_start"
        for batch in parquet.iter_batches(batch_size=65_536, columns=sorted(required)):
            for row in batch.to_pylist():
                group = row["aircraft_group_id"]
                if group != current_group:
                    if pending is not None:
                        track.append(pending)
                    emit(track, boundary)
                    current_group, track, pending, boundary = group, [], None, "aircraft_start"
                if pending is not None and row["timestamp"] != pending["timestamp"]:
                    candidate = pending
                    split_reason = None
                    if track:
                        previous = track[-1]
                        dt = (candidate["timestamp"] - previous["timestamp"]).total_seconds()
                        if candidate["observation_date"] != previous["observation_date"]:
                            split_reason = "date"
                        elif candidate["starts_after_removal"]:
                            split_reason = "remove"
                        elif dt > config.max_gap_seconds:
                            split_reason = "gap"
                        elif dt > 0:
                            distance = _distance_nm(previous, candidate)
                            if (
                                distance is not None
                                and distance * 3600 / dt > config.max_position_speed_knots
                            ):
                                split_reason = "spatial_jump"
                        if (
                            previous.get("on_ground") is not None
                            and candidate.get("on_ground") is not None
                            and previous["on_ground"] != candidate["on_ground"]
                        ):
                            split_reason = split_reason or "ground_state"
                    if split_reason:
                        emit(track, split_reason)
                        track, boundary = [], split_reason
                        reason_counts[split_reason] += 1
                    track.append(candidate)
                if pending is not None and row["timestamp"] == pending["timestamp"]:
                    row["is_snapshot"] = row["is_snapshot"] or pending["is_snapshot"]
                    row["starts_after_removal"] = (
                        row["starts_after_removal"] or pending["starts_after_removal"]
                    )
                pending = row
        if pending is not None:
            track.append(pending)
        emit(track, boundary)
        source_counts[artifact_key] = {
            "normalizedRows": parquet.metadata.num_rows,
            "segments": len(segments) - before_segments,
            "windows": len(windows) - before_windows,
        }

    split = _split_manifest(segments, inventory, config_digest)
    eligibility = {
        "schemaVersion": ELIGIBILITY_SCHEMA_VERSION,
        "status": "eligible" if windows and split["status"] == "frozen" else "insufficient",
        "reason": None
        if windows and split["status"] == "frozen"
        else (
            "strict date-aircraft component split cannot populate all three splits"
            if split["status"] != "frozen"
            else "no eligible 60/300/900-second windows"
        ),
        "inputSchemaVersion": INPUT_SCHEMA_VERSION,
        "segmenterVersion": SEGMENTER_VERSION,
        "inputInventory": inventory,
        "inputInventoryDigest": inventory["inventoryDigest"],
        "artifactPaths": {key: str(resolved_by_key[key]) for key in sorted(resolved_by_key)},
        "config": json.loads(json.dumps(asdict(config))),
        "configDigest": config_digest,
        "funnel": _format_funnel(funnel, config),
        "counts": {
            "normalizedRows": sum(value["normalizedRows"] for value in source_counts.values()),
            "segments": len(segments),
            "windows": len(windows),
            "byArtifact": source_counts,
            "typeRows": dict(sorted(type_counts.items())),
            "eligibleWindowsByType": dict(sorted(eligible_type_counts.items())),
            "windowsByPhase": dict(sorted(Counter(row["phase"] for row in windows).items())),
            "windowsByHorizon": {
                str(key): value
                for key, value in sorted(Counter(row["horizon_seconds"] for row in windows).items())
            },
            "boundaryReasons": dict(sorted(reason_counts.items())),
        },
        "outputs": {},
    }
    pq.write_table(
        pa.Table.from_pylist(segments, schema=_segment_schema(pa)),
        temp / "segments.parquet",
        compression="zstd",
    )
    pq.write_table(
        pa.Table.from_pylist(windows, schema=_window_schema(pa)),
        temp / "window-index.parquet",
        compression="zstd",
    )
    (temp / "split-manifest.json").write_text(json.dumps(split, indent=2, sort_keys=True) + "\n")
    for name in ("segments.parquet", "window-index.parquet", "split-manifest.json"):
        eligibility["outputs"][name] = {
            "sha256": _sha256(temp / name),
            "bytes": (temp / name).stat().st_size,
        }
    (temp / "eligibility.json").write_text(json.dumps(eligibility, indent=2, sort_keys=True) + "\n")
    try:
        os.replace(temp, target)
    except OSError:
        if not target.exists():
            raise
        shutil.rmtree(temp, ignore_errors=True)
        cached = json.loads((target / "eligibility.json").read_text())
        if cached != eligibility:
            raise ADSBiqError("civil segment target collision has different metadata")
        return cached
    return eligibility
