"""Scan the configured BADA sources and atomically emit a portable strict-JSON report."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

from Home.Research import BadaDataRegistry, defaultBadaSources


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project-root",
        type=Path,
        default=Path.cwd(),
        help="repository root (default: current working directory)",
    )
    parser.add_argument("--output", required=True, type=Path)
    return parser


def _portable_report(registry: BadaDataRegistry, project_root: Path) -> dict[str, object]:
    root = project_root.expanduser().resolve(strict=True)
    report = registry.toDict()
    sources = report["sources"]
    if not isinstance(sources, list):
        raise TypeError("registry sources must be a list")
    for source in sources:
        if not isinstance(source, dict) or not isinstance(source.get("root"), str):
            raise TypeError("registry source root must be a string")
        source_root = Path(source["root"]).resolve(strict=True)
        try:
            source["root"] = source_root.relative_to(root).as_posix()
        except ValueError as exc:
            raise ValueError(f"source root is outside project root: {source_root}") from exc

    per_source = []
    for descriptor in registry.listSources():
        files = registry.filesFor(descriptor.sourceId, descriptor.family, descriptor.version)
        coverage = registry.aircraftCoverage(
            descriptor.sourceId, descriptor.family, descriptor.version
        )
        per_source.append(
            {
                "sourceId": descriptor.sourceId,
                "family": descriptor.family,
                "version": descriptor.version,
                "role": descriptor.role,
                "dummyOnly": descriptor.dummyOnly,
                "recursive": descriptor.recursive,
                "fileCount": len(files),
                "aircraftCount": len(coverage),
                "kindCounts": dict(sorted(Counter(record.kind for record in files).items())),
            }
        )
    report["summary"] = {
        "sources": per_source,
        "exactDuplicateGroupCount": len(registry.duplicateGroups()),
        "conflictCount": len(registry.conflicts()),
    }
    return report


def _atomic_write(output: Path, payload: str) -> None:
    output = output.expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{output.name}.", dir=output.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, output)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        project_root = args.project_root.expanduser().resolve(strict=True)
        registry = BadaDataRegistry.scan(defaultBadaSources(project_root))
        report = _portable_report(registry, project_root)
        payload = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        _atomic_write(args.output, payload)
    except (OSError, TypeError, ValueError) as exc:
        print(f"BADA data registry validation failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
