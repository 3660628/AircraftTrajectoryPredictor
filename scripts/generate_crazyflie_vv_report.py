#!/usr/bin/env python3
"""Generate Crazyflie V&V only from verified manifests and evaluator outputs."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import tempfile
from pathlib import Path

from Home.UAS.Calibration.replay import ReplaySpecification, trusted_replay
from Home.UAS.Observational.evaluation import (
    THRESHOLD_VERSION,
    EvidenceRecord,
    observational_verdict,
)


def strict_load(path):
    def hook(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                raise ValueError(f"duplicate JSON key: {key}")
            out[key] = value
        return out

    value = json.loads(
        Path(path).read_text(encoding="utf-8"),
        object_pairs_hook=hook,
        parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)),
    )

    def check(x):
        if isinstance(x, float) and not math.isfinite(x):
            raise ValueError("non-finite JSON")
        if isinstance(x, dict):
            for y in x.values():
                check(y)
        elif isinstance(x, list):
            for y in x:
                check(y)

    check(value)
    return value


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verified_manifest(path):
    value = strict_load(path)
    if value.get("schema_version") != "crazyflie-observational-run-v1" or set(value) != {
        "schema_version",
        "dataset_id",
        "platform_id",
        "evidence_level",
        "independent",
        "domain",
        "split",
        "run_group",
        "normalized_artifact",
        "normalized_sha256",
        "threshold_version",
        "limitations",
    }:
        raise ValueError("invalid run manifest")
    artifact = (Path(path).parent / value["normalized_artifact"]).resolve()
    if (
        Path(path).parent.resolve() not in artifact.parents
        or digest(artifact) != value["normalized_sha256"]
    ):
        raise ValueError("normalized artifact hash mismatch")
    if value["threshold_version"] != THRESHOLD_VERSION:
        raise ValueError("threshold version mismatch")
    return value, artifact


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", action="append", default=[], type=Path)
    parser.add_argument("--evaluation", action="append", default=[], type=Path)
    parser.add_argument("--output", required=True, type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--replay", type=Path)
    source.add_argument("--base", type=Path)
    parser.add_argument("--overlay", type=Path)
    parser.add_argument("--numerical-artifact", type=Path)
    parser.add_argument("--seed", type=int, default=1729)
    args = parser.parse_args(argv)
    if args.replay:
        specification, root = ReplaySpecification.load(args.replay)
    else:
        if args.overlay is None:
            parser.error("--base requires --overlay")
        specification = ReplaySpecification(
            base=str(args.base),
            overlay=str(args.overlay),
            artifact=str(args.numerical_artifact) if args.numerical_artifact else None,
            seed=args.seed,
        )
        root = Path(".")
    claimed = strict_load(args.numerical_artifact) if args.numerical_artifact else None
    numerical = trusted_replay(specification, root, claimed_artifact=claimed)
    if len(args.manifest) != len(args.evaluation):
        raise ValueError("one evaluation per manifest required")
    records = []
    runs = []
    for manifest_path, evaluation_path in zip(args.manifest, args.evaluation):
        m, artifact = verified_manifest(manifest_path)
        e = strict_load(evaluation_path)
        if (
            set(e)
            != {
                "schema_version",
                "dataset_id",
                "threshold_version",
                "metrics",
                "thresholds",
                "measurement_floors",
                "verdict",
                "limitations",
            }
            or e["schema_version"] != "crazyflie-observational-evaluation-v1"
            or e["dataset_id"] != m["dataset_id"]
            or e["threshold_version"] != THRESHOLD_VERSION
            or e["verdict"] not in {"pass", "fail", "insufficient"}
        ):
            raise ValueError("invalid evaluator output")
        passed = e["verdict"] == "pass"
        records.append(
            EvidenceRecord(
                m["dataset_id"],
                m["evidence_level"],
                m["platform_id"],
                m["domain"],
                m["split"],
                m["run_group"],
                bool(m["independent"]),
                passed,
            )
        )
        runs.append(
            {
                "manifest_sha256": digest(manifest_path),
                "evaluation_sha256": digest(evaluation_path),
                "normalized_sha256": digest(artifact),
                "manifest": m,
                "evaluation": e,
            }
        )
    verdict = observational_verdict(records)
    limitations = sorted(
        {
            item
            for run in runs
            for item in run["manifest"]["limitations"] + run["evaluation"]["limitations"]
        }
    )
    report = {
        "schema_version": "crazyflie-vv-report-v1",
        "platform_id": "crazyflie_2_1_public_v1",
        "threshold_version": THRESHOLD_VERSION,
        "verdicts": {
            **verdict,
            "numerical": numerical["verdict"],
            "verification": "pass"
            if all(gate["passed"] for gate in numerical["gates"].values())
            else "fail",
            "overall": "pass"
            if (numerical["verdict"] == "pass" and verdict.get("observational") == "pass")
            else "insufficient"
            if verdict.get("observational") == "insufficient"
            else "fail",
        },
        "numerical": {
            "trust_mode": "trusted-replay",
            "artifact_digest": numerical["artifact_digest"],
            "evaluator_version": numerical["evaluator_version"],
            "evaluator_config": numerical["evaluator_config"],
            "required_gates": numerical["gates"],
            "input_hashes": numerical["input_hashes"],
        },
        "runs": runs,
        "limitations": limitations,
        "raw_data_embedded": False,
    }
    content = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=args.output.parent, prefix=".crazyflie-vv-")
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
