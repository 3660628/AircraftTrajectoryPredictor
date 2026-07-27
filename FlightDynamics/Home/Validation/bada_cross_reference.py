"""Privacy-preserving contracts for independent BADA cross-reference evidence."""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from importlib.resources import files
from pathlib import Path
from typing import Any, Mapping, Sequence

REPORT_CONTRACT = "bada-cross-reference-v1-trust-2026-07-point-bound"
_POINT_DOMAIN = "ATP/BADA-381/cross-reference/point/v1"
_MANIFEST_DOMAIN = "ATP/BADA-381/cross-reference/manifest/v1"
GENERATOR = "Home.Experiments.bada_cross_reference"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_REQUIRED_ALIGNMENT = (
    "aircraft", "table", "phase", "mass", "pressure_altitude", "delta_isa",
    "configuration", "speed_law",
)
_EXPECTED_COVERAGE = ("A321/PTD", "A321/PTF", "A320/PTD", "A320/PTF", "A319/tables")
_FORBIDDEN_KEYS = {
    "reference", "calculated", "error", "absolute_error", "relative_error", "tolerance",
    "value", "values", "coefficient", "coefficients", "point", "record", "records",
    "row", "rows", "oracle_raw", "raw", "mass_kg", "altitude_ft", "pressure_pa",
}


def strict_digest(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def point_hash(hidden_inputs: Mapping[str, Any], *, report_salt: str) -> str:
    """One-way bind a report point to canonical licensed inputs without publishing them."""
    if not _SHA256.fullmatch(report_salt):
        raise ValueError("report_salt must be SHA-256 shaped")
    required = {"flight_level", "actual_mass", "phase", "speed_target_identity"}
    if set(hidden_inputs) != required:
        raise ValueError("hidden point inputs must contain the canonical identity fields")
    return strict_digest({
        "domain": _POINT_DOMAIN,
        "salt": report_salt,
        "hidden_inputs": dict(hidden_inputs),
    })


def build_point_manifest(
    ordered_point_hashes: Sequence[str], *, expected_point_count: int, report_salt: str,
    required_field_hashes: Mapping[str, Sequence[str]] | None = None,
) -> dict[str, Any]:
    """Build the trusted sidecar used to reconstruct report point identity."""
    hashes = list(ordered_point_hashes)
    if not _SHA256.fullmatch(report_salt) or expected_point_count != len(hashes):
        raise ValueError("point manifest count or salt is invalid")
    if any(not _SHA256.fullmatch(item) for item in hashes) or len(set(hashes)) != len(hashes):
        raise ValueError("point manifest hashes must be unique SHA-256 values")
    required = {} if required_field_hashes is None else {
        key: list(value) for key, value in required_field_hashes.items()
    }
    if set(required) - set(hashes) or any(
        not fields or len(fields) != len(set(fields)) or any(not _SHA256.fullmatch(f) for f in fields)
        for fields in required.values()
    ):
        raise ValueError("point manifest required fields are invalid")
    manifest = {"domain": _MANIFEST_DOMAIN, "report_salt": report_salt,
                "expected_point_count": expected_point_count,
                "ordered_point_hashes": hashes, "required_field_hashes": required}
    manifest["manifest_digest"] = strict_digest(manifest)
    return manifest


def validate_point_manifest(manifest: Mapping[str, Any]) -> None:
    try:
        import jsonschema
        schema = json.loads(files("Home.Validation").joinpath(
            "schema/bada-cross-reference-point-manifest-v1.schema.json").read_text())
        jsonschema.validate(manifest, schema)
    except Exception as exc:
        raise ValueError(f"point manifest schema validation failed: {exc}") from exc
    required = {"domain", "report_salt", "expected_point_count", "ordered_point_hashes",
                "required_field_hashes", "manifest_digest"}
    if set(manifest) != required or manifest["domain"] != _MANIFEST_DOMAIN:
        raise ValueError("point manifest shape or domain mismatch")
    rebuilt = build_point_manifest(
        manifest["ordered_point_hashes"], expected_point_count=manifest["expected_point_count"],
        report_salt=manifest["report_salt"], required_field_hashes=manifest["required_field_hashes"],
    )
    if dict(manifest) != rebuilt:
        raise ValueError("point manifest digest mismatch")


def _insufficient(
    reason: str,
    source_digest: str | None = None,
    identity: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "status": "evidence-insufficient",
        "reason": reason,
        "normalized_residual_bucket": "unavailable",
    }
    if source_digest is not None:
        out["source_digest"] = source_digest
    del identity
    out["result_hash"] = strict_digest(out)
    return out


def record_aligned_evidence_gap(
    identity: Mapping[str, str], *, point_hash_value: str, reason: str, source_digest: str
) -> dict[str, Any]:
    """Record a strictly identified point that cannot be numerically evaluated."""
    if not _SHA256.fullmatch(source_digest):
        raise ValueError("source_digest must be SHA-256")
    if not _SHA256.fullmatch(point_hash_value):
        raise ValueError("point_hash must be SHA-256")
    if set(identity) != set(_REQUIRED_ALIGNMENT) or any(not identity[k] for k in _REQUIRED_ALIGNMENT):
        raise ValueError("all exact-alignment fields are required")
    out = _insufficient(reason, source_digest, identity)
    out["point_hash"] = point_hash_value
    out["result_hash"] = strict_digest({k: v for k, v in out.items() if k != "result_hash"})
    return out


def compare_aligned_point(
    identity: Mapping[str, str], *, point_hash_value: str, reference: float, calculated: float,
    tolerance_components: Mapping[str, float], source_digest: str,
) -> dict[str, Any]:
    """Consume one exactly aligned raw pair and return only a non-recoverable result."""
    if not _SHA256.fullmatch(source_digest):
        raise ValueError("source_digest must be SHA-256")
    if not _SHA256.fullmatch(point_hash_value):
        raise ValueError("point_hash must be SHA-256")
    if set(identity) != set(_REQUIRED_ALIGNMENT) or any(not identity[k] for k in _REQUIRED_ALIGNMENT):
        out = _insufficient("EXACT_ALIGNMENT_UNPROVEN", source_digest, identity)
        out["point_hash"] = point_hash_value
        out["result_hash"] = strict_digest({k: v for k, v in out.items() if k != "result_hash"})
        return out
    required = {"display_resolution", "input_quantization_jacobian", "float"}
    if set(tolerance_components) != required:
        out = _insufficient("TOLERANCE_COMPONENT_MISSING", source_digest, identity)
        out["point_hash"] = point_hash_value
        out["result_hash"] = strict_digest({k: v for k, v in out.items() if k != "result_hash"})
        return out
    numbers = (float(reference), float(calculated), *(float(tolerance_components[k]) for k in required))
    if not all(math.isfinite(v) for v in numbers) or any(float(tolerance_components[k]) < 0 for k in required):
        out = _insufficient("NONFINITE_OR_INVALID_INPUT", source_digest, identity)
        out["point_hash"] = point_hash_value
        out["result_hash"] = strict_digest({k: v for k, v in out.items() if k != "result_hash"})
        return out
    tolerance = (
        float(tolerance_components["display_resolution"]) / 2
        + float(tolerance_components["input_quantization_jacobian"])
        + float(tolerance_components["float"])
    )
    if tolerance <= 0:
        out = _insufficient("TOLERANCE_COMPONENT_MISSING", source_digest, identity)
        out["point_hash"] = point_hash_value
        out["result_hash"] = strict_digest({k: v for k, v in out.items() if k != "result_hash"})
        return out
    ratio = abs(float(calculated) - float(reference)) / tolerance
    bucket = (
        "zero" if ratio == 0 else "within-half" if ratio <= 0.5 else "within-limit"
        if ratio <= 1 else "over-1x" if ratio <= 2 else "over-2x" if ratio <= 10 else "over-10x"
    )
    status = "pass" if ratio <= 1 else "fail"
    public_identity = {"point_hash": point_hash_value, "source_digest": source_digest}
    out = {
        **public_identity,
        "normalized_residual_bucket": bucket,
        "status": status,
        "reason": "WITHIN_DERIVED_RESOLUTION" if status == "pass" else "OUTSIDE_DERIVED_RESOLUTION",
    }
    out["result_hash"] = strict_digest(out)
    return out



def centered_quantization_bound(
    evaluator, inputs: Mapping[str, float], resolutions: Mapping[str, float],
) -> float:
    """Propagate displayed input half-quantization through a stable centered Jacobian."""
    if not resolutions or not set(resolutions) <= set(inputs):
        raise ValueError("every propagated evaluator input requires a resolution")
    base = {key: float(value) for key, value in inputs.items()}
    steps = {key: float(value) for key, value in resolutions.items()}
    if not all(math.isfinite(value) for value in (*base.values(), *steps.values())) or any(
        value <= 0.0 for value in steps.values()
    ):
        raise ValueError("input values and resolutions must be finite; resolutions must be positive")
    total = 0.0
    for key, step in steps.items():
        derivatives = []
        for scale in (1.0, 0.5):
            h = step * scale
            lower, upper = dict(base), dict(base)
            lower[key] -= h
            upper[key] += h
            low_value, high_value = float(evaluator(lower)), float(evaluator(upper))
            if not math.isfinite(low_value) or not math.isfinite(high_value):
                raise ValueError("Jacobian probe is unavailable")
            derivatives.append((high_value - low_value) / (2.0 * h))
        coarse, fine = derivatives
        scale = max(abs(coarse), abs(fine), 1.0)
        if abs(coarse - fine) > 1e-6 * scale:
            raise ValueError("centered Jacobian is not stable at the displayed input resolution")
        total += abs(fine) * step / 2.0
    if not math.isfinite(total):
        raise ValueError("Jacobian propagation is unavailable")
    return total


def _discrepancy_reason(reference: float, calculated: float) -> str:
    if reference != 0.0 and calculated != 0.0 and math.copysign(1.0, reference) != math.copysign(1.0, calculated):
        return "SIGN_DISCREPANCY"
    ratio = abs(calculated / reference) if reference != 0.0 else math.inf
    unit_scales = (0.00508, 0.3048, 0.5144444444444445, 60.0, 196.8503937007874)
    if any(math.isclose(ratio, scale, rel_tol=2e-3) for scale in unit_scales):
        return "UNIT_DISCREPANCY"
    return "IMPLEMENTATION_DISCREPANCY"


def evaluate_table_field(
    identity: Mapping[str, str], *, point_hash_value: str, field: str, reference: float,
    display_resolution: float, inputs: Mapping[str, float],
    input_resolutions: Mapping[str, float], evaluator, source_digest: str,
    coverage_key: str,
) -> dict[str, Any]:
    """Evaluate one aligned field and immediately reduce all licensed numerics."""
    try:
        calculated = float(evaluator(dict(inputs)))
        jacobian = centered_quantization_bound(evaluator, inputs, input_resolutions)
    except (ArithmeticError, TypeError, ValueError):
        gap = _insufficient("JACOBIAN_UNSTABLE_OR_UNAVAILABLE", source_digest, identity)
        gap["point_hash"] = point_hash_value
        gap["coverage_key"] = coverage_key
        gap["field_hash"] = strict_digest(field)
        gap["result_hash"] = strict_digest({k: v for k, v in gap.items() if k != "result_hash"})
        return gap
    ref = float(reference)
    resolution = float(display_resolution)
    float_bound = 8.0 * (math.ulp(max(abs(ref), 1.0)) + math.ulp(max(abs(calculated), 1.0)))
    result = compare_aligned_point(
        identity, point_hash_value=point_hash_value, reference=ref, calculated=calculated,
        tolerance_components={"display_resolution": resolution,
                              "input_quantization_jacobian": jacobian, "float": float_bound},
        source_digest=source_digest,
    )
    if result["status"] == "fail":
        result["reason"] = _discrepancy_reason(ref, calculated)
    result["coverage_key"] = coverage_key
    result["field_hash"] = strict_digest(field)
    result["result_hash"] = strict_digest({k: v for k, v in result.items() if k != "result_hash"})
    return result


def aggregate_cross_version(
    raw: Sequence[Mapping[str, Any]], *, version: str, commit: str,
    code_tree: str, data_tree: str, request_digest: str,
) -> dict[str, Any]:
    """Immediately reduce oracle raw pairs to categorical discrepancy aggregates."""
    if not _COMMIT.fullmatch(commit) or not all(
        _SHA256.fullmatch(x) for x in (code_tree, data_tree, request_digest)
    ):
        raise ValueError("cross-version identity digests are invalid")
    grouped: dict[str, Counter[str]] = {}
    for item in raw:
        if set(item) != {"metric", "project", "oracle"}:
            raise ValueError("oracle pair must contain only metric/project/oracle")
        project, oracle = float(item["project"]), float(item["oracle"])
        if not math.isfinite(project) or not math.isfinite(oracle):
            raise ValueError("oracle pair must be finite")
        relation = "equal" if project == oracle else "higher" if project > oracle else "lower"
        grouped.setdefault(str(item["metric"]), Counter())[relation] += 1
    aggregates = []
    for metric, counts in sorted(grouped.items()):
        dominant = sorted(counts, key=lambda key: (-counts[key], key))[0]
        item = {"metric_hash": strict_digest(metric), "relation": dominant, "relation_counts": dict(counts)}
        item["aggregate_hash"] = strict_digest(item)
        aggregates.append(item)
    return {
        "status": "informational" if aggregates else "evidence-insufficient",
        "reason": "CROSS_VERSION_ONLY_NOT_BADA_381_VERDICT" if aggregates else "ORACLE_UNAVAILABLE",
        "identity": {"version": version, "commit": commit, "code_tree": code_tree,
                     "data_tree": data_tree, "request_digest": request_digest,
                     "execution_trust": "trusted-local-code",
                     "isolation": "environment-hygiene-only"},
        "aggregates": aggregates,
    }


def aggregate_adsbiq_reference(summary: Mapping[str, Any] | None) -> dict[str, Any]:
    if summary is None:
        return {"status": "evidence-insufficient", "reason": "TRUSTED_RELEASE_SUMMARY_UNAVAILABLE",
                "digest": "0" * 64, "counts": {}}
    if "rows" in summary or "records" in summary or "points" in summary:
        raise ValueError("ADSBiq rows/records/points are forbidden")
    if set(summary) != {"verified", "digest", "status", "counts"} or summary["verified"] is not True:
        raise ValueError("ADSBiq summary must be verified and contain only digest/status/counts")
    if not _SHA256.fullmatch(str(summary["digest"])):
        raise ValueError("ADSBiq summary digest must be SHA-256")
    counts = summary["counts"]
    if not isinstance(counts, Mapping) or any(
        isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in counts.values()
    ):
        raise ValueError("ADSBiq counts must be non-negative integers")
    status = "informational" if summary["status"] == "verified" else "evidence-insufficient"
    return {"status": status, "reason": "TRUSTED_SUMMARY_ACCEPTED" if status == "informational"
            else "TRUSTED_SUMMARY_REPORTS_INSUFFICIENT", "digest": summary["digest"],
            "counts": dict(counts)}


def _point_statuses(
    results: Sequence[Mapping[str, Any]], manifest: Mapping[str, Any],
) -> tuple[dict[str, str], Counter[str]]:
    grouped: dict[str, list[Mapping[str, Any]]] = {h: [] for h in manifest["ordered_point_hashes"]}
    observed_order: list[str] = []
    for result in results:
        key = result["point_hash"]
        if key not in grouped:
            raise ValueError("result point hash is absent from trusted manifest")
        if not grouped[key]:
            observed_order.append(key)
        if any(item["field_hash"] == result["field_hash"] for item in grouped[key]):
            raise ValueError("duplicate point field comparison")
        grouped[key].append(result)
    if observed_order != list(manifest["ordered_point_hashes"]):
        raise ValueError("point sequence, count, duplicate, or missing mismatch")
    statuses: dict[str, str] = {}
    for key, fields in grouped.items():
        required = set(manifest["required_field_hashes"].get(key, [f["field_hash"] for f in fields]))
        by_field = {item["field_hash"]: item for item in fields}
        expected_field_order = manifest["required_field_hashes"].get(
            key, [item["field_hash"] for item in fields]
        )
        if set(by_field) != required or [item["field_hash"] for item in fields] != expected_field_order:
            raise ValueError("required field comparison sequence mismatch")
        values = [by_field[field]["status"] for field in required]
        # Point rule: any fail wins; otherwise pass requires at least one required pass and no
        # blocking insufficiency among required fields; all other cases are insufficient.
        statuses[key] = ("fail" if "fail" in values else "pass" if values and
                         all(value == "pass" for value in values) else "evidence-insufficient")
    return statuses, Counter(statuses.values())


def _same_version(results: Sequence[Mapping[str, Any]], manifest: Mapping[str, Any]) -> dict[str, Any]:
    validate_point_manifest(manifest)
    coverage = {
        key: {"status": "evidence-insufficient", "reason": (
            "TABLES_UNAVAILABLE" if key in {"A320/PTF", "A319/tables"} else "NO_ALIGNED_POINTS"
        )} for key in _EXPECTED_COVERAGE
    }
    safe_results = []
    for result in results:
        privacy_scan(result)
        key = str(result.get("coverage_key", ""))
        if key not in {"A321/PTD", "A321/PTF", "A320/PTD"}:
            raise ValueError("same-version coverage is outside the approved table set")
        clean = dict(result)
        safe_results.append(clean)
        previous = coverage[key]
        rank = {"pass": 0, "evidence-insufficient": 1, "fail": 2}
        if rank[clean["status"]] >= rank[previous["status"]]:
            coverage[key] = {"status": clean["status"], "reason": clean["reason"]}
    point_statuses, _ = _point_statuses(safe_results, manifest)
    statuses = list(point_statuses.values())
    status = "fail" if "fail" in statuses else "evidence-insufficient" if any(
        item["status"] == "evidence-insufficient" for item in coverage.values()
    ) else "pass"
    return {"status": status, "reason": "SAME_VERSION_DISCREPANCY" if status == "fail"
            else "REQUIRED_EVIDENCE_INCOMPLETE" if status == "evidence-insufficient"
            else "ALL_EXACTLY_ALIGNED_POINTS_WITHIN_TOLERANCE", "coverage": coverage,
            "results": safe_results}


def _summary(layers: Mapping[str, Mapping[str, Any]], manifest: Mapping[str, Any]) -> dict[str, Any]:
    results = layers["same_version_bada_381"]["results"]
    _, point_counts = _point_statuses(results, manifest)
    field_counts = Counter(item["status"] for item in results)
    overall = layers["same_version_bada_381"]["status"]
    return {"points": {"total_points": manifest["expected_point_count"],
                       "status_counts": dict(point_counts)},
            "field_comparisons": {"total": len(results), "status_counts": dict(field_counts)},
            "overall_status": overall}


def build_report(*, same_version_records: Sequence[Mapping[str, Any]],
                 point_manifest: Mapping[str, Any], pybada_raw: Mapping[str, Any] | None, adsbiq_summary: Mapping[str, Any] | None,
                 identities: Mapping[str, str]) -> dict[str, Any]:
    if set(identities) != {"code_tree", "data_tree"} or not all(
        _SHA256.fullmatch(value) for value in identities.values()
    ):
        raise ValueError("report identities must contain code_tree/data_tree SHA-256")
    cross = ({"status": "evidence-insufficient", "reason": "ORACLE_UNAVAILABLE",
              "identity": {"version": "unavailable", "commit": "0" * 40,
                           "code_tree": identities["code_tree"], "data_tree": "0" * 64,
                           "request_digest": "0" * 64,
                           "execution_trust": "trusted-local-code",
                           "isolation": "environment-hygiene-only"}, "aggregates": []}
             if pybada_raw is None else aggregate_cross_version(**pybada_raw))
    validate_point_manifest(point_manifest)
    layers = {"same_version_bada_381": _same_version(same_version_records, point_manifest),
              "pybada_316_cross_version": cross,
              "adsbiq_development_reference": aggregate_adsbiq_reference(adsbiq_summary)}
    report = {"schema_version": 1, "contract": REPORT_CONTRACT,
              "classification": "aggregate-cross-reference-not-ground-truth",
              "identity": {**dict(identities), "point_manifest_digest": point_manifest["manifest_digest"]},
              "layers": layers, "summary": _summary(layers, point_manifest)}
    return seal_report(report)


def privacy_scan(value: Any, path: str = "$") -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            lowered = str(key).lower()
            allowed_summary_points = path == "$.summary" and lowered == "points"
            if (not allowed_summary_points and lowered in _FORBIDDEN_KEYS) or "coefficient" in lowered or lowered.endswith("_raw"):
                raise ValueError(f"privacy violation at {path}.{key}")
            privacy_scan(child, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            privacy_scan(child, f"{path}[{index}]")
    elif isinstance(value, str):
        if value.startswith(("/", "~/")) or re.match(r"^[A-Za-z]:[\\/]", value):
            raise ValueError(f"privacy violation: absolute path at {path}")


def seal_report(value: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(value)
    out.pop("content_digest", None)
    out["content_digest"] = strict_digest(out)
    return out


def validate_report(
    value: Mapping[str, Any], *, point_manifest: Mapping[str, Any] | None = None,
    expected_manifest_digest: str | None = None,
    expected_identities: Mapping[str, str] | None = None,
    expected_cross_identity: Mapping[str, str] | None = None,
) -> None:
    try:
        import jsonschema
        schema = json.loads(files("Home.Validation").joinpath(
            "schema/bada-cross-reference-v1.schema.json").read_text())
        jsonschema.validate(value, schema)
    except ImportError as exc:
        raise ValueError("jsonschema is required") from exc
    except Exception as exc:
        raise ValueError(f"report schema validation failed: {exc}") from exc
    content = {k: v for k, v in value.items() if k != "content_digest"}
    if value["contract"] != REPORT_CONTRACT or value["content_digest"] != strict_digest(content):
        raise ValueError("content digest or contract mismatch")
    privacy_scan(value)
    if point_manifest is None:
        raise ValueError("trusted point manifest is required")
    validate_point_manifest(point_manifest)
    if expected_manifest_digest is None or not _SHA256.fullmatch(expected_manifest_digest):
        raise ValueError("independent manifest authority digest is required")
    if point_manifest["manifest_digest"] != expected_manifest_digest:
        raise ValueError("trusted manifest digest mismatch")
    if expected_identities is None or set(expected_identities) != {"code_tree", "data_tree"}:
        raise ValueError("trusted code/data identity authority is required")
    if value["identity"]["code_tree"] != expected_identities["code_tree"]:
        raise ValueError("current code tree identity mismatch")
    if value["identity"]["data_tree"] != expected_identities["data_tree"]:
        raise ValueError("trusted data tree identity mismatch")
    if value["identity"]["point_manifest_digest"] != point_manifest["manifest_digest"]:
        raise ValueError("point manifest identity mismatch")
    layers = value["layers"]
    if set(layers) != {"same_version_bada_381", "pybada_316_cross_version",
                       "adsbiq_development_reference"}:
        raise ValueError("layer identity mismatch")
    for result in layers["same_version_bada_381"]["results"]:
        expected_status = (
            "evidence-insufficient" if result["normalized_residual_bucket"] == "unavailable"
            else "pass" if result["normalized_residual_bucket"] in {"zero", "within-half", "within-limit"}
            else "fail"
        )
        expected_reason = (
            result["reason"] if expected_status == "evidence-insufficient"
            else "WITHIN_DERIVED_RESOLUTION" if expected_status == "pass"
            else result["reason"] if result["reason"] in {
                "SIGN_DISCREPANCY", "UNIT_DISCREPANCY", "SEMANTIC_DISCREPANCY",
                "VERSION_DISCREPANCY", "IMPLEMENTATION_DISCREPANCY",
            } else "INVALID_FAILURE_REASON"
        )
        if result["status"] != expected_status or result["reason"] != expected_reason:
            raise ValueError("result status/reason semantic mismatch")
        if result["result_hash"] != strict_digest({k: v for k, v in result.items() if k != "result_hash"}):
            raise ValueError("result identity hash mismatch")
    rebuilt_same = _same_version(layers["same_version_bada_381"]["results"], point_manifest)
    if layers["same_version_bada_381"] != rebuilt_same:
        raise ValueError("layer status/coverage identity mismatch")
    cross = layers["pybada_316_cross_version"]
    if cross["identity"].get("execution_trust") != "trusted-local-code" or cross["identity"].get("isolation") != "environment-hygiene-only":
        raise ValueError("pyBADA execution trust/isolation semantic mismatch")
    if expected_cross_identity is not None and cross["identity"] != dict(expected_cross_identity):
        raise ValueError("trusted pyBADA code/data/request identity mismatch")
    if cross["status"] == "informational" and expected_cross_identity is None:
        raise ValueError("trusted pyBADA identity authority is required")
    for aggregate in cross["aggregates"]:
        counts = aggregate["relation_counts"]
        dominant = sorted(counts, key=lambda key: (-counts[key], key))[0]
        if aggregate["relation"] != dominant:
            raise ValueError("cross-version relation semantic mismatch")
        if aggregate["aggregate_hash"] != strict_digest({k: v for k, v in aggregate.items() if k != "aggregate_hash"}):
            raise ValueError("cross-version aggregate identity mismatch")
    if cross["status"] != ("informational" if cross["aggregates"] else "evidence-insufficient"):
        raise ValueError("cross-version layer status mismatch")
    if value["summary"] != _summary(layers, point_manifest):
        raise ValueError("summary mismatch")


def write_report(
    path: Path, report: Mapping[str, Any], *, point_manifest: Mapping[str, Any],
    expected_identities: Mapping[str, str], expected_cross_identity: Mapping[str, str] | None,
) -> None:
    validate_report(
        report, point_manifest=point_manifest,
        expected_manifest_digest=point_manifest["manifest_digest"],
        expected_identities=expected_identities, expected_cross_identity=expected_cross_identity,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n")
