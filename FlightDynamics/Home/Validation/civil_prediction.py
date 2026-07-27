"""Strict per-window civil prediction metrics and content-addressed replay artifacts."""

from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Iterable

from Home.Data.manifest import canonical_digest, canonical_json, file_digest
from Home.Simulation.civil_open_loop import (
    CivilModelResult,
    CivilPrediction,
    ModelPolicy,
    predict_civil_window,
)

from .civil_windows import (
    LoadedCivilWindow,
    build_verified_normalized_snapshot,
    load_civil_window,
)

EARTH_RADIUS_M = 6_371_008.8


@dataclass(frozen=True, slots=True)
class CivilMetrics:
    endpoint_geodesic_m: float
    along_track_error_m: float
    cross_track_error_m: float
    baro_altitude_change_error_ft: float
    geom_altitude_change_error_ft: float | None
    ground_speed_error_kt: float | None
    track_error_deg: float | None


@dataclass(frozen=True, slots=True)
class CivilWindowEvaluation:
    window_id: str
    model: str
    phase: str
    horizon_seconds: int
    status: str
    reason: str | None
    prediction: CivilPrediction | None
    metrics: CivilMetrics | None
    endpoint_overshoot_seconds: float
    aircraft_group_id: str
    segment_id: str
    observation_date: str
    aircraft_typecode: str
    split: str
    mass_category: str | None


def _inverse(lat1: float, lon1: float, lat2: float, lon2: float) -> tuple[float, float]:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    bearing = math.atan2(y, x)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    distance = EARTH_RADIUS_M * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1 - a)))
    return distance, math.degrees(bearing) % 360.0


def evaluate_prediction(
    window: LoadedCivilWindow, result: CivilModelResult
) -> CivilWindowEvaluation:
    start, truth = window.start, window.truth
    if result.prediction is None:
        return CivilWindowEvaluation(
            start.window_id,
            "unknown",
            start.phase_label_audit_only,
            start.nominal_horizon_seconds,
            "rejected",
            result.reason.value,
            None,
            None,
            truth.endpoint_overshoot_seconds,
            start.aircraft_group_id,
            start.segment_id,
            start.observation_date,
            start.aircraft_typecode,
            start.split,
            None,
        )
    prediction = result.prediction
    distance, bearing = _inverse(
        truth.latitude_deg, truth.longitude_deg, prediction.latitude_deg, prediction.longitude_deg
    )
    relative = math.radians((bearing - start.t0.track_deg + 180.0) % 360.0 - 180.0)
    track_error = (
        None
        if truth.track_deg is None
        else (prediction.track_deg - truth.track_deg + 180.0) % 360.0 - 180.0
    )
    metrics = CivilMetrics(
        endpoint_geodesic_m=distance,
        along_track_error_m=distance * math.cos(relative),
        cross_track_error_m=distance * math.sin(relative),
        baro_altitude_change_error_ft=(prediction.baro_altitude_ft - start.t0.baro_altitude_ft)
        - (truth.baro_altitude_ft - start.t0.baro_altitude_ft),
        geom_altitude_change_error_ft=(prediction.geom_altitude_ft - start.t0.geom_altitude_ft)
        - (truth.geom_altitude_ft - start.t0.geom_altitude_ft)
        if truth.geom_datum_compatible
        and prediction.geom_altitude_ft is not None
        and start.t0.geom_altitude_ft is not None
        else None,
        ground_speed_error_kt=None
        if truth.ground_speed_kt is None
        else prediction.ground_speed_kt - truth.ground_speed_kt,
        track_error_deg=track_error,
    )
    if not all(math.isfinite(value) for value in asdict(metrics).values() if value is not None):
        return CivilWindowEvaluation(
            start.window_id,
            prediction.model.value,
            start.phase_label_audit_only,
            start.nominal_horizon_seconds,
            "rejected",
            "nonfinite-metric",
            prediction,
            None,
            truth.endpoint_overshoot_seconds,
            start.aircraft_group_id,
            start.segment_id,
            start.observation_date,
            start.aircraft_typecode,
            start.split,
            prediction.mass_category,
        )
    return CivilWindowEvaluation(
        start.window_id,
        prediction.model.value,
        start.phase_label_audit_only,
        start.nominal_horizon_seconds,
        "metric",
        None,
        prediction,
        metrics,
        truth.endpoint_overshoot_seconds,
        start.aircraft_group_id,
        start.segment_id,
        start.observation_date,
        start.aircraft_typecode,
        start.split,
        prediction.mass_category,
    )


def _canonical(value: object) -> bytes:
    return canonical_json(value).encode("utf-8")


def _sha256_file(path: Path) -> str:
    return file_digest(path)[0]


def _policy_key(policy: ModelPolicy) -> str:
    category = policy.mass_sensitivity[0]
    return (
        f"{policy.model.value}:{category}"
        if policy.model.value.startswith("bada-")
        else policy.model.value
    )


def _load_schema(name: str) -> dict[str, Any]:
    return json.loads((Path(__file__).with_name("schema") / name).read_text())


def _validate_schema(instance: object, name: str) -> None:
    try:
        import jsonschema
    except ImportError as exc:
        raise ValueError("jsonschema is required for trusted civil replay") from exc
    jsonschema.Draft202012Validator(_load_schema(name)).validate(instance)


def _descriptor(path: Path, logical_name: str) -> dict[str, Any]:
    digest, size = file_digest(path)
    return {"logicalName": logical_name, "sha256": digest, "bytes": size}


def _request_key(request: dict[str, Any]) -> str:
    return canonical_digest(request)


def _result_manifest(result: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in result.items() if key != "contentKey"}


def _summary_from_detail(detail: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    coverage: dict[str, Counter[str]] = defaultdict(Counter)
    phases: dict[str, Counter[str]] = defaultdict(Counter)
    overshoots_by_window: dict[str, float] = {}
    for evaluation in detail["evaluations"]:
        key = evaluation["model"]
        if evaluation["mass_category"] is not None:
            key = f"{key}:{evaluation['mass_category']}"
        coverage[key]["eligible"] += 1
        if evaluation["status"] == "metric":
            for stage in ("supported", "initialized", "executed", "finite", "metric"):
                coverage[key][stage] += 1
        else:
            coverage[key]["unsupported"] += 1
            coverage[key][f"reason:{evaluation['reason']}"] += 1
        phases[key][evaluation["phase"]] += 1
        window_id = evaluation["window_id"]
        overshoot = evaluation["endpoint_overshoot_seconds"]
        previous = overshoots_by_window.setdefault(window_id, overshoot)
        if previous != overshoot:
            raise ValueError("civil replay models disagree on endpoint overshoot")
    overshoots = list(overshoots_by_window.values())
    return (
        {key: dict(sorted(value.items())) for key, value in sorted(coverage.items())},
        {key: dict(sorted(value.items())) for key, value in sorted(phases.items())},
        {"count": len(overshoots), "min": min(overshoots) if overshoots else None,
         "max": max(overshoots) if overshoots else None,
         "mean": sum(overshoots) / len(overshoots) if overshoots else None},
    )


def verify_civil_replay(
    artifact: Path,
    *,
    normalized_artifacts: dict[str, Path] | None = None,
    segment_artifact: Path | None = None,
    expected_request: dict[str, Any] | None = None,
    expected_request_key: str | None = None,
    expected_content_key: str | None = None,
) -> dict[str, Any]:
    """Strictly verify a replay using explicit logical-key-to-path mappings."""
    artifact = artifact.resolve(strict=True)
    result_path, request_path, detail_path = artifact / "result.json", artifact / "request.json", artifact / "replay-detail.json"
    if not all(path.is_file() for path in (result_path, request_path, detail_path)):
        raise ValueError("civil replay artifact is incomplete")
    result, request, detail = (json.loads(path.read_text()) for path in (result_path, request_path, detail_path))
    _validate_schema(request, "civil-replay-request-v1.schema.json")
    _validate_schema(detail, "civil-replay-detail-v1.schema.json")
    _validate_schema(result, "civil-replay-result-v1.schema.json")
    request_key = _request_key(request)
    if result["requestKey"] != request_key or (expected_request is not None and request != expected_request):
        raise ValueError("civil replay request mismatch")
    if expected_request_key is not None and request_key != expected_request_key:
        raise ValueError("civil replay request key mismatch")
    for descriptor, path in ((result["detail"], detail_path), (result["requestFile"], request_path)):
        if descriptor != _descriptor(path, path.name):
            raise ValueError(f"civil replay {path.name} identity mismatch")
    coverage, phases, overshoot = _summary_from_detail(detail)
    if result["coverage"] != coverage or result["phaseCounts"] != phases or result["endpointOvershootSeconds"] != overshoot:
        raise ValueError("civil replay claimed summary does not match detail")
    if result["codeDigest"] != canonical_digest(result["moduleDigests"]):
        raise ValueError("civil replay code digest mismatch")
    current_modules = {
        "civil_prediction": Path(__file__), "civil_windows": Path(__file__).with_name("civil_windows.py"),
        "civil_open_loop": Path(__file__).parents[1] / "Simulation" / "civil_open_loop.py",
        "atmosphere": Path(__file__).parents[1] / "Environment" / "AtmosphereModel.py",
        "integrator": Path(__file__).parents[1] / "BadaAircraftPerformance" / "BadaIntegratorFile.py",
        "phase_kernel": Path(__file__).parents[1] / "BadaAircraftPerformance" / "BadaCorrectedPhaseStepFile.py",
        "coordinator": Path(__file__).parents[1] / "BadaAircraftPerformance" / "BadaStepCoordinatorFile.py",
    }
    if result["moduleDigests"] != {name: _sha256_file(path) for name, path in current_modules.items()}:
        raise ValueError("civil replay implementation identity mismatch")
    if normalized_artifacts is not None:
        if set(normalized_artifacts) != set(request["normalizedArtifacts"]):
            raise ValueError("civil replay normalized artifact mapping mismatch")
        for key, supplied in normalized_artifacts.items():
            path = Path(supplied).resolve(strict=True)
            if path.name != key:
                raise ValueError("civil replay normalized content key/path mismatch")
            expected = request["normalizedArtifacts"][key]
            if expected != {"metadataSha256": _sha256_file(path / "metadata.json"), "tracksSha256": _sha256_file(path / "tracks.parquet")}:
                raise ValueError("civil replay normalized source identity mismatch")
    if segment_artifact is not None:
        segment = Path(segment_artifact).resolve(strict=True)
        expected = request["segmentArtifact"]
        actual = {"contentKey": segment.name, "eligibilitySha256": _sha256_file(segment / "eligibility.json"),
                  "segmentsSha256": _sha256_file(segment / "segments.parquet"), "windowsSha256": _sha256_file(segment / "window-index.parquet"),
                  "splitSha256": _sha256_file(segment / "split-manifest.json")}
        if expected != actual:
            raise ValueError("civil replay segment source identity mismatch")
    final_key = canonical_digest(_result_manifest(result))
    if result["contentKey"] != final_key or artifact.name != final_key or (expected_content_key and final_key != expected_content_key):
        raise ValueError("civil replay content key mismatch")
    return result


def evaluate_civil_artifact(
    normalized: Path | dict[str, Path],
    segments: Path,
    output_root: Path,
    policies: Iterable[ModelPolicy],
    *,
    limit: int | None = None,
    prehistory_seconds: float = 120.0,
    horizon_seconds: tuple[int, ...] | None = None,
) -> dict[str, Any]:
    import pyarrow.parquet as pq

    requested_policies = tuple(policies)
    policies = tuple(
        ModelPolicy(p.model, p.step_seconds, (category,), p.bada_dir)
        for p in requested_policies
        for category in (p.mass_sensitivity if p.model.value.startswith("bada-") else ("AV",))
    )
    window_rows = pq.read_table(
        segments / "window-index.parquet",
        columns=["window_id", "aircraft_group_id", "horizon_seconds"],
    ).to_pylist()
    selected_horizons = set(horizon_seconds or ())
    if selected_horizons:
        window_rows = [
            row for row in window_rows if row.get("horizon_seconds") in selected_horizons
        ]
    window_ids = sorted(row["window_id"] for row in window_rows)
    if limit is not None:
        window_ids = window_ids[:limit]
    selected = set(window_ids)
    groups = {row["aircraft_group_id"] for row in window_rows if row["window_id"] in selected}
    normalized_rows_by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    normalized_map = (
        normalized if isinstance(normalized, dict) else {normalized.resolve().name: normalized}
    )
    normalized_snapshots_by_key = {
        key: build_verified_normalized_snapshot(path) for key, path in normalized_map.items()
    }
    for artifact_key, artifact_path in normalized_map.items():
        normalized_file = normalized_snapshots_by_key[artifact_key].parquet
        for batch in normalized_file.iter_batches():
            for row in batch.to_pylist():
                if row["aircraft_group_id"] in groups:
                    normalized_rows_by_group[row["aircraft_group_id"]].append(row)
    normalized_rows_index = {
        group: tuple(rows) for group, rows in normalized_rows_by_group.items()
    }
    derived_verified = __import__(
        "Home.Validation.civil_windows", fromlist=["_verify_derived"]
    )._verify_derived(segments)
    _, _, segment_parquet, window_parquet = derived_verified
    segment_rows_by_id = {
        row["segment_id"]: row for row in segment_parquet.read().to_pylist()
    }
    window_rows_by_id = {
        row["window_id"]: row for row in window_parquet.read().to_pylist()
    }
    eligibility_path = segments / "eligibility.json"
    segment_files = [segments / name for name in ("segments.parquet", "window-index.parquet", "split-manifest.json")]
    normalized_descriptors = {
        key: {"metadataSha256": _sha256_file(path / "metadata.json"), "tracksSha256": _sha256_file(path / "tracks.parquet")}
        for key, path in sorted(normalized_map.items())
    }
    segment_descriptor = {
        "contentKey": segments.resolve().name,
        "eligibilitySha256": _sha256_file(eligibility_path),
        "segmentsSha256": _sha256_file(segment_files[0]),
        "windowsSha256": _sha256_file(segment_files[1]),
        "splitSha256": _sha256_file(segment_files[2]),
    }
    request = {
        "schemaVersion": "civil-replay-request-v1",
        "normalizedArtifacts": normalized_descriptors,
        "segmentArtifact": segment_descriptor,
        "windowIdsDigest": canonical_digest(window_ids),
        "models": [
            {"model": p.model.value, "stepSeconds": p.step_seconds, "massCategory": p.mass_sensitivity[0],
             "badaDirectoryConfigured": p.bada_dir is not None}
            for p in policies
        ],
        "prehistorySeconds": prehistory_seconds,
        "horizonSeconds": sorted(selected_horizons),
    }
    request_key = _request_key(request)

    module_paths = {
        "civil_prediction": Path(__file__),
        "civil_windows": Path(__file__).with_name("civil_windows.py"),
        "civil_open_loop": Path(__file__).parents[1] / "Simulation" / "civil_open_loop.py",
        "atmosphere": Path(__file__).parents[1] / "Environment" / "AtmosphereModel.py",
        "integrator": Path(__file__).parents[1]
        / "BadaAircraftPerformance"
        / "BadaIntegratorFile.py",
        "phase_kernel": Path(__file__).parents[1]
        / "BadaAircraftPerformance"
        / "BadaCorrectedPhaseStepFile.py",
        "coordinator": Path(__file__).parents[1]
        / "BadaAircraftPerformance"
        / "BadaStepCoordinatorFile.py",
    }
    module_digests = {name: _sha256_file(path) for name, path in module_paths.items()}
    code_digest = canonical_digest(module_digests)
    output_root.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=f".{request_key}.", dir=output_root))
    details = []
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    phase_counts: dict[str, Counter[str]] = defaultdict(Counter)
    overshoots = []
    source_digests = None
    try:
        for window_id in window_ids:
            window = load_civil_window(
                normalized,
                segments,
                window_id,
                prehistory_seconds=prehistory_seconds,
                _normalized_rows_by_group=normalized_rows_index,
                _derived_verified=derived_verified,
                _segment_rows_by_id=segment_rows_by_id,
                _window_rows_by_id=window_rows_by_id,
                _normalized_snapshots_by_key=normalized_snapshots_by_key,
            )
            source_digests = window.provenance
            overshoots.append(window.truth.endpoint_overshoot_seconds)
            for policy in policies:
                counts[_policy_key(policy)]["eligible"] += 1
                model_result = predict_civil_window(window.start, policy)
                if model_result.prediction is None:
                    counts[_policy_key(policy)]["unsupported"] += 1
                    counts[_policy_key(policy)][f"reason:{model_result.reason.value}"] += 1
                else:
                    counts[_policy_key(policy)]["supported"] += 1
                    counts[_policy_key(policy)]["initialized"] += 1
                    counts[_policy_key(policy)]["executed"] += 1
                    counts[_policy_key(policy)]["finite"] += 1
                evaluation = evaluate_prediction(window, model_result)
                if evaluation.prediction is None:
                    evaluation = replace(
                        evaluation,
                        model=policy.model.value,
                        mass_category=(
                            policy.mass_sensitivity[0]
                            if policy.model.value.startswith("bada-")
                            else None
                        ),
                    )
                if evaluation.metrics is not None:
                    counts[_policy_key(policy)]["metric"] += 1
                phase_counts[_policy_key(policy)][window.start.phase_label_audit_only] += 1
                details.append(asdict(evaluation))
        detail_path = temp / "replay-detail.json"
        detail_path.write_bytes(
            _canonical({"schemaVersion": "civil-replay-detail-v1", "evaluations": details}) + b"\n"
        )
        result = {
            "schemaVersion": "civil-replay-result-v1",
            "requestKey": request_key,
            "codeDigest": code_digest,
            "moduleDigests": module_digests,
            "policy": "civil-replay-v2",
            "sourceDigests": source_digests or {},
            "coverage": {key: dict(sorted(value.items())) for key, value in sorted(counts.items())},
            "phaseCounts": {
                key: dict(sorted(value.items())) for key, value in sorted(phase_counts.items())
            },
            "endpointOvershootSeconds": {
                "count": len(overshoots),
                "min": min(overshoots) if overshoots else None,
                "max": max(overshoots) if overshoots else None,
                "mean": sum(overshoots) / len(overshoots) if overshoots else None,
            },
            "detail": _descriptor(detail_path, detail_path.name),
            "claim": "replay evaluation; not observational validation",
        }
        request_path = temp / "request.json"
        request_path.write_bytes(_canonical(request) + b"\n")
        result["requestFile"] = _descriptor(request_path, request_path.name)
        result["contentKey"] = canonical_digest(result)
        target = output_root / result["contentKey"]
        (temp / "result.json").write_bytes(_canonical(result) + b"\n")
        try:
            os.replace(temp, target)
        except OSError:
            if not target.exists():
                raise
            shutil.rmtree(temp, ignore_errors=True)
            return verify_civil_replay(target, normalized_artifacts=normalized_map, segment_artifact=segments, expected_request=request)
    except BaseException:
        shutil.rmtree(temp, ignore_errors=True)
        raise
    return result


__all__ = [
    "CivilMetrics",
    "CivilWindowEvaluation",
    "evaluate_civil_artifact",
    "evaluate_prediction",
    "verify_civil_replay",
]
