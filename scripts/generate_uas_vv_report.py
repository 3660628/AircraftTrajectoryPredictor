#!/usr/bin/env python3
"""Generate a strict portable UAS six-DOF V&V report."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from Home.UAS.Calibration.report import build_uas_report, sha256_file, write_uas_report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--input", action="append", default=[], type=Path)
    parser.add_argument("--seed", action="append", default=[], type=int)
    args = parser.parse_args(argv)
    value = json.loads(
        args.results.read_text(encoding="utf-8"),
        parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)),
    )
    report = build_uas_report(
        model_id=value["model_id"],
        synthetic=value.get("synthetic", True),
        input_hashes={path.name: sha256_file(path) for path in args.input},
        seeds=args.seed or value.get("seeds", []),
        splits=value["splits"],
        metrics=value["metrics"],
        gates=value["gates"],
        observational_available=value.get("observational_available", False),
        uncertainty=value.get("uncertainty", {}),
        limitations=value.get(
            "limitations",
            ["synthetic baseline; not a real aircraft", "not for operational or certification use"],
        ),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_uas_report(args.output, report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
