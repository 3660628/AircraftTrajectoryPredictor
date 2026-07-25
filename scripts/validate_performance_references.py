"""Validate independent performance references and emit strict JSON."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from Home.Experiments.performance_reference import generate_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resources-dir", required=True, type=Path)
    parser.add_argument("--bada-dir", required=True, type=Path)
    parser.add_argument("--aircraft", required=True)
    parser.add_argument("--output", required=True, type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = generate_report(args.resources_dir, args.bada_dir, args.aircraft)
        payload = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"performance reference validation failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
