import json

import numpy as np
import pytest
from Home.UAS.Calibration.manifest import ExperimentManifest
from Home.UAS.Calibration.observations import Observation, group_holdout
from Home.UAS.Calibration.report import build_uas_report
from Home.UAS.Calibration.uncertainty import correlated_samples, validate_uncertainty
from Home.UAS.Calibration.validation import hard_gates, standard_case_catalog

pytestmark = pytest.mark.sixdof


def test_hierarchy_rejects_joint_aero_controller_fit():
    value = {
        "experiment_id": "x",
        "seed": 1,
        "holdout_fraction": 0.5,
        "holdout_unit": "entire_flight",
        "stages": [
            {
                "stage_id": "servo",
                "kind": "servo",
                "datasets": ["s"],
                "parameter_groups": ["servo"],
            },
            {
                "stage_id": "bad",
                "kind": "aero_static_derivatives",
                "datasets": ["f"],
                "parameter_groups": ["aerodynamics", "controller"],
                "depends_on": ["servo"],
            },
        ],
    }
    with pytest.raises(ValueError, match="aerodynamics and controller"):
        ExperimentManifest.from_dict(value)


@pytest.mark.observational
def test_whole_flight_holdout_has_no_leakage():
    rows = [
        Observation("e", f"f{i}", "gnss", i, (i, 0, 0), "UTC", "ENU", "c", "good") for i in range(4)
    ]
    train, valid, held = group_holdout(rows, 0.5, 2, "entire_flight")
    assert {x.flight_id for x in train}.isdisjoint({x.flight_id for x in valid})
    assert len(held) == 2


@pytest.mark.uncertainty
def test_correlated_uncertainty_is_reproducible_and_named_honestly():
    bounds = {"mass": (1, 2), "drag": (0.1, 0.3)}
    corr = np.array([[1, 0.4], [0.4, 1]])
    assert np.array_equal(
        correlated_samples(bounds, corr, 12, seed=3)[1],
        correlated_samples(bounds, corr, 12, seed=3)[1],
    )
    result = validate_uncertainty(
        lambda p: np.array([p["mass"] + p["drag"]]),
        bounds,
        corr,
        count=10,
        seeds=(1, 2),
        failure_predicate=lambda x: x[0] > 3,
    )
    assert result.method == "correlated-lhs/local-linear-sensitivity"
    assert 0 <= result.failure_probability_ci[0] <= result.failure_probability_ci[1] <= 1


@pytest.mark.rotorcraft
def test_catalog_and_hard_gates_cover_required_cases():
    catalog = standard_case_catalog()
    assert "hover_trim" in catalog["rotorcraft"]
    gates = hard_gates(
        quaternion=(1, 0, 0, 0),
        rk4_order=4,
        electrical_closure=0.001,
        event_time_error_s=1e-5,
        collision_error_m=0.01,
        seed_reproducible=True,
        mechanical_energy_error=1e-8,
        angular_momentum_error=1e-8,
    )
    assert all(g.passed for g in gates)


def test_report_is_strict_and_observationally_insufficient():
    report = build_uas_report(
        model_id="research_quadrotor_v1",
        synthetic=True,
        input_hashes={"data.csv": "0" * 64},
        seeds=[1, 2],
        splits={"holdout_unit": "entire_flight", "groups": ["f2"]},
        metrics={"rmse": 1.0},
        gates=[{"name": "q", "passed": True, "value": 0.0, "threshold": 1e-10}],
        observational_available=False,
        uncertainty={},
        limitations=["synthetic baseline; not real aircraft"],
    )
    assert (
        report["verdicts"]["overall"] == "insufficient"
        and not report["model"]["real_aircraft_claim"]
    )
    json.dumps(report, allow_nan=False)
