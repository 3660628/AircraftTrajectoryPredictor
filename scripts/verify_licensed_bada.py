#!/usr/bin/env python3
"""Fail-closed verification for a read-only licensed BADA installation."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import stat
from pathlib import Path

_MANIFEST_LINE = re.compile(r"^([0-9a-fA-F]{64}) [ *](.+)$")
_CHUNK_SIZE = 1024 * 1024


def _absolute(path: Path) -> Path:
    return path if path.is_absolute() else Path.cwd() / path


def _reject_symlink_components(path: Path, *, start: Path | None = None) -> None:
    path = _absolute(path)
    if start is None:
        current = Path(path.anchor)
        parts = path.parts[1:]
    else:
        current = _absolute(start)
        try:
            parts = path.relative_to(current).parts
        except ValueError as exc:
            raise ValueError(f"path is outside licensed BADA root: {path}") from exc
    for part in parts:
        current /= part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError as exc:
            raise ValueError(f"licensed BADA path component is missing: {current}") from exc
        if stat.S_ISLNK(mode):
            raise ValueError(f"licensed BADA path component is a symlink: {current}")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_installation(
    root: Path,
    manifest: Path,
    *,
    require_read_only: bool = True,
    forbidden_roots: tuple[Path, ...] = (),
) -> int:
    root = _absolute(root)
    manifest = _absolute(manifest)
    _reject_symlink_components(root)
    if not root.is_dir():
        raise ValueError("licensed BADA root is not a directory")

    try:
        manifest.relative_to(root)
    except ValueError as exc:
        raise ValueError("licensed BADA manifest must be inside the data root") from exc
    _reject_symlink_components(manifest, start=root)
    if not manifest.is_file():
        raise ValueError("licensed BADA manifest is not a regular file")

    resolved_root = root.resolve(strict=True)
    resolved_manifest = manifest.resolve(strict=True)
    try:
        resolved_manifest.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError("licensed BADA manifest escapes the data root") from exc
    if any(resolved_root == item.resolve(strict=False) for item in forbidden_roots):
        raise ValueError("licensed BADA data must use a dedicated read-only mount")
    if require_read_only and (os.access(root, os.W_OK) or os.access(manifest, os.W_OK)):
        raise ValueError("licensed BADA root and manifest must be read-only")

    entries = 0
    for line_number, line in enumerate(manifest.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        match = _MANIFEST_LINE.fullmatch(line)
        if match is None:
            raise ValueError(f"invalid manifest line {line_number}")
        expected, relative_name = match.groups()
        relative = Path(relative_name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"unsafe manifest path on line {line_number}")
        candidate = root / relative
        _reject_symlink_components(candidate, start=root)
        if not candidate.is_file():
            raise ValueError(f"manifest entry is not a regular file: {relative_name}")
        resolved_candidate = candidate.resolve(strict=True)
        try:
            resolved_candidate.relative_to(resolved_root)
        except ValueError as exc:
            raise ValueError(f"manifest path escapes data root: {relative_name}") from exc
        if _sha256(candidate).lower() != expected.lower():
            raise ValueError(f"manifest digest mismatch: {relative_name}")
        entries += 1
    if entries == 0:
        raise ValueError("licensed BADA manifest contains no files")
    return entries


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--forbid-root", type=Path, action="append", default=[])
    args = parser.parse_args()
    try:
        entries = validate_installation(
            args.root,
            args.manifest,
            forbidden_roots=tuple(args.forbid_root),
        )
    except (OSError, UnicodeError, ValueError) as exc:
        parser.exit(2, f"licensed BADA verification failed: {exc}\n")
    print(f"verified {entries} licensed BADA manifest entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
