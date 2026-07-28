#!/usr/bin/env python3
"""Replay normalized public observations and emit a raw-free aggregate evidence bundle."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

from Home.Simulation.civil_open_loop import CivilModel, ModelPolicy
from Home.Validation.civil_prediction import evaluate_civil_artifact
from Home.Validation.civil_statistics import build_civil_statistics


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    root = args.state_root.resolve(strict=True)
    normalized_candidates = [
        p
        for p in (root / "normalized" / args.source_id).glob("*/*/*")
        if (p / "metadata.json").is_file()
    ]
    segments = [
        p
        for p in (root / "derived/civil-flight-segments").glob("*")
        if (p / "metadata.json").is_file()
    ]
    if len(normalized_candidates) != 1 or len(segments) != 1:
        raise ValueError("exactly one normalized and segment artifact is required")
    normalized, segment = normalized_candidates[0], segments[0]
    mapping = {normalized.name: normalized}
    replay_meta = evaluate_civil_artifact(
        mapping,
        segment,
        root / "derived/civil-replay",
        [ModelPolicy(CivilModel(name)) for name in ("cv-gs", "cvvr", "ctrv-vr")],
    )
    replay = root / "derived/civil-replay" / replay_meta["contentKey"]
    statistics_meta = build_civil_statistics(
        replay,
        root / "derived/civil-statistics",
        normalized_artifacts=mapping,
        segment_artifact=segment,
    )
    statistics = root / "derived/civil-statistics" / statistics_meta["contentKey"] / "report.json"
    output = args.output
    if output.exists():
        raise ValueError("output already exists")
    copies = {
        f"normalized/{normalized.name}": normalized,
        "segments": segment,
        "replay": replay,
    }
    output.mkdir(parents=True)
    for relative, source in copies.items():
        shutil.copytree(source, output / relative)
    (output / "statistics").mkdir()
    shutil.copy2(statistics, output / "statistics/report.json")
    files = {}
    for path in sorted(p for p in output.rglob("*") if p.is_file()):
        relative = path.relative_to(output).as_posix()
        media = "application/json" if path.suffix == ".json" else "application/vnd.apache.parquet"
        files[relative] = {"sha256": sha256(path), "size": path.stat().st_size, "mediaType": media}
    inventory = [
        [name, item["size"], item["sha256"], item["mediaType"]]
        for name, item in sorted(files.items())
    ]
    digest = hashlib.sha256(json.dumps(inventory, separators=(",", ":")).encode()).hexdigest()
    manifest = {
        "schemaVersion": "trusted-observational-bundle-v2",
        "producer": {
            "repository": __import__("os").environ["GITHUB_REPOSITORY"],
            "workflow": ".github/workflows/nightly-public-evidence.yml",
            "runId": int(__import__("os").environ["GITHUB_RUN_ID"]),
            "headSha": __import__("os").environ["GITHUB_SHA"],
            "event": __import__("os").environ["GITHUB_EVENT_NAME"],
            "protectedIdentity": True,
        },
        "bundleSha256": digest,
        "files": files,
        "validationStatus": "validated",
        "statistics": "statistics/report.json",
        "civilReplay": "replay",
        "segmentArtifact": "segments",
        "normalizedArtifacts": {normalized.name: f"normalized/{normalized.name}"},
    }
    (output / "bundle-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    )
    print(digest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
