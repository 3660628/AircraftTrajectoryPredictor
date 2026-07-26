#!/usr/bin/env python3
"""Explicitly generate or verify non-executable scientific regression baselines."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from Home.Validation import (
    generate_builtin_baseline,
    load_baseline,
    validate_baseline,
    write_baseline,
)

BUILTINS = ("synthetic-corrected-high-altitude-cruise", "uas-point-mass-v1")
DEFAULT_ROOT = Path(__file__).resolve().parents[1] / "FlightDynamics/Home/Validation/baselines"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    generate = sub.add_parser("generate", help="explicitly regenerate a deterministic baseline")
    generate.add_argument("name", choices=BUILTINS)
    generate.add_argument("--output", type=Path)
    verify = sub.add_parser("verify", help="verify strict JSON and, for built-ins, regenerate")
    verify.add_argument("paths", nargs="*", type=Path)
    local = sub.add_parser("local-bada-manifest", help="validate the opt-in A320 manifest contract")
    local.add_argument(
        "--manifest",
        type=Path,
        default=Path("FlightDynamics/Home/Validation/manifests/a320-local-bada-departure.json"),
    )
    generate_local = sub.add_parser(
        "generate-local-a320", help="opt-in generation using an A320 scenario and ATP_BADA_DIR"
    )
    generate_local.add_argument("--scenario", type=Path, required=True)
    generate_local.add_argument("--output", type=Path, required=True)
    verify_local = sub.add_parser(
        "verify-local-a320", help="verify a locally generated A320 baseline"
    )
    verify_local.add_argument("baseline", type=Path)
    return parser


def _verify(path: Path) -> None:
    actual = load_baseline(path)
    if path.stem in BUILTINS:
        expected = generate_builtin_baseline(path.stem)
        if actual != expected:
            raise SystemExit(f"baseline drift: regenerate {path}")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "generate":
        output = args.output or DEFAULT_ROOT / f"{args.name}.json"
        write_baseline(output, generate_builtin_baseline(args.name))
        print(output)
        return 0
    if args.command == "verify":
        paths = args.paths or sorted(DEFAULT_ROOT.glob("*.json"))
        for path in paths:
            _verify(path)
        print(f"verified {len(paths)} scientific baseline(s)")
        return 0
    if args.command == "verify-local-a320":
        value = load_baseline(args.baseline)
        if value["scenario"].get("aircraft") != "A320" or not value["data"].get("licensed_data"):
            raise SystemExit("expected a licensed-data A320 baseline")
        print(f"verified local A320 baseline: {args.baseline}")
        return 0
    if args.command == "generate-local-a320":
        _generate_local_a320(args.scenario, args.output)
        print(args.output)
        return 0
    value = json.loads(args.manifest.read_text(encoding="utf-8"))
    validate_baseline(value)
    if not value["data"].get("licensed_data"):
        raise SystemExit("local BADA manifest must declare licensed_data=true")
    bada_dir = os.environ.get("ATP_BADA_DIR")
    if bada_dir and not Path(bada_dir).is_dir():
        raise SystemExit("ATP_BADA_DIR is set but is not a directory")
    print("A320 local-BADA manifest valid; generation is opt-in via ATP_BADA_DIR")
    return 0


def _generate_local_a320(scenario_path: Path, output: Path) -> None:
    import tempfile

    from Home.Scenarios import ScenarioRepository
    from Home.Simulation import SimulationRequest, SimulationRunner

    bada_value = os.environ.get("ATP_BADA_DIR")
    if not bada_value:
        raise SystemExit("generate-local-a320 requires ATP_BADA_DIR")
    bada_dir = Path(bada_value)
    if not bada_dir.is_dir():
        raise SystemExit("ATP_BADA_DIR is not a directory")
    scenario = ScenarioRepository(scenario_path.parent).load(scenario_path)
    if scenario.vehicle_family != "commercial" or scenario.aircraft != "A320":
        raise SystemExit("generate-local-a320 requires a commercial A320 scenario")
    with tempfile.TemporaryDirectory(prefix="atp-a320-baseline-") as temporary:
        request = SimulationRequest(
            route=scenario.route,
            aircraft=scenario.aircraft,
            flight_level=scenario.flight_level,
            cruise_mach=scenario.cruise_mach,
            mass_kg=scenario.mass_kg,
            time_step_seconds=scenario.time_step_seconds,
            initial_altitude_m=scenario.initial_altitude_m,
            initial_speed_mps=scenario.initial_speed_mps,
            bada_dir=bada_dir,
            output_root=Path(temporary),
            exporters=(),
            run_id="a320-local-baseline",
            metadata=scenario.metadata,
            physics=scenario.physics,
        )
        run = SimulationRunner().run(request)
        result = run.result
        if result is None:
            raise SystemExit("A320 simulation produced no result")
        run_manifest = json.loads((run.directory / "manifest.json").read_text(encoding="utf-8"))
    fingerprints = [
        {key: item[key] for key in ("name", "sha256", "sizeBytes", "source") if key in item}
        for item in run_manifest.get("dataFingerprints", [])
    ]
    value = {
        "schema_version": 1,
        "classification": "project-regression-not-ground-truth",
        "scenario": {
            "id": scenario.name,
            "vehicle_family": "commercial",
            "aircraft": "A320",
            "route": scenario.route,
        },
        "model": {"dynamics": "legacy-bada3-point-mass", "scope": "local-A320-scenario"},
        "data": {"licensed_data": True, "content_embedded": False, "fingerprints": fingerprints},
        "numerics": {
            "time_step_s": scenario.time_step_seconds,
            "physics": scenario.physics.to_dict(),
        },
        "events": [{"id": result.terminationReason, "time_s": result.elapsedTimeSeconds}],
        "metrics": {
            "completed": result.completed,
            "elapsed_s": result.elapsedTimeSeconds,
            "distance_m": result.distanceMeters,
            "initial_mass_kg": result.initialMassKilograms,
            "final_mass_kg": result.finalMassKilograms,
        },
        "provenance": {
            "generator": "scripts/manage_scientific_baselines.py",
            "generator_version": 1,
            "opt_in": True,
            "restricted_contents_embedded": False,
        },
    }
    write_baseline(output, value)


if __name__ == "__main__":
    raise SystemExit(main())
