#!/usr/bin/env python3
"""Validate wheel and sdist contents for release-policy compliance."""

from __future__ import annotations

import argparse
import tarfile
import zipfile
from pathlib import Path

BADA_NAMES = {"SYNONYM.NEW"}
BADA_SUFFIXES = {".OPF", ".APF", ".PTD", ".PTF"}
REQUIRED_BASENAMES = {"LICENSE", "THIRD_PARTY_NOTICES"}


def archive_names(path: Path) -> set[str]:
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as archive:
            return set(archive.namelist())
    if path.name.endswith(".tar.gz"):
        with tarfile.open(path, "r:gz") as archive:
            return set(archive.getnames())
    raise ValueError(f"unsupported distribution artifact: {path}")


def validate(path: Path) -> list[str]:
    names = archive_names(path)
    errors: list[str] = []
    forbidden = sorted(
        name for name in names
        if Path(name).name in BADA_NAMES or Path(name).suffix.upper() in BADA_SUFFIXES
    )
    if forbidden:
        errors.append(f"contains excluded BADA data: {', '.join(forbidden)}")
    basenames = {Path(name).name for name in names}
    missing = sorted(REQUIRED_BASENAMES - basenames)
    if missing:
        errors.append(f"missing license notices: {', '.join(missing)}")
    if any("/xlrd/" in f"/{name}/" or "/xlwt/" in f"/{name}/" for name in names):
        errors.append("contains removed bundled xlrd/xlwt code")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("artifacts", nargs="+", type=Path)
    args = parser.parse_args()
    failed = False
    for artifact in args.artifacts:
        errors = validate(artifact)
        if errors:
            failed = True
            for error in errors:
                print(f"{artifact}: ERROR: {error}")
        else:
            print(f"{artifact}: OK")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
