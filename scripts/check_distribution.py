#!/usr/bin/env python3
"""Validate wheel and sdist contents for release-policy compliance."""

from __future__ import annotations

import argparse
import re
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

BADA_NAMES = {"SYNONYM.NEW"}
BADA_SUFFIXES = {".OPF", ".APF", ".PTD", ".PTF"}
WEATHER_SUFFIXES = {".grib", ".grib2", ".grb", ".nc", ".nc4", ".netcdf", ".zarr"}
DATABASE_SUFFIXES = {".sqlite", ".sqlite3", ".db", ".db-wal", ".db-shm"}
UAS_DATA_SUFFIXES = {
    ".tif",
    ".tiff",
    ".geotiff",
    ".h5",
    ".hdf5",
    ".hdf",
    ".ulg",
    ".bag",
    ".mcap",
    ".binlog",
    ".telemetry",
}
REQUIRED_BASENAMES = {"LICENSE", "THIRD_PARTY_NOTICES", "DATA_LICENSE.md"}
STATIC_INDEX = "Home/static/index.html"
REQUIRED_PATH_SUFFIXES = {
    "Home/Scenarios/schema/scenario-v1.schema.json",
    "Home/Scenarios/schema/scenario-v2.schema.json",
    "examples/scenarios/toulouse-orly.json",
    "docs/TUTORIAL.md",
    "docs/TUTORIAL.zh-CN.md",
}
FORBIDDEN_COMPONENTS = {
    "node_modules",
    "dist",
    ".omc",
    ".weather-cache",
    "weather-cache",
    "raw",
    "normalized",
    "overlays",
    "uas-public-data",
    "publicdata",
    "badadatabase",
}
LOCAL_SCENARIO_PATTERN = re.compile(r"(^|/)(scenarios|scenario-cache)(/|$)")


def archive_names(path: Path) -> set[str]:
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as archive:
            return set(archive.namelist())
    if path.name.endswith(".tar.gz"):
        with tarfile.open(path, "r:gz") as archive:
            return set(archive.getnames())
    raise ValueError(f"unsupported distribution artifact: {path}")


def _is_forbidden(name: str) -> bool:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    parts = {part.lower() for part in path.parts}
    basename = path.name
    suffix = path.suffix.lower()
    if basename in BADA_NAMES or path.suffix.upper() in BADA_SUFFIXES:
        return True
    if suffix in WEATHER_SUFFIXES or suffix in DATABASE_SUFFIXES or suffix in UAS_DATA_SUFFIXES:
        return True
    if parts & FORBIDDEN_COMPONENTS:
        return True
    if "cache" in basename.lower() and suffix in {".json", ".bin", ".pkl", ".pickle"}:
        return True
    if LOCAL_SCENARIO_PATTERN.search(normalized):
        lower_parts = tuple(part.lower() for part in path.parts)
        is_packaged_example = any(
            lower_parts[index : index + 2] == ("examples", "scenarios")
            for index in range(len(lower_parts) - 1)
        )
        if not is_packaged_example:
            return True
    return False


def validate(path: Path) -> list[str]:
    names = archive_names(path)
    errors: list[str] = []
    forbidden = sorted(name for name in names if _is_forbidden(name))
    if forbidden:
        errors.append(f"contains private/generated runtime data: {', '.join(forbidden)}")
    basenames = {PurePosixPath(name).name for name in names}
    missing = sorted(REQUIRED_BASENAMES - basenames)
    if missing:
        errors.append(f"missing license notices: {', '.join(missing)}")
    required_paths = {
        "Home/Scenarios/schema/scenario-v1.schema.json",
        "Home/Scenarios/schema/scenario-v2.schema.json",
        STATIC_INDEX,
    }
    if path.name.endswith(".tar.gz"):
        required_paths = REQUIRED_PATH_SUFFIXES | {STATIC_INDEX}
    missing_paths = sorted(
        suffix
        for suffix in required_paths
        if not any(name.replace("\\", "/").endswith(suffix) for name in names)
    )
    if missing_paths:
        errors.append(f"missing required release assets: {', '.join(missing_paths)}")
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
