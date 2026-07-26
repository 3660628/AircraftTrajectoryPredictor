#!/usr/bin/env python3
"""Generate a strict V&V report from layer-result JSON files."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from Home import __version__
from Home.Validation.report import build_report, write_report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layers", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--data", action="append", default=[], type=Path)
    args = parser.parse_args(argv)
    layers = json.loads(args.layers.read_text(encoding="utf-8"))
    data = [json.loads(path.read_text(encoding="utf-8")) for path in args.data]
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True, timeout=5
        ).stdout.strip()
    except Exception:
        revision = None
    report = build_report(
        code={"package_version": __version__, "git_revision": revision},
        data=data,
        model={"family": "BADA3", "implementation": "corrected", "status": "experimental"},
        layers=layers,
        limitations=[
            "not for operational or certification use",
            "cross-model references are not ground truth",
            "observational accuracy is claimed only when that layer passes",
        ],
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_report(args.output, report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
