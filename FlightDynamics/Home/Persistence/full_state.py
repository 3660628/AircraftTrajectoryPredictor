"""Bounded-memory paging and sidecar indexes for immutable full-state JSONL artifacts."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

INDEX_SCHEMA_VERSION = "full-state-index-v1"
DEFAULT_INDEX_STRIDE = 1024


class ArtifactCorruptError(RuntimeError):
    """The full-state artifact or its sidecar index failed integrity validation."""


@dataclass(frozen=True)
class FullStatePage:
    metadata: dict[str, object]
    items: list[object]
    offset: int
    limit: int
    total: int
    next_offset: int | None
    etag: str

    def payload(self) -> dict[str, object]:
        return {
            **self.metadata,
            "items": self.items,
            "offset": self.offset,
            "limit": self.limit,
            "total": self.total,
            "next_offset": self.next_offset,
        }


def index_path(path: Path) -> Path:
    return Path(f"{path}.index.json")


def build_full_state_index(path: Path, *, stride: int = DEFAULT_INDEX_STRIDE) -> Path:
    """Read a completed JSONL artifact and atomically publish its sparse byte index."""
    if stride <= 0:
        raise ValueError("index stride must be positive")
    digest = hashlib.sha256()
    offsets: list[int] = []
    total = 0
    saw_metadata = False
    try:
        with path.open("rb") as stream:
            while True:
                position = stream.tell()
                line = stream.readline()
                if not line:
                    break
                digest.update(line)
                value = _decode_line(line)
                if _is_metadata(value):
                    saw_metadata = True
                    continue
                if total % stride == 0:
                    offsets.append(position)
                total += 1
    except OSError as exc:
        raise ArtifactCorruptError("full-state artifact could not be indexed") from exc
    if not saw_metadata:
        raise ArtifactCorruptError("full-state metadata row is missing")
    payload = {
        "schemaVersion": INDEX_SCHEMA_VERSION,
        "total": total,
        "stride": stride,
        "byteOffsets": offsets,
        "fileSize": path.stat().st_size,
        "sha256": digest.hexdigest(),
    }
    destination = index_path(path)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{destination.name}.", dir=destination.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, sort_keys=True, separators=(",", ":"))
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
    return destination


class FullStateRepository:
    """Page immutable JSONL artifacts using a sparse index when available."""

    def __init__(self, *, on_line_parsed: Callable[[], None] | None = None):
        self._on_line_parsed = on_line_parsed

    def page(self, path: Path, *, offset: int, limit: int) -> FullStatePage:
        if offset < 0 or limit <= 0:
            raise ValueError("offset and limit must be positive")
        sidecar = index_path(path)
        if sidecar.is_file():
            return self._indexed_page(path, sidecar, offset, limit)
        return self._streaming_page(path, offset, limit)

    def _indexed_page(self, path: Path, sidecar: Path, offset: int, limit: int) -> FullStatePage:
        index = self._load_index(sidecar)
        digest, size = _digest(path)
        if size != index["fileSize"] or digest != index["sha256"]:
            raise ArtifactCorruptError("full-state index digest does not match artifact")
        total = index["total"]
        metadata = self._metadata(path)
        items: list[object] = []
        if offset < total:
            checkpoint = offset // index["stride"]
            offsets = index["byteOffsets"]
            if checkpoint >= len(offsets):
                raise ArtifactCorruptError("full-state index checkpoint is missing")
            row_number = checkpoint * index["stride"]
            try:
                with path.open("rb") as stream:
                    stream.seek(offsets[checkpoint])
                    while row_number < offset + limit:
                        line = stream.readline()
                        if not line:
                            break
                        value = self._parse(line)
                        if _is_metadata(value):
                            continue
                        if row_number >= offset:
                            items.append(value)
                        row_number += 1
            except OSError as exc:
                raise ArtifactCorruptError("full-state artifact could not be read") from exc
            if len(items) != min(limit, total - offset):
                raise ArtifactCorruptError("full-state artifact ended before indexed total")
        return _page(metadata, items, offset, limit, total, digest)

    def _streaming_page(self, path: Path, offset: int, limit: int) -> FullStatePage:
        metadata: dict[str, object] | None = None
        items: list[object] = []
        total = 0
        digest = hashlib.sha256()
        try:
            with path.open("rb") as stream:
                for line in stream:
                    digest.update(line)
                    value = self._parse(line)
                    if _is_metadata(value):
                        if metadata is None:
                            metadata = value
                        continue
                    if offset <= total < offset + limit:
                        items.append(value)
                    total += 1
        except OSError as exc:
            raise ArtifactCorruptError("full-state artifact could not be read") from exc
        if metadata is None:
            raise ArtifactCorruptError("full-state metadata row is missing")
        return _page(metadata, items, offset, limit, total, digest.hexdigest())

    def _metadata(self, path: Path) -> dict[str, object]:
        try:
            with path.open("rb") as stream:
                for line in stream:
                    value = self._parse(line)
                    if _is_metadata(value):
                        return value
                    raise ArtifactCorruptError("full-state metadata must be the first row")
        except OSError as exc:
            raise ArtifactCorruptError("full-state artifact could not be read") from exc
        raise ArtifactCorruptError("full-state metadata row is missing")

    def _parse(self, line: bytes) -> object:
        if self._on_line_parsed is not None:
            self._on_line_parsed()
        return _decode_line(line)

    @staticmethod
    def _load_index(path: Path) -> dict[str, object]:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            total = value["total"]
            stride = value["stride"]
            offsets = value["byteOffsets"]
            size = value["fileSize"]
            digest = value["sha256"]
            valid = (
                value["schemaVersion"] == INDEX_SCHEMA_VERSION
                and isinstance(total, int) and total >= 0
                and isinstance(stride, int) and stride > 0
                and isinstance(offsets, list)
                and len(offsets) == ((total + stride - 1) // stride)
                and all(isinstance(item, int) and item >= 0 for item in offsets)
                and offsets == sorted(offsets) and len(offsets) == len(set(offsets))
                and isinstance(size, int) and size >= 0
                and isinstance(digest, str) and len(digest) == 64
            )
            if not valid:
                raise ValueError
            return value
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise ArtifactCorruptError("full-state index is invalid") from exc


def _decode_line(line: bytes) -> object:
    try:
        if not line.strip():
            raise ValueError
        return json.loads(line)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ArtifactCorruptError("full-state artifact contains a corrupt JSONL row") from exc


def _is_metadata(value: object) -> bool:
    return isinstance(value, dict) and value.get("record_type") == "metadata"


def _digest(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    try:
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
                size += len(block)
    except OSError as exc:
        raise ArtifactCorruptError("full-state artifact could not be read") from exc
    return digest.hexdigest(), size


def _page(metadata: dict[str, object], items: list[object], offset: int, limit: int, total: int, digest: str) -> FullStatePage:
    following = offset + len(items)
    return FullStatePage(metadata, items, offset, limit, total, following if following < total else None, f'"sha256-{digest}"')
