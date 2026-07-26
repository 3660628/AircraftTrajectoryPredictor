import hashlib
import json
import os
from pathlib import Path

import pytest
from Home.UAS.Observational import (
    THRESHOLD_VERSION,
    EvidenceRecord,
    evaluate_thresholds,
    interval_coverage,
    observational_verdict,
    parse_csv_observations,
    scalar_metrics,
    standard_channel_maps,
    step_metrics,
    wilson_interval,
    write_normalized_artifact,
)

from scripts import generate_crazyflie_vv_report as report
from tests.support.crazyflie import synthetic_crazyflie_overlay


def test_parser_normalizer_units_frames_lineage(tmp_path):
    raw = Path("FlightDynamics/Home/UAS/Observational/fixtures/synthetic_telemetry_contract.csv")
    rows = parse_csv_observations(
        raw,
        experiment_id="e",
        flight_id="f",
        time_field="time_s",
        channels=standard_channel_maps("telemetry"),
        sample_rate_hz=10,
    )
    assert {x.channel for x in rows} == {"attitude", "rpm", "voltage", "wind"}
    assert next(x for x in rows if x.channel == "attitude").units == ("rad",) * 3
    out = tmp_path / "normalized.json"
    receipt = write_normalized_artifact(
        out,
        rows,
        source_id="fixture",
        raw_path=raw,
        evidence_level="synthetic",
        platform_id="synthetic-contract-only",
        lineage_independent=True,
    )
    value = json.loads(out.read_text())
    assert receipt["count"] == 8 and value["evidence"]["crazyflie_truth"] is False


def test_metrics_threshold_floor_and_wilson():
    metrics = scalar_metrics([0, 1, 2], [0, 1.1, 1.9], scale=2)
    assert metrics["nrmse"] < 0.1
    assert step_metrics([0, 0.1, 0.2, 0.3], [0, 0, 1, 1], [0, 0.1, 0.95, 1])["rise_time_s"] <= 0.2
    assert interval_coverage([1, 2], [0, 2], [1, 3])["coverage"] == 1
    assert wilson_interval(0, 20)["wilson_high"] > 0
    assert evaluate_thresholds({"x": 0.1}, {"x": 0.2}, {"x": 0.3})["x"]["verdict"] == "insufficient"


def record(
    name, level, domain, split="release", group="g", platform="crazyflie_2_1_public_v1", passed=True
):
    return EvidenceRecord(name, level, platform, domain, split, group, True, passed)


def test_evidence_escalation_prevention_and_minimum_direct_release():
    other = record("o", "component-method-other-platform", "prop_motor", platform="other")
    synthetic = record("s", "synthetic", "battery", platform="synthetic")
    assert observational_verdict([other, synthetic])["observational"] == "insufficient"
    direct = [
        record("p", "direct-crazyflie", "prop_motor"),
        record("b", "direct-crazyflie", "battery"),
        record("f1", "direct-crazyflie", "flight", group="f1"),
        record("f2", "direct-crazyflie", "flight", group="f2"),
    ]
    assert observational_verdict(direct)["observational"] == "pass"
    assert observational_verdict(direct[:-1])["reality_accuracy"] == "insufficient"


def write_run(tmp_path, name, level, domain, group, platform="crazyflie_2_1_public_v1"):
    artifact = tmp_path / f"{name}.normalized.json"
    artifact.write_text("{}\n")
    sha = hashlib.sha256(artifact.read_bytes()).hexdigest()
    manifest = {
        "schema_version": "crazyflie-observational-run-v1",
        "dataset_id": name,
        "platform_id": platform,
        "evidence_level": level,
        "independent": True,
        "domain": domain,
        "split": "release",
        "run_group": group,
        "normalized_artifact": artifact.name,
        "normalized_sha256": sha,
        "threshold_version": THRESHOLD_VERSION,
        "limitations": [],
    }
    evaluation = {
        "schema_version": "crazyflie-observational-evaluation-v1",
        "dataset_id": name,
        "threshold_version": THRESHOLD_VERSION,
        "metrics": {},
        "thresholds": {},
        "measurement_floors": {},
        "verdict": "pass",
        "limitations": [],
    }
    mp = tmp_path / f"{name}.manifest.json"
    ep = tmp_path / f"{name}.eval.json"
    mp.write_text(json.dumps(manifest))
    ep.write_text(json.dumps(evaluation))
    return mp, ep


def test_report_reads_verified_outputs_not_boolean(tmp_path):
    paths = [
        write_run(tmp_path, "p", "direct-crazyflie", "prop_motor", "p"),
        write_run(tmp_path, "b", "direct-crazyflie", "battery", "b"),
        write_run(tmp_path, "f1", "direct-crazyflie", "flight", "f1"),
        write_run(tmp_path, "f2", "direct-crazyflie", "flight", "f2"),
    ]
    output = tmp_path / "report.json"
    overlay = tmp_path / "overlay.json"
    overlay.write_text(json.dumps(synthetic_crazyflie_overlay()))
    base = Path("FlightDynamics/Home/UAS/Platforms/data/crazyflie_2_1_public_v1")
    argv = sum((["--manifest", str(m), "--evaluation", str(e)] for m, e in paths), []) + [
        "--output",
        str(output),
        "--base",
        str(base),
        "--overlay",
        str(overlay),
    ]
    assert (
        report.main(argv) == 0
        and json.loads(output.read_text())["verdicts"]["observational"] == "pass"
    )
    value = json.loads(paths[0][0].read_text())
    value["observational_available"] = True
    paths[0][0].write_text(json.dumps(value))
    with pytest.raises(ValueError, match="invalid run manifest"):
        report.main(argv)


@pytest.mark.observational
def test_optional_data_environment_is_consumed():
    root = os.environ.get("ATP_UAS_OBSERVATIONS")
    if not root:
        pytest.skip("optional public data lake not installed")
    root = Path(root)
    assert root.is_dir() and any(root.rglob("receipt.json")), (
        "configured data lake has no verified receipt"
    )
