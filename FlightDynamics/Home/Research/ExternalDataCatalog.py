"""Deterministic quality catalog for an injected BlueSky resources tree.

The scanner records metadata and fingerprints only.  It does not parse navigation
formats or inspect licensed BADA performance files.
"""

from __future__ import annotations

import os
import stat
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from typing import Literal

DatasetStatus = Literal["active", "reference-only", "rejected"]

BLUESKY_SOURCE_NAME = "BlueSky"
BLUESKY_REVISION = "bfd2e3f89e439eb7d2dc672a1ff8b05c8dda2188"
BLUESKY_LICENSE = "GPL-3.0"
BLUESKY_SOURCE_URL = "https://github.com/Shulu-Chen/bluesky-DCB"
_EMPTY_DIRECTORY_SHA256 = sha256(b"").hexdigest()


@dataclass(frozen=True)
class ExternalDataset:
    """Quality decision and content summary for one external dataset."""

    name: str
    relativePath: str
    fileCount: int
    sizeBytes: int
    sha256: str | None
    status: DatasetStatus
    reason: str

    def toDict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class ExternalDataCatalog:
    """Source provenance plus an ordered set of external dataset reports."""

    sourceName: str
    revision: str
    license: str
    sourceUrl: str
    datasets: tuple[ExternalDataset, ...]
    schemaVersion: str = "1.0.0"

    def toDict(self) -> dict[str, object]:
        return {
            "schemaVersion": self.schemaVersion,
            "sourceName": self.sourceName,
            "revision": self.revision,
            "license": self.license,
            "sourceUrl": self.sourceUrl,
            "datasets": [dataset.toDict() for dataset in self.datasets],
        }


@dataclass(frozen=True)
class _DatasetSpec:
    name: str
    relativePath: str
    status: DatasetStatus
    reason: str
    emptyStatus: DatasetStatus = "rejected"
    emptyReason: str = "dataset is empty"
    badaPlaceholder: bool = False


_DATASET_SPECS = (
    _DatasetSpec("nav.airports", "navdata/airports.dat", "active", "supplemental legacy airport catalog; active status does not imply runtime authority"),
    _DatasetSpec("nav.airways", "navdata/awy.dat", "active", "airway topology source; active status does not imply authority for all navigation data"),
    _DatasetSpec("nav.fir", "navdata/fir", "active", "flight information region boundaries"),
    _DatasetSpec("nav.coastlines", "navdata/coastlines.dat", "active", "coastline geometry"),
    _DatasetSpec(
        "nav.magnetic-declination",
        "navdata/geo_declination_data.csv",
        "active",
        "magnetic declination grid",
    ),
    _DatasetSpec(
        "nav.apt-zip",
        "navdata/apt.zip",
        "reference-only",
        "compressed airport source retained for provenance, not direct use",
    ),
    _DatasetSpec(
        "nav.waypoints-old",
        "navdata/waypoints-old.dat",
        "reference-only",
        "legacy waypoint catalog retained only for comparison",
    ),
    _DatasetSpec("nav.fix", "navdata/fix.dat", "active", "available fix dataset; active status does not imply runtime authority"),
    _DatasetSpec("nav.navaids", "navdata/nav.dat", "active", "available navigation-aid dataset; active status does not imply runtime authority"),
    _DatasetSpec(
        "performance.openap",
        "performance/OpenAP",
        "reference-only",
        "external performance model retained for future comparison",
    ),
    _DatasetSpec(
        "performance.bs",
        "performance/BS",
        "reference-only",
        "BlueSky performance model retained for future comparison",
    ),
    _DatasetSpec(
        "performance.validation-aircraft",
        "performance/AC Performance Validation Results.docx",
        "reference-only",
        "validation document retained as reference evidence",
    ),
    _DatasetSpec(
        "performance.validation-bada",
        "performance/BADA Validation Results.docx",
        "reference-only",
        "validation document retained as reference evidence",
    ),
    _DatasetSpec(
        "performance.bada",
        "performance/BADA",
        "rejected",
        "licensed BADA content is outside catalog authorization",
        emptyReason="BADA placeholder contains no licensed performance data",
        badaPlaceholder=True,
    ),
)


def _regularFiles(path: Path) -> tuple[Path, ...]:
    if path.is_file() and not path.is_symlink():
        return (path,)
    if not path.is_dir() or path.is_symlink():
        return ()
    return tuple(
        sorted(
            (candidate for candidate in path.rglob("*") if candidate.is_file() and not candidate.is_symlink()),
            key=lambda candidate: candidate.relative_to(path).as_posix(),
        )
    )


def _summarize(path: Path) -> tuple[int, int, str | None]:
    files = _regularFiles(path)
    if not path.exists():
        return 0, 0, None

    digest = sha256()
    size = 0
    for filePath in files:
        relative = filePath.name if path.is_file() else filePath.relative_to(path).as_posix()
        fileSize = filePath.stat().st_size
        size += fileSize
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(fileSize).encode("ascii"))
        digest.update(b"\0")
        with filePath.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        digest.update(b"\0")
    return len(files), size, digest.hexdigest()


def _summarizeBadaPlaceholder(path: Path) -> tuple[int, int, str | None, bool]:
    """Inspect names only; never open or hash potentially licensed BADA files."""
    try:
        rootStat = path.lstat()
    except FileNotFoundError:
        return 0, 0, None, True
    except OSError:
        return 0, 0, None, False
    if stat.S_ISLNK(rootStat.st_mode) or not stat.S_ISDIR(rootStat.st_mode):
        return 0, 0, None, False

    payloadSuffixes = {".apf", ".opf", ".ptd", ".ptf"}

    def containsPayloadOrUnsafeEntry(directory: Path) -> bool:
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if entry.is_symlink():
                        return True
                    if entry.is_dir(follow_symlinks=False):
                        if containsPayloadOrUnsafeEntry(Path(entry.path)):
                            return True
                    elif entry.is_file(follow_symlinks=False):
                        name = entry.name
                        if Path(name).suffix.lower() in payloadSuffixes or name.upper() == "SYNONYM.NEW":
                            return True
        except OSError:
            return True
        return False

    if containsPayloadOrUnsafeEntry(path):
        return 0, 0, None, False
    return 0, 0, _EMPTY_DIRECTORY_SHA256, True


def scanBlueSkyResources(
    resourcesRoot: str | Path,
    *,
    revision: str = BLUESKY_REVISION,
    sourceName: str = BLUESKY_SOURCE_NAME,
    license: str = BLUESKY_LICENSE,
    sourceUrl: str = BLUESKY_SOURCE_URL,
) -> ExternalDataCatalog:
    """Scan an explicitly injected ``bluesky/resources`` directory.

    Missing, empty, and non-regular datasets are reported rather than raising.
    Paths in the result are always portable paths relative to ``resourcesRoot``.
    """
    root = Path(resourcesRoot)
    datasets: list[ExternalDataset] = []
    for spec in _DATASET_SPECS:
        datasetPath = root.joinpath(*Path(spec.relativePath).parts)
        if spec.badaPlaceholder:
            count, size, fingerprint, isEmpty = _summarizeBadaPlaceholder(datasetPath)
            reason = spec.emptyReason if isEmpty else spec.reason
            datasets.append(
                ExternalDataset(
                    spec.name,
                    spec.relativePath,
                    count,
                    size,
                    fingerprint,
                    "rejected",
                    reason,
                )
            )
            continue

        count, size, fingerprint = _summarize(datasetPath)
        if not datasetPath.exists():
            status: DatasetStatus = "rejected"
            reason = "dataset path is missing"
        elif count == 0 or size == 0:
            status = spec.emptyStatus
            reason = spec.emptyReason
        else:
            status = spec.status
            reason = spec.reason
        datasets.append(
            ExternalDataset(
                spec.name,
                spec.relativePath,
                count,
                size,
                fingerprint,
                status,
                reason,
            )
        )

    return ExternalDataCatalog(sourceName, revision, license, sourceUrl, tuple(datasets))
