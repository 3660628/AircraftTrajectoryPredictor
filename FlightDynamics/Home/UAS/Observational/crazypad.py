"""Strict, evidence-limited CrazyPAD uSD log normalization."""

from __future__ import annotations

import binascii
import hashlib
import json
import math
import os
import re
import shutil
import struct
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterator

from Home.Data.acquisition import AcquisitionError, atomic_write
from Home.Data.observations import DEFAULT_LAKE_CAP_BYTES, directory_size

MAGIC = 0xBC
PRODUCTION_VERSION = 2
DECODER_VERSION = "crazypad-strict-v1"
METADATA_SCHEMA_VERSION = "crazypad-normalized-v1"
RECEIPT_SCHEMA_VERSION = "crazypad-decode-receipt-v1"
ALLOWED_TYPES = frozenset("BbHhIife")
MAX_EVENT_TYPES = 64
MAX_VARIABLES = 128
MAX_NAME_BYTES = 255
G0 = 9.80665

# Frozen by field set, never by event id. Six accepted layouts include legacy files with
# omitted marker events and old motor logs with no yaw channel.
_CONTROLLER = frozenset(
    {
        "stateEstimate.x(f)",
        "stateEstimate.y(f)",
        "stateEstimate.z(f)",
        "controller.cmd_thrust(f)",
        "controller.cmd_roll(f)",
        "controller.cmd_pitch(f)",
        "controller.cmd_yaw(f)",
        "controller.r_roll(f)",
        "controller.r_pitch(f)",
        "controller.r_yaw(f)",
        "controller.accelz(f)",
        "controller.actuatorThrust(f)",
        "controller.roll(f)",
        "controller.pitch(f)",
        "controller.yaw(f)",
        "controller.rollRate(f)",
        "controller.pitchRate(f)",
        "controller.yawRate(f)",
        "controller.ctr_yaw(h)",
    }
)
_MOTOR = frozenset(
    {
        "motor.m1(I)",
        "motor.m2(I)",
        "motor.m3(I)",
        "motor.m4(I)",
        "pwm.m1_pwm(I)",
        "pwm.m2_pwm(I)",
        "pwm.m3_pwm(I)",
        "pwm.m4_pwm(I)",
        "pm.vbatMV(H)",
        "stateEstimate.x(f)",
        "stateEstimate.y(f)",
        "stateEstimate.z(f)",
        "stateEstimate.vx(f)",
        "stateEstimate.vy(f)",
        "stateEstimate.vz(f)",
        "stateEstimate.ax(f)",
        "stateEstimate.ay(f)",
        "stateEstimate.az(f)",
        "stateEstimate.roll(f)",
        "stateEstimate.yaw(f)",
    }
)
_MARKER = frozenset({"mode(B)"})
SCHEMA_ALLOWLIST = frozenset(
    {
        frozenset({("fixedFrequency", _CONTROLLER)}),
        frozenset({("fixedFrequency", _CONTROLLER), ("activeMarkerModeChanged", _MARKER)}),
        frozenset({("fixedFrequency", _MOTOR)}),
        frozenset({("fixedFrequency", _MOTOR), ("activeMarkerModeChanged", _MARKER)}),
        frozenset({("fixedFrequency", _MOTOR - {"stateEstimate.yaw(f)"})}),
        frozenset(
            {
                ("fixedFrequency", _MOTOR - {"stateEstimate.yaw(f)"}),
                ("activeMarkerModeChanged", _MARKER),
            }
        ),
    }
)

# Only semantics supported by upstream names/configuration evidence are converted.
FIELD_DICTIONARY = {
    **{
        f"stateEstimate.{axis}": (f"position_{axis}_m", "m", "ENU room estimator", 1.0)
        for axis in "xyz"
    },
    **{
        f"stateEstimate.v{axis}": (f"velocity_{axis}_m_s", "m/s", "ENU estimator", 1.0)
        for axis in "xyz"
    },
    **{
        f"stateEstimate.a{axis}": (
            f"acceleration_{axis}_m_s2",
            "m/s^2",
            "ENU estimator; stateEstimate az has gravity removed",
            G0,
        )
        for axis in "xyz"
    },
    "stateEstimate.roll": ("roll_rad", "rad", "estimator attitude", math.pi / 180.0),
    "stateEstimate.yaw": ("yaw_rad", "rad", "estimator attitude", math.pi / 180.0),
    "pm.vbatMV": ("battery_voltage_v", "V", "battery millivolt telemetry", 0.001),
    **{
        f"motor.m{i}": (f"motor_m{i}_raw", "dimensionless_uint", "raw motor command", 1.0)
        for i in range(1, 5)
    },
    **{
        f"pwm.m{i}_pwm": (f"pwm_m{i}_raw", "dimensionless_uint", "raw PWM command", 1.0)
        for i in range(1, 5)
    },
}


class CrazyPADDecodeError(AcquisitionError):
    """A fail-closed CrazyPAD format or evidence-contract violation."""


@dataclass(frozen=True, slots=True)
class Variable:
    source_name: str
    type_code: str


@dataclass(frozen=True, slots=True)
class EventSchema:
    event_id: int
    name: str
    variables: tuple[Variable, ...]
    payload: struct.Struct


@dataclass(frozen=True, slots=True)
class DecodedEvent:
    event_name: str
    timestamp_us: int
    relative_time_s: float
    values: tuple[object, ...]


class _BodyReader:
    def __init__(self, stream: BinaryIO, body_size: int):
        self.stream, self.remaining, self.crc = stream, body_size, 0

    def read(self, count: int) -> bytes:
        if count < 0 or count > self.remaining:
            raise CrazyPADDecodeError("truncated payload")
        value = self.stream.read(count)
        if len(value) != count:
            raise CrazyPADDecodeError("truncated input")
        self.remaining -= count
        self.crc = binascii.crc32(value, self.crc)
        return value

    def nul_utf8(self) -> str:
        data = bytearray()
        while True:
            if len(data) >= MAX_NAME_BYTES:
                raise CrazyPADDecodeError("unterminated or oversized name")
            byte = self.read(1)
            if byte == b"\0":
                break
            data.extend(byte)
        if not data:
            raise CrazyPADDecodeError("empty name")
        try:
            value = data.decode("utf-8", "strict")
        except UnicodeDecodeError as exc:
            raise CrazyPADDecodeError("invalid UTF-8 name") from exc
        if "\x00" in value:
            raise CrazyPADDecodeError("NUL in name")
        return value


class CrazyPADStream:
    def __init__(self, path: Path, *, production: bool = True):
        self.path, self.production = Path(path), production
        self.version = 0
        self.schemas: tuple[EventSchema, ...] = ()
        self.raw_crc32 = 0
        self.raw_sha256 = ""
        self.quality: dict[str, object] = {}

    def events(self) -> Iterator[DecodedEvent]:
        size = self.path.stat().st_size
        if size < 9:
            raise CrazyPADDecodeError("truncated CrazyPAD file")
        digest = hashlib.sha256()
        with self.path.open("rb") as source:
            while chunk := source.read(1024 * 1024):
                digest.update(chunk)
        self.raw_sha256 = digest.hexdigest()
        with self.path.open("rb") as source:
            body = _BodyReader(source, size - 4)
            if body.read(1)[0] != MAGIC:
                raise CrazyPADDecodeError("invalid CrazyPAD magic")
            self.version, event_count = struct.unpack("<HH", body.read(4))
            if self.version not in {1, 2} or (
                self.production and self.version != PRODUCTION_VERSION
            ):
                raise CrazyPADDecodeError("unsupported CrazyPAD version")
            if not 1 <= event_count <= MAX_EVENT_TYPES:
                raise CrazyPADDecodeError("event type count out of bounds")
            schemas, ids, names = [], set(), set()
            for _ in range(event_count):
                event_id = struct.unpack("<H", body.read(2))[0]
                name = body.nul_utf8()
                variable_count = struct.unpack("<H", body.read(2))[0]
                if event_id in ids or name in names or not 1 <= variable_count <= MAX_VARIABLES:
                    raise CrazyPADDecodeError("duplicate event id/name or invalid variable count")
                ids.add(event_id)
                names.add(name)
                variables, variable_names, format_codes = [], set(), []
                for _ in range(variable_count):
                    declaration = body.nul_utf8()
                    match = re.fullmatch(r"([^()]+)\(([BbHhIife])\)", declaration)
                    if not match or match.group(2) not in ALLOWED_TYPES:
                        raise CrazyPADDecodeError("invalid variable declaration/type")
                    variable_name, type_code = match.groups()
                    if variable_name in variable_names:
                        raise CrazyPADDecodeError("duplicate variable name")
                    variable_names.add(variable_name)
                    variables.append(Variable(variable_name, type_code))
                    format_codes.append(type_code)
                schemas.append(
                    EventSchema(
                        event_id, name, tuple(variables), struct.Struct("<" + "".join(format_codes))
                    )
                )
            self.schemas = tuple(schemas)
            actual_schema = frozenset(
                (s.name, frozenset(f"{v.source_name}({v.type_code})" for v in s.variables))
                for s in schemas
            )
            if actual_schema not in SCHEMA_ALLOWLIST:
                raise CrazyPADDecodeError("unapproved CrazyPAD field set")
            by_id = {schema.event_id: schema for schema in schemas}
            first, previous = {}, {}
            intervals, duplicate_counts, gap_counts, counts = (
                defaultdict(list),
                Counter(),
                Counter(),
                Counter(),
            )
            while body.remaining:
                timestamp_size = 4 if self.version == 1 else 8
                prefix_size = 2 + timestamp_size
                if body.remaining < prefix_size:
                    raise CrazyPADDecodeError("trailing or truncated event prefix")
                event_id = struct.unpack("<H", body.read(2))[0]
                schema = by_id.get(event_id)
                if schema is None:
                    raise CrazyPADDecodeError("unknown event id")
                timestamp_us = struct.unpack(
                    "<I" if self.version == 1 else "<Q", body.read(timestamp_size)
                )[0]
                if body.remaining < schema.payload.size:
                    raise CrazyPADDecodeError("truncated event payload")
                values = schema.payload.unpack(body.read(schema.payload.size))
                if any(isinstance(value, float) and not math.isfinite(value) for value in values):
                    raise CrazyPADDecodeError("NaN/Inf payload rejected")
                if schema.name in previous:
                    delta = timestamp_us - previous[schema.name]
                    if delta < 0:
                        raise CrazyPADDecodeError("non-monotonic per-event timestamp")
                    if delta == 0:
                        duplicate_counts[schema.name] += 1
                    else:
                        intervals[schema.name].append(delta)
                    if delta > 20_000:
                        gap_counts[schema.name] += 1
                else:
                    first[schema.name] = timestamp_us
                previous[schema.name] = timestamp_us
                counts[schema.name] += 1
                yield DecodedEvent(
                    schema.name,
                    timestamp_us,
                    (timestamp_us - first[schema.name]) / 1_000_000.0,
                    values,
                )
            expected = source.read(4)
            if len(expected) != 4 or source.read(1):
                raise CrazyPADDecodeError("missing CRC or trailing bytes")
            expected_crc = struct.unpack("<I", expected)[0]
            self.raw_crc32 = body.crc & 0xFFFFFFFF
            if self.raw_crc32 != expected_crc:
                raise CrazyPADDecodeError("CRC32 mismatch")
            self.quality = _quality(
                intervals, duplicate_counts, gap_counts, counts, first, previous
            )


def _quality(intervals, duplicates, gaps, counts, first, previous):
    result = {}
    for name in sorted(counts):
        values = sorted(intervals[name])

        def percentile(q):
            if not values:
                return None
            return values[min(len(values) - 1, round((len(values) - 1) * q))]

        duration = (previous[name] - first[name]) / 1_000_000.0
        result[name] = {
            "count": counts[name],
            "duration_s": duration,
            "interval_us": {
                "min": values[0] if values else None,
                "median": percentile(0.5),
                "p95": percentile(0.95),
                "max": values[-1] if values else None,
            },
            "expected_rate_hz": 100 if name == "fixedFrequency" else None,
            "actual_rate_hz": (counts[name] - 1) / duration if duration > 0 else None,
            "duplicate_timestamps": duplicates[name],
            "dropout_gaps_over_20ms": gaps[name],
        }
    return result


def field_contract(source_name: str) -> tuple[str, str, str, float]:
    if source_name in FIELD_DICTIONARY:
        return FIELD_DICTIONARY[source_name]
    return (
        "raw_" + re.sub(r"[^A-Za-z0-9]+", "_", source_name).strip("_").lower(),
        "unknown",
        "raw source channel; excluded from physics metrics",
        1.0,
    )


def condition_manifest(source) -> dict[str, object]:
    directories = sorted(
        {
            Path(item["path"]).parts[2]
            for item in source["include"]
            if len(Path(item["path"]).parts) >= 4 and "_log" in item["path"]
        }
    )
    rows = []
    for logical in directories:
        lower = logical.lower()
        kind = (
            "normal"
            if lower == "normal_flight"
            else "suspended_weight"
            if "weight_on_string" in lower
            else "added_weight"
            if "add_weight" in lower
            else "tape"
            if "tape" in lower
            else "cut"
        )
        motors = sorted({int(x) for x in re.findall(r"(?:^|_)m([1-4])(?:_|$)", lower)})
        numbers = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*(?:mm|мм)", lower)]
        weight = next((int(x) for x in re.findall(r"(?:^|_)w(\d+)(?:_|$)", lower)), None)
        rows.append(
            {
                "condition_id": hashlib.sha256(logical.encode()).hexdigest(),
                "kind": kind,
                "motor_or_propeller": motors,
                "severity_mm": numbers,
                "weight_label": weight,
                "source_label_sha256": hashlib.sha256(logical.encode()).hexdigest(),
            }
        )
    if len(rows) != 60:
        raise CrazyPADDecodeError(f"condition allowlist drift: expected 60, got {len(rows)}")
    return {"schema_version": "crazypad-conditions-v1", "frozen": True, "conditions": rows}


def run_identity(relative_path: str, item: dict[str, object]) -> dict[str, object]:
    path = Path(relative_path)
    match = re.fullmatch(r"(E[89])_log\d+", path.name)
    if not match:
        raise CrazyPADDecodeError("invalid CrazyPAD run filename")
    vehicle = {"E8": "crazyflie_radio_e8", "E9": "crazyflie_radio_e9"}[match.group(1)]
    return {
        "source_path_sha256": hashlib.sha256(relative_path.encode()).hexdigest(),
        "raw_blob": item["gitBlob"],
        "raw_digest": item["sha256"],
        "vehicle_id": vehicle,
        "battery_id": "unknown",
        "session_id": "unknown",
        "experiment_day": "unknown",
        "run_id": hashlib.sha256((relative_path + ":" + str(item["gitBlob"])).encode()).hexdigest(),
        "stream": path.parts[1],
        "paired_run_id": None,
    }


def decode_receipt(
    path: Path, relative_path: str, item: dict[str, object], *, production=True
) -> dict[str, object]:
    decoder = CrazyPADStream(path, production=production)
    counts = Counter()
    minima, maxima, constants, saturation = {}, {}, {}, Counter()
    schemas = None
    for event in decoder.events():
        schema = next(s for s in decoder.schemas if s.name == event.event_name)
        schemas = decoder.schemas
        counts[event.event_name] += 1
        for variable, value in zip(schema.variables, event.values):
            key = f"{event.event_name}.{variable.source_name}"
            minima[key] = value if key not in minima else min(minima[key], value)
            maxima[key] = value if key not in maxima else max(maxima[key], value)
            if key in constants and constants[key] != value:
                constants[key] = None
            elif key not in constants:
                constants[key] = value
            if variable.type_code in "BbHhIi":
                low, high = {
                    "B": (0, 255),
                    "b": (-128, 127),
                    "H": (0, 65535),
                    "h": (-32768, 32767),
                    "I": (0, 4294967295),
                    "i": (-2147483648, 2147483647),
                }[variable.type_code]
                if value in (low, high):
                    saturation[key] += 1
    return {
        "schema_version": RECEIPT_SCHEMA_VERSION,
        "decoder_version": DECODER_VERSION,
        "source": run_identity(relative_path, item),
        "format_version": decoder.version,
        "raw_crc32": f"{decoder.raw_crc32:08x}",
        "raw_sha256": decoder.raw_sha256,
        "events": dict(sorted(counts.items())),
        "schemas": [
            {"name": s.name, "fields": [f"{v.source_name}({v.type_code})" for v in s.variables]}
            for s in (schemas or ())
        ],
        "clock": {
            "raw_unit": "us",
            "relative_unit": "s",
            "kind": "device monotonic boot clock",
            "utc": False,
        },
        "qc": decoder.quality,
        "ranges": {
            k: {
                "min": minima[k],
                "max": maxima[k],
                "constant": constants[k] is not None,
                "saturation_count": saturation[k],
            }
            for k in sorted(minima)
        },
    }



def _validate_cached_crazypad(target: Path, expected: dict[str, object]) -> dict[str, object]:
    try:
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise CrazyPADDecodeError("pyarrow is required for CrazyPAD cache validation") from exc
    metadata_path, samples_path = target / "metadata.json", target / "samples.parquet"
    if not metadata_path.is_file() or not samples_path.is_file() or target.name != expected["normalized_artifact"]["content_key"]:
        raise CrazyPADDecodeError("cached CrazyPAD artifact is incomplete or misaddressed")
    actual = json.loads(metadata_path.read_text())
    if actual != expected:
        raise CrazyPADDecodeError("cached CrazyPAD metadata does not match current staged normalization")
    artifact = actual.get("normalized_artifact") or {}
    digest = hashlib.sha256(samples_path.read_bytes()).hexdigest()
    parquet = pq.ParquetFile(samples_path)
    schema_metadata = parquet.schema_arrow.metadata or {}
    if (artifact.get("content_key") != target.name or artifact.get("content_sha256") != digest or
        artifact.get("size") != samples_path.stat().st_size or artifact.get("record_count") != parquet.metadata.num_rows or
        artifact.get("schema") != METADATA_SCHEMA_VERSION or schema_metadata.get(b"schema_version") != METADATA_SCHEMA_VERSION.encode() or
        schema_metadata.get(b"decoder_version") != DECODER_VERSION.encode()):
        raise CrazyPADDecodeError("cached CrazyPAD samples identity/schema/rows mismatch")
    return actual

def normalize_crazypad(
    source,
    raw_root: Path,
    output: Path | None = None,
    *,
    persist_root: Path | None = None,
    lake_root: Path | None = None,
    cap: int = DEFAULT_LAKE_CAP_BYTES,
) -> dict[str, object]:
    logs = [item for item in source["include"] if "_log" in item["path"]]
    worst_case = sum(int(item["size"]) for item in logs) * 4
    conditions = condition_manifest(source)
    receipts = []
    persistent = output is None
    if persistent:
        if persist_root is None or lake_root is None:
            for item in logs:
                receipts.append(decode_receipt(raw_root / item["path"], item["path"], item))
            return _write_receipts(
                source, receipts, conditions, None, worst_case, persist_root, cap
            )
        output_parent = Path(persist_root)
    else:
        output_parent = Path(output).expanduser().parent
    lake_size_before = (
        directory_size(lake_root) if lake_root is not None and lake_root.exists() else 0
    )
    if persistent and lake_size_before + worst_case > cap:
        raise CrazyPADDecodeError(
            f"CrazyPAD worst-case write would exceed configured {cap}-byte lake cap; "
            "set --lake-cap-bytes or AIRCRAFT_TRAJECTORY_OBSERVATION_LAKE_CAP_BYTES higher"
        )
    output_parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    free_bytes = shutil.disk_usage(output_parent).free
    if free_bytes < worst_case:
        raise CrazyPADDecodeError(
            f"insufficient disk space for CrazyPAD worst-case write: {free_bytes} < {worst_case}"
        )
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise CrazyPADDecodeError("pyarrow is required for CrazyPAD Parquet output") from exc
    stage = Path(tempfile.mkdtemp(prefix=".crazypad.", dir=output_parent))
    os.chmod(stage, 0o700)
    try:
        parquet_path = stage / "samples.parquet"
        schema = pa.schema(
            [
                ("run_id", pa.string()),
                ("stream", pa.string()),
                ("event", pa.string()),
                ("timestamp_us", pa.uint64()),
                ("relative_time_s", pa.float64()),
                ("field", pa.string()),
                ("value", pa.float64()),
                ("unit", pa.string()),
                ("frame", pa.string()),
                ("physics_eligible", pa.bool_()),
            ],
            metadata={
                b"schema_version": METADATA_SCHEMA_VERSION.encode(),
                b"decoder_version": DECODER_VERSION.encode(),
                b"clock": b"device-monotonic-us;relative-seconds;not-utc",
                b"firmware": b"unknown",
            },
        )
        writer = pq.ParquetWriter(parquet_path, schema, compression="zstd", version="2.6")
        record_count = 0
        try:
            for item in logs:
                path = raw_root / item["path"]
                decoder = CrazyPADStream(path)
                identity = run_identity(item["path"], item)
                batch = {name: [] for name in schema.names}
                for event in decoder.events():
                    event_schema = next(s for s in decoder.schemas if s.name == event.event_name)
                    for variable, raw_value in zip(event_schema.variables, event.values):
                        field, unit, frame, scale = field_contract(variable.source_name)
                        values = (
                            identity["run_id"],
                            identity["stream"],
                            event.event_name,
                            event.timestamp_us,
                            event.relative_time_s,
                            field,
                            float(raw_value) * scale,
                            unit,
                            frame,
                            unit != "unknown",
                        )
                        for name, value in zip(schema.names, values):
                            batch[name].append(value)
                        record_count += 1
                    if len(batch["value"]) >= 65536:
                        writer.write_table(pa.table(batch, schema=schema), row_group_size=65536)
                        batch = {name: [] for name in schema.names}
                if batch["value"]:
                    writer.write_table(pa.table(batch, schema=schema), row_group_size=65536)
                receipts.append(decode_receipt(path, item["path"], item))
        finally:
            writer.close()
        digest = hashlib.sha256()
        with parquet_path.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
        content_key = digest.hexdigest()
        artifact = {
            "storage": "persistent-lake" if persistent else "explicit-output",
            "content_key": content_key,
            "content_sha256": content_key,
            "size": parquet_path.stat().st_size,
            "record_count": record_count,
            "schema": METADATA_SCHEMA_VERSION,
        }
        metadata = _write_receipts(
            source, receipts, conditions, artifact, worst_case, persist_root, cap, write=False
        )
        atomic_write(
            stage / "metadata.json",
            (json.dumps(metadata, sort_keys=True, separators=(",", ":")) + "\n").encode(),
        )
        actual_size = directory_size(stage)
        if persistent and lake_size_before + actual_size > cap:
            raise CrazyPADDecodeError(
                f"CrazyPAD actual write would exceed configured {cap}-byte lake cap"
            )
        if persistent:
            target = output_parent / content_key
        else:
            target = Path(output).expanduser()
        if target.exists():
            if persistent:
                _validate_cached_crazypad(target, metadata)
                shutil.rmtree(stage)
                return metadata | {"decode_output": os.fspath(target), "output_size": directory_size(target), "lake_size": directory_size(lake_root)}
            raise CrazyPADDecodeError("decode output already exists")
        try:
            os.replace(stage, target)
        except (FileExistsError, OSError):
            if not persistent or not target.exists():
                raise
            winner = _validate_cached_crazypad(target, metadata)
            shutil.rmtree(stage, ignore_errors=True)
            final_size = directory_size(lake_root)
            if final_size > cap:
                raise CrazyPADDecodeError("post-write lake cap check failed")
            return winner | {
                "decode_output": os.fspath(target),
                "output_size": directory_size(target),
                "lake_size": final_size,
            }
        final_size = directory_size(lake_root) if lake_root is not None else directory_size(target)
        if persistent and final_size > cap:
            raise CrazyPADDecodeError("post-write lake cap check failed")
        return metadata | {
            "decode_output": os.fspath(target),
            "output_size": directory_size(target),
            "lake_size": final_size,
        }
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def _write_receipts(
    source, receipts, conditions, artifact, worst_case, persist_root, cap, *, write=True
):
    value = {
        "schema_version": "crazypad-normalization-report-v1",
        "source_id": source["id"],
        "revision": source["revision"],
        "decoder_version": DECODER_VERSION,
        "estimate_worst_case_bytes": worst_case,
        "file_count": len(receipts),
        "conditions": conditions,
        "receipts": receipts,
        "normalized_artifact": artifact,
        "firmware": "unknown",
        "config_hashes": sorted(
            item["sha256"] for item in source["include"] if "config_" in item["path"]
        ),
        "split": {
            "identification_vehicle": "crazyflie_radio_e8",
            "development": [],
            "release_vehicle": "crazyflie_radio_e9",
            "highest_claim": "conditional-on-E9",
            "full_validation": "insufficient: battery/session/day independence unknown",
        },
    }
    if write and persist_root is not None:
        content = (
            json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n"
        ).encode()
        current = directory_size(persist_root) if persist_root.exists() else 0
        if current + len(content) <= cap:
            atomic_write(persist_root / "crazypad-decode-receipts.json", content)
        else:
            value["receipt_persistence"] = "not-persisted-insufficient-budget"
    return value
