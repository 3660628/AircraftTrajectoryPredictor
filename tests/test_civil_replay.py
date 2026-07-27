from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from Home.Simulation.civil_open_loop import (
    CivilModel,
    ModelPolicy,
    classify_causal_phase,
    predict_civil_window,
)
from Home.Validation.civil_prediction import _summary_from_detail, evaluate_prediction
from Home.Validation.civil_windows import (
    CivilObservation,
    CivilWindowStart,
    CivilWindowTruth,
    LoadedCivilWindow,
)

pytestmark = [pytest.mark.observational, pytest.mark.formula, pytest.mark.invariant]


def obs(seconds=0, **values):
    base = dict(
        timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=seconds),
        latitude_deg=0.0,
        longitude_deg=0.0,
        baro_altitude_ft=10000.0,
        geom_altitude_ft=10100.0,
        ground_speed_kt=360.0,
        true_airspeed_kt=None,
        indicated_airspeed_kt=None,
        baro_rate_fpm=600.0,
        geom_rate_fpm=600.0,
        track_deg=90.0,
        track_rate_deg_s=None,
    )
    return CivilObservation(**(base | values))


def start(**values):
    base = dict(
        window_id="w",
        segment_id="s",
        aircraft_typecode="A320",
        nominal_horizon_seconds=60,
        phase_label_audit_only="descent",
        split="development",
        t0=obs(),
        pre_t0_history=(),
    )
    return CivilWindowStart(**(base | values))


def truth(**values):
    base = dict(
        window_id="w",
        nominal_timestamp=obs(60).timestamp,
        latitude_deg=0.0,
        longitude_deg=0.1,
        baro_altitude_ft=10600.0,
        geom_altitude_ft=10700.0,
        geom_datum_compatible=True,
        ground_speed_kt=360.0,
        track_deg=90.0,
        bracket_before_timestamp=obs(50).timestamp,
        bracket_after_timestamp=obs(70).timestamp,
        endpoint_overshoot_seconds=10.0,
    )
    return CivilWindowTruth(**(base | values))


@pytest.mark.parametrize("model", [CivilModel.CV_GS, CivilModel.CVVR, CivilModel.CTRV_VR])
def test_kinematic_exact_nominal_horizon_and_finite(model):
    result = predict_civil_window(start(), ModelPolicy(model, step_seconds=17.0))
    assert result.reason is None
    assert result.prediction.elapsed_seconds == 60
    assert -180 <= result.prediction.longitude_deg <= 180


def test_cv_and_phase_are_causal_and_future_truth_cannot_change_prediction():
    causal = start(phase_label_audit_only="descent")
    first = predict_civil_window(causal, ModelPolicy(CivilModel.CVVR)).prediction
    assert first.phase == "climb"
    a = LoadedCivilWindow(causal, truth(), {"x": "0" * 64})
    b = replace(
        a, truth=replace(a.truth, latitude_deg=20.0, longitude_deg=-140.0, baro_altitude_ft=40000.0)
    )
    assert (
        predict_civil_window(a.start, ModelPolicy(CivilModel.CVVR)).prediction
        == predict_civil_window(b.start, ModelPolicy(CivilModel.CVVR)).prediction
    )


def test_ctrv_uses_only_t0_or_prehistory_track_rate():
    history = (obs(-10, track_deg=80.0),)
    derived = predict_civil_window(
        start(t0=obs(track_rate_deg_s=None), pre_t0_history=history),
        ModelPolicy(CivilModel.CTRV_VR),
    ).prediction
    observed = predict_civil_window(
        start(t0=obs(track_rate_deg_s=0.0), pre_t0_history=history), ModelPolicy(CivilModel.CTRV_VR)
    ).prediction
    assert derived.track_deg == pytest.approx(150.0)
    assert observed.track_deg == 90.0


def test_metrics_keep_baro_geom_datums_separate_and_initial_track_axes():
    window = LoadedCivilWindow(start(), truth(geom_datum_compatible=False), {})
    prediction = predict_civil_window(window.start, ModelPolicy(CivilModel.CVVR))
    metrics = evaluate_prediction(window, prediction).metrics
    assert metrics.geom_altitude_change_error_ft is None
    assert metrics.baro_altitude_change_error_ft == pytest.approx(0.0)


def test_legacy_is_typed_reject_and_corrected_absence_does_not_break_baseline():
    legacy = predict_civil_window(start(), ModelPolicy(CivilModel.BADA_LEGACY))
    corrected = predict_civil_window(start(), ModelPolicy(CivilModel.BADA_CORRECTED))
    baseline = predict_civil_window(start(), ModelPolicy(CivilModel.CV_GS))
    assert legacy.reason.value == "legacy-route-leak-unsafe"
    assert corrected.reason.value == "bada-data-unavailable"
    assert baseline.prediction is not None


def test_determinism_and_mass_sensitivity_cannot_pick_best():
    policy = ModelPolicy(CivilModel.CVVR, mass_sensitivity=("LO", "HI"))
    assert predict_civil_window(start(), policy) == predict_civil_window(start(), policy)
    assert policy.mass_sensitivity == ("LO", "HI")


def test_default_mass_category_is_average_and_kinematic_reports_average_gs():
    policy = ModelPolicy(CivilModel.BADA_CORRECTED)
    assert policy.mass_sensitivity == ("AV",)
    prediction = predict_civil_window(start(), ModelPolicy(CivilModel.CVVR)).prediction
    assert prediction.ground_speed_kt == prediction.average_ground_speed_kt


def test_negative_airborne_altitude_is_not_rejected_as_ground():
    result = predict_civil_window(
        start(t0=obs(baro_altitude_ft=-1.0)), ModelPolicy(CivilModel.CVVR)
    )
    assert result.prediction is not None


def test_causal_phase_requires_history_and_is_future_independent():
    with pytest.raises(Exception) as exc_info:
        classify_causal_phase(start(pre_t0_history=()))
    assert exc_info.value.reason.value == "phase-history-insufficient"
    history = (obs(-20, baro_rate_fpm=700.0), obs(-10, baro_rate_fpm=650.0))
    causal = start(t0=obs(baro_rate_fpm=620.0), pre_t0_history=history)
    assert classify_causal_phase(causal) == "climb"
    future_mutated = replace(causal, phase_label_audit_only="descent")
    assert classify_causal_phase(future_mutated) == "climb"


def test_causal_phase_rejects_hysteresis_band():
    history = (obs(-20, baro_rate_fpm=510.0), obs(-10, baro_rate_fpm=520.0))
    with pytest.raises(Exception) as exc_info:
        classify_causal_phase(start(t0=obs(baro_rate_fpm=530.0), pre_t0_history=history))
    assert exc_info.value.reason.value == "phase-history-ambiguous"


def test_replay_summary_counts_endpoint_overshoot_once_per_window():
    evaluations = []
    for window_id, overshoot in (("w1", 1.0), ("w2", 3.0)):
        for model in ("cv-gs", "cvvr", "ctrv-vr"):
            evaluations.append(
                {
                    "window_id": window_id,
                    "model": model,
                    "mass_category": None,
                    "status": "metric",
                    "reason": None,
                    "phase": "cruise",
                    "endpoint_overshoot_seconds": overshoot,
                }
            )
    _, _, summary = _summary_from_detail({"evaluations": evaluations})
    assert summary == {"count": 2, "min": 1.0, "max": 3.0, "mean": 2.0}


def test_causal_phase_uses_only_nearest_contiguous_dwell_window():
    history = (
        obs(-60, baro_rate_fpm=-700.0),
        obs(-50, baro_rate_fpm=-700.0),
        obs(-20, baro_rate_fpm=700.0),
        obs(-10, baro_rate_fpm=700.0),
    )
    causal = start(t0=obs(baro_rate_fpm=700.0), pre_t0_history=history)

    assert classify_causal_phase(causal) == "climb"


def test_causal_phase_gap_breaks_dwell_and_rejects_insufficient_recent_window():
    history = (
        obs(-40, baro_rate_fpm=700.0),
        obs(-30, baro_rate_fpm=700.0),
        obs(-5, baro_rate_fpm=700.0),
    )
    with pytest.raises(Exception) as exc_info:
        classify_causal_phase(start(t0=obs(baro_rate_fpm=700.0), pre_t0_history=history))
    assert exc_info.value.reason.value == "phase-history-insufficient"
