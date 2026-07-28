"""Canonical, content-addressed manifests for reproducible runs."""

from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import asdict, dataclass, field, is_dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any, Mapping

from Home.Research.SimulationContext import SimulationContext
from Home.security import ensure_private_directory, make_private_file, reject_symlink_components


def _plain(value: Any) -> Any:
    if hasattr(value, "toDict"):
        return _plain(value.toDict())
    if is_dataclass(value):
        return _plain(asdict(value))
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("manifest cannot contain NaN or infinity")
    return value


def canonicalJson(value: Any) -> str:
    return json.dumps(
        _plain(value), ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    )


def sha256File(path: str | Path) -> str:
    digest = sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass(frozen=True)
class DataFingerprint:
    name: str
    sha256: str
    sizeBytes: int
    source: str | None = None

    @classmethod
    def fromFile(cls, name: str, path: str | Path, source: str | None = None):
        filePath = Path(path)
        return cls(name, sha256File(filePath), filePath.stat().st_size, source or str(filePath))


@dataclass(frozen=True)
class Artifact:
    path: str
    mediaType: str | None = None
    sha256: str | None = None
    sizeBytes: int | None = None

    @classmethod
    def fromFile(cls, path: str | Path, mediaType: str | None = None):
        filePath = Path(path)
        return cls(str(filePath), mediaType, sha256File(filePath), filePath.stat().st_size)


@dataclass(frozen=True)
class RunManifest:
    """Versioned, canonical record of inputs, environment, outcome, and artifacts."""

    context: SimulationContext
    dataFingerprints: tuple[DataFingerprint, ...] = field(default_factory=tuple)
    artifacts: tuple[Artifact, ...] = field(default_factory=tuple)
    metadata: Mapping[str, Any] = field(default_factory=dict)
    schemaVersion: str = "3.0.0"
    runId: str | None = None
    status: str | None = None
    termination: str | None = None
    code: Mapping[str, Any] = field(default_factory=dict)
    dependencies: Mapping[str, Any] = field(default_factory=dict)
    environment: Mapping[str, Any] = field(default_factory=dict)
    dataSelection: Mapping[str, Any] | None = None
    dataDescriptors: tuple[Mapping[str, Any], ...] = field(default_factory=tuple)
    dataBundleDigest: str | None = None
    overlayDigests: tuple[str, ...] = field(default_factory=tuple)
    parserVersions: Mapping[str, str] = field(default_factory=dict)

    def toDict(self) -> dict[str, Any]:
        return {
            "schemaVersion": self.schemaVersion,
            "runId": self.runId,
            "status": self.status,
            "termination": self.termination,
            "context": self.context.toDict(),
            "code": _plain(self.code),
            "dependencies": _plain(self.dependencies),
            "environment": _plain(self.environment),
            "dataSelection": _plain(self.dataSelection),
            "dataDescriptors": [_plain(item) for item in self.dataDescriptors],
            "dataBundleDigest": self.dataBundleDigest,
            "overlayDigests": list(self.overlayDigests),
            "parserVersions": _plain(self.parserVersions),
            "dataFingerprints": [_plain(item) for item in self.dataFingerprints],
            "artifacts": [_plain(item) for item in self.artifacts],
            "metadata": _plain(self.metadata),
        }

    def canonicalJson(self) -> str:
        return canonicalJson(self.toDict())

    @property
    def manifestHash(self) -> str:
        return sha256(self.canonicalJson().encode("utf-8")).hexdigest()

    def writeAtomic(self, path: str | Path) -> Path:
        destination = reject_symlink_components(path, allow_missing_leaf=True)
        ensure_private_directory(destination.parent)
        payload = self.canonicalJson() + "\n"
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{destination.name}.", dir=destination.parent
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            reject_symlink_components(destination, allow_missing_leaf=True)
            os.replace(temporary, destination)
            reject_symlink_components(destination)
            make_private_file(destination)
        except BaseException:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
            raise
        return destination


def readRunManifest(path: str | Path) -> dict[str, Any]:
    """Read v1 or v2 manifests without rewriting historical documents."""
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if value.get("schemaVersion") not in {"1.0.0", "2.0.0", "3.0.0"}:
        raise ValueError("unsupported run manifest schema version")
    return value
