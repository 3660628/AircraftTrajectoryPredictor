"""Trusted observational evaluation replay from frozen raw-lineage manifests."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

from Home.UAS.Platforms.model import canonical_digest

from .evaluation import EvidenceRecord, observational_verdict, scalar_metrics, step_metrics

EVALUATOR_VERSION = "crazyflie-observational-evaluator-v1"
EVALUATOR_CONFIG = {
    "required_release_flight_groups": 2,
    "threshold_direction": "maximum",
    "synthetic_release_eligible": False,
}
_HEX = frozenset("0123456789abcdef")
_IDENTITY_FIELDS = {
    "source_dataset",
    "platform_id",
    "hardware_config",
    "vehicle_id",
    "battery_id",
    "propeller_id",
    "defect_id",
    "session_id",
    "experiment_day",
    "flight_id",
    "run_id",
    "raw_parent_digest",
}
_LEAKAGE_FIELDS = (
    "raw_parent_digest",
    "run_id",
    "vehicle_id",
    "battery_id",
    "propeller_id",
    "defect_id",
    "session_id",
)


def _strict_load(path):
    def hook(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    value = json.loads(
        Path(path).read_text(encoding="utf-8"),
        object_pairs_hook=hook,
        parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)),
    )

    def finite(item):
        if isinstance(item, float) and not math.isfinite(item):
            raise ValueError("non-finite JSON")
        if isinstance(item, dict):
            for child in item.values():
                finite(child)
        elif isinstance(item, list):
            for child in item:
                finite(child)

    finite(value)
    return value


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _resolve(root, relative):
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if root != path and root not in path.parents:
        raise ValueError("replay path escapes its root")
    return path


def _threshold_contract():
    path = Path(__file__).with_name("thresholds-v1.json")
    value = _strict_load(path)
    if value.get("schema_version") != "crazyflie-observational-thresholds-v2":
        raise ValueError("unsupported observational thresholds")
    acceptance = value.get("performanceAcceptance")
    definitions = value.get("metricDefinitions")
    if (not isinstance(acceptance, dict) or acceptance.get("status") != "not-established" or acceptance.get("thresholds") != {} or
        not isinstance(definitions, dict) or set(definitions) != {"prop_motor", "battery", "flight"} or any(not isinstance(names, list) or not names or len(names) != len(set(names)) for names in definitions.values())):
        raise ValueError("performance acceptance thresholds must remain explicitly not established")
    return path, value


@dataclass(frozen=True, slots=True)
class ObservationalReplaySpecification:
    dataset_manifest: str
    split_manifest: str
    artifact: str | None = None
    evaluator_version: str = EVALUATOR_VERSION
    evaluator_config: dict | None = None

    def __post_init__(self):
        config = dict(EVALUATOR_CONFIG if self.evaluator_config is None else self.evaluator_config)
        object.__setattr__(self, "evaluator_config", config)
        if self.evaluator_version != EVALUATOR_VERSION or config != EVALUATOR_CONFIG:
            raise ValueError("unsupported observational evaluator version or config")

    @classmethod
    def load(cls, path):
        source = Path(path)
        value = _strict_load(source)
        allowed = {
            "dataset_manifest",
            "split_manifest",
            "artifact",
            "evaluator_version",
            "evaluator_config",
        }
        if (
            not isinstance(value, dict)
            or set(value) - allowed
            or not {
                "dataset_manifest",
                "split_manifest",
            }
            <= set(value)
        ):
            raise ValueError("invalid observational replay specification")
        return cls(**value), source.parent


def _validate_identity(identity):
    if not isinstance(identity, dict) or set(identity) != _IDENTITY_FIELDS:
        raise ValueError("dataset identity fields are incomplete")
    if any(not isinstance(identity[key], str) or not identity[key] for key in _IDENTITY_FIELDS):
        raise ValueError("dataset identity values are required")
    digest = identity["raw_parent_digest"]
    if len(digest) != 64 or any(char not in _HEX for char in digest):
        raise ValueError("raw_parent_digest must be sha256")


def _load_manifests(specification, root):
    dataset_path = _resolve(root, specification.dataset_manifest)
    split_path = _resolve(root, specification.split_manifest)
    datasets = _strict_load(dataset_path)
    splits = _strict_load(split_path)
    if (
        not isinstance(datasets, dict)
        or set(datasets) != {"schema_version", "frozen", "datasets"}
        or datasets["schema_version"] != "crazyflie-observational-datasets-v1"
        or datasets["frozen"] is not True
        or not isinstance(datasets["datasets"], list)
        or not datasets["datasets"]
    ):
        raise ValueError("invalid frozen dataset manifest")
    if (
        not isinstance(splits, dict)
        or set(splits) != {"schema_version", "frozen", "assignments"}
        or splits["schema_version"] != "crazyflie-observational-splits-v1"
        or splits["frozen"] is not True
        or not isinstance(splits["assignments"], dict)
    ):
        raise ValueError("invalid frozen split manifest")
    ids = [row.get("dataset_id") for row in datasets["datasets"]]
    if len(ids) != len(set(ids)) or any(not isinstance(value, str) or not value for value in ids):
        raise ValueError("dataset ids must be unique and non-empty")
    if set(splits["assignments"]) != set(ids) or any(
        value not in {"identification", "development", "release"}
        for value in splits["assignments"].values()
    ):
        raise ValueError("split assignments must exactly cover datasets")
    seen = {key: {} for key in _LEAKAGE_FIELDS}
    for row in datasets["datasets"]:
        required = {
            "dataset_id",
            "domain",
            "evidence_level",
            "platform_id",
            "normalized_artifact",
            "normalized_sha256",
            "identity",
            "measurement_floors",
            "limitations",
        }
        if set(row) != required:
            raise ValueError("invalid dataset manifest entry")
        _validate_identity(row["identity"])
        if (
            row["identity"]["source_dataset"] != row["dataset_id"]
            or row["identity"]["platform_id"] != row["platform_id"]
        ):
            raise ValueError("dataset identity mismatch")
        split = splits["assignments"][row["dataset_id"]]
        for key in _LEAKAGE_FIELDS:
            value = row["identity"][key]
            prior = seen[key].get(value)
            if prior is not None and prior != split:
                raise ValueError(f"{key} leaks across splits")
            seen[key][value] = split
    return dataset_path, split_path, datasets["datasets"], splits["assignments"]


def _compute_metric(name, comparison):
    if not isinstance(comparison, dict) or "kind" not in comparison:
        raise ValueError(f"invalid normalized comparison for {name}")
    kind = comparison["kind"]
    if kind == "nrmse" and set(comparison) == {"kind", "reference", "prediction", "scale"}:
        return scalar_metrics(
            comparison["reference"], comparison["prediction"], scale=comparison["scale"]
        )["nrmse"]
    if kind in {"rise_time_s", "settling_time_s"} and set(comparison) == {
        "kind",
        "time_s",
        "reference",
        "prediction",
    }:
        return step_metrics(
            comparison["time_s"], comparison["reference"], comparison["prediction"]
        )[kind]
    raise ValueError(f"unsupported normalized comparison for {name}")


def _evaluate_dataset(row, split, root, thresholds):
    domain = row["domain"]
    if domain not in thresholds:
        raise ValueError("unknown observational domain")
    required_metrics = set(thresholds[domain])
    floors = row["measurement_floors"]
    if not isinstance(floors, dict) or set(floors) != required_metrics:
        raise ValueError("measurement floors must exactly cover required metrics")
    artifact_path = _resolve(root, row["normalized_artifact"])
    if _sha256(artifact_path) != row["normalized_sha256"]:
        raise ValueError("normalized artifact hash mismatch")
    artifact = _strict_load(artifact_path)
    if (
        not isinstance(artifact, dict)
        or set(artifact)
        != {
            "schema_version",
            "dataset_id",
            "domain",
            "source",
            "evidence",
            "comparisons",
        }
        or artifact["schema_version"] != "uas-normalized-evidence-v1"
        or artifact["dataset_id"] != row["dataset_id"]
        or artifact["domain"] != domain
        or set(artifact["source"]) != {"raw_sha256"}
        or artifact["source"]["raw_sha256"] != row["identity"]["raw_parent_digest"]
        or set(artifact["evidence"]) != {"level", "platform_id"}
        or artifact["evidence"]["level"] != row["evidence_level"]
        or artifact["evidence"]["platform_id"] != row["platform_id"]
        or not isinstance(artifact["comparisons"], dict)
        or set(artifact["comparisons"]) != required_metrics
    ):
        raise ValueError("normalized evidence does not match frozen manifest")
    if (
        row["evidence_level"] == "direct-crazyflie"
        and row["platform_id"] != "crazyflie_2_1_public_v1"
    ):
        raise ValueError("direct evidence platform mismatch")
    if row["evidence_level"] == "synthetic" and row["platform_id"] == "crazyflie_2_1_public_v1":
        raise ValueError("synthetic evidence cannot impersonate direct evidence")
    metrics = {
        name: _compute_metric(name, artifact["comparisons"][name]) for name in required_metrics
    }
    gates = {}
    for name in sorted(required_metrics):
        floor = float(floors[name])
        value = float(metrics[name])
        if not all(math.isfinite(item) and item >= 0 for item in (floor, value)):
            raise ValueError("metrics and floors must be finite and non-negative")
        gates[name] = {"value": value, "target": None, "measurement_floor": floor, "verdict": "insufficient"}
    verdict = (
        "insufficient"
        if any(gate["verdict"] == "insufficient" for gate in gates.values())
        else "pass"
        if all(gate["verdict"] == "pass" for gate in gates.values())
        else "fail"
    )
    identity = row["identity"]
    run_group = canonical_digest(
        {
            key: identity[key]
            for key in (
                "raw_parent_digest",
                "run_id",
                "vehicle_id",
                "battery_id",
                "propeller_id",
                "defect_id",
                "session_id",
            )
        }
    )
    direct_release = (
        row["evidence_level"] == "direct-crazyflie"
        and row["platform_id"] == "crazyflie_2_1_public_v1"
        and split == "release"
    )
    return {
        "schema_version": "crazyflie-observational-evaluation-v1",
        "dataset_id": row["dataset_id"],
        "domain": domain,
        "evidence_level": row["evidence_level"],
        "platform_id": row["platform_id"],
        "split": split,
        "run_group": run_group,
        "independent": direct_release or row["evidence_level"] != "direct-crazyflie",
        "metrics": dict(sorted(metrics.items())),
        "gates": gates,
        "verdict": verdict,
        "normalized_sha256": row["normalized_sha256"],
        "limitations": list(row["limitations"]),
    }


def trusted_observational_replay(specification, root=Path("."), *, claimed_artifact=None):
    if not isinstance(specification, ObservationalReplaySpecification):
        raise TypeError("specification must be ObservationalReplaySpecification")
    root = Path(root)
    threshold_path, threshold_contract = _threshold_contract()
    dataset_path, split_path, rows, splits = _load_manifests(specification, root)
    evaluations = [
        _evaluate_dataset(
            row, splits[row["dataset_id"]], dataset_path.parent, threshold_contract["metricDefinitions"]
        )
        for row in rows
    ]
    records = [
        EvidenceRecord(
            item["dataset_id"],
            item["evidence_level"],
            item["platform_id"],
            item["domain"],
            item["split"],
            item["run_group"],
            item["independent"],
            item["verdict"] == "pass",
        )
        for item in evaluations
        if item["verdict"] != "insufficient"
    ]
    aggregate = observational_verdict(records)
    if any(item["verdict"] == "insufficient" for item in evaluations):
        aggregate = {
            "observational": "insufficient",
            "reality_accuracy": "insufficient",
            "reason": "required observational measurements are insufficient",
        }
    input_hashes = {
        "dataset_manifest": _sha256(dataset_path),
        "split_manifest": _sha256(split_path),
        "thresholds": _sha256(threshold_path),
        "evaluator_source": _sha256(Path(__file__)),
        "evaluator_version": hashlib.sha256(EVALUATOR_VERSION.encode()).hexdigest(),
        "evaluator_config": canonical_digest(EVALUATOR_CONFIG),
    }
    actual = {
        "schema_version": "crazyflie-observational-replay-v1",
        "threshold_version": threshold_contract["schema_version"],
        "performanceAcceptance": threshold_contract["performanceAcceptance"],
        "evaluator_version": EVALUATOR_VERSION,
        "evaluator_config": EVALUATOR_CONFIG,
        "input_hashes": dict(sorted(input_hashes.items())),
        "evaluations": evaluations,
        "verdicts": aggregate,
    }
    actual["artifact_digest"] = canonical_digest(actual)
    claim = claimed_artifact
    if claim is None and specification.artifact is not None:
        claim = _strict_load(_resolve(root, specification.artifact))
    if claim is not None and canonical_digest(claim) != canonical_digest(actual):
        raise ValueError("trusted observational replay artifact mismatch")
    return actual
