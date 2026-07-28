#!/usr/bin/env python3
"""Validate release archives and tracked paths against one content policy."""

from __future__ import annotations

import argparse
import fnmatch
import re
import stat
import subprocess
import tarfile
import unicodedata
import zipfile
from pathlib import Path, PurePosixPath

BADA_NAMES = {"synonym.new", "bada.gpf", "releasesummary"}
BADA_SUFFIXES = {".opf", ".apf", ".ptd", ".ptf", ".gpf"}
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
BACKUP_SUFFIXES = {".bu", ".bak", ".backup", ".old", ".orig", ".tmp"}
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
    "resultsfiles",
}
LOCAL_SCENARIO_PATTERN = re.compile(r"(^|/)(scenarios|scenario-cache)(/|$)")
WINDOWS_ABSOLUTE_PATTERN = re.compile(r"^[A-Za-z]:")

def _normalize_member_name(name: str) -> tuple[str | None, str | None]:
    """Return a stable policy key, or a non-sensitive rejection reason."""
    if "\x00" in name:
        return None, "NUL byte"
    if "\\" in name:
        return None, "non-POSIX separator"
    if name.startswith("/") or WINDOWS_ABSOLUTE_PATTERN.match(name):
        return None, "absolute path"
    stripped = name[:-1] if name.endswith("/") else name
    if not stripped:
        return None, "empty path"
    parts = stripped.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        return None, "empty, dot, or parent component"
    key = "/".join(unicodedata.normalize("NFC", part).casefold() for part in parts)
    return key, None


def _zip_entries(path: Path) -> tuple[list[str], list[str]]:
    names: list[str] = []
    errors: list[str] = []
    with zipfile.ZipFile(path) as archive:
        for member in archive.infolist():
            mode = member.external_attr >> 16
            kind = stat.S_IFMT(mode)
            if kind and not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                errors.append("contains a non-regular archive entry")
            names.append(member.filename)
    return names, errors


def _tar_entries(path: Path) -> tuple[list[str], list[str]]:
    names: list[str] = []
    errors: list[str] = []
    with tarfile.open(path, "r:gz") as archive:
        for member in archive.getmembers():
            if not (member.isfile() or member.isdir()):
                errors.append("contains a link, device, FIFO, or other non-regular entry")
            names.append(member.name)
    return names, errors


def archive_entries(path: Path) -> tuple[list[str], list[str]]:
    if path.suffix == ".whl":
        return _zip_entries(path)
    if path.name.endswith(".tar.gz"):
        return _tar_entries(path)
    raise ValueError(f"unsupported distribution artifact type: {path.suffix}")


def archive_names(path: Path) -> set[str]:
    """Compatibility helper returning names only; validation uses archive_entries."""
    names, _ = archive_entries(path)
    return set(names)


def _is_bada_payload(path: PurePosixPath) -> bool:
    basename = path.name.casefold()
    return (
        basename in BADA_NAMES
        or basename.startswith("releasesummary.")
        or fnmatch.fnmatch(basename, "synonym*.lst")
        or path.suffix.casefold() in BADA_SUFFIXES
    )


def _is_forbidden(name: str) -> bool:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    parts = {part.casefold() for part in path.parts}
    basename = path.name
    suffix = path.suffix.casefold()
    if _is_bada_payload(path):
        return True
    if suffix in WEATHER_SUFFIXES or suffix in DATABASE_SUFFIXES or suffix in UAS_DATA_SUFFIXES:
        return True
    if suffix in BACKUP_SUFFIXES:
        return True
    if parts & FORBIDDEN_COMPONENTS:
        return True
    if "cache" in basename.casefold() and suffix in {".json", ".bin", ".pkl", ".pickle"}:
        return True
    if LOCAL_SCENARIO_PATTERN.search(normalized):
        lower_parts = tuple(part.casefold() for part in path.parts)
        is_packaged_example = any(
            lower_parts[index : index + 2] == ("examples", "scenarios")
            for index in range(len(lower_parts) - 1)
        )
        if not is_packaged_example:
            return True
    return False


def scan_names(names: list[str] | set[str]) -> tuple[list[str], list[str]]:
    """Apply path safety and release-content policy without exposing member names."""
    errors: list[str] = []
    safe_names: list[str] = []
    seen: set[str] = set()
    invalid_reasons: set[str] = set()
    duplicates = 0
    forbidden = 0
    for name in names:
        key, reason = _normalize_member_name(name)
        if reason:
            invalid_reasons.add(reason)
            continue
        assert key is not None
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        safe_names.append(name[:-1] if name.endswith("/") else name)
        if _is_forbidden(name):
            forbidden += 1
    if invalid_reasons:
        errors.append("contains unsafe member paths: " + ", ".join(sorted(invalid_reasons)))
    if duplicates:
        errors.append(f"contains {duplicates} normalized duplicate member(s)")
    if forbidden:
        errors.append(f"contains {forbidden} private/generated/backup member(s)")
    return safe_names, errors


def validate_repository_paths(paths: list[str] | set[str]) -> list[str]:
    """Validate tracked repository paths against the release-content policy."""
    _, errors = scan_names(paths)
    return errors


def validate(path: Path) -> list[str]:
    names, errors = archive_entries(path)
    safe_names, policy_errors = scan_names(names)
    errors.extend(policy_errors)
    basenames = {PurePosixPath(name).name for name in safe_names}
    missing = sorted(REQUIRED_BASENAMES - basenames)
    if missing:
        errors.append("missing license notices: " + ", ".join(missing))
    required_paths = {
        "Home/Scenarios/schema/scenario-v1.schema.json",
        "Home/Scenarios/schema/scenario-v2.schema.json",
        STATIC_INDEX,
    }
    if path.name.endswith(".tar.gz"):
        required_paths = REQUIRED_PATH_SUFFIXES | {STATIC_INDEX}
    missing_paths = sorted(
        suffix for suffix in required_paths if not any(name.endswith(suffix) for name in safe_names)
    )
    if missing_paths:
        errors.append("missing required release assets: " + ", ".join(missing_paths))
    if any("/xlrd/" in f"/{name}/" or "/xlwt/" in f"/{name}/" for name in safe_names):
        errors.append("contains removed bundled xlrd/xlwt code")
    return errors


def tracked_paths(repository: Path = Path.cwd()) -> list[str]:
    """Return tracked paths without shell parsing or lossy newline splitting."""
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=repository,
        check=True,
        capture_output=True,
    )
    paths = [
        path.decode("utf-8", errors="surrogateescape")
        for path in result.stdout.split(b"\0")
        if path
    ]
    return [path for path in paths if (repository / path).exists()]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("artifacts", nargs="*", type=Path)
    parser.add_argument(
        "--tracked-tree",
        action="store_true",
        help="also validate paths tracked by Git in the current repository",
    )
    args = parser.parse_args()
    if not args.artifacts and not args.tracked_tree:
        parser.error("provide at least one artifact or --tracked-tree")

    failed = False
    checks: list[tuple[str, list[str]]] = []
    if args.tracked_tree:
        checks.append(("tracked-tree", validate_repository_paths(tracked_paths())))
    checks.extend((artifact.name, validate(artifact)) for artifact in args.artifacts)
    for label, errors in checks:
        if errors:
            failed = True
            for error in errors:
                print(f"{label}: ERROR: {error}")
        else:
            print(f"{label}: OK")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
