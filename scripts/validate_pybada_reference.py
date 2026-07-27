"""Validate a caller-supplied pyBADA oracle and emit strict JSON."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from Home.Experiments.pybada_reference import query_pybada_reference

EXAMPLE_REPOSITORY = "FlightDynamics/Home/Bada381DataFiles/PyBADAReference/repository"


def _altitudes(value: str) -> list[float]:
    try:
        result = [float(item.strip()) for item in value.split(",") if item.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected comma-separated numeric altitudes") from exc
    if not result:
        raise argparse.ArgumentTypeError("at least one altitude is required")
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    default_repo = os.environ.get("PYBADA_REFERENCE_REPO")
    parser.add_argument("--reference-repo", required=default_repo is None,
                        default=Path(default_repo) if default_repo else None, type=Path,
                        help=("pyBADA checkout; defaults to PYBADA_REFERENCE_REPO "
                              f"(example ignored path: {EXAMPLE_REPOSITORY})"))
    parser.add_argument("--family", required=True, choices=("BADA3", "BADA4", "BADAH"))
    parser.add_argument("--version", required=True)
    parser.add_argument("--aircraft", required=True)
    parser.add_argument("--altitudes-ft", required=True, type=_altitudes)
    parser.add_argument("--delta-temp-k", type=float, default=0.0)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--expected-commit")
    parser.add_argument("--expected-code-tree")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = query_pybada_reference(args.reference_repo, family=args.family,
                                        version=args.version, aircraft=args.aircraft,
                                        altitudes_ft=args.altitudes_ft,
                                        delta_temp_k=args.delta_temp_k,
                                        expected_commit=args.expected_commit,
                                        expected_code_tree=args.expected_code_tree)
        payload = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        args.output.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{args.output.name}.", dir=args.output.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(payload)
            os.replace(temporary, args.output)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"pyBADA reference validation failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
