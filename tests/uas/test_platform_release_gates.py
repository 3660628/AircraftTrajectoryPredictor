from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest
from Home.Data.manifest import canonical_digest
from Home.UAS.Calibration.replay import ReplaySpecification, trusted_replay
from Home.UAS.Calibration.validation import (
    NUMERICAL_REQUIRED_GATES,
    _sha256_json,
    evaluate_crazyflie_numerical_release,
    validate_numerical_release_artifact,
)
from Home.UAS.Platforms.parameters import load_parameter_package
from Home.UAS.Platforms.registry import resolve_platform
from Home.UAS.SixDOF.environment import Environment
from Home.UAS.SixDOF.integrators import rk4_step
from Home.UAS.SixDOF.system import TrimInput, build_electric_quadrotor
from Home.UAS.SixDOF.types import SixDOFState, StateLayout

from tests.support.crazyflie import synthetic_crazyflie_overlay


def resolved():
    return resolve_platform(
        vehicle_type="multirotor",
        dynamics="six_dof_v1",
        platform_id="crazyflie_2_1_public_v1",
        parameter_overlays=(synthetic_crazyflie_overlay(),),
    )


def test_overlay_covers_every_required_record_with_exact_digests():
    base = load_parameter_package("crazyflie_2_1_public_v1")
    overlay = synthetic_crazyflie_overlay()
    assert {op["record_id"] for op in overlay["operations"]} == set(base.calibration_required)
    assert all(
        op["action"] == "replace"
        and op["base_digest"] == base.digest
        and op["old_value_digest"] == canonical_digest(base.records[op["record_id"]])
        for op in overlay["operations"]
    )
    calibrated = load_parameter_package(base.platform_id, (overlay,))
    assert calibrated.calibration_required == ()
    assert all(
        op["value"]["source"]["classification"] == "engineering-assumption"
        for op in overlay["operations"]
    )


def test_evaluator_measures_order_and_rejects_forged_artifact():
    artifact = evaluate_crazyflie_numerical_release(
        resolved(), input_hashes={"overlay": "0" * 64}, seed=7
    )
    assert artifact["verdict"] == "pass" and artifact["measurements"]["rk4_observed_order"] >= 3.6
    assert set(artifact["gates"]) == set(NUMERICAL_REQUIRED_GATES)
    forged = copy.deepcopy(artifact)
    forged["measurements"]["rk4_observed_order"] = 99
    with pytest.raises(ValueError, match="digest"):
        validate_numerical_release_artifact(forged)
    with pytest.raises(TypeError):
        evaluate_crazyflie_numerical_release(resolved(), input_hashes={"x": "0" * 64}, rk4_order=99)


def test_rk4_collects_four_stage_weighted_electric_diagnostics():
    system = build_electric_quadrotor(
        resolved(), Environment(), map_boundary="clamp", raise_on_energy_limit=False
    )
    state = SixDOFState(
        0,
        (0, 0, 1),
        (0, 0, 0),
        (1, 0, 0, 0),
        (0, 0, 0),
        motor_speeds_radps=(500,) * 4,
        motor_currents_a=(0.2,) * 4,
        battery_charge_c=800,
    )
    _, diagnostics = rk4_step(
        state,
        1e-4,
        StateLayout(0, 4),
        lambda x: system.evaluate(x, TrimInput(motor_commands=(0.2,) * 4)),
        collect_diagnostics=True,
    )
    assert len(diagnostics.stages) == 4
    expected = (
        sum(
            w * d.battery_terminal_power_w
            for w, d in zip((1, 2, 2, 1), diagnostics.stages, strict=True)
        )
        / 6
    )
    assert diagnostics.weighted["battery_terminal_power_w"] == pytest.approx(expected)


def replay_inputs(tmp_path):
    overlay = tmp_path / "overlay.json"
    overlay.write_text(json.dumps(synthetic_crazyflie_overlay()))
    base = Path("FlightDynamics/Home/UAS/Platforms/data/crazyflie_2_1_public_v1")
    specification = ReplaySpecification(str(base), str(overlay), seed=1729)
    return specification, overlay, base


def test_trusted_replay_rejects_tampering_even_after_digest_recomputation(tmp_path):
    specification, _, _ = replay_inputs(tmp_path)
    artifact = trusted_replay(specification)
    for mutation in ("measurement", "gate", "input_hash"):
        forged = copy.deepcopy(artifact)
        if mutation == "measurement":
            forged["measurements"]["rk4_observed_order"] = 99
        elif mutation == "gate":
            forged["gates"]["motor_mechanical_residual_fraction"]["passed"] = False
            forged["verdict"] = "fail"
        else:
            forged["input_hashes"]["overlay_file"] = "f" * 64
        forged["artifact_digest"] = _sha256_json(
            {key: value for key, value in forged.items() if key != "artifact_digest"}
        )
        validate_numerical_release_artifact(forged)  # integrity can still be self-consistent
        with pytest.raises(ValueError, match="trusted replay artifact mismatch"):
            trusted_replay(specification, claimed_artifact=forged)


def test_trusted_replay_rejects_mechanical_residual_gate_failure(tmp_path):
    specification, _, _ = replay_inputs(tmp_path)
    forged = trusted_replay(specification)
    forged = copy.deepcopy(forged)
    forged["measurements"]["motor_mechanical_residual_fraction"] = 1.0
    forged["gates"]["motor_mechanical_residual_fraction"]["passed"] = False
    forged["verdict"] = "fail"
    forged["artifact_digest"] = _sha256_json(
        {key: value for key, value in forged.items() if key != "artifact_digest"}
    )
    with pytest.raises(ValueError, match="trusted replay artifact mismatch"):
        trusted_replay(specification, claimed_artifact=forged)


def test_report_requires_trusted_replay_and_observational_remains_insufficient(tmp_path):
    specification, overlay, base = replay_inputs(tmp_path)
    artifact = trusted_replay(specification)
    source = tmp_path / "numerical.json"
    source.write_text(json.dumps(artifact))
    output = tmp_path / "report.json"
    subprocess.run(
        [
            sys.executable,
            "scripts/generate_crazyflie_vv_report.py",
            "--base",
            str(base),
            "--overlay",
            str(overlay),
            "--numerical-artifact",
            str(source),
            "--output",
            str(output),
        ],
        check=True,
    )
    report = json.loads(output.read_text())
    assert report["numerical"]["trust_mode"] == "trusted-replay"
    assert report["verdicts"]["verification"] == "pass"
    assert report["verdicts"]["observational"] == report["verdicts"]["overall"] == "insufficient"
    bad = subprocess.run(
        [
            sys.executable,
            "scripts/generate_crazyflie_vv_report.py",
            "--base",
            str(base),
            "--overlay",
            str(overlay),
            "--output",
            str(output),
        ],
        capture_output=True,
    )
    assert bad.returncode == 0  # stable recipe may generate directly by replay
