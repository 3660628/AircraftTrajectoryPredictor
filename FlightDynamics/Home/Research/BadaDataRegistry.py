"""Read-only, provenance-isolated inventory of explicitly registered BADA trees.

The registry never imports pyBADA and never parses BADA payloads.  It inspects file
names and computes SHA-256 fingerprints so independently sourced datasets remain
comparable without allowing one source to shadow another.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from typing import Literal

SourceRole = Literal["runtime-authority", "reference-only", "external-oracle"]
_FILE_KINDS = ("APF", "OPF", "PTD", "PTF")
_SPECIAL_NAMES = {"SYNONYM.NEW": "SYNONYM"}
_METADATA_SUFFIXES = {".GPF": "GPF", ".LST": "LST"}


def _dict(value: object) -> dict[str, object]:
    return asdict(value)


@dataclass(frozen=True)
class BadaSourceDescriptor:
    sourceId: str
    family: str
    version: str
    root: Path
    role: SourceRole = "reference-only"
    dummyOnly: bool = False
    recursive: bool = True

    def __post_init__(self) -> None:
        if not self.sourceId or not self.family or not self.version:
            raise ValueError("sourceId, family, and version must be non-empty")
        if self.role == "runtime-authority" and (
            self.family.upper() != "BADA3" or self.version != "3.8.1"
        ):
            raise ValueError("runtime authority is restricted to BADA3 3.8.1")
        if self.dummyOnly and self.version.upper() != "DUMMY":
            raise ValueError("dummyOnly sources must use version DUMMY")

    def toDict(self) -> dict[str, object]:
        result = _dict(self)
        result["root"] = str(self.root)
        return result


@dataclass(frozen=True)
class BadaFileRecord:
    sourceId: str
    family: str
    version: str
    relativePath: str
    fileName: str
    aircraft: str | None
    kind: str
    sha256: str
    sizeBytes: int

    def toDict(self) -> dict[str, object]:
        return _dict(self)


@dataclass(frozen=True)
class AircraftCoverage:
    sourceId: str
    family: str
    version: str
    aircraft: str
    availableKinds: tuple[str, ...]
    missingKinds: tuple[str, ...]
    completeness: float

    def toDict(self) -> dict[str, object]:
        result = _dict(self)
        result["availableKinds"] = list(self.availableKinds)
        result["missingKinds"] = list(self.missingKinds)
        return result


@dataclass(frozen=True)
class DuplicateGroup:
    aircraft: str
    kind: str
    sha256: str
    records: tuple[BadaFileRecord, ...]

    def toDict(self) -> dict[str, object]:
        return {
            "aircraft": self.aircraft,
            "kind": self.kind,
            "sha256": self.sha256,
            "records": [record.toDict() for record in self.records],
        }


@dataclass(frozen=True)
class BadaConflict:
    aircraft: str
    kind: str
    records: tuple[BadaFileRecord, ...]

    def toDict(self) -> dict[str, object]:
        return {
            "aircraft": self.aircraft,
            "kind": self.kind,
            "records": [record.toDict() for record in self.records],
        }


def _safeRoot(path: Path) -> Path:
    expanded = path.expanduser()
    if expanded.is_symlink():
        raise ValueError(f"source root must not be a symlink: {expanded}")
    resolved = expanded.resolve(strict=True)
    if not resolved.is_dir():
        raise NotADirectoryError(resolved)
    return resolved


def _safeFiles(root: Path, *, recursive: bool) -> tuple[Path, ...]:
    files: list[Path] = []
    candidates = root.rglob("*") if recursive else root.iterdir()
    for candidate in candidates:
        if candidate.is_symlink():
            raise ValueError(f"symlinks are not allowed in BADA sources: {candidate}")
        resolved = candidate.resolve(strict=True)
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"path escapes BADA source root: {candidate}") from exc
        if resolved.is_file():
            files.append(resolved)
    return tuple(sorted(files, key=lambda item: item.relative_to(root).as_posix()))


def _classification(path: Path) -> tuple[str, str | None] | None:
    name = path.name.upper()
    if name in _SPECIAL_NAMES:
        return _SPECIAL_NAMES[name], None
    suffix = path.suffix.upper()
    kind = suffix.removeprefix(".")
    if kind in _FILE_KINDS:
        aircraft = path.stem.upper().rstrip("_")
        return kind, aircraft or path.stem.upper()
    if suffix in _METADATA_SUFFIXES:
        return _METADATA_SUFFIXES[suffix], None
    if "RELEASESUMMARY" in name.replace("_", "").replace("-", ""):
        return "RELEASE_SUMMARY", None
    return None


def _hashFile(path: Path) -> tuple[str, int]:
    digest = sha256()
    size = 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            size += len(block)
            digest.update(block)
    return digest.hexdigest(), size


class BadaDataRegistry:
    """Immutable index keyed by source identity, family, and version."""

    def __init__(
        self, sources: tuple[BadaSourceDescriptor, ...], files: tuple[BadaFileRecord, ...]
    ) -> None:
        keys = [(item.sourceId, item.family.upper(), item.version) for item in sources]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate sourceId/family/version registration")
        if sum(item.role == "runtime-authority" for item in sources) > 1:
            raise ValueError("only one runtime-authority source is allowed")
        self._sources = tuple(
            sorted(sources, key=lambda item: (item.sourceId, item.family.upper(), item.version))
        )
        self._files = tuple(
            sorted(
                files,
                key=lambda item: (item.sourceId, item.family, item.version, item.relativePath),
            )
        )

    @classmethod
    def scan(
        cls, sources: tuple[BadaSourceDescriptor, ...] | list[BadaSourceDescriptor]
    ) -> BadaDataRegistry:
        normalized: list[BadaSourceDescriptor] = []
        records: list[BadaFileRecord] = []
        for source in sources:
            root = _safeRoot(Path(source.root))
            normalizedSource = BadaSourceDescriptor(
                source.sourceId,
                source.family.upper(),
                source.version,
                root,
                source.role,
                source.dummyOnly,
                source.recursive,
            )
            normalized.append(normalizedSource)
            for path in _safeFiles(root, recursive=source.recursive):
                classified = _classification(path)
                if classified is None:
                    continue
                kind, aircraft = classified
                fingerprint, size = _hashFile(path)
                records.append(
                    BadaFileRecord(
                        source.sourceId,
                        source.family.upper(),
                        source.version,
                        path.relative_to(root).as_posix(),
                        path.name,
                        aircraft,
                        kind,
                        fingerprint,
                        size,
                    )
                )
        return cls(tuple(normalized), tuple(records))

    def listSources(self) -> tuple[BadaSourceDescriptor, ...]:
        return self._sources

    def list_sources(self) -> tuple[BadaSourceDescriptor, ...]:
        return self.listSources()

    def select(self, sourceId: str, family: str, version: str) -> BadaSourceDescriptor:
        matches = [
            item
            for item in self._sources
            if item.sourceId == sourceId
            and item.family == family.upper()
            and item.version == version
        ]
        if not matches:
            raise KeyError((sourceId, family, version))
        return matches[0]

    def filesFor(self, sourceId: str, family: str, version: str) -> tuple[BadaFileRecord, ...]:
        self.select(sourceId, family, version)
        return tuple(
            item
            for item in self._files
            if item.sourceId == sourceId
            and item.family == family.upper()
            and item.version == version
        )

    def aircraftCoverage(
        self, sourceId: str, family: str, version: str, aircraft: str | None = None
    ) -> tuple[AircraftCoverage, ...]:
        files = self.filesFor(sourceId, family, version)
        byAircraft: dict[str, set[str]] = {}
        for record in files:
            if record.aircraft is not None:
                byAircraft.setdefault(record.aircraft, set()).add(record.kind)
        requested = aircraft.upper().rstrip("_") if aircraft is not None else None
        coverage = []
        for name in sorted(byAircraft):
            if requested is not None and name != requested:
                continue
            available = tuple(kind for kind in _FILE_KINDS if kind in byAircraft[name])
            missing = tuple(kind for kind in _FILE_KINDS if kind not in byAircraft[name])
            coverage.append(
                AircraftCoverage(
                    sourceId,
                    family.upper(),
                    version,
                    name,
                    available,
                    missing,
                    len(available) / len(_FILE_KINDS),
                )
            )
        return tuple(coverage)

    def aircraft_coverage(
        self, source_id: str, family: str, version: str, aircraft: str | None = None
    ) -> tuple[AircraftCoverage, ...]:
        return self.aircraftCoverage(source_id, family, version, aircraft)

    def duplicateGroups(self) -> tuple[DuplicateGroup, ...]:
        groups = self._logicalGroups()
        duplicates: list[DuplicateGroup] = []
        for (aircraft, kind), records in groups.items():
            byHash: dict[str, list[BadaFileRecord]] = {}
            for record in records:
                byHash.setdefault(record.sha256, []).append(record)
            for fingerprint, same in sorted(byHash.items()):
                sourceKeys = {(item.sourceId, item.family, item.version) for item in same}
                if len(sourceKeys) > 1:
                    duplicates.append(DuplicateGroup(aircraft, kind, fingerprint, tuple(same)))
        return tuple(duplicates)

    def conflicts(self) -> tuple[BadaConflict, ...]:
        conflicts = []
        for (aircraft, kind), records in self._logicalGroups().items():
            sourceKeys = {(item.sourceId, item.family, item.version) for item in records}
            if len(sourceKeys) > 1 and len({item.sha256 for item in records}) > 1:
                conflicts.append(BadaConflict(aircraft, kind, tuple(records)))
        return tuple(conflicts)

    def _logicalGroups(self) -> dict[tuple[str, str], list[BadaFileRecord]]:
        groups: dict[tuple[str, str], list[BadaFileRecord]] = {}
        for record in self._files:
            if record.aircraft is not None and record.kind in _FILE_KINDS:
                groups.setdefault((record.aircraft, record.kind), []).append(record)
        return dict(sorted(groups.items()))

    def toDict(self) -> dict[str, object]:
        return {
            "schemaVersion": "1.0.0",
            "sources": [item.toDict() for item in self._sources],
            "files": [item.toDict() for item in self._files],
            "coverage": [
                item.toDict()
                for source in self._sources
                for item in self.aircraftCoverage(source.sourceId, source.family, source.version)
            ],
            "exactDuplicates": [item.toDict() for item in self.duplicateGroups()],
            "conflicts": [item.toDict() for item in self.conflicts()],
        }


def defaultBadaSources(projectRoot: str | Path) -> tuple[BadaSourceDescriptor, ...]:
    """Return explicit built-in source locations without scanning or importing them."""
    base = Path(projectRoot) / "FlightDynamics/Home/Bada381DataFiles"
    aircraft = base / "PyBADAReference/repository/src/aircraft"
    return (
        BadaSourceDescriptor(
            "project-bada-381", "BADA3", "3.8.1", base, "runtime-authority", recursive=False
        ),
        BadaSourceDescriptor(
            "nasa-nats",
            "BADA3",
            "unknown-nats-libbada",
            base / "ExternalDataLake/sources/nasa-nats-aa221380/libbada",
        ),
        BadaSourceDescriptor(
            "kau-tbosim",
            "BADA3",
            "3.11",
            base / "ExternalDataLake/sources/kau-tbosim-980bc18/bada_311",
        ),
        BadaSourceDescriptor(
            "bluesky-performance",
            "BADA3",
            "3.12",
            base / "ExternalDataLake/sources/bluesky-performance-54f15bc/BADA",
        ),
        BadaSourceDescriptor(
            "pybada", "BADA3", "bada_316", aircraft / "BADA3/bada_316", "external-oracle"
        ),
        BadaSourceDescriptor(
            "pybada-offisa",
            "BADA3",
            "bada_316_offISA",
            aircraft / "BADA3/bada_316_offISA",
            "external-oracle",
        ),
        BadaSourceDescriptor(
            "pybada", "BADA4", "DUMMY", aircraft / "BADA4/DUMMY", "external-oracle", True
        ),
        BadaSourceDescriptor(
            "pybada", "BADAH", "DUMMY", aircraft / "BADAH/DUMMY", "external-oracle", True
        ),
    )


__all__ = [
    "AircraftCoverage",
    "BadaConflict",
    "BadaDataRegistry",
    "BadaFileRecord",
    "BadaSourceDescriptor",
    "DuplicateGroup",
    "SourceRole",
    "defaultBadaSources",
]
