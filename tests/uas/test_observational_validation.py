import copy
import hashlib
import json
import os
from pathlib import Path

import pytest
from Home.UAS.Observational import (
    EvidenceRecord,
    ObservationalReplaySpecification,
    evaluate_thresholds,
    interval_coverage,
    observational_verdict,
    parse_csv_observations,
    scalar_metrics,
    standard_channel_maps,
    step_metrics,
    trusted_observational_replay,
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
    assert observational_verdict(direct)["observational"] == "insufficient"
    assert observational_verdict(direct[:-1])["reality_accuracy"] == "insufficient"



def _comparison(name):
    if name in {"rise_time_s", "gust_settling_s"}:
        kind = "rise_time_s" if name == "rise_time_s" else "settling_time_s"
        return {
            "kind": kind,
            "time_s": [0.0, 0.1, 0.2, 0.3],
            "reference": [0.0, 0.0, 1.0, 1.0],
            "prediction": [0.0, 0.0, 1.0, 1.0],
        }
    return {"kind": "nrmse", "reference": [0.0, 1.0], "prediction": [0.0, 1.0], "scale": 1.0}


def write_replay(tmp_path, rows):
    tmp_path.mkdir(parents=True, exist_ok=True)
    thresholds = json.loads(
        Path("FlightDynamics/Home/UAS/Observational/thresholds-v1.json").read_text()
    )["metricDefinitions"]
    datasets = []
    assignments = {}
    for index, (name, level, domain, run_id) in enumerate(rows):
        platform = (
            "crazyflie_2_1_public_v1" if level == "direct-crazyflie" else "synthetic-contract-only"
        )
        raw_digest = hashlib.sha256(f"raw-{run_id}".encode()).hexdigest()
        artifact = {
            "schema_version": "uas-normalized-evidence-v1",
            "dataset_id": name,
            "domain": domain,
            "source": {"raw_sha256": raw_digest},
            "evidence": {"level": level, "platform_id": platform},
            "comparisons": {metric: _comparison(metric) for metric in thresholds[domain]},
        }
        artifact_path = tmp_path / f"{name}.normalized.json"
        artifact_path.write_text(json.dumps(artifact, sort_keys=True))
        identity = {
            "source_dataset": name,
            "platform_id": platform,
            "hardware_config": f"hardware-{index}",
            "vehicle_id": f"vehicle-{run_id}",
            "battery_id": f"battery-{run_id}",
            "propeller_id": f"propeller-{run_id}",
            "defect_id": f"defect-{run_id}",
            "session_id": f"session-{run_id}",
            "experiment_day": f"2026-07-{index + 1:02d}",
            "flight_id": f"flight-{run_id}",
            "run_id": run_id,
            "raw_parent_digest": raw_digest,
        }
        datasets.append(
            {
                "dataset_id": name,
                "domain": domain,
                "evidence_level": level,
                "platform_id": platform,
                "normalized_artifact": artifact_path.name,
                "normalized_sha256": hashlib.sha256(artifact_path.read_bytes()).hexdigest(),
                "identity": identity,
                "measurement_floors": {metric: 0.0 for metric in thresholds[domain]},
                "limitations": ["synthetic algorithm fixture"] if level == "synthetic" else [],
            }
        )
        assignments[name] = "release"
    dataset_manifest = tmp_path / "datasets.json"
    split_manifest = tmp_path / "splits.json"
    dataset_manifest.write_text(
        json.dumps(
            {
                "schema_version": "crazyflie-observational-datasets-v1",
                "frozen": True,
                "datasets": datasets,
            }
        )
    )
    split_manifest.write_text(
        json.dumps(
            {
                "schema_version": "crazyflie-observational-splits-v1",
                "frozen": True,
                "assignments": assignments,
            }
        )
    )
    replay_path = tmp_path / "observational-replay.json"
    replay_path.write_text(
        json.dumps(
            {"dataset_manifest": dataset_manifest.name, "split_manifest": split_manifest.name}
        )
    )
    return replay_path, dataset_manifest, split_manifest


def direct_rows():
    return [
        ("p", "direct-crazyflie", "prop_motor", "prop-run"),
        ("b", "direct-crazyflie", "battery", "battery-run"),
        ("f1", "direct-crazyflie", "flight", "flight-run-1"),
        ("f2", "direct-crazyflie", "flight", "flight-run-2"),
    ]


def test_trusted_observational_replay_recomputes_and_rejects_claim_tampering(tmp_path):
    replay_path, _, _ = write_replay(tmp_path, direct_rows())
    specification, root = ObservationalReplaySpecification.load(replay_path)
    actual = trusted_observational_replay(specification, root)
    assert actual["verdicts"]["observational"] == "insufficient"
    for mutation in ("metrics", "verdict", "independent", "split"):
        forged = copy.deepcopy(actual)
        evaluation = forged["evaluations"][0]
        if mutation == "metrics":
            evaluation["metrics"][next(iter(evaluation["metrics"]))] = 99
        elif mutation == "verdict":
            evaluation["verdict"] = "fail"
        elif mutation == "independent":
            evaluation["independent"] = False
        else:
            evaluation["split"] = "development"
        forged["artifact_digest"] = hashlib.sha256(
            json.dumps(forged, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        with pytest.raises(ValueError, match="trusted observational replay artifact mismatch"):
            trusted_observational_replay(specification, root, claimed_artifact=forged)


def test_required_metrics_floors_and_independent_groups_fail_closed(tmp_path):
    replay_path, dataset_path, _ = write_replay(tmp_path, direct_rows())
    value = json.loads(dataset_path.read_text())
    value["datasets"][0]["measurement_floors"].pop("rpm_nrmse")
    dataset_path.write_text(json.dumps(value))
    specification, root = ObservationalReplaySpecification.load(replay_path)
    with pytest.raises(ValueError, match="measurement floors"):
        trusted_observational_replay(specification, root)

    replay_path, _, _ = write_replay(tmp_path / "floor", direct_rows())
    specification, root = ObservationalReplaySpecification.load(replay_path)
    dataset_path = root / specification.dataset_manifest
    value = json.loads(dataset_path.read_text())
    value["datasets"][0]["measurement_floors"]["rpm_nrmse"] = 1.0
    dataset_path.write_text(json.dumps(value))
    assert trusted_observational_replay(specification, root)["verdicts"]["observational"] == "insufficient"

    copied = direct_rows()[:-1] + [("f2", "direct-crazyflie", "flight", "flight-run-1")]
    replay_path, _, _ = write_replay(tmp_path / "copied", copied)
    specification, root = ObservationalReplaySpecification.load(replay_path)
    assert trusted_observational_replay(specification, root)["verdicts"]["observational"] == "insufficient"


def test_synthetic_fixture_cannot_make_direct_release_claim(tmp_path):
    rows = [(name, "synthetic", domain, run_id) for name, _, domain, run_id in direct_rows()]
    replay_path, _, _ = write_replay(tmp_path, rows)
    specification, root = ObservationalReplaySpecification.load(replay_path)
    actual = trusted_observational_replay(specification, root)
    assert actual["evaluations"][0]["verdict"] == "insufficient"
    assert actual["verdicts"]["observational"] == "insufficient"


def test_report_requires_trusted_observational_replay_and_allows_absence(tmp_path):
    output = tmp_path / "report.json"
    overlay = tmp_path / "overlay.json"
    overlay.write_text(json.dumps(synthetic_crazyflie_overlay()))
    base = Path("FlightDynamics/Home/UAS/Platforms/data/crazyflie_2_1_public_v1")
    base_argv = [
        "--output",
        str(output),
        "--base",
        str(base),
        "--overlay",
        str(overlay),
    ]
    assert report.main(base_argv) == 0
    assert json.loads(output.read_text())["verdicts"]["overall"] == "insufficient"

    replay_path, _, _ = write_replay(tmp_path / "trusted", direct_rows())
    assert report.main(base_argv + ["--observational-replay", str(replay_path)]) == 0
    assert json.loads(output.read_text())["verdicts"]["observational"] == "insufficient"

    specification, root = ObservationalReplaySpecification.load(replay_path)
    forged = trusted_observational_replay(specification, root)
    forged["evaluations"][0]["verdict"] = "fail"
    claim = tmp_path / "forged.json"
    claim.write_text(json.dumps(forged))
    with pytest.raises(ValueError, match="trusted observational replay artifact mismatch"):
        report.main(
            base_argv
            + [
                "--observational-replay",
                str(replay_path),
                "--observational-artifact",
                str(claim),
            ]
        )


@pytest.mark.observational
@pytest.mark.local_raw
def test_optional_data_environment_is_consumed():
    root = os.environ.get("ATP_UAS_OBSERVATIONS")
    if not root:
        pytest.skip("optional public data lake not installed")
    root = Path(root)
    assert root.is_dir() and any(root.rglob("receipt.json")), (
        "configured data lake has no verified receipt"
    )
