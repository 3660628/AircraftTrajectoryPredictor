#!/usr/bin/env python3
"""Build and verify the repository-local, non-distributable BADA data mirror."""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Iterable

SCHEMA_VERSION = 1
BUILDER = "scripts/build_bada_database.py"
PYBADA_URL = "https://github.com/NilsBarner/pybada"
PYBADA_COMMIT = "e0abd7216d2872d2bb1f8e88ab0545cede465d09"
PYBADA_VERSION = "0.1.7"
EXCLUDED_DIRS = {".git", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
EXCLUDED_FILES = {".DS_Store"}
EXCLUDED_GLOBS = ("*.pyc", "*.pyo")


@dataclass(frozen=True)
class Dataset:
    id: str
    family: str
    version: str
    source_id: str
    source_path: str
    target_path: str
    data_role: str
    version_evidence: dict[str, object]
    production_ready: bool
    license_status: str
    top_level_only: bool = False
    extra_source_path: str | None = None


DATASETS = (
    Dataset(
        "bada3-3.8.1-project-runtime", "BADA3", "3.8.1-project-declared",
        "project-runtime", "FlightDynamics/Home/Bada381DataFiles",
        "bada3/3.8.1-project-declared/project-runtime/data", "runtime-authority",
        {"type": "project-registry/declaration", "declaredVersion": "3.8.1", "evidenceComplete": False,
         "limitations": [
             "ReleaseSummary is absent",
             "a version-matched BADA.GPF is not established",
             "runtime-authority is the current project role only; production readiness, license status, and public release are not established",
         ]},
        False, "restricted-data-license-not-established", True,
        "FlightDynamics/Home/BadaAircraftPerformance/SYNONYM.NEW",
    ),
    Dataset(
        "bada3-3.11-kau-tbosim", "BADA3", "3.11", "kau-tbosim",
        "FlightDynamics/Home/Bada381DataFiles/ExternalDataLake/sources/kau-tbosim-980bc18/bada_311",
        "bada3/3.11/kau-tbosim/data", "reference-only",
        {"type": "ReleaseSummary", "evidenceComplete": True}, False,
        "restricted-data-license-not-established",
    ),
    Dataset(
        "bada3-3.12-bluesky-performance", "BADA3", "3.12", "bluesky-performance",
        "FlightDynamics/Home/Bada381DataFiles/ExternalDataLake/sources/bluesky-performance-54f15bc/BADA",
        "bada3/3.12/bluesky-performance/data", "reference-only",
        {"type": "ReleaseSummary", "evidenceComplete": True}, False,
        "restricted-data-license-not-established",
    ),
    Dataset(
        "bada3-3.16-pybada", "BADA3", "3.16", "pybada",
        "FlightDynamics/Home/Bada381DataFiles/PyBADAReference/repository/src/aircraft/BADA3/bada_316",
        "bada3/3.16/pybada/data", "cross-version-reference",
        {"type": "ReleaseSummary", "evidenceComplete": True}, False,
        "restricted-data-license-not-established",
    ),
    Dataset(
        "bada3-3.16-offisa-pybada", "BADA3", "3.16-offISA", "pybada",
        "FlightDynamics/Home/Bada381DataFiles/PyBADAReference/repository/src/aircraft/BADA3/bada_316_offISA",
        "bada3/3.16-offISA/pybada/data", "cross-version-reference",
        {
            "type": "derived-from-bada-3.16-layout",
            "evidenceComplete": False,
            "baselineEvidencePath": "../bada_316/ReleaseSummary",
            "limitations": [
                "bada_316_offISA has no ReleaseSummary of its own",
                "the sibling BADA 3.16 baseline ReleaseSummary plus checkout layout and directory naming provide provenance clues but do not independently prove the offISA version",
            ],
        }, False,
        "restricted-data-license-not-established",
    ),
    Dataset(
        "bada3-unknown-nasa-nats-libbada", "BADA3", "unknown", "nasa-nats-libbada",
        "FlightDynamics/Home/Bada381DataFiles/ExternalDataLake/sources/nasa-nats-aa221380/libbada",
        "bada3/unknown/nasa-nats-libbada/data", "reference-only",
        {"type": "unknown", "evidenceComplete": False,
         "limitations": ["No reliable BADA version evidence is asserted"]}, False,
        "restricted-data-license-not-established",
    ),
    Dataset(
        "bada4-dummy-pybada", "BADA4", "DUMMY", "pybada",
        "FlightDynamics/Home/Bada381DataFiles/PyBADAReference/repository/src/aircraft/BADA4/DUMMY",
        "bada4/DUMMY/pybada/data", "test-fixture",
        {"type": "directory-name", "declaredVersion": "DUMMY", "evidenceComplete": True}, False,
        "dummy-non-production; underlying-data-license-not-established",
    ),
    Dataset(
        "badah-dummy-pybada", "BADAH", "DUMMY", "pybada",
        "FlightDynamics/Home/Bada381DataFiles/PyBADAReference/repository/src/aircraft/BADAH/DUMMY",
        "badah/DUMMY/pybada/data", "test-fixture",
        {"type": "directory-name", "declaredVersion": "DUMMY", "evidenceComplete": True}, False,
        "dummy-non-production; underlying-data-license-not-established",
    ),
)


def _json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def _write_json(path: Path, value: object) -> None:
    path.write_bytes(_json_bytes(value))


def _is_generated(name: str, *, directory: bool) -> bool:
    if directory:
        return name in EXCLUDED_DIRS
    return name in EXCLUDED_FILES or any(fnmatch.fnmatch(name, pattern) for pattern in EXCLUDED_GLOBS)


def _check_regular_source(path: Path) -> None:
    if path.is_symlink():
        raise ValueError(f"symbolic links are forbidden: {path}")
    if not path.exists():
        raise FileNotFoundError(f"required source does not exist: {path}")


def _copy_recursive(source: Path, target: Path) -> None:
    _check_regular_source(source)
    if not source.is_dir():
        raise NotADirectoryError(source)
    target.mkdir(parents=True, exist_ok=True)
    with os.scandir(source) as entries:
        for entry in sorted(entries, key=lambda item: item.name):
            source_item = Path(entry.path)
            if entry.is_symlink():
                raise ValueError(f"symbolic links are forbidden: {source_item}")
            if entry.is_dir(follow_symlinks=False):
                if not _is_generated(entry.name, directory=True):
                    _copy_recursive(source_item, target / entry.name)
            elif entry.is_file(follow_symlinks=False):
                if not _is_generated(entry.name, directory=False):
                    shutil.copy2(source_item, target / entry.name, follow_symlinks=False)
            else:
                raise ValueError(f"unsupported source entry: {source_item}")


def _allowed_381_file(name: str) -> bool:
    upper = name.upper()
    return (
        Path(name).suffix.upper() in {".OPF", ".APF", ".PTD", ".PTF"}
        or upper in {"SYNONYM.NEW", "BADA.GPF", "RELEASESUMMARY"}
        or (upper.startswith("RELEASESUMMARY") and "." in name)
        or fnmatch.fnmatch(upper, "SYNONYM*.LST")
    )


def _copy_top_level_381(source: Path, target: Path) -> None:
    _check_regular_source(source)
    if not source.is_dir():
        raise NotADirectoryError(source)
    target.mkdir(parents=True, exist_ok=True)
    with os.scandir(source) as entries:
        for entry in sorted(entries, key=lambda item: item.name):
            source_item = Path(entry.path)
            if entry.is_symlink():
                raise ValueError(f"symbolic links are forbidden: {source_item}")
            if not _allowed_381_file(entry.name):
                continue
            if not entry.is_file(follow_symlinks=False):
                raise ValueError(f"allowed top-level entry is not a regular file: {source_item}")
            shutil.copy2(source_item, target / entry.name, follow_symlinks=False)


def _data_files(root: Path) -> list[Path]:
    if not root.is_dir():
        raise FileNotFoundError(f"data directory missing: {root}")
    files: list[Path] = []
    for directory, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(directory)
        for name in list(dirnames):
            child = current / name
            if child.is_symlink():
                raise ValueError(f"symbolic links are forbidden: {child}")
        for name in filenames:
            child = current / name
            if child.is_symlink():
                raise ValueError(f"symbolic links are forbidden: {child}")
            if not child.is_file():
                raise ValueError(f"unsupported data entry: {child}")
            files.append(child)
    return sorted(files, key=lambda path: path.relative_to(root).as_posix())


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _tree_summary(data_root: Path) -> dict[str, object]:
    files = _data_files(data_root)
    aggregate = hashlib.sha256()
    total = 0
    for path in files:
        relative = path.relative_to(data_root).as_posix()
        size = path.stat().st_size
        content_hash = _file_hash(path)
        total += size
        aggregate.update(relative.encode("utf-8"))
        aggregate.update(b"\0")
        aggregate.update(content_hash.encode("ascii"))
        aggregate.update(b"\n")
    return {
        "fileCount": len(files),
        "byteCount": total,
        "sha256Digest": aggregate.hexdigest(),
        "digestDefinition": "SHA-256 over each POSIX data-relative path, NUL, lowercase content SHA-256, LF; sorted by path",
    }


def _record(dataset: Dataset, summary: dict[str, object]) -> dict[str, object]:
    return {
        "id": dataset.id,
        "family": dataset.family,
        "version": dataset.version,
        "sourceId": dataset.source_id,
        "sourcePath": dataset.source_path,
        "targetPath": dataset.target_path,
        "dataRole": dataset.data_role,
        "versionEvidence": dataset.version_evidence,
        "productionReady": dataset.production_ready,
        "licenseStatus": dataset.license_status,
        **summary,
    }


def _readme() -> str:
    return """# BADADATAbase Local Restricted-Data Mirror

[English](#english) | [简体中文](#简体中文)

<a id="english"></a>
## English

`scripts/build_bada_database.py` generated this mirror from data in the repository checkout. It copied data, not pyBADA source code, and left the source paths unchanged.

### Evidence

- `bada3/3.8.1-project-declared/project-runtime/data` is the project's declared runtime set. It has no complete `ReleaseSummary` or established version-matched `BADA.GPF`. `dataRole=runtime-authority` records its use; `productionReady=false` records the incomplete evidence and release status.
- BADA 3.11, 3.12, 3.16, and 3.16-offISA are source-isolated references, not runtime replacements. offISA has no independent `ReleaseSummary`; its provenance derives from the pinned checkout's adjacent 3.16 summary and layout.
- NASA NATS libbada remains version `unknown` because the available evidence is insufficient.
- BADA4 and BADAH `DUMMY` directories are test data.

Inspect provenance, roles, evidence limits, counts, and tree digests in `MANIFEST.json` and each `metadata.json`. Verify all files with `CHECKSUMS.sha256`. These records do not validate model accuracy or readiness.

### License boundary

This directory grants no rights to public redistribution or use beyond the original licenses and the user's authorization. pyBADA's EUPL-1.2 license and amendment govern its code; they do not automatically cover accompanying or referenced BADA data. The project has not established the license status of every BADA or third-party dataset. Manifests and checksums document provenance and integrity; they are not license grants.

<a id="简体中文"></a>
## 简体中文

`scripts/build_bada_database.py` 从当前仓库已有数据生成此镜像。它只复制数据，不复制 pyBADA 源码，也不改动源路径。

### 证据

- `bada3/3.8.1-project-declared/project-runtime/data` 是项目声明的运行数据。它没有完整 `ReleaseSummary`，也没有已确认与版本匹配的 `BADA.GPF`。`dataRole=runtime-authority` 记录其用途；`productionReady=false` 记录证据与发布条件尚不完整。
- BADA 3.11、3.12、3.16 和 3.16-offISA 是按来源隔离的参考数据，不替代运行数据。offISA 没有独立 `ReleaseSummary`，其来源依据固定版本中相邻的 3.16 摘要和目录布局。
- NASA NATS libbada 的证据不足，版本保持 `unknown`。
- BADA4 和 BADAH 的 `DUMMY` 目录是测试数据。

来源、角色、证据限制、文件统计和目录摘要见 `MANIFEST.json` 及各 `metadata.json`；完整文件校验使用 `CHECKSUMS.sha256`。这些记录不证明模型精度或可发布状态。

### 许可边界

本目录不授予公开再分发权，也不授予超出原许可和使用者自身授权的用途。pyBADA 的 EUPL-1.2 许可及补充条款适用于其代码，不自动覆盖随附或引用的 BADA 数据。项目尚未确认所有 BADA 或第三方数据集的许可状态。清单和校验和只记录来源与完整性，不构成许可授予。
"""


def _license_readme() -> str:
    return """# 许可边界

`pybada-EUPL-1.2.txt` 和 `pybada-amendment.md` 原样复制自本地 pyBADA 上游镜像；它们许可 pyBADA 代码。本数据库不复制 pyBADA 源码。

这些条款不许可 BADA 性能数据、元数据或第三方数据。项目尚未确认各数据集的许可状态，因此不得据此声称数据可公开再分发。允许的用途以原提供方条款和使用者自身授权为准。
"""


def _copy_licenses(project_root: Path, output: Path) -> None:
    repository = project_root / "FlightDynamics/Home/Bada381DataFiles/PyBADAReference/repository"
    mappings = (
        (repository / "LICENCE.txt", output / "licenses/pybada-EUPL-1.2.txt"),
        (repository / "AMENDMENT_TO_EUPL_license.md", output / "licenses/pybada-amendment.md"),
    )
    (output / "licenses").mkdir(parents=True, exist_ok=True)
    (output / "licenses/README.md").write_text(_license_readme(), encoding="utf-8")
    for source, target in mappings:
        _check_regular_source(source)
        if not source.is_file():
            raise FileNotFoundError(f"required pyBADA license file missing: {source}")
        shutil.copy2(source, target, follow_symlinks=False)


def _write_checksums(output: Path) -> None:
    files = sorted(
        (path for path in output.rglob("*") if path.is_file() and path.name != "CHECKSUMS.sha256"),
        key=lambda path: path.relative_to(output).as_posix(),
    )
    lines = [f"{_file_hash(path)}  {path.relative_to(output).as_posix()}" for path in files]
    (output / "CHECKSUMS.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _paths_overlap(first: Path, second: Path) -> bool:
    return first == second or first in second.parents or second in first.parents


def _validate_output(project_root: Path, output: Path) -> None:
    if output == project_root:
        raise ValueError("output must not be the project root")
    for dataset in DATASETS:
        source = (project_root / dataset.source_path).resolve(strict=False)
        if _paths_overlap(output, source):
            raise ValueError(f"output overlaps source directory: {dataset.source_path}")
        if dataset.extra_source_path:
            extra = (project_root / dataset.extra_source_path).resolve(strict=False)
            if output == extra or output in extra.parents:
                raise ValueError(f"output contains source file: {dataset.extra_source_path}")


def _build_staging(project_root: Path, staging: Path) -> None:
    records: list[dict[str, object]] = []
    for dataset in DATASETS:
        source = project_root / dataset.source_path
        target = staging / dataset.target_path
        if dataset.top_level_only:
            _copy_top_level_381(source, target)
            assert dataset.extra_source_path
            extra = project_root / dataset.extra_source_path
            _check_regular_source(extra)
            if not extra.is_file():
                raise FileNotFoundError(extra)
            shutil.copy2(extra, target / extra.name, follow_symlinks=False)
        else:
            _copy_recursive(source, target)
        summary = _tree_summary(target)
        record = _record(dataset, summary)
        metadata = {"schemaVersion": SCHEMA_VERSION, **record}
        _write_json(target.parent / "metadata.json", metadata)
        records.append(record)

    (staging / "README.md").write_text(_readme(), encoding="utf-8")
    _copy_licenses(project_root, staging)
    manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAtUtc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "builder": BUILDER,
        "pyBADA": {"upstreamUrl": PYBADA_URL, "commit": PYBADA_COMMIT, "version": PYBADA_VERSION},
        "datasets": records,
        "summary": {
            "datasetCount": len(records),
            "fileCount": sum(int(item["fileCount"]) for item in records),
            "byteCount": sum(int(item["byteCount"]) for item in records),
        },
    }
    _write_json(staging / "MANIFEST.json", manifest)
    _write_checksums(staging)


def build(project_root: Path, output: Path) -> None:
    project_root = project_root.resolve(strict=True)
    output = output.resolve(strict=False)
    _validate_output(project_root, output)
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{output.name}.build-", dir=output.parent))
    backup: Path | None = None
    try:
        _build_staging(project_root, staging)
        verify(staging)
        if output.exists():
            if output.is_symlink() or not output.is_dir():
                raise ValueError(f"existing output is not a regular directory: {output}")
            backup = Path(tempfile.mkdtemp(prefix=f".{output.name}.backup-", dir=output.parent))
            backup.rmdir()
            os.replace(output, backup)
        try:
            os.replace(staging, output)
        except BaseException:
            if backup is not None:
                os.replace(backup, output)
                backup = None
            raise
        if backup is not None:
            shutil.rmtree(backup)
            backup = None
    finally:
        if staging.exists():
            shutil.rmtree(staging)
        if backup is not None and backup.exists() and not output.exists():
            os.replace(backup, output)


def _load_json(path: Path) -> dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read valid JSON: {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return value


def _verify_checksums(output: Path) -> None:
    checksum_path = output / "CHECKSUMS.sha256"
    lines = checksum_path.read_text(encoding="utf-8").splitlines()
    expected_paths: list[str] = []
    for line in lines:
        digest, separator, relative = line.partition("  ")
        if not separator or len(digest) != 64 or PurePosixPath(relative).is_absolute() or ".." in PurePosixPath(relative).parts:
            raise ValueError(f"invalid checksum entry: {line!r}")
        path = output.joinpath(*PurePosixPath(relative).parts)
        if not path.is_file() or path.is_symlink() or _file_hash(path) != digest:
            raise ValueError(f"checksum mismatch: {relative}")
        expected_paths.append(relative)
    if expected_paths != sorted(expected_paths) or len(expected_paths) != len(set(expected_paths)):
        raise ValueError("checksum paths are not unique and stably sorted")
    actual_paths = sorted(
        path.relative_to(output).as_posix()
        for path in output.rglob("*")
        if path.is_file() and path.name != "CHECKSUMS.sha256"
    )
    if expected_paths != actual_paths:
        raise ValueError("CHECKSUMS.sha256 does not cover every database file")


def verify(output: Path) -> None:
    output = output.resolve(strict=True)
    if output.is_symlink() or not output.is_dir():
        raise ValueError("output must be a regular directory")
    manifest = _load_json(output / "MANIFEST.json")
    records = manifest.get("datasets")
    if manifest.get("schemaVersion") != SCHEMA_VERSION or not isinstance(records, list):
        raise ValueError("unsupported or malformed MANIFEST.json")
    configured = {dataset.id: dataset for dataset in DATASETS}
    if {item.get("id") for item in records if isinstance(item, dict)} != set(configured):
        raise ValueError("manifest dataset IDs do not match builder configuration")
    total_files = 0
    total_bytes = 0
    for raw_record in records:
        if not isinstance(raw_record, dict):
            raise ValueError("manifest dataset record must be an object")
        dataset = configured[str(raw_record["id"])]
        target = output / dataset.target_path
        summary = _tree_summary(target)
        expected = _record(dataset, summary)
        if raw_record != expected:
            raise ValueError(f"manifest dataset mismatch: {dataset.id}")
        metadata = _load_json(target.parent / "metadata.json")
        if metadata != {"schemaVersion": SCHEMA_VERSION, **expected}:
            raise ValueError(f"metadata mismatch: {dataset.id}")
        total_files += int(summary["fileCount"])
        total_bytes += int(summary["byteCount"])
    expected_summary = {"datasetCount": len(DATASETS), "fileCount": total_files, "byteCount": total_bytes}
    if manifest.get("summary") != expected_summary:
        raise ValueError("manifest summary mismatch")
    _verify_checksums(output)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify-only", action="store_true")
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    project_root = args.project_root.resolve(strict=False)
    output = (args.output if args.output is not None else project_root / "BADADATAbase").resolve(strict=False)
    try:
        _validate_output(project_root, output)
        if args.verify_only:
            verify(output)
            print(f"verified: {output}")
        else:
            build(project_root, output)
            print(f"built and verified: {output}")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
