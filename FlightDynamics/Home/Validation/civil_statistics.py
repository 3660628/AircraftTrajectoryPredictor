"""Trusted, paired civil replay statistics derived only from verified detail rows."""
from __future__ import annotations

import json
import math
import os
import random
import shutil
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from typing import Any

from Home.Data.manifest import canonical_digest, canonical_json, file_digest

from .civil_prediction import verify_civil_replay

METRICS = (
    "endpoint_geodesic_m", "along_track_error_m", "cross_track_error_m",
    "baro_altitude_change_error_ft", "geom_altitude_change_error_ft",
    "ground_speed_error_kt", "track_error_deg",
)
ABSOLUTE_METRICS = {"endpoint_geodesic_m"}
FROZEN_THRESHOLDS = {
    "status": "research-provisional",
    "source": "repository-frozen-not-fit-to-observation-date",
    "minimumGroupsPerCell": 30,
    "minimumWindowsPerCell": 100,
    "minimumDatesPerCell": 3,
    "minimumOverallCoverage": 0.95,
    "minimumPhaseCoverage": 0.90,
}


def _canonical(value: object) -> bytes:
    return canonical_json(value).encode("utf-8")


def _sha256(path: Path) -> str:
    return file_digest(path)[0]


def _quantile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = probability * (len(ordered) - 1)
    left = math.floor(position)
    fraction = position - left
    return ordered[left] + fraction * (ordered[min(left + 1, len(ordered) - 1)] - ordered[left])


def _summary(values: list[float]) -> dict[str, float | int]:
    return {
        "n": len(values), "median": median(values),
        "mae": sum(abs(value) for value in values) / len(values),
        "rmse": math.sqrt(sum(value * value for value in values) / len(values)),
        "p90Absolute": _quantile([abs(value) for value in values], 0.90),
        "p95Absolute": _quantile([abs(value) for value in values], 0.95),
        "signedBias": sum(values) / len(values),
    }


def _loss(row: dict[str, Any], metric: str) -> float | None:
    value = row["metrics"].get(metric) if row["metrics"] is not None else None
    if value is None:
        return None
    return value if metric in ABSOLUTE_METRICS else abs(value)


def _bootstrap_effects(pairs: list[dict[str, Any]], metric: str, *, seed: int, samples: int) -> dict[str, Any]:
    effects = [(_loss(item["bada"], metric), _loss(item["baseline"], metric), item) for item in pairs]
    effects = [(b - c, item) for b, c, item in effects if b is not None and c is not None]
    if not effects:
        return {"nPairs": 0, "status": "insufficient"}
    values = [value for value, _ in effects]
    dates: dict[str, list[tuple[float, dict[str, Any]]]] = defaultdict(list)
    for value, item in effects:
        dates[item["bada"]["observation_date"]].append((value, item))
    rng = random.Random(seed)
    estimates = []
    date_keys = sorted(dates)
    for _ in range(samples):
        sampled = []
        for date in rng.choices(date_keys, k=len(date_keys)):
            groups: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
            for value, item in dates[date]:
                row = item["bada"]
                groups[row["aircraft_group_id"]][row["segment_id"]].append(value)
            for group in rng.choices(sorted(groups), k=len(groups)):
                segments = groups[group]
                for segment in rng.choices(sorted(segments), k=len(segments)):
                    sampled.extend(segments[segment])
        estimates.append(sum(sampled) / len(sampled))
    wins = sum(value < 0 for value in values)
    ties = sum(value == 0 for value in values)
    return {
        "nPairs": len(values), "meanAbsoluteDifferenceBadaMinusCvvr": sum(values) / len(values),
        "medianAbsoluteDifferenceBadaMinusCvvr": median(values),
        "winTieLoss": {"win": wins, "tie": ties, "loss": len(values) - wins - ties},
        "bootstrap": {"seed": seed, "samples": samples, "ci95": [_quantile(estimates, .025), _quantile(estimates, .975)],
                      "hierarchy": "date->aircraft_group->segment/window block" if len(date_keys) > 1 else "single-date aircraft-group cluster",
                      "crossDateInference": len(date_keys) > 1},
    }


def _compute_report(result: dict[str, Any], rows: list[dict[str, Any]], *, bootstrap_samples: int, seed: int) -> dict[str, Any]:
    raw_rows = len(rows)
    unique_states = {(row["window_id"], row["model"], row["mass_category"]) for row in rows}
    if len(unique_states) != raw_rows:
        raise ValueError("duplicate replay state rows would double count statistics")
    cells: dict[tuple[str, str, str, int, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row["status"] != "metric":
            continue
        model = row["model"] + (f":{row['mass_category']}" if row["mass_category"] else "")
        for metric in METRICS:
            if row["metrics"][metric] is not None:
                cells[(model, row["phase"], row["aircraft_typecode"], row["horizon_seconds"], metric)].append(row)
    cell_reports, insufficient = [], False
    for key, members in sorted(cells.items()):
        values = [member["metrics"][key[-1]] for member in members]
        groups = {member["aircraft_group_id"] for member in members}
        segments = {member["segment_id"] for member in members}
        dates = {member["observation_date"] for member in members}
        concentrations = Counter(member["aircraft_group_id"] for member in members)
        shares = [count / len(members) for count in concentrations.values()]
        enough = (len(groups) >= FROZEN_THRESHOLDS["minimumGroupsPerCell"] and len(members) >= FROZEN_THRESHOLDS["minimumWindowsPerCell"] and len(dates) >= FROZEN_THRESHOLDS["minimumDatesPerCell"])
        insufficient |= not enough
        cell_reports.append({"model": key[0], "phase": key[1], "aircraftType": key[2], "horizonSeconds": key[3], "metric": key[4],
            "groups": len(groups), "segments": len(segments), "dates": len(dates), **_summary(values),
            "clusterConcentration": {"maxShare": max(shares), "effectiveN": 1.0 / sum(share * share for share in shares)},
            "status": "development" if len(dates) < 3 else ("sufficient" if enough else "insufficient")})
    by_identity = {(r["window_id"], r["model"], r["mass_category"]): r for r in rows if r["status"] == "metric"}
    pairs = [
        {"bada": bada, "baseline": by_identity[(window, "cvvr", None)]}
        for (window, model, category), bada in by_identity.items()
        if model == "bada-corrected"
        and category == "AV"
        and (window, "cvvr", None) in by_identity
    ]
    paired = {metric: _bootstrap_effects(pairs, metric, seed=seed, samples=bootstrap_samples) for metric in METRICS}
    coverage = result["coverage"]
    coverage_ratios = {model: (counts.get("metric", 0) / counts["eligible"] if counts.get("eligible") else 0.0) for model, counts in coverage.items()}
    phase_ratios = {}
    for model, counts in result["phaseCounts"].items():
        model_rows = [r for r in rows if r["model"] + (f":{r['mass_category']}" if r["mass_category"] else "") == model]
        phase_ratios[model] = {phase: sum(r["status"] == "metric" and r["phase"] == phase for r in model_rows) / total for phase, total in counts.items()}
    hard_anomalies = sum(r["reason"] in {"invalid-pressure-altitude", "invalid-geometric-altitude", "phase-direction-reversal", "nonfinite-physical-state"} for r in rows)
    dates = {r["observation_date"] for r in rows}
    release_rows = sum(r["split"] == "release" for r in rows)
    sampling_gate = (not insufficient and len(dates) >= 3 and release_rows > 0 and hard_anomalies == 0 and all(value >= FROZEN_THRESHOLDS["minimumOverallCoverage"] for value in coverage_ratios.values()) and all(value >= FROZEN_THRESHOLDS["minimumPhaseCoverage"] for phases in phase_ratios.values() for value in phases.values()))
    assumptions = Counter(a for r in rows if r["prediction"] for a in r["prediction"]["assumptions"])
    mass_spread = defaultdict(list)
    for pair in pairs:
        mass_spread[pair["bada"]["window_id"]].append(pair["bada"]["metrics"]["endpoint_geodesic_m"])
    threshold_policy = dict(FROZEN_THRESHOLDS)
    threshold_digest = canonical_digest(threshold_policy)
    return {"schemaVersion": "civil-statistics-report-v1", "source": {"replayContentKey": result["contentKey"], "detailSha256": result["detail"]["sha256"]},
        "rowSemantics": {"rawEvaluationRows": raw_rows, "uniqueTimestampStates": len(unique_states), "doubleCounting": "forbidden; one window/model/mass scenario is one state"},
        "cells": cell_reports, "coverage": {"funnel": coverage, "ratios": coverage_ratios, "phaseRatios": phase_ratios, "reasons": dict(sorted(Counter(r["reason"] for r in rows if r["reason"]).items()))},
        "pairedCvvr": paired, "thresholdPolicy": threshold_policy, "thresholdDigest": threshold_digest,
        "performanceAcceptance": {"status": "not-established", "version": "civil-performance-acceptance-v1", "thresholds": {}, "requiredFutureFields": ["metric", "population", "horizonSeconds", "maximumError", "unit", "source", "rationale"]},
        "decision": {"status": "insufficient", "samplingGatesPass": sampling_gate, "claim": "performance thresholds not established", "singleDate": len(dates) == 1, "releaseRows": release_rows},
        "errorBudget": {"initialQuality": {"nicNacpSilQuantizationCoverage": "not present in normalized replay detail"}, "unknownWind": raw_rows,
            "groundSpeedAsTas": assumptions["ground-speed-as-tas-still-air"], "observedTas": assumptions["tas-observed"],
            "massScenarioSpread": {"meaning": "sensitivity range, not probability confidence interval", "windows": sum(len(v) > 1 for v in mass_spread.values())},
            "datumAvailability": {"status": "unknown" if not any(r["metrics"] and r["metrics"]["geom_altitude_change_error_ft"] is not None for r in rows) else "verified-compatible", "geomMetrics": sum(r["metrics"] is not None and r["metrics"]["geom_altitude_change_error_ft"] is not None for r in rows)},
            "stepConvergence": {"status": "development", "requiredDtSeconds": [1.0, 0.5, 0.25], "claim": "not allocated to unidentifiable error components"}},
        "hardAnomalies": hard_anomalies, "bootstrapConfig": {"seed": seed, "samples": bootstrap_samples}}


def verify_civil_statistics(artifact: Path, *, replay_artifact: Path, normalized_artifacts: dict[str, Path], segment_artifact: Path) -> dict[str, Any]:
    artifact = Path(artifact).resolve(strict=True)
    report_path = artifact / "report.json" if artifact.is_dir() else artifact
    report = json.loads(report_path.read_text())
    _validate_statistics_schema(report)
    replay = verify_civil_replay(replay_artifact, normalized_artifacts=normalized_artifacts, segment_artifact=segment_artifact)
    detail_path = Path(replay_artifact) / "replay-detail.json"
    rows = json.loads(detail_path.read_text())["evaluations"]
    config = report["bootstrapConfig"]
    expected = _compute_report(replay, rows, bootstrap_samples=config["samples"], seed=config["seed"])
    content_key = canonical_digest(expected)
    expected["contentKey"] = content_key
    if report != expected or report_path.parent.name != content_key or report_path.name != "report.json":
        raise ValueError("civil statistics report does not match verified replay detail")
    return report


def _validate_statistics_schema(report: object) -> None:
    try:
        import jsonschema
    except ImportError as exc:
        raise ValueError("jsonschema is required for trusted civil statistics") from exc
    schema = json.loads((Path(__file__).with_name("schema") / "civil-statistics-report-v1.schema.json").read_text())
    jsonschema.Draft202012Validator(schema).validate(report)


def build_civil_statistics(replay_artifact: Path, output_root: Path, *, normalized_artifacts: dict[str, Path] | None = None, segment_artifact: Path | None = None, bootstrap_samples: int = 10_000, seed: int = 20260726) -> dict[str, Any]:
    if bootstrap_samples <= 0 or not isinstance(seed, int):
        raise ValueError("bootstrap_samples must be positive and seed must be an integer")
    if normalized_artifacts is None or segment_artifact is None:
        verify_civil_replay(replay_artifact)
        raise ValueError("explicit normalized_artifacts and segment_artifact mappings are required")
    result = verify_civil_replay(replay_artifact, normalized_artifacts=normalized_artifacts, segment_artifact=segment_artifact)
    rows = json.loads((Path(replay_artifact) / "replay-detail.json").read_text())["evaluations"]
    report = _compute_report(result, rows, bootstrap_samples=bootstrap_samples, seed=seed)
    content_key = canonical_digest(report)
    report["contentKey"] = content_key
    target = Path(output_root) / content_key
    if target.exists():
        return verify_civil_statistics(target, replay_artifact=replay_artifact, normalized_artifacts=normalized_artifacts, segment_artifact=segment_artifact)
    Path(output_root).mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=f".{content_key}.", dir=output_root))
    try:
        (temp / "report.json").write_bytes(_canonical(report) + b"\n")
        try:
            os.replace(temp, target)
        except OSError:
            if not target.exists():
                raise
            shutil.rmtree(temp, ignore_errors=True)
            return verify_civil_statistics(target, replay_artifact=replay_artifact, normalized_artifacts=normalized_artifacts, segment_artifact=segment_artifact)
    except BaseException:
        shutil.rmtree(temp, ignore_errors=True)
        raise
    return report

__all__ = ["FROZEN_THRESHOLDS", "build_civil_statistics", "verify_civil_statistics"]
