from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from Home.Validation.bada_convergence import (
    CellStatus,
    ConvergenceSeries,
    build_validation_grid,
    classify_convergence,
    strict_json_hash,
    validate_report,
)
from jsonschema import Draft202012Validator


@pytest.mark.formula
def test_grid_uses_three_mass_categories_and_envelope_clipped_altitudes():
    cells = build_validation_grid(
        aircraft="SYN",
        minimum_mass_kg=40_000.0,
        reference_mass_kg=60_000.0,
        maximum_mass_kg=80_000.0,
        maximum_pressure_altitude_ft=30_000.0,
        crossovers_ft={"climb": 20_000.0, "cruise": 22_000.0, "descent": 18_000.0},
    )
    assert {cell.mass_category for cell in cells} == {"LO", "AV", "HI"}
    assert {cell.mass_kg for cell in cells} == {50_000.0, 60_000.0, 70_000.0}
    assert all(cell.pressure_altitude_ft <= 30_000.0 for cell in cells)
    assert {19_500.0, 20_500.0} <= {
        cell.pressure_altitude_ft for cell in cells if cell.phase == "climb"
    }
    assert len({cell.cell_id for cell in cells}) == len(cells)


@pytest.mark.convergence
def test_convergence_gate_requires_order_ratio_and_matching_events():
    passed = classify_convergence(
        ConvergenceSeries((1.0, 0.5, 0.25), (10.0, 8.0, 7.5), ("x",), ("x",), ("x",)),
        noise_floor=1e-12,
    )
    assert passed.status is CellStatus.PASS
    assert passed.observed_order == pytest.approx(2.0)
    mismatched = classify_convergence(
        ConvergenceSeries((1.0, 0.5, 0.25), (10.0, 8.0, 7.5), ("x",), ("x", "y"), ("x",)),
        noise_floor=1e-12,
    )
    assert mismatched.status is CellStatus.NON_ASYMPTOTIC
    assert mismatched.reason_code == "EVENT_SEQUENCE_MISMATCH"


@pytest.mark.invariant
def test_noise_limited_is_typed_and_not_silently_passed():
    result = classify_convergence(
        ConvergenceSeries((1.0, 0.5, 0.25), (1.0, math.nextafter(1.0, 2.0), 1.0), (), (), ()),
        noise_floor=4 * math.ulp(1.0),
    )
    assert result.status is CellStatus.INPUT_INSUFFICIENT
    assert result.reason_code == "NOISE_LIMITED"


@pytest.mark.formula
def test_report_schema_is_strict_and_hash_is_canonical():
    from Home.Validation.bada_convergence import REPORT_CONTRACT, current_run_identity, seal_report

    report = seal_report(
        {
            "schema_version": 1,
            "contract": REPORT_CONTRACT,
            "classification": "local-licensed-model-verification-not-ground-truth",
            "run": {**current_run_identity("a" * 64), "manifest_schema_sha256": __import__("hashlib").sha256(Path("FlightDynamics/Home/Validation/schema/bada-convergence-run-manifest-v1.schema.json").read_bytes()).hexdigest()},
            "data": [],
            "cells": [],
            "summary": {
                "total": 0,
                "status_counts": {},
                "group_counts": {},
                "overall_status": "input-insufficient",
            },
        }
    )
    with pytest.raises(ValueError, match="trusted run manifest"):
        validate_report(report)
    schema = json.loads(
        Path("FlightDynamics/Home/Validation/schema/bada-convergence-v1.schema.json").read_text()
    )
    Draft202012Validator.check_schema(schema)
    assert strict_json_hash({"b": 2, "a": 1}) == strict_json_hash({"a": 1, "b": 2})
    with pytest.raises(ValueError, match="schema"):
        validate_report({**report, "licensed_coefficients": []})


@pytest.mark.invariant
def test_fixed_duration_clips_last_step_and_integrates_residuals():
    from Home.Validation.bada_convergence import integrate_fixed_duration

    result = integrate_fixed_duration(
        initial=0.0,
        duration_s=2.3,
        step_s=1.0,
        step=lambda value, dt: (value + dt, ("event",) if value < 1 <= value + dt else ()),
        sample=lambda value: {"energy_power_residual_w": value, "mass_residual_kgps": -value},
    )
    assert result.final == pytest.approx(2.3)
    assert result.steps_s == pytest.approx((1.0, 1.0, 0.3))
    assert result.events == ("event",)
    assert result.integrated_energy_residual_j == pytest.approx(2.645)
    assert result.integrated_mass_residual_kg == pytest.approx(-2.645)


@pytest.mark.formula
def test_point_contract_requires_independent_recalculation():
    from Home.Validation.bada_convergence import compare_point_values

    verdict = compare_point_values(
        {"tas_mps": 200.0, "mach": 0.7},
        {"tas_mps": 200.0, "mach": 0.7},
        authority="independent-formula-v1",
        tolerances={"tas_mps": 1e-12, "mach": 1e-12},
    )
    assert verdict["status"] == "pass"
    with pytest.raises(ValueError, match="independent"):
        compare_point_values({}, {}, authority="production-helper", tolerances={})


@pytest.mark.invariant
def test_current_contract_rejects_legacy_and_digest_tampering():
    from Home.Validation.bada_convergence import REPORT_CONTRACT, current_run_identity, seal_report

    report = seal_report(
        {
            "schema_version": 1,
            "contract": REPORT_CONTRACT,
            "classification": "local-licensed-model-verification-not-ground-truth",
            "run": {**current_run_identity("a" * 64), "manifest_schema_sha256": __import__("hashlib").sha256(Path("FlightDynamics/Home/Validation/schema/bada-convergence-run-manifest-v1.schema.json").read_bytes()).hexdigest()},
            "data": [],
            "cells": [],
            "summary": {
                "total": 0,
                "status_counts": {},
                "group_counts": {},
                "overall_status": "input-insufficient",
            },
        }
    )
    with pytest.raises(ValueError, match="trusted run manifest"):
        validate_report(report)
    legacy = dict(report)
    legacy["contract"] = "legacy-v0"
    with pytest.raises(ValueError):
        validate_report(legacy)
    tampered = json.loads(json.dumps(report))
    tampered["summary"]["total"] = 1
    with pytest.raises(ValueError, match="trusted run manifest|digest|summary"):
        validate_report(tampered)


@pytest.mark.invariant
def test_semantic_verifier_rejects_resealed_point_gate_tampering():
    from Home.Validation.bada_convergence import REPORT_CONTRACT, current_run_identity, seal_report

    point = {
        "status": "pass",
        "authority": "independent-public-formulas-v1",
        "source_sha256": "b" * 64,
        "metrics": {
            "drag": {
                "status": "pass",
                "reason_code": "INDEPENDENT_FORMULA_MATCH",
                "normalized_residual": 0.0,
            }
        },
    }
    input_record = {
        "aircraft": "A320",
        "phase": "cruise",
        "mass_category": "AV",
        "case_sha256": "c" * 64,
    }
    cell = {
        "id": "d" * 20,
        "input": input_record,
        "input_sha256": strict_json_hash(input_record),
        "status": "pass",
        "failure_class": None,
        "reason_code": "ALL_GATES_PASSED",
        "target": {"mode": "CAS", "source_sha256": "e" * 64},
        "point": point,
        "runs": [
            {
                "dt_s": dt,
                "status": "pass",
                "event_sequence_sha256": "f" * 64,
                "terminal_sha256": "0" * 64,
            }
            for dt in (1.0, 0.5, 0.25)
        ],
        "convergence": {},
        "integrated_gates": {},
    }
    report = seal_report(
        {
            "schema_version": 1,
            "contract": REPORT_CONTRACT,
            "classification": "local-licensed-model-verification-not-ground-truth",
            "run": {**current_run_identity("a" * 64), "manifest_schema_sha256": __import__("hashlib").sha256(Path("FlightDynamics/Home/Validation/schema/bada-convergence-run-manifest-v1.schema.json").read_bytes()).hexdigest()},
            "data": [],
            "cells": [cell],
            "summary": {
                "total": 1,
                "status_counts": {"pass": 1},
                "group_counts": {"A320/cruise/AV": {"pass": 1}},
                "overall_status": "pass",
            },
        }
    )
    with pytest.raises(ValueError, match="trusted run manifest"):
        validate_report(report)
    report["cells"][0]["point"]["status"] = "fail"
    report = seal_report(report)
    with pytest.raises(ValueError, match="trusted run manifest|point"):
        validate_report(report)


@pytest.mark.invariant
def test_distribution_privacy_scanner_rejects_recoverable_values():
    from Home.Validation.bada_convergence import assert_distribution_safe

    assert_distribution_safe(
        {
            "target": {"mode": "CAS", "source_sha256": "a" * 64},
            "point": {"metrics": {"drag": {"normalized_residual": 0.0, "status": "pass"}}},
            "convergence": {
                "tas_mps": {"status": "input-insufficient"},
                "mass_kg": {"status": "input-insufficient"},
            },
        }
    )
    for payload in (
        {"target": {"value": 250}},
        {"point": {"expected": 42}},
        {"runs": [{"drag_n": 1000}]},
        {"input": {"mass_kg": 60000}},
        {"convergence": {"tas_mps": {"value": 200.0}}},
        {"point": {"metrics": {"drag": {"expected": 1000.0}}}},
    ):
        with pytest.raises(ValueError, match="distribution|licensed|raw"):
            assert_distribution_safe(payload)


@pytest.mark.invariant
def test_noise_floor_requires_metric_resolution_and_derivative_units():
    from Home.Validation.bada_convergence import metric_noise_floor

    unavailable = metric_noise_floor(
        state_scale=1000.0,
        local_derivative_scale=20.0,
        event_time_tolerance_s=1e-6,
        displayed_resolution=None,
    )
    assert unavailable["status"] == "noise-floor-unavailable"
    available = metric_noise_floor(
        state_scale=1000.0,
        local_derivative_scale=20.0,
        event_time_tolerance_s=1e-6,
        displayed_resolution=0.01,
    )
    assert available["status"] == "available"
    assert available["value"] >= 0.01002
