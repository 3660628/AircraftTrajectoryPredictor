#!/usr/bin/env python3
"""Validate a trusted observational bundle manifest and run the scientific claim gate."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from scripts.check_scientific_claim import main as check_scientific_claim

SCHEMA_VERSION = "trusted-observational-bundle-v1"


def _load_relative(root: Path, value: object, *, field: str, directory: bool) -> Path:
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        raise ValueError(f"{field} must be a non-empty relative path")
    candidate = (root / value).resolve(strict=True)
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"{field} escapes the trusted bundle") from exc
    if candidate.is_dir() is not directory:
        expected = "directory" if directory else "file"
        raise ValueError(f"{field} must identify a {expected}")
    return candidate


def claim_arguments(bundle: Path) -> list[str]:
    """Build a complete, path-safe check_scientific_claim argument list."""
    root = bundle.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("trusted bundle must be a directory")
    manifest_path = root / "bundle-manifest.json"
    manifest: Any = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or set(manifest) != {
        "schemaVersion",
        "statistics",
        "civilReplay",
        "segmentArtifact",
        "normalizedArtifacts",
    }:
        raise ValueError("trusted bundle manifest has unexpected fields")
    if manifest["schemaVersion"] != SCHEMA_VERSION:
        raise ValueError("unsupported trusted bundle schema")
    mappings = manifest["normalizedArtifacts"]
    if not isinstance(mappings, dict) or not mappings:
        raise ValueError("normalizedArtifacts must be a non-empty object")

    statistics = _load_relative(root, manifest["statistics"], field="statistics", directory=False)
    replay = _load_relative(root, manifest["civilReplay"], field="civilReplay", directory=True)
    segments = _load_relative(
        root, manifest["segmentArtifact"], field="segmentArtifact", directory=True
    )
    arguments = [
        "--claim",
        "observational-validation",
        "--statistics",
        str(statistics),
        "--civil-replay",
        str(replay),
        "--segment-artifact",
        str(segments),
    ]
    for key, relative in sorted(mappings.items()):
        if (
            not isinstance(key, str)
            or len(key) != 64
            or any(character not in "0123456789abcdef" for character in key)
        ):
            raise ValueError("normalized artifact keys must be lowercase SHA-256 values")
        artifact = _load_relative(
            root, relative, field=f"normalizedArtifacts[{key}]", directory=True
        )
        if artifact.name != key:
            raise ValueError("normalized artifact path basename must match its content key")
        arguments.extend(("--normalized-map", f"{key}={artifact}"))
    return arguments


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        arguments = claim_arguments(args.bundle)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        text = json.dumps(
            {
                "softwareRelease": "pass",
                "scientificClaim": "insufficient",
                "limitations": [str(exc)],
            },
            indent=2,
            sort_keys=True,
        ) + "\n"
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
        print(text, end="")
        return 2
    return check_scientific_claim([*arguments, "--output", str(args.output)])


if __name__ == "__main__":
    raise SystemExit(main())
