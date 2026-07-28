"""Unified exporter registry and built-in trajectory exporters."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import tempfile
from dataclasses import asdict, is_dataclass
from itertools import chain
from pathlib import Path
from typing import Any, Callable, Protocol

from Home.OutputFiles.KmlOutput import KmlOutput
from Home.OutputFiles.XlsxOutputFile import XlsxOutput
from Home.Persistence.full_state import build_full_state_index

from .models import ExportArtifact, ExportContext
from .serialization import result_to_dict, sample_to_dict


class Exporter(Protocol):
    name: str
    media_type: str
    suffix: str

    def export(self, context: ExportContext, destination: Path) -> None: ...


class ExporterUnavailableError(RuntimeError):
    pass


class ExporterRegistry:
    def __init__(self) -> None:
        self._factories: dict[str, Callable[[], Exporter]] = {}

    def register(
        self, name: str, factory: Callable[[], Exporter], *, replace: bool = False
    ) -> None:
        key = name.lower()
        if key in self._factories and not replace:
            raise ValueError(f"exporter already registered: {name}")
        self._factories[key] = factory

    def create(self, name: str) -> Exporter:
        try:
            return self._factories[name.lower()]()
        except KeyError as exception:
            raise KeyError(
                f"unknown exporter {name!r}; available: {', '.join(self.names())}"
            ) from exception

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._factories))

    def export(self, names: tuple[str, ...], context: ExportContext) -> tuple[ExportArtifact, ...]:
        artifacts = []
        for name in names:
            _check_cancelled(context)
            exporter = self.create(name)
            destination = context.run_directory / f"trajectory{exporter.suffix}"
            exporter.export(context, destination)
            _check_cancelled(context)
            digest = hashlib.sha256()
            size_bytes = 0
            with destination.open("rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    size_bytes += len(chunk)
                    digest.update(chunk)
            artifacts.append(
                ExportArtifact(
                    exporter.name, exporter.media_type, destination,
                    size_bytes, digest.hexdigest(),
                )
            )
        return tuple(artifacts)


def _strict_json_dumps(data: object, **kwargs: object) -> str:
    try:
        return json.dumps(data, allow_nan=False, **kwargs)
    except ValueError as exception:
        raise ValueError(
            "JSON output contains a non-finite number (NaN or Infinity)"
        ) from exception


def _check_cancelled(context: ExportContext) -> None:
    if context.cancellation_token is not None:
        context.cancellation_token.raise_if_cancelled()


def _atomic_bytes(
    destination: Path, payload: bytes, context: ExportContext | None = None
) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=f".{destination.name}.", dir=destination.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            view = memoryview(payload)
            for offset in range(0, len(view), 1024 * 1024):
                if context is not None:
                    _check_cancelled(context)
                stream.write(view[offset : offset + 1024 * 1024])
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def _atomic_jsonl(
    destination: Path, rows, context: ExportContext | None = None
) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=f".{destination.name}.", dir=destination.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            for row in rows:
                if context is not None:
                    _check_cancelled(context)
                stream.write(_strict_json_dumps(row, sort_keys=True))
                stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def _full_state_row(sample, capacity_c: float | None) -> dict[str, object]:
    state = sample.state
    q = state.quaternion_body_to_enu_wxyz
    import math
    w, x, y, z = q
    roll = math.atan2(2*(w*x+y*z), 1-2*(x*x+y*y))
    pitch = math.asin(max(-1.0, min(1.0, 2*(w*y-z*x))))
    yaw = math.atan2(2*(w*z+x*y), 1-2*(y*y+z*z))
    return {
        "time_s": state.time_s, "position_enu_m": list(state.position_enu_m),
        "velocity_ground_enu_mps": list(state.velocity_ground_enu_mps),
        "quaternion_body_to_enu_wxyz": list(q), "euler_rpy_rad": [roll, pitch, yaw],
        "roll_rad": roll, "pitch_rad": pitch, "yaw_rad": yaw,
        "body_rates_frd_radps": list(state.body_rates_frd_radps),
        "motor_speeds_radps": list(state.motor_speeds_radps),
        "motor_currents_a": list(state.motor_currents_a),
        "battery_state_of_charge": state.battery_charge_c / capacity_c if capacity_c else None,
    }


def _plain_diagnostic(value: Any) -> Any:
    if value is None:
        return None
    if is_dataclass(value):
        return {key: _plain_diagnostic(item) for key, item in asdict(value).items()}
    if isinstance(value, dict):
        return {str(key): _plain_diagnostic(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain_diagnostic(item) for item in value]
    if hasattr(value, "value"):
        return value.value
    return value


def _platform_state_row(sample, capacity_c: float | None) -> dict[str, object]:
    row = _full_state_row(sample, capacity_c)
    diagnostics = _plain_diagnostic(sample.diagnostics)
    row.update({
        "tick": sample.tick,
        "diagnostics": diagnostics,
        "event": _plain_diagnostic(sample.event),
    })
    return row


class UASPlatformArtifactExporter:
    name = "uas-platform-artifact"
    media_type = "application/x-ndjson"
    suffix = ".uas-platform.jsonl"

    def export(self, context: ExportContext, destination: Path) -> None:
        if destination.exists():
            return
        samples = getattr(context.result, "fullStateSamples", ())
        if context.provenance is None or not samples:
            raise ExporterUnavailableError("uas-platform-artifact requires a resolved six-DOF platform")
        metadata = {
            "record_type": "metadata",
            "schema_version": "uas_platform_artifact_v1",
            "provenance": context.provenance.to_dict(),
            "units": {"bus_voltage": "V", "current": "A", "rpm": "1/min", "thrust": "N", "wrench": "N,Nm"},
            "frames": {"position": "local-ENU", "body": "FRD", "quaternion": "body-to-ENU/wxyz"},
        }
        capacity = context.request.uas.battery_capacity_c if context.request.uas else None
        rows = chain((metadata,), (_platform_state_row(item, capacity) for item in samples))
        _atomic_jsonl(destination, rows, context)


class UASStateJsonlExporter:
    name, media_type, suffix = "uas-state-jsonl", "application/x-ndjson", ".uas-state.jsonl"

    def export(self, context: ExportContext, destination: Path) -> None:
        if destination.exists():
            return
        samples = getattr(context.result, "fullStateSamples", ())
        if not samples:
            raise ExporterUnavailableError("uas-state-jsonl requires a six-DOF result")
        metadata = {"record_type": "metadata", "schema_version": "six_dof_state_v1",
                    "units": {"time": "s", "position": "m", "velocity": "m/s", "attitude": "rad", "body_rates": "rad/s", "motor_speed": "rad/s", "motor_current": "A", "battery_state_of_charge": "1"},
                    "frames": {"position": "local-ENU", "velocity": "local-ENU", "body": "FRD", "quaternion": "body-to-ENU/wxyz"}}
        capacity = context.request.uas.battery_capacity_c if context.request.uas else None
        rows = chain((metadata,), (_full_state_row(item, capacity) for item in samples))
        _atomic_jsonl(destination, rows, context)
        build_full_state_index(destination)


class CommercialCanonicalExporter:
    name, media_type, suffix = "commercial-canonical", "application/json", ".commercial-canonical.json"

    def export(self, context: ExportContext, destination: Path) -> None:
        if context.request.vehicle_family != "commercial":
            raise ExporterUnavailableError("commercial-canonical requires a commercial result")
        payload = {"schema_version": "commercial_trajectory_v1",
                   "units": {"elapsed_time": "s", "latitude": "deg", "longitude": "deg", "altitude": "m", "speed": "m/s", "mass": "kg", "force": "N"},
                   "frames": {"position": "WGS84", "track": "true-north-clockwise"},
                   "items": [sample_to_dict(item) for item in getattr(context.result, "samples", ())]}
        _atomic_bytes(
            destination, (_strict_json_dumps(payload, sort_keys=True) + "\n").encode(), context
        )


class JsonExporter:
    name, media_type, suffix = "json", "application/json", ".json"

    def export(self, context: ExportContext, destination: Path) -> None:
        destination.write_text(
            _strict_json_dumps(result_to_dict(context.result), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )


class CsvExporter:
    name, media_type, suffix = "csv", "text/csv", ".csv"

    def export(self, context: ExportContext, destination: Path) -> None:
        fields = [
            "name",
            "elapsedTimeSeconds",
            "latitudeDegrees",
            "longitudeDegrees",
            "altitudeMeters",
            "trueAirSpeedMetersPerSecond",
            "groundSpeedMetersPerSecond",
            "groundTrackDegrees",
        ]
        with destination.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fields, extrasaction="ignore")
            writer.writeheader()
            for item in getattr(context.result, "samples", ()):
                _check_cancelled(context)
                writer.writerow(sample_to_dict(item))


class GeoJsonExporter:
    name, media_type, suffix = "geojson", "application/geo+json", ".geojson"

    def export(self, context: ExportContext, destination: Path) -> None:
        samples = tuple(getattr(context.result, "samples", ()))
        coordinates = []
        for item in samples:
            _check_cancelled(context)
            coordinates.append(
                [item.longitudeDegrees, item.latitudeDegrees, item.altitudeMeters]
            )
        data = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "run_id": context.run_id,
                        "completed": bool(getattr(context.result, "completed", False)),
                    },
                    "geometry": {"type": "LineString", "coordinates": coordinates},
                }
            ],
        }
        destination.write_text(_strict_json_dumps(data, indent=2) + "\n", encoding="utf-8")


class KmlExporter:
    name, media_type, suffix = "kml", "application/vnd.google-earth.kml+xml", ".kml"

    def export(self, context: ExportContext, destination: Path) -> None:
        output = KmlOutput(destination.name, output_dir=destination.parent)
        for item in getattr(context.result, "samples", ()):
            _check_cancelled(context)
            output.write(
                str(item.name),
                float(item.longitudeDegrees),
                float(item.latitudeDegrees),
                float(item.altitudeMeters),
            )
        actual = output.close()
        if actual != destination:
            actual.replace(destination)


class XlsxExporter:
    name, media_type, suffix = (
        "xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xlsx",
    )

    def export(self, context: ExportContext, destination: Path) -> None:
        # The legacy writer supplies safe cell handling; rename its timestamped output into the run contract.
        output = XlsxOutput("trajectory", output_dir=destination.parent)
        output.writeHeaders(
            [
                "elapsed_s",
                "name",
                "longitude_deg",
                "latitude_deg",
                "altitude_m",
                "tas_mps",
                "ground_speed_mps",
                "ground_track_deg",
            ]
        )
        for item in getattr(context.result, "samples", ()):
            _check_cancelled(context)
            row = output.RowIndex
            output.worksheet.write(row, 0, item.elapsedTimeSeconds)
            output.worksheet.write_string(row, 1, str(item.name))
            output.worksheet.write_row(
                row,
                2,
                [
                    item.longitudeDegrees,
                    item.latitudeDegrees,
                    item.altitudeMeters,
                    item.trueAirSpeedMetersPerSecond,
                    item.groundSpeedMetersPerSecond,
                    item.groundTrackDegrees,
                ],
            )
            output.RowIndex += 1
        actual = output.close()
        if actual != destination:
            actual.replace(destination)


class ParquetExporter:
    name, media_type, suffix = "parquet", "application/vnd.apache.parquet", ".parquet"

    def export(self, context: ExportContext, destination: Path) -> None:
        try:
            import pyarrow as pa
            import pyarrow.parquet as pq
        except ImportError as exception:
            raise ExporterUnavailableError(
                "parquet export requires the optional 'pyarrow' package"
            ) from exception
        rows = [sample_to_dict(item) for item in getattr(context.result, "samples", ())]
        pq.write_table(pa.Table.from_pylist(rows), destination)


def default_exporter_registry() -> ExporterRegistry:
    registry = ExporterRegistry()
    for exporter in (
        JsonExporter,
        CsvExporter,
        GeoJsonExporter,
        KmlExporter,
        XlsxExporter,
        ParquetExporter,
        UASStateJsonlExporter,
        UASPlatformArtifactExporter,
        CommercialCanonicalExporter,
    ):
        registry.register(exporter.name, exporter)
    return registry


DEFAULT_EXPORTERS = default_exporter_registry()
