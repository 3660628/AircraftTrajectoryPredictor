"""Streaming, deterministic reconstruction of ADSBiq sparse aircraft states."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import shutil
import tempfile
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from Home.Data.manifest import canonical_digest, canonical_json

SCHEMA_VERSION = "adsbiq-normalized-v2"
RECONSTRUCTOR_VERSION = "2.1.0"
_ICAO24 = re.compile(r"^[0-9a-f]{6}$")
_TYPECODE = re.compile(r"^[A-Z0-9][A-Z0-9-]{1,7}$")
_DBFLAG_MILITARY = 1
_DBFLAG_PIA = 4
_DBFLAG_LADD = 8
REQUIRED_COLUMNS = {
    "hex",
    "ts",
    "is_snapshot",
    "is_removed",
    "src",
    "type",
    "t",
    "dbFlags",
    "lat",
    "lon",
    "alt_baro",
    "alt_geom",
    "baro_rate",
    "geom_rate",
    "gs",
    "tas",
    "ias",
    "nic",
    "nac_p",
    "nac_v",
    "sil",
    "sil_type",
    "date",
}
STATE_COLUMNS = (
    "src",
    "type",
    "t",
    "dbFlags",
    "lat",
    "lon",
    "alt_baro",
    "alt_geom",
    "ground",
    "baro_rate",
    "geom_rate",
    "gs",
    "tas",
    "ias",
    "mach",
    "track",
    "track_rate",
    "calc_track",
    "roll",
    "mag_heading",
    "true_heading",
    "nic",
    "nic_baro",
    "nac_p",
    "nac_v",
    "sil",
    "sil_type",
    "sda",
    "gva",
    "version",
    "category",
    "date",
)


class ADSBiqError(ValueError):
    """Raised when ADSBiq input cannot be reconstructed safely."""


@dataclass(frozen=True)
class ReconstructionConfig:
    batch_size: int = 65_536
    max_gap_seconds: float = 900.0
    max_ground_speed_knots: float = 800.0
    max_vertical_rate_fpm: float = 12_000.0
    min_altitude_ft: float = -2_000.0
    max_altitude_ft: float = 100_000.0
    max_position_speed_knots: float = 1_200.0
    salt_id: str | None = None
    publication_mode: bool = False
    exclude_pia_ladd: bool = True

    def __post_init__(self) -> None:
        numeric = (self.max_gap_seconds, self.max_ground_speed_knots, self.max_vertical_rate_fpm,
                   self.max_position_speed_knots)
        if isinstance(self.batch_size, bool) or self.batch_size <= 0:
            raise ValueError("batch_size must be a positive integer")
        if any(not math.isfinite(value) or value <= 0 for value in numeric):
            raise ValueError("reconstruction limits must be finite and positive")
        if not all(math.isfinite(value) for value in (self.min_altitude_ft, self.max_altitude_ft)) or self.min_altitude_ft >= self.max_altitude_ft:
            raise ValueError("altitude limits must be finite and ordered")
        if self.salt_id is not None and (not isinstance(self.salt_id, str) or not self.salt_id.strip()):
            raise ValueError("salt_id must be a non-empty string")


@dataclass
class ReconstructionStats:
    input_rows: int = 0
    output_rows: int = 0
    removed_rows: int = 0
    rejected_rows: int = 0
    duplicate_timestamp_rows: int = 0
    conflicting_timestamp_rows: int = 0
    anomaly_rows: int = 0
    privacy_excluded_rows: int = 0


def _canonical(value: object) -> bytes:
    return canonical_json(value).encode("utf-8")


def _source_digest() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _group_id(hex_value: str, *, salt: bytes | None, dataset_id: str) -> str:
    message = hex_value.lower().encode()
    if salt is not None:
        return hmac.new(salt, message, hashlib.sha256).hexdigest()[:32]
    return hashlib.sha256(dataset_id.encode() + b"\0" + message).hexdigest()[:32]


def _distance_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 3440.065 * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a)))


def _quality_layer(src: object, type_value: object, mlat_fields: object) -> str:
    values = " ".join(str(v or "").lower() for v in (src, type_value, mlat_fields))
    if "mlat" in values:
        return "mlat"
    if "adsb" in values:
        return "adsb"
    return "other"


def _output_schema(pa):
    metadata = {
        b"schema_version": SCHEMA_VERSION.encode(),
        b"time_basis": b"UTC",
        b"coordinates": b"latitude/longitude degrees, WGS84",
        b"alt_baro": b"feet, barometric pressure altitude (upstream ADSB semantics)",
        b"alt_geom": b"feet, geometric altitude; WGS84 datum when upstream provides it, otherwise unknown",
        b"speed": b"knots",
        b"vertical_rate": b"feet/minute",
    }
    return pa.schema(
        [
            pa.field("aircraft_group_id", pa.string(), nullable=False),
            pa.field("timestamp", pa.timestamp("us", tz="UTC"), nullable=False),
            pa.field("row_ordinal", pa.int64(), nullable=False),
            pa.field("is_snapshot", pa.bool_(), nullable=False),
            pa.field("starts_after_removal", pa.bool_(), nullable=False),
            pa.field("source", pa.string()),
            pa.field("surveillance_type", pa.string()),
            pa.field("aircraft_typecode", pa.string()),
            pa.field("type_resolution_status", pa.string(), nullable=False),
            pa.field("quality_layer", pa.string(), nullable=False),
            pa.field("latitude_deg", pa.float64()),
            pa.field("longitude_deg", pa.float64()),
            pa.field("baro_altitude_ft", pa.int32()),
            pa.field("geom_altitude_ft", pa.int32()),
            pa.field("on_ground", pa.bool_()),
            pa.field("ground_speed_kt", pa.float64()),
            pa.field("true_airspeed_kt", pa.float64()),
            pa.field("indicated_airspeed_kt", pa.float64()),
            pa.field("baro_rate_fpm", pa.int32()),
            pa.field("geom_rate_fpm", pa.int32()),
            pa.field("track_deg", pa.float64()),
            pa.field("track_rate_deg_s", pa.float64()),
            pa.field("nic", pa.int8()),
            pa.field("nac_p", pa.int8()),
            pa.field("nac_v", pa.int8()),
            pa.field("sil", pa.int8()),
            pa.field("sil_type", pa.string()),
            pa.field("observation_date", pa.date32()),
            pa.field("quality_flags", pa.list_(pa.string()), nullable=False),
            pa.field("transport_annotations", pa.list_(pa.string()), nullable=False),
        ],
        metadata=metadata,
    )


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_expected_provenance(metadata: dict[str, Any], expected: dict[str, Any]) -> None:
    actual = {
        "source": metadata.get("source"),
        "sourceRevision": metadata.get("sourceRevision"),
        "sourceCatalogDigest": metadata.get("sourceCatalogDigest"),
        "rawSha256": metadata.get("raw", {}).get("sha256"),
        "sourceDigest": metadata.get("reconstructor", {}).get("sourceDigest"),
        "configDigest": metadata.get("reconstructor", {}).get("configDigest"),
        "aircraftTypeCatalogDigest": (metadata.get("aircraftTypeCatalog") or {}).get("digest"),
        "keyFingerprint": metadata.get("privacy", {}).get("keyFingerprint"),
        "saltId": metadata.get("privacy", {}).get("saltId"),
    }
    if actual != expected:
        raise ADSBiqError("normalized artifact provenance does not match requested content key")


def reconstruct_adsbiq(
    source: dict[str, Any],
    raw_file: Path,
    normalized: Path,
    *,
    config: ReconstructionConfig | None = None,
    salt: bytes | None = None,
    aircraft_type_catalog: Any | None = None,
) -> dict[str, Any]:
    """Reconstruct a sorted ADSBiq sparse-diff Parquet into an atomic normalized asset."""
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise ADSBiqError("pyarrow is required for ADSBiq reconstruction") from exc
    config = config or ReconstructionConfig()
    if config.publication_mode and salt is None:
        raise ADSBiqError("publication mode requires an owner-only HMAC salt")
    if salt is not None and len(salt) < 32:
        raise ADSBiqError("HMAC salt must contain at least 32 bytes")
    if salt is not None and not config.salt_id:
        raise ADSBiqError("salt_id is required with an HMAC salt")
    parquet = pq.ParquetFile(raw_file)
    names = set(parquet.schema_arrow.names)
    missing = sorted(REQUIRED_COLUMNS - names)
    if missing:
        raise ADSBiqError("ADSBiq schema missing required columns: " + ", ".join(missing))
    ts_field = parquet.schema_arrow.field("ts")
    if not pa.types.is_timestamp(ts_field.type) or ts_field.type.tz != "UTC":
        raise ADSBiqError("ts must be a timezone-aware UTC timestamp")
    expected_sha = source["include"][0]["sha256"]
    raw_sha = hashlib.sha256()
    with raw_file.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            raw_sha.update(chunk)
    if raw_sha.hexdigest() != expected_sha:
        raise ADSBiqError("raw SHA-256 does not match catalog")
    dataset_id = f"{source['id']}:{source['revision']}:{expected_sha}"
    config_digest = hashlib.sha256(_canonical(asdict(config))).hexdigest()
    catalog_digest = aircraft_type_catalog.digest if aircraft_type_catalog is not None else None
    key_fingerprint = (
        hmac.new(
            salt, b"AircraftTrajectoryPredictor:aircraft-group-key:v1", hashlib.sha256
        ).hexdigest()
        if salt is not None
        else "dataset-scoped-pseudonymous"
    )
    content_key = hashlib.sha256(
        _canonical(
            {
                "dataset": dataset_id,
                "config": config_digest,
                "source": _source_digest(),
                "aircraftTypeCatalog": catalog_digest,
                "keyFingerprint": key_fingerprint,
                "saltId": config.salt_id,
            }
        )
    ).hexdigest()
    request_key = content_key
    expected_provenance = {
        "source": source["id"],
        "sourceRevision": source["revision"],
        "sourceCatalogDigest": hashlib.sha256(_canonical(source)).hexdigest(),
        "rawSha256": expected_sha,
        "sourceDigest": _source_digest(),
        "configDigest": config_digest,
        "aircraftTypeCatalogDigest": catalog_digest,
        "keyFingerprint": key_fingerprint,
        "saltId": config.salt_id,
    }
    normalized.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=f".{request_key}.", dir=normalized))
    stats = ReconstructionStats()
    reasons: Counter[str] = Counter()
    source_counts: Counter[str] = Counter()
    layer_counts: Counter[str] = Counter()
    type_counts: Counter[str] = Counter()
    resolution_counts: Counter[str] = Counter()
    privacy_counts: Counter[str] = Counter()
    missingness: Counter[str] = Counter()
    tracks: set[str] = set()
    state: dict[str, Any] = {}
    active = False
    starts_after_removal = False
    current_hex: str | None = None
    previous_key: tuple[str, datetime] | None = None
    previous_output: dict[str, Any] | None = None
    previous_raw: dict[str, Any] | None = None
    privacy_suppressed = False
    writer = pq.ParquetWriter(temp / "tracks.parquet", _output_schema(pa), compression="zstd")
    ordinal = 0
    try:
        read_columns = list(dict.fromkeys([*REQUIRED_COLUMNS, *STATE_COLUMNS, "mlat_fields"]))
        read_columns = [name for name in read_columns if name in names]
        for batch in parquet.iter_batches(batch_size=config.batch_size, columns=read_columns):
            output_rows = []
            for row in batch.to_pylist():
                stats.input_rows += 1
                hex_value, ts = row.get("hex"), row.get("ts")
                if not isinstance(hex_value, str) or not hex_value or ts is None:
                    stats.rejected_rows += 1
                    reasons["missing_identity_or_time"] += 1
                    ordinal += 1
                    continue
                normalized_hex = hex_value.lower()
                if ts.tzinfo is None or ts.utcoffset() != timezone.utc.utcoffset(ts):
                    raise ADSBiqError(f"non-UTC timestamp at row {ordinal}")
                key = (hex_value, ts)
                if previous_key is not None and key < previous_key:
                    raise ADSBiqError(f"input is not sorted by (hex, ts) at row {ordinal}")
                duplicate = previous_key == key
                duplicate_identical = duplicate and row == previous_raw
                conflicting_duplicate = duplicate and not duplicate_identical
                if duplicate:
                    stats.duplicate_timestamp_rows += 1
                if conflicting_duplicate:
                    stats.conflicting_timestamp_rows += 1
                if hex_value != current_hex:
                    current_hex, state, active, previous_output = hex_value, {}, False, None
                    starts_after_removal = False
                    privacy_suppressed = False
                if row.get("is_snapshot"):
                    state = {name: row.get(name) for name in STATE_COLUMNS if name in names}
                    active = True
                elif not active:
                    stats.rejected_rows += 1
                    reasons["diff_without_snapshot"] += 1
                    previous_key, previous_raw = key, row
                    ordinal += 1
                    continue
                else:
                    for name in STATE_COLUMNS:
                        if name in names and row.get(name) is not None:
                            state[name] = row[name]
                if row.get("is_removed"):
                    stats.removed_rows += 1
                    active = False
                    state = {}
                    previous_output = None
                    starts_after_removal = True
                    privacy_suppressed = False
                    previous_key, previous_raw = key, row
                    ordinal += 1
                    continue
                db_flags = int(state.get("dbFlags") or 0)
                privacy_reason = None
                if db_flags & _DBFLAG_MILITARY:
                    privacy_reason = "military"
                elif config.exclude_pia_ladd and db_flags & _DBFLAG_PIA:
                    privacy_reason = "pia"
                elif config.exclude_pia_ladd and db_flags & _DBFLAG_LADD:
                    privacy_reason = "ladd"
                if privacy_reason is not None:
                    stats.privacy_excluded_rows += 1
                    privacy_counts[privacy_reason] += 1
                    privacy_suppressed = True
                    previous_key, previous_raw = key, row
                    ordinal += 1
                    continue
                transport_annotations = []
                if duplicate_identical:
                    transport_annotations.append("duplicate_timestamp_last_ordinal_wins")
                if privacy_suppressed:
                    transport_annotations.append("privacy_gap")
                    previous_output = None
                    privacy_suppressed = False
                lat, lon = state.get("lat"), state.get("lon")
                if (lat is None) != (lon is None) or (
                    lat is not None and not (-90 <= lat <= 90 and -180 <= lon <= 180)
                ):
                    stats.rejected_rows += 1
                    reasons["invalid_coordinates"] += 1
                    previous_key = key
                    ordinal += 1
                    continue
                flags = []
                if conflicting_duplicate:
                    flags.append("conflicting_timestamp_values")
                for field in ("gs", "tas", "ias"):
                    value = state.get(field)
                    if value is not None and (value < 0 or value > config.max_ground_speed_knots):
                        flags.append(f"abnormal_{field}")
                for field in ("baro_rate", "geom_rate"):
                    value = state.get(field)
                    if value is not None and abs(value) > config.max_vertical_rate_fpm:
                        flags.append(f"abnormal_{field}")
                for field in ("alt_baro", "alt_geom"):
                    value = state.get(field)
                    if value is not None and not (
                        config.min_altitude_ft <= value <= config.max_altitude_ft
                    ):
                        flags.append(f"abnormal_{field}")
                if previous_output is not None:
                    dt = (ts - previous_output["timestamp"]).total_seconds()
                    if dt < 0:
                        raise ADSBiqError(f"time reversal at row {ordinal}")
                    if dt > config.max_gap_seconds:
                        flags.append("long_gap")
                    if dt > 0 and lat is not None and previous_output["latitude_deg"] is not None:
                        implied = (
                            _distance_nm(
                                previous_output["latitude_deg"],
                                previous_output["longitude_deg"],
                                lat,
                                lon,
                            )
                            * 3600
                            / dt
                        )
                        if implied > config.max_position_speed_knots:
                            flags.append("position_jump")
                layer = _quality_layer(state.get("src"), state.get("type"), row.get("mlat_fields"))
                raw_type = state.get("t")
                raw_typecode = None
                if raw_type not in (None, ""):
                    candidate = str(raw_type).strip().upper()
                    if _TYPECODE.fullmatch(candidate):
                        raw_typecode = candidate
                joinable = "~" not in normalized_hex and bool(_ICAO24.fullmatch(normalized_hex))
                catalog_typecode = (
                    aircraft_type_catalog.typecodes.get(normalized_hex)
                    if aircraft_type_catalog is not None and joinable
                    else None
                )
                if not joinable:
                    resolution_status = "non_icao"
                    resolved_typecode = raw_typecode
                elif raw_typecode and catalog_typecode and raw_typecode != catalog_typecode:
                    resolution_status = "conflict"
                    resolved_typecode = None
                elif raw_typecode and catalog_typecode:
                    resolution_status = "confirmed"
                    resolved_typecode = raw_typecode
                elif raw_typecode:
                    resolution_status = "raw_only"
                    resolved_typecode = raw_typecode
                elif catalog_typecode:
                    resolution_status = "catalog_only"
                    resolved_typecode = catalog_typecode
                else:
                    resolution_status = "missing"
                    resolved_typecode = None
                group = _group_id(normalized_hex, salt=salt, dataset_id=dataset_id)
                out = {
                    "aircraft_group_id": group,
                    "timestamp": ts,
                    "row_ordinal": ordinal,
                    "is_snapshot": bool(row.get("is_snapshot")),
                    "starts_after_removal": starts_after_removal,
                    "source": state.get("src"),
                    "surveillance_type": state.get("type"),
                    "aircraft_typecode": resolved_typecode,
                    "type_resolution_status": resolution_status,
                    "quality_layer": layer,
                    "latitude_deg": lat,
                    "longitude_deg": lon,
                    "baro_altitude_ft": state.get("alt_baro"),
                    "geom_altitude_ft": state.get("alt_geom"),
                    "on_ground": state.get("ground"),
                    "ground_speed_kt": state.get("gs"),
                    "true_airspeed_kt": state.get("tas"),
                    "indicated_airspeed_kt": state.get("ias"),
                    "baro_rate_fpm": state.get("baro_rate"),
                    "geom_rate_fpm": state.get("geom_rate"),
                    "track_deg": state.get("track"),
                    "track_rate_deg_s": state.get("track_rate"),
                    "nic": state.get("nic"),
                    "nac_p": state.get("nac_p"),
                    "nac_v": state.get("nac_v"),
                    "sil": state.get("sil"),
                    "sil_type": state.get("sil_type"),
                    "observation_date": state.get("date") or ts.date(),
                    "quality_flags": sorted(set(flags)),
                    "transport_annotations": sorted(set(transport_annotations)),
                }
                output_rows.append(out)
                stats.output_rows += 1
                tracks.add(group)
                source_counts[str(out["source"] or "unknown")] += 1
                layer_counts[layer] += 1
                type_counts[str(out["aircraft_typecode"] or "missing")] += 1
                resolution_counts[resolution_status] += 1
                if flags:
                    stats.anomaly_rows += 1
                for field, value in out.items():
                    if value is None:
                        missingness[field] += 1
                previous_output = out
                starts_after_removal = False
                previous_key, previous_raw = key, row
                ordinal += 1
            if output_rows:
                writer.write_table(pa.Table.from_pylist(output_rows, schema=_output_schema(pa)))
    except BaseException:
        writer.close()
        shutil.rmtree(temp, ignore_errors=True)
        raise
    else:
        writer.close()
    result = {
        "schemaVersion": SCHEMA_VERSION,
        "reconstructorVersion": RECONSTRUCTOR_VERSION,
        "source": source["id"],
        "sourceRevision": source["revision"],
        "dataType": source["descriptor"]["dataType"],
        "geomDatum": "unknown",
        "observationDate": source["include"][0]["path"]
        .removeprefix("aircraft_diffs_")
        .removesuffix(".parquet"),
        "raw": {
            "sha256": expected_sha,
            "assetId": source["include"][0].get("assetId"),
            "logicalName": source["include"][0]["path"],
        },
        "sourceCatalogDigest": hashlib.sha256(_canonical(source)).hexdigest(),
        "aircraftTypeCatalog": (aircraft_type_catalog.provenance | {"digest": catalog_digest})
        if aircraft_type_catalog is not None
        else None,
        "reconstructor": {
            "sourceDigest": _source_digest(),
            "configDigest": config_digest,
            "config": asdict(config),
        },
        "privacy": {
            "method": "HMAC-SHA256" if salt else "dataset-scoped-SHA256",
            "classification": "private-HMAC-pseudonym" if salt else "pseudonymous-not-private",
            "saltId": config.salt_id,
            "keyFingerprint": key_fingerprint,
            "publicationMode": config.publication_mode,
            "piaLaddPolicy": "excluded" if config.exclude_pia_ladd else "included",
        },
        "rows": asdict(stats),
        "trackCount": len(tracks),
        "rejectionCounts": dict(sorted(reasons.items())),
        "sourceCounts": dict(sorted(source_counts.items())),
        "qualityLayerCounts": dict(sorted(layer_counts.items())),
        "aircraftTypeCounts": dict(sorted(type_counts.items())),
        "typeResolutionCounts": dict(sorted(resolution_counts.items())),
        "privacyExclusionCounts": dict(sorted(privacy_counts.items())),
        "missingness": {
            name: {
                "nullCount": missingness[name],
                "fraction": missingness[name] / stats.output_rows if stats.output_rows else None,
            }
            for name in _output_schema(pa).names
        },
        "output": {
            "path": "tracks.parquet",
            "bytes": (temp / "tracks.parquet").stat().st_size,
            "sha256": _file_sha256(temp / "tracks.parquet"),
        },
        "sameTimestampPolicy": (
            "stable input row ordinal; exact duplicate raw pairs are transport audit; "
            "conflicting values remain a scientific anomaly; later ordinal is authoritative"
        ),
    }
    manifest = dict(result)
    result["metadataManifestDigest"] = canonical_digest(manifest)
    result["contentKey"] = canonical_digest({"metadataManifestDigest": result["metadataManifestDigest"], "tracksSha256": result["output"]["sha256"]})
    content_key = result["contentKey"]
    target = normalized / content_key
    (temp / "metadata.json").write_bytes(_canonical(result) + b"\n")
    try:
        os.replace(temp, target)
    except OSError:
        if not target.exists():
            raise
        shutil.rmtree(temp, ignore_errors=True)
        existing, _ = load_normalized_adsbiq(target)
        _validate_expected_provenance(existing, expected_provenance)
        if existing != result:
            raise ADSBiqError("normalized target collision has different metadata")
        return existing
    return result


NORMALIZED_INPUT_SET_SCHEMA_VERSION = "adsbiq-normalized-input-set-v1"


def normalized_input_inventory(artifacts: Sequence[Path], *, expected_key_fingerprint: str | None = None, expected_salt_id: str | None = None, normalization_receipt: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate and canonically identify a publication-safe normalized input set."""
    if not artifacts:
        raise ADSBiqError("normalized input set must be non-empty")
    entries = []
    compatibility = None
    seen = set()
    for supplied in artifacts:
        artifact = supplied.expanduser().resolve(strict=True)
        metadata, _ = load_normalized_adsbiq(artifact)
        content_key = metadata["contentKey"]
        if content_key in seen:
            raise ADSBiqError("duplicate normalized artifact content key")
        seen.add(content_key)
        privacy = metadata.get("privacy") or {}
        current = {
            "schemaVersion": metadata.get("schemaVersion"),
            "reconstructorConfigDigest": metadata.get("reconstructor", {}).get("configDigest"),
            "aircraftTypeCatalogDigest": (metadata.get("aircraftTypeCatalog") or {}).get("digest"),
            "privacyMethod": privacy.get("method"),
            "publicationMode": privacy.get("publicationMode"),
            "keyFingerprint": privacy.get("keyFingerprint"),
            "saltId": privacy.get("saltId"),
        }
        if (
            current["privacyMethod"] != "HMAC-SHA256"
            or current["publicationMode"] is not True
            or not current["keyFingerprint"]
            or not current["saltId"]
        ):
            raise ADSBiqError("joint input requires publication-mode HMAC-SHA256 artifacts")
        if compatibility is None:
            compatibility = current
        elif current != compatibility:
            raise ADSBiqError(
                "normalized artifacts have incompatible schema/config/catalog/privacy"
            )
        metadata_path = artifact / "metadata.json"
        entry = {
            "contentKey": content_key,
            "source": metadata["source"],
            "sourceRevision": metadata["sourceRevision"],
            "observationDate": metadata["observationDate"],
            "rawSha256": metadata["raw"]["sha256"],
            "tracksSha256": metadata["output"]["sha256"],
            "metadataSha256": _file_sha256(metadata_path),
            "sourceCatalogDigest": metadata["sourceCatalogDigest"],
            "reconstructorSourceDigest": metadata["reconstructor"]["sourceDigest"],
            "reconstructorConfigDigest": metadata["reconstructor"]["configDigest"],
            "aircraftTypeCatalogDigest": current["aircraftTypeCatalogDigest"],
            "privacyDigest": hashlib.sha256(_canonical(privacy)).hexdigest(),
        }
        entry["artifactDigest"] = hashlib.sha256(_canonical(entry)).hexdigest()
        entries.append(entry)
    entries.sort(key=lambda item: item["contentKey"])
    dates = {entry["observationDate"] for entry in entries}
    if len(dates) > 1:
        receipt_ok = isinstance(normalization_receipt, dict) and normalization_receipt.get("inventoryContentKeys") == [entry["contentKey"] for entry in entries] and normalization_receipt.get("keyFingerprint") == compatibility["keyFingerprint"] and normalization_receipt.get("saltId") == compatibility["saltId"]
        explicit_ok = expected_key_fingerprint == compatibility["keyFingerprint"] and expected_salt_id == compatibility["saltId"]
        if not (receipt_ok or explicit_ok):
            raise ADSBiqError("cross-date publication requires expected key fingerprint/salt id or verified normalization receipt")
    body = {
        "schemaVersion": NORMALIZED_INPUT_SET_SCHEMA_VERSION,
        "compatibility": compatibility,
        "artifacts": entries,
    }
    body["inventoryDigest"] = hashlib.sha256(_canonical(body)).hexdigest()
    return body


def load_normalized_adsbiq(artifact: Path) -> tuple[dict[str, Any], Any]:
    """Load and validate a normalized artifact without access to its raw source."""
    try:
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise ADSBiqError("pyarrow is required for normalized ADSBiq data") from exc
    artifact = artifact.resolve(strict=True)
    metadata_path = artifact / "metadata.json"
    data_path = artifact / "tracks.parquet"
    if not metadata_path.is_file() or not data_path.is_file():
        raise ADSBiqError("normalized artifact is incomplete")
    metadata = json.loads(metadata_path.read_text())
    try:
        import jsonschema
    except ImportError as exc:
        raise ADSBiqError("jsonschema is required for normalized ADSBiq data") from exc
    schema = json.loads((Path(__file__).with_name("schema") / "adsbiq-normalized-v2.schema.json").read_text())
    jsonschema.Draft202012Validator(schema).validate(metadata)
    manifest = {key: value for key, value in metadata.items() if key not in {"contentKey", "metadataManifestDigest"}}
    manifest_digest = canonical_digest(manifest)
    expected_key = canonical_digest({"metadataManifestDigest": manifest_digest, "tracksSha256": metadata.get("output", {}).get("sha256")})
    if metadata.get("metadataManifestDigest") != manifest_digest or metadata.get("contentKey") != expected_key or expected_key != artifact.name:
        raise ADSBiqError("normalized metadata/content key does not match artifact directory")
    if metadata.get("schemaVersion") != SCHEMA_VERSION:
        raise ADSBiqError("unsupported normalized ADSBiq schema")
    if metadata.get("output", {}).get("path") != "tracks.parquet":
        raise ADSBiqError("unsafe normalized output path")
    output = metadata.get("output", {})
    if output.get("bytes") != data_path.stat().st_size:
        raise ADSBiqError("normalized byte count does not match metadata")
    if output.get("sha256") != _file_sha256(data_path):
        raise ADSBiqError("normalized tracks SHA-256 does not match metadata")
    config = metadata.get("reconstructor", {}).get("config")
    config_digest = metadata.get("reconstructor", {}).get("configDigest")
    if (
        not isinstance(config, dict)
        or config_digest != hashlib.sha256(_canonical(config)).hexdigest()
    ):
        raise ADSBiqError("normalized config provenance is invalid")
    privacy = metadata.get("privacy", {})
    cfg = ReconstructionConfig(**config)
    expected_method = "HMAC-SHA256" if cfg.salt_id else "dataset-scoped-SHA256"
    if privacy.get("method") != expected_method or privacy.get("publicationMode") != cfg.publication_mode or privacy.get("saltId") != cfg.salt_id or privacy.get("piaLaddPolicy") != ("excluded" if cfg.exclude_pia_ladd else "included"):
        raise ADSBiqError("normalized privacy/config relationship is invalid")
    if metadata.get("geomDatum") not in {"unknown", "WGS84"}:
        raise ADSBiqError("normalized geometric datum is invalid")
    parquet = pq.ParquetFile(data_path)
    if parquet.schema_arrow.metadata.get(b"schema_version") != SCHEMA_VERSION.encode():
        raise ADSBiqError("Parquet schema version does not match metadata")
    if parquet.metadata.num_rows != metadata.get("rows", {}).get("output_rows"):
        raise ADSBiqError("normalized row count does not match metadata")
    return metadata, parquet
