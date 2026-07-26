#!/usr/bin/env python3
"""Smoke-test safe commands and required references in the Chinese tutorial."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TUTORIAL = ROOT / "docs" / "TUTORIAL.zh-CN.md"
REQUIRED_REFERENCES = (
    "AIRCRAFT_TRAJECTORY_BADA_DIR",
    "aircraft-trajectory-web --help",
    "examples/scenarios/toulouse-orly.json",
    "Home.Environment.weather",
    "Home.Experiments.calibration",
    "Home.Experiments.uncertainty",
    "scripts/check_distribution.py",
    "generate_crazyflie_vv_report.py",
    "--numerical-artifact",
    "observational",
    "insufficient",
)


def run(*arguments: str) -> None:
    environment = os.environ.copy()
    source_root = os.fspath(ROOT / "FlightDynamics")
    environment["PYTHONPATH"] = os.pathsep.join(
        filter(None, (source_root, environment.get("PYTHONPATH")))
    )
    subprocess.run(
        arguments,
        cwd=ROOT,
        env=environment,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def main() -> int:
    text = TUTORIAL.read_text(encoding="utf-8")
    missing = [reference for reference in REQUIRED_REFERENCES if reference not in text]
    if missing:
        raise SystemExit(f"tutorial is missing required references: {', '.join(missing)}")
    scenario = ROOT / "examples" / "scenarios" / "toulouse-orly.json"
    schema = ROOT / "FlightDynamics" / "Home" / "Scenarios" / "schema" / "scenario-v1.schema.json"
    json.loads(scenario.read_text(encoding="utf-8"))
    json.loads(schema.read_text(encoding="utf-8"))
    run(sys.executable, "-m", "Home.cli", "--help")
    try:
        run(sys.executable, "-m", "Home.api.cli", "--help")
    except subprocess.CalledProcessError as exception:
        if "No module named" not in exception.stdout:
            raise
        print("Web extra is not installed; skipped web CLI smoke")
    print(f"{TUTORIAL.relative_to(ROOT)}: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
