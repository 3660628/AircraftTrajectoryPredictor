#!/usr/bin/env python3
"""Separate package release readiness from evidence-backed scientific claims."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from Home.Validation.civil_statistics import verify_civil_statistics

CLAIMS_WITHOUT_EVIDENCE = {"none", "development"}


def _load(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def check_claim(claim: str, *, statistics: Path | None = None, replay: Path | None = None, normalized_artifacts: dict[str, Path] | None = None, segment_artifact: Path | None = None) -> dict[str, Any]:
    if claim in CLAIMS_WITHOUT_EVIDENCE:
        return {
            "softwareRelease": "pass",
            "scientificClaim": "not-claimed" if claim == "none" else "development-only",
            "limitations": [
                "Software packaging is not evidence of observational validation.",
                "No release-grade scientific claim was requested.",
            ],
        }
    if claim != "observational-validation":
        raise ValueError(f"unsupported scientific claim: {claim}")
    if statistics is None or replay is None:
        raise ValueError("observational-validation requires --statistics and --civil-replay")

    if not normalized_artifacts or segment_artifact is None:
        raise ValueError("observational-validation requires explicit normalized artifact mappings and segment artifact")
    report = verify_civil_statistics(statistics, replay_artifact=replay, normalized_artifacts=normalized_artifacts, segment_artifact=segment_artifact)
    acceptance = report.get("performanceAcceptance", {})
    if acceptance.get("status") != "established":
        raise ValueError("performance acceptance thresholds are not established")
    if report.get("decision", {}).get("status") != "pass":
        raise ValueError("all established performance gates must pass")
    return {"softwareRelease": "pass", "scientificClaim": "validated", "limitations": []}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claim", choices=["none", "development", "observational-validation"], default="none")
    parser.add_argument("--statistics", type=Path)
    parser.add_argument("--civil-replay", type=Path)
    parser.add_argument("--normalized-map", action="append", default=[], metavar="CONTENT_KEY=PATH")
    parser.add_argument("--segment-artifact", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        mappings = {}
        for value in args.normalized_map:
            key, separator, path = value.partition("=")
            if not separator or key in mappings:
                raise ValueError("--normalized-map requires unique CONTENT_KEY=PATH")
            mappings[key] = Path(path)
        result = check_claim(args.claim, statistics=args.statistics, replay=args.civil_replay, normalized_artifacts=mappings or None, segment_artifact=args.segment_artifact)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        result = {"softwareRelease": "pass", "scientificClaim": "insufficient", "limitations": [str(exc)]}
        text = json.dumps(result, indent=2, sort_keys=True) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding="utf-8")
        print(text, end="")
        return 2
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
