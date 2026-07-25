"""Read-only, streaming access to an injected BlueSky ``resources/navdata`` tree."""

from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Generic, Iterator, Literal, TypeVar

SourceStatus = Literal["active", "reference-only", "rejected"]
Severity = Literal["warning", "error"]
T = TypeVar("T")


@dataclass(frozen=True)
class Provenance:
    source: str
    relative_path: str
    line_number: int | None = None


@dataclass(frozen=True)
class AirportRecord:
    icao: str
    name: str
    latitude_deg: float
    longitude_deg: float
    airport_class: str
    max_runway_ft: float | None
    country: str
    elevation_ft: float | None
    provenance: Provenance


@dataclass(frozen=True)
class AirwaySegment:
    from_fix: str
    from_latitude_deg: float
    from_longitude_deg: float
    to_fix: str
    to_latitude_deg: float
    to_longitude_deg: float
    direction: int
    base_fl: int
    top_fl: int
    airway_id: str
    provenance: Provenance


@dataclass(frozen=True)
class FIRBoundaryPoint:
    fir: str
    latitude_deg: float
    longitude_deg: float
    provenance: Provenance


@dataclass(frozen=True)
class QualityIssue:
    severity: Severity
    code: str
    relative_path: str
    line_number: int | None
    message: str


@dataclass(frozen=True)
class ResourceMetadata:
    name: str
    relative_path: str
    status: SourceStatus
    reason: str
    exists: bool
    file_count: int
    size_bytes: int
    sha256: str | None


@dataclass(frozen=True)
class QualityReport:
    resources: tuple[ResourceMetadata, ...]
    issues: tuple[QualityIssue, ...]
    parsed_records: tuple[tuple[str, int], ...]
    skipped_comments: tuple[tuple[str, int], ...]
    skipped_bad_lines: tuple[tuple[str, int], ...]

    def count(self, relative_path: str, category: str = "parsed") -> int:
        table = {
            "parsed": self.parsed_records,
            "comments": self.skipped_comments,
            "bad_lines": self.skipped_bad_lines,
        }[category]
        return dict(table).get(relative_path, 0)


@dataclass(frozen=True)
class SourcedValue(Generic[T]):
    value: T
    source: str
    provenance: Provenance


class _Collector:
    def __init__(self) -> None:
        self.issues: list[QualityIssue] = []
        self.parsed: dict[str, int] = {}
        self.comments: dict[str, int] = {}
        self.bad: dict[str, int] = {}

    def add(self, table: dict[str, int], path: str) -> None:
        table[path] = table.get(path, 0) + 1

    def bad_line(self, path: str, line: int | None, code: str, message: str) -> None:
        self.add(self.bad, path)
        self.issues.append(QualityIssue("error", code, path, line, message))


_FIR_RE = re.compile(
    r"^([NS])(\d{2,3})\.(\d{2})\.(\d{2}(?:\.\d+)?)\s+"
    r"([EW])(\d{3})\.(\d{2})\.(\d{2}(?:\.\d+)?)$"
)


class BlueSkyNavigationReference:
    """Parse BlueSky reference data without mutating or caching its source files."""

    def __init__(self, navdata_root: str | Path):
        self.root = Path(navdata_root).expanduser().resolve()

    def _path(self, relative: str) -> Path:
        candidate = (self.root / relative).resolve()
        if not candidate.is_relative_to(self.root):
            raise ValueError(f"path escapes navdata root: {relative}")
        return candidate

    def _lines(self, relative: str, collector: _Collector) -> Iterator[tuple[int, str]]:
        path = self._path(relative)
        if not path.is_file() or path.is_symlink():
            collector.issues.append(QualityIssue("error", "missing-or-unsafe", relative, None, "regular file is missing or is a symlink"))
            return
        try:
            with path.open("rb") as stream:
                for number, raw in enumerate(stream, 1):
                    try:
                        line = raw.decode("ascii").strip()
                    except UnicodeDecodeError as exc:
                        collector.bad_line(relative, number, "non-ascii", str(exc))
                        continue
                    if not line or line.startswith("#"):
                        collector.add(collector.comments, relative)
                        continue
                    yield number, line
        except OSError as exc:
            collector.issues.append(QualityIssue("error", "read-error", relative, None, str(exc)))

    @staticmethod
    def _coordinate(value: str, latitude: bool) -> float:
        number = float(value)
        limit = 90.0 if latitude else 180.0
        if not math.isfinite(number) or not -limit <= number <= limit:
            raise ValueError(f"coordinate outside [-{limit:g}, {limit:g}]")
        return number

    def iter_airports(self, _collector: _Collector | None = None) -> Iterator[AirportRecord]:
        collector = _collector or _Collector()
        relative = "airports.dat"
        for number, line in self._lines(relative, collector):
            try:
                fields = next(csv.reader([line], skipinitialspace=True))
                if len(fields) != 8:
                    raise ValueError(f"expected 8 fields, got {len(fields)}")
                code, name, lat, lon, airport_class, runway, country, elevation = (v.strip() for v in fields)
                if not code or airport_class.lower() == "closed":
                    raise ValueError("missing ICAO code or closed airport")
                if len(code) != 4 or not code.isalnum():
                    raise ValueError("ICAO code must contain four alphanumeric characters")
                lat_value = self._coordinate(lat, True)
                lon_value = self._coordinate(lon, False)
                runway_value = float(runway) if runway else None
                elevation_value = float(elevation) if elevation else None
                if runway_value is not None and (not math.isfinite(runway_value) or runway_value < 0):
                    raise ValueError("max runway must be a finite non-negative value")
                if elevation_value is not None and not math.isfinite(elevation_value):
                    raise ValueError("elevation must be finite")
            except (csv.Error, ValueError) as exc:
                collector.bad_line(relative, number, "invalid-airport", str(exc))
                continue
            collector.add(collector.parsed, relative)
            yield AirportRecord(code.upper(), name, lat_value, lon_value, airport_class, runway_value, country.upper(), elevation_value, Provenance("BlueSky", relative, number))

    def airport_by_icao(self, icao: str) -> AirportRecord | None:
        wanted = icao.strip().upper()
        return next((airport for airport in self.iter_airports() if airport.icao == wanted), None)

    def iter_airway_segments(self, _collector: _Collector | None = None) -> Iterator[AirwaySegment]:
        collector = _collector or _Collector()
        relative = "awy.dat"
        for number, line in self._lines(relative, collector):
            try:
                fields = line.split()
                if len(fields) < 10:
                    raise ValueError(f"expected at least 10 fields, got {len(fields)}")
                from_fix, to_fix = fields[0].upper(), fields[3].upper()
                from_lat = self._coordinate(fields[1], True)
                from_lon = self._coordinate(fields[2], False)
                to_lat = self._coordinate(fields[4], True)
                to_lon = self._coordinate(fields[5], False)
                direction, base_fl, top_fl = map(int, fields[6:9])
                if direction not in (1, 2):
                    raise ValueError("direction must be 1 or 2")
                if not (0 <= base_fl <= top_fl <= 999):
                    raise ValueError("flight levels must satisfy 0 <= base <= top <= 999")
                airway_ids = tuple(value for value in fields[9].upper().split("-") if value)
                if not from_fix or not to_fix or not airway_ids:
                    raise ValueError("fix and airway identifiers are required")
            except ValueError as exc:
                collector.bad_line(relative, number, "invalid-airway", str(exc))
                continue
            for airway_id in airway_ids:
                collector.add(collector.parsed, relative)
                yield AirwaySegment(from_fix, from_lat, from_lon, to_fix, to_lat, to_lon, direction, base_fl, top_fl, airway_id, Provenance("BlueSky", relative, number))

    def segments_by_airway(self, airway_id: str) -> tuple[AirwaySegment, ...]:
        wanted = airway_id.strip().upper()
        return tuple(segment for segment in self.iter_airway_segments() if segment.airway_id == wanted)

    def iter_fir_points(self, _collector: _Collector | None = None) -> Iterator[FIRBoundaryPoint]:
        collector = _collector or _Collector()
        directory = self._path("FIR")
        if not directory.exists():
            directory = self._path("fir")
        if not directory.is_dir() or directory.is_symlink():
            collector.issues.append(QualityIssue("error", "missing-or-unsafe", "FIR", None, "FIR directory is missing or is a symlink"))
            return
        for path in sorted(directory.glob("*.txt"), key=lambda item: item.name):
            relative = path.relative_to(self.root).as_posix()
            for number, line in self._lines(relative, collector):
                match = _FIR_RE.fullmatch(line.upper())
                if match is None:
                    collector.bad_line(relative, number, "invalid-fir-point", "expected DDD.MM.SS.sss hemisphere coordinates")
                    continue
                try:
                    lat = self._dms(match.group(1), match.group(2), match.group(3), match.group(4), True)
                    lon = self._dms(match.group(5), match.group(6), match.group(7), match.group(8), False)
                except ValueError as exc:
                    collector.bad_line(relative, number, "invalid-fir-point", str(exc))
                    continue
                collector.add(collector.parsed, relative)
                yield FIRBoundaryPoint(path.stem.upper(), lat, lon, Provenance("BlueSky", relative, number))

    @staticmethod
    def _dms(hemisphere: str, degrees: str, minutes: str, seconds: str, latitude: bool) -> float:
        minute, second = int(minutes), float(seconds)
        if minute >= 60 or not math.isfinite(second) or second >= 60:
            raise ValueError("DMS minutes and seconds must be below 60")
        value = int(degrees) + minute / 60.0 + second / 3600.0
        if hemisphere in "SW":
            value = -value
        return BlueSkyNavigationReference._coordinate(str(value), latitude)

    def quality_report(self) -> QualityReport:
        collector = _Collector()
        tuple(self.iter_airports(collector))
        tuple(self.iter_airway_segments(collector))
        tuple(self.iter_fir_points(collector))
        resources = tuple(self._resource_metadata(name, relative, status, reason) for name, relative, status, reason in (
            ("airports", "airports.dat", "active", "airport supplement"),
            ("airways", "awy.dat", "active", "airway segment reference"),
            ("fir", "FIR", "active", "FIR boundaries"),
            ("coastlines", "coastlines.dat", "reference-only", "metadata only; not used by trajectory solving"),
            ("geo-declination", "geo_declination_data.csv", "reference-only", "metadata only; not used by trajectory solving"),
            ("apt-zip", "apt.zip", "reference-only", "archive metadata only"),
            ("fix", "fix.dat", "rejected", "empty/incomplete source is not accepted"),
            ("navaids", "nav.dat", "reference-only", "small/incomplete source is not used"),
            ("waypoints-old", "waypoints-old.dat", "reference-only", "obsolete waypoint source"),
        ))
        return QualityReport(resources, tuple(collector.issues), tuple(sorted(collector.parsed.items())), tuple(sorted(collector.comments.items())), tuple(sorted(collector.bad.items())))

    def _resource_metadata(self, name: str, relative: str, status: SourceStatus, reason: str) -> ResourceMetadata:
        path = self._path(relative)
        if name == "fir" and not path.exists():
            path = self._path("fir")
            relative = "fir"
        files = (path,) if path.is_file() and not path.is_symlink() else tuple(sorted((item for item in path.glob("*.txt") if item.is_file() and not item.is_symlink()), key=lambda item: item.name)) if path.is_dir() and not path.is_symlink() else ()
        digest = sha256()
        size = 0
        for item in files:
            rel = item.relative_to(path).as_posix() if path.is_dir() else item.name
            item_size = item.stat().st_size
            size += item_size
            digest.update(rel.encode())
            digest.update(b"\0")
            digest.update(str(item_size).encode())
            digest.update(b"\0")
            with item.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            digest.update(b"\0")
        exists = path.exists() and not path.is_symlink()
        actual_status = status
        actual_reason = reason
        if not exists:
            actual_status, actual_reason = "rejected", "resource is missing or unsafe"
        elif name == "fix" and size:
            actual_reason = "source is rejected by policy"
        elif name == "navaids" and size < 1024:
            actual_status, actual_reason = "rejected", "source is too small to be reliable"
        return ResourceMetadata(name, relative, actual_status, actual_reason, exists, len(files), size, digest.hexdigest() if exists else None)


def merge_airport_current_first(current: T | None, icao: str, reference: BlueSkyNavigationReference, *, current_provenance: Provenance | None = None) -> SourcedValue[T | AirportRecord] | None:
    """Return current data when present; consult BlueSky only for a missing airport."""
    if current is not None:
        provenance = current_provenance or Provenance("current", "Environment/Airports.csv")
        return SourcedValue(current, "current", provenance)
    supplement = reference.airport_by_icao(icao)
    return SourcedValue(supplement, "BlueSky", supplement.provenance) if supplement is not None else None
