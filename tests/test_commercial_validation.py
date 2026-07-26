from __future__ import annotations

import json
from pathlib import Path

import pytest
from Home.Validation import (
    Observation,
    build_report,
    clean_observations,
    compare_points,
    decide_default_policy,
    grouped_holdout,
    parse_apf,
    parse_ptd,
    parse_ptf,
    probe_reference_format,
)

BADA = Path("FlightDynamics/Home/Bada381DataFiles")


@pytest.mark.local_bada
@pytest.mark.licensed_data
def test_local_a320_ptd_and_apf_are_fingerprinted_and_quantized():
    ptd = parse_ptd(BADA / "A320__.PTD")
    apf = parse_apf(BADA / "A320__.APF")
    assert ptd.aircraft == apf.aircraft == "A320"
    assert ptd.evidence.model_version == "BADA-3.8.1" and len(ptd.evidence.sha256) == 64
    assert not ptd.evidence.content_embedded and ptd.points[0].values["tas"].resolution > 0
    assert {point.mass_level for point in apf.points} == {"LOW", "NOMINAL", "HIGH"}


@pytest.mark.local_bada
@pytest.mark.licensed_data
def test_local_a321_ptf_grid_sign_and_ignored_report():
    table = parse_ptf(BADA / "A321__.PTF")
    assert len(table.points) >= 60
    descent = next(point for point in table.points if point.phase == "descent")
    assert descent.values["rocd_nominal"].value < 0
    result = compare_points(
        table,
        lambda point: {
            name: value.value for name, value in point.values.items() if name in {"tas", "fuel"}
        },
    )
    assert result["ignored"] and result["verdict"] == "pass"


def _obs(flight, time, flags=()):
    return Observation(
        flight,
        time,
        "UTC",
        37.0,
        127.0,
        1000.0,
        "mean-sea-level",
        wind_uncertainty_mps=2.0,
        quality_flags=flags,
    )


@pytest.mark.observational
def test_observation_schema_cleaning_and_grouped_split():
    cleaned, report = clean_observations(
        [_obs("A", 0), _obs("A", 0), _obs("B", 0), _obs("C", 0, ("invalid",))]
    )
    train, holdout = grouped_holdout(cleaned, holdout_fraction=0.5, seed=3)
    assert {x.flight_id for x in train}.isdisjoint({x.flight_id for x in holdout})
    assert report["reality_accuracy_claim"] is False and report["dropped"] == {
        "duplicate": 1,
        "quality_flag": 1,
    }
    with pytest.raises(ValueError):
        _obs("A", 0).__class__("A", 0, "local", 37, 127, 1000, "unknown")


@pytest.mark.observational
@pytest.mark.local_bada
@pytest.mark.licensed_data
def test_kau_reference_probe_does_not_embed_raw_data():
    path = BADA / "ExternalDataLake/sources/kau-tbosim-980bc18/RadarData/201501/20150101.txt"
    assert path.is_file(), "local KAU reference data is unavailable"
    report = probe_reference_format(path, source_id="kau-tbosim@980bc18")
    assert report["parseable"] and report["raw_content_embedded"] is False
    assert report["reality_accuracy_claim"] is False and report["sha256"]


def test_report_separates_layers_and_keeps_defaults_conservative(tmp_path):
    layers = {
        name: {"verdict": verdict, "classification": "not-ground-truth"}
        for name, verdict in {
            "formula": "pass",
            "bada_tables": "pass",
            "convergence": "pass",
            "cross_model": "pass",
            "observational": "insufficient",
        }.items()
    }
    report = build_report(
        code={"git_revision": "abc"},
        data=[],
        model={"version": "BADA-3.8.1"},
        layers=layers,
        limitations=["insufficient observations"],
    )
    assert report["default_policy"]["research_profile"] == "corrected"
    assert report["default_policy"]["scenario_v2_commercial"] == "legacy"
    assert report["default_policy"]["corrected_label"] == "experimental"
    assert report["claims"]["reality_accuracy"] is False
    json.dumps(report, allow_nan=False)
    assert decide_default_policy({"bada_tables": "fail", "convergence": "pass"}).switched is False
