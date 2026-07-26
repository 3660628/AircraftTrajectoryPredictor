"""Strict JSON canonicalization and safe filesystem digests."""

from __future__ import annotations

import json
import math
import os
import stat
from dataclasses import fields, is_dataclass
from enum import Enum
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from Home.Data.errors import UnsafePathError

_JSON_SCALARS = (str, int, bool, type(None))


def _plain(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: _plain(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("canonical JSON object keys must be strings")
            result[key] = _plain(item)
        return result
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("canonical JSON rejects NaN and infinity")
        return value
    if isinstance(value, _JSON_SCALARS):
        return value
    raise TypeError(f"unsupported canonical JSON value: {type(value).__name__}")


def canonical_json(value: Any) -> str:
    return json.dumps(
        _plain(value), ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    )


def canonical_digest(value: Any) -> str:
    return sha256(canonical_json(value).encode("utf-8")).hexdigest()


def freeze_json(value: Any) -> Any:
    plain = _plain(value)
    if isinstance(plain, dict):
        return MappingProxyType({key: freeze_json(item) for key, item in plain.items()})
    if isinstance(plain, list):
        return tuple(freeze_json(item) for item in plain)
    return plain


def file_digest(path: str | Path) -> tuple[str, int]:
    file_path = Path(path)
    info = file_path.lstat()
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise UnsafePathError("dataset file must be a regular non-symlink file")
    digest = sha256()
    with file_path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest(), info.st_size


def tree_digest(path: str | Path) -> tuple[str, int, int]:
    root = Path(path)
    root_info = root.lstat()
    if stat.S_ISLNK(root_info.st_mode):
        raise UnsafePathError("dataset root must not be a symlink")
    if stat.S_ISREG(root_info.st_mode):
        digest, size = file_digest(root)
        return digest, 1, size
    if not stat.S_ISDIR(root_info.st_mode):
        raise UnsafePathError("dataset root must be a directory or regular file")
    entries: list[tuple[str, str, int]] = []
    for directory, names, filenames in os.walk(root, followlinks=False):
        directory_path = Path(directory)
        for name in (*names, *filenames):
            candidate = directory_path / name
            info = candidate.lstat()
            if stat.S_ISLNK(info.st_mode):
                raise UnsafePathError("symlinks are not allowed in dataset trees")
        names.sort()
        filenames.sort()
        for name in filenames:
            candidate = directory_path / name
            digest, size = file_digest(candidate)
            entries.append((candidate.relative_to(root).as_posix(), digest, size))
    entries.sort()
    total = sum(size for _, _, size in entries)
    return canonical_digest({"files": entries}), len(entries), total
