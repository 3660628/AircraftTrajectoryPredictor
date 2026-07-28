#!/usr/bin/env python3
"""Validate a trusted observational bundle manifest and run the scientific claim gate."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from scripts.check_scientific_claim import main as check_scientific_claim

SCHEMA_VERSION = "trusted-observational-bundle-v2"
_HEX64 = re.compile(r"[0-9a-f]{64}")
_HEAD_SHA = re.compile(r"[0-9a-f]{40}")
_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_WORKFLOW = ".github/workflows/nightly-public-evidence.yml"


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


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _bundle_digest(root: Path, files: dict[str, object]) -> str:
    inventory = []
    for relative, metadata in sorted(files.items()):
        if not isinstance(metadata, dict) or set(metadata) != {"sha256", "size", "mediaType"}:
            raise ValueError("bundle file metadata is invalid")
        path = _load_relative(root, relative, field=f"files[{relative}]", directory=False)
        if (
            not _HEX64.fullmatch(str(metadata["sha256"]))
            or not isinstance(metadata["size"], int)
            or metadata["size"] < 0
            or not isinstance(metadata["mediaType"], str)
            or "/" not in metadata["mediaType"]
            or path.stat().st_size != metadata["size"]
            or _sha256(path) != metadata["sha256"]
        ):
            raise ValueError(f"bundle file digest/metadata mismatch: {relative}")
        inventory.append([relative, metadata["size"], metadata["sha256"], metadata["mediaType"]])
    return hashlib.sha256(json.dumps(inventory, separators=(",", ":")).encode()).hexdigest()


def claim_arguments(
    bundle: Path,
    *,
    expected_repository: str,
    expected_run_id: int,
    expected_head_sha: str,
    expected_bundle_sha256: str,
) -> list[str]:
    """Validate externally supplied producer identity and build claim arguments."""
    root = bundle.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("trusted bundle must be a directory")
    manifest_path = root / "bundle-manifest.json"
    manifest: Any = json.loads(manifest_path.read_text(encoding="utf-8"))
    required = {
        "schemaVersion",
        "producer",
        "bundleSha256",
        "files",
        "validationStatus",
        "statistics",
        "civilReplay",
        "segmentArtifact",
        "normalizedArtifacts",
    }
    if not isinstance(manifest, dict) or set(manifest) != required:
        raise ValueError("trusted bundle manifest has unexpected fields")
    if manifest["schemaVersion"] != SCHEMA_VERSION:
        raise ValueError("unsupported trusted bundle schema")
    producer = manifest["producer"]
    if not isinstance(producer, dict) or set(producer) != {
        "repository",
        "workflow",
        "runId",
        "headSha",
        "event",
        "protectedIdentity",
    }:
        raise ValueError("producer identity is invalid")
    if (
        not _REPOSITORY.fullmatch(expected_repository)
        or not _HEAD_SHA.fullmatch(expected_head_sha)
        or not _HEX64.fullmatch(expected_bundle_sha256)
        or producer
        != {
            "repository": expected_repository,
            "workflow": _WORKFLOW,
            "runId": expected_run_id,
            "headSha": expected_head_sha,
            "event": producer.get("event"),
            "protectedIdentity": True,
        }
        or producer["event"] not in {"schedule", "workflow_dispatch"}
    ):
        raise ValueError("producer identity does not match trusted workflow inputs")
    if manifest["validationStatus"] != "validated":
        raise ValueError("acquisition-only bundle cannot satisfy a validation claim")
    files = manifest["files"]
    if not isinstance(files, dict) or not files:
        raise ValueError("bundle files must be a non-empty object")
    actual_digest = _bundle_digest(root, files)
    if actual_digest != manifest["bundleSha256"] or actual_digest != expected_bundle_sha256:
        raise ValueError("top-level bundle digest mismatch")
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
        if not isinstance(key, str) or not _HEX64.fullmatch(key):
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
    parser.add_argument("--expected-repository", required=True)
    parser.add_argument("--expected-run-id", type=int, required=True)
    parser.add_argument("--expected-head-sha", required=True)
    parser.add_argument("--expected-bundle-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        arguments = claim_arguments(
            args.bundle,
            expected_repository=args.expected_repository,
            expected_run_id=args.expected_run_id,
            expected_head_sha=args.expected_head_sha,
            expected_bundle_sha256=args.expected_bundle_sha256,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        text = (
            json.dumps(
                {
                    "softwareRelease": "pass",
                    "scientificClaim": "insufficient",
                    "limitations": [str(exc)],
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
        print(text, end="")
        return 2
    return check_scientific_claim([*arguments, "--output", str(args.output)])


if __name__ == "__main__":
    raise SystemExit(main())
