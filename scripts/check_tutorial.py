#!/usr/bin/env python3
"""Smoke-test commands and both language sections of the canonical tutorial."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TUTORIAL = ROOT / "docs" / "TUTORIAL.md"
ENGLISH_ANCHOR = '<a id="english"></a>'
CHINESE_ANCHOR = '<a id="简体中文"></a>'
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
    english_start = text.find(ENGLISH_ANCHOR)
    chinese_start = text.find(CHINESE_ANCHOR)
    if english_start < 0 or chinese_start < 0 or english_start >= chinese_start:
        raise SystemExit("canonical tutorial has missing or misordered language anchors")
    sections = {
        "English": text[english_start:chinese_start],
        "Simplified Chinese": text[chinese_start:],
    }
    failures = []
    for language, section in sections.items():
        missing = [reference for reference in REQUIRED_REFERENCES if reference not in section]
        if missing:
            failures.append(f"{language} section is missing: {', '.join(missing)}")
    if failures:
        raise SystemExit("tutorial required-reference check failed; " + "; ".join(failures))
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
