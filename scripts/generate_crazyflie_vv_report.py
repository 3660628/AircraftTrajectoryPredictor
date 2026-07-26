#!/usr/bin/env python3
"""Generate Crazyflie V&V only from trusted numerical and observational replay."""

from __future__ import annotations

import argparse
import json
import math
import os
import tempfile
from pathlib import Path

from Home.UAS.Calibration.replay import ReplaySpecification, trusted_replay
from Home.UAS.Observational.evaluation import THRESHOLD_VERSION
from Home.UAS.Observational.trusted import (
    ObservationalReplaySpecification,
    trusted_observational_replay,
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



def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--observational-replay", type=Path)
    parser.add_argument("--observational-artifact", type=Path)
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
    if args.observational_artifact and not args.observational_replay:
        raise ValueError("claimed observational artifact requires --observational-replay")
    if args.observational_replay:
        observational_specification, observational_root = ObservationalReplaySpecification.load(
            args.observational_replay
        )
        observational_claim = (
            strict_load(args.observational_artifact) if args.observational_artifact else None
        )
        observational = trusted_observational_replay(
            observational_specification,
            observational_root,
            claimed_artifact=observational_claim,
        )
        verdict = observational["verdicts"]
        runs = observational["evaluations"]
    else:
        observational = None
        verdict = {
            "observational": "insufficient",
            "reality_accuracy": "insufficient",
            "reason": "no trusted observational replay supplied",
        }
        runs = []
    limitations = sorted(
        {
            item
            for run in runs
            for item in run["limitations"]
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
        "observational": {
            "trust_mode": "trusted-replay" if observational is not None else "not-supplied",
            "artifact_digest": observational["artifact_digest"] if observational else None,
            "evaluator_version": observational["evaluator_version"] if observational else None,
            "evaluator_config": observational["evaluator_config"] if observational else None,
            "input_hashes": observational["input_hashes"] if observational else {},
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
