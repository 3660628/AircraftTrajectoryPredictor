"""Preregistered observational metrics, uncertainty, and evidence gates."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

EVIDENCE_LEVELS = ("direct-crazyflie", "component-method-other-platform", "synthetic")
REQUIRED_DOMAINS = {"prop_motor", "battery", "flight"}
CLAIM_REQUIREMENTS = {
    "flight_response_observational": {
        "domain": "flight_response",
        "allowed_observations": frozenset({"position", "velocity", "attitude"}),
        "interpretation": "estimator response, not truth accuracy",
    },
    "fault_detection_validation": {
        "domain": "fault_detection",
        "allowed_observations": frozenset({"nominal_defect_features", "classification"}),
        "interpretation": "frozen nominal-vs-defect split; no physics promotion",
    },
    "full_6dof": {
        "domains": frozenset({"prop_motor", "battery", "flight"}),
        "interpretation": "requires direct measurements in every domain",
    },
}
THRESHOLD_VERSION = "crazyflie-observational-thresholds-v2"


@dataclass(frozen=True, slots=True)
class EvidenceRecord:
    dataset_id: str
    level: str
    platform_id: str
    domain: str
    split: str
    run_group: str
    independent: bool
    passed: bool

    def __post_init__(self):
        if self.level not in EVIDENCE_LEVELS or self.split not in {
            "identification",
            "development",
            "release",
        }:
            raise ValueError("invalid evidence record")
        if self.level == "direct-crazyflie" and self.platform_id != "crazyflie_2_1_public_v1":
            raise ValueError("direct evidence platform mismatch")
        if self.level != "direct-crazyflie" and not self.independent:
            raise ValueError("non-direct evidence must declare lineage independence")


def scalar_metrics(reference, prediction, *, scale=None):
    ref, pred = np.asarray(reference, float), np.asarray(prediction, float)
    if (
        ref.shape != pred.shape
        or not ref.size
        or not np.all(np.isfinite(ref))
        or not np.all(np.isfinite(pred))
    ):
        raise ValueError("finite paired observations required")
    residual = pred - ref
    denominator = float(scale if scale is not None else np.ptp(ref))
    return {
        "nrmse": float(np.sqrt(np.mean(residual**2)) / denominator)
        if denominator > 0
        else math.inf,
        "bias": float(np.mean(residual)),
        "p95_abs": float(np.percentile(np.abs(residual), 95)),
    }


def step_metrics(time_s, reference, prediction):
    t, ref, pred = map(lambda x: np.asarray(x, float), (time_s, reference, prediction))
    if t.shape != ref.shape or ref.shape != pred.shape or t.size < 4 or np.any(np.diff(t) <= 0):
        raise ValueError("ordered paired step samples required")
    initial, final = float(ref[0]), float(ref[-1])
    span = final - initial
    if span == 0:
        raise ValueError("step amplitude is zero")
    direction = 1 if span > 0 else -1
    normalized = direction * (pred - initial) / abs(span)

    def first(level):
        indices = np.flatnonzero(normalized >= level)
        return float(t[indices[0]] - t[0]) if indices.size else math.inf

    rise = first(0.9) - first(0.1)
    tolerance = 0.02 * abs(span)
    settling = math.inf
    for index in range(t.size):
        if np.all(np.abs(pred[index:] - final) <= tolerance):
            settling = float(t[index] - t[0])
            break
    return {"rise_time_s": float(rise), "settling_time_s": settling}


def interval_coverage(reference, lower, upper):
    ref, low, high = map(lambda x: np.asarray(x, float), (reference, lower, upper))
    if ref.shape != low.shape or low.shape != high.shape or not ref.size or np.any(low > high):
        raise ValueError("invalid prediction interval")
    covered = (low <= ref) & (ref <= high)
    return {
        "coverage": float(np.mean(covered)),
        "count": int(ref.size),
        "covered": int(covered.sum()),
    }


def wilson_interval(failures, total, confidence_z=1.959963984540054):
    if not 0 <= failures <= total or total <= 0:
        raise ValueError("invalid failure count")
    p = failures / total
    z2 = confidence_z**2
    denominator = 1 + z2 / total
    center = (p + z2 / (2 * total)) / denominator
    radius = confidence_z * math.sqrt(p * (1 - p) / total + z2 / (4 * total**2)) / denominator
    return {
        "failure_rate": p,
        "wilson_low": max(0.0, center - radius),
        "wilson_high": min(1.0, center + radius),
        "failures": failures,
        "total": total,
    }


def evaluate_thresholds(metrics, thresholds, measurement_floors):
    if not isinstance(thresholds, dict) or not thresholds:
        raise ValueError("thresholds must be non-empty")
    required = set(thresholds)
    if set(metrics) != required or set(measurement_floors) != required:
        raise ValueError("metrics and measurement floors must exactly match thresholds")
    verdicts = {}
    for name, target in thresholds.items():
        target = float(target)
        floor = float(measurement_floors[name])
        value = float(metrics[name])
        if not all(math.isfinite(x) and x >= 0 for x in (target, floor, value)):
            raise ValueError("metrics, thresholds, and floors must be finite and non-negative")
        verdicts[name] = {
            "value": value,
            "target": target,
            "measurement_floor": floor,
            "verdict": "insufficient"
            if floor > target
            else ("pass" if value <= target else "fail"),
        }
    return verdicts


def observational_verdict(records):
    records = tuple(records)
    direct_release = [
        x
        for x in records
        if x.level == "direct-crazyflie" and x.independent and x.split == "release"
    ]
    domains = {x.domain for x in direct_release}
    flights = {x.run_group for x in direct_release if x.domain == "flight"}
    complete = REQUIRED_DOMAINS <= domains and len(flights) >= 2
    if not complete:
        return {
            "observational": "insufficient",
            "reality_accuracy": "insufficient",
            "reason": "requires direct independent release prop_motor, battery, and at least two flight run groups",
        }
    return {
        "observational": "insufficient",
        "reality_accuracy": "insufficient",
        "performanceAcceptance": {"status": "not-established"},
        "reason": "domain-defensible external performance thresholds are not established",
    }


def claim_scoped_verdict(
    claim,
    records,
    *,
    measurement_floors,
    comparison_kind=None,
    truth_in_loop=None,
    command_semantics_observed=True,
    initial_full_state_observed=True,
):
    """Fail-closed scientific verdict for one explicitly named claim."""
    if claim not in CLAIM_REQUIREMENTS:
        raise ValueError("unknown observational claim")
    if not isinstance(measurement_floors, dict) or not measurement_floors:
        return {
            "claim": claim,
            "verdict": "insufficient",
            "reason": "direct measurement floors required",
        }
    if any(
        value is None or not math.isfinite(float(value)) or float(value) < 0
        for value in measurement_floors.values()
    ):
        return {"claim": claim, "verdict": "insufficient", "reason": "invalid measurement floor"}
    if comparison_kind == "teacher_forced":
        return {
            "claim": claim,
            "verdict": "unsupported",
            "reason": "teacher-forced replay cannot pass",
        }
    if comparison_kind == "closed_loop" and truth_in_loop is not False:
        return {
            "claim": claim,
            "verdict": "unsupported",
            "reason": "closed loop requires truth_in_loop=false",
        }
    if comparison_kind == "open_loop" and (
        not command_semantics_observed or not initial_full_state_observed
    ):
        return {
            "claim": claim,
            "verdict": "unsupported",
            "reason": "open-loop plant requires observed command semantics and full initial state",
        }
    records = tuple(records)
    if claim == "full_6dof":
        base = observational_verdict(records)
        return {"claim": claim, "verdict": base["observational"], "reason": base["reason"]}
    domain = CLAIM_REQUIREMENTS[claim]["domain"]
    eligible = [
        record
        for record in records
        if record.domain == domain
        and record.split == "release"
        and record.level == "direct-crazyflie"
        and record.independent
    ]
    verdict = "insufficient" if not eligible or all(record.passed for record in eligible) else "fail"
    return {
        "claim": claim,
        "verdict": verdict,
        "reason": CLAIM_REQUIREMENTS[claim]["interpretation"],
    }
