"""Unified exporter registry and built-in trajectory exporters."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Callable, Protocol

from Home.OutputFiles.KmlOutput import KmlOutput
from Home.OutputFiles.XlsxOutputFile import XlsxOutput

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
            exporter = self.create(name)
            destination = context.run_directory / f"trajectory{exporter.suffix}"
            exporter.export(context, destination)
            data = destination.read_bytes()
            artifacts.append(
                ExportArtifact(
                    exporter.name,
                    exporter.media_type,
                    destination,
                    len(data),
                    hashlib.sha256(data).hexdigest(),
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
            writer.writerows(
                sample_to_dict(item) for item in getattr(context.result, "samples", ())
            )


class GeoJsonExporter:
    name, media_type, suffix = "geojson", "application/geo+json", ".geojson"

    def export(self, context: ExportContext, destination: Path) -> None:
        samples = tuple(getattr(context.result, "samples", ()))
        coordinates = [
            [item.longitudeDegrees, item.latitudeDegrees, item.altitudeMeters] for item in samples
        ]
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
    ):
        registry.register(exporter.name, exporter)
    return registry


DEFAULT_EXPORTERS = default_exporter_registry()
