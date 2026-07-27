from __future__ import annotations

import copy

import pytest
from Home.Validation.bada_cross_reference import (
    REPORT_CONTRACT,
    aggregate_adsbiq_reference,
    aggregate_cross_version,
    build_point_manifest,
    build_report,
    centered_quantization_bound,
    compare_aligned_point,
    evaluate_table_field,
    point_hash,
    privacy_scan,
    seal_report,
    strict_digest,
    validate_report,
)


def components():
    return {"display_resolution": 2.0, "input_quantization_jacobian": 0.25, "float": 1e-12}


def sample_point_id() -> str:
    return "9" * 64


def empty_manifest():
    return build_point_manifest([], expected_point_count=0, report_salt="8" * 64)


@pytest.mark.cross_reference
def test_exact_alignment_and_parser_resolution_are_mandatory():
    identity = {"aircraft": "A321", "table": "PTD", "phase": "climb", "mass": "NOMINAL",
                "pressure_altitude": "FL200", "delta_isa": "ISA", "configuration": "CLEAN",
                "speed_law": "CAS"}
    matched = compare_aligned_point(identity, point_hash_value=sample_point_id(), reference=100.0, calculated=100.5,
                                    tolerance_components=components(), source_digest="a" * 64)
    assert matched["status"] == "pass"
    assert matched["normalized_residual_bucket"] == "within-half"
    assert "reference" not in matched and "calculated" not in matched and "tolerance" not in matched
    for key in ("speed_law", "configuration", "delta_isa"):
        broken = dict(identity)
        broken.pop(key)
        result = compare_aligned_point(broken, point_hash_value=sample_point_id(), reference=100.0, calculated=100.0,
                                       tolerance_components=components(), source_digest="a" * 64)
        assert result["status"] == "evidence-insufficient"
    missing = dict(components())
    missing.pop("input_quantization_jacobian")
    assert compare_aligned_point(identity, point_hash_value=sample_point_id(), reference=100.0, calculated=100.0,
                                 tolerance_components=missing, source_digest="a" * 64)["status"] == "evidence-insufficient"


@pytest.mark.cross_reference
def test_same_version_coverage_is_exact_and_missing_tables_are_insufficient():
    report = build_report(same_version_records=[], point_manifest=empty_manifest(), pybada_raw=None, adsbiq_summary=None,
                          identities={"code_tree": "b" * 64, "data_tree": "c" * 64})
    layer = report["layers"]["same_version_bada_381"]
    assert set(layer["coverage"]) == {"A321/PTD", "A321/PTF", "A320/PTD", "A320/PTF", "A319/tables"}
    assert layer["coverage"]["A320/PTF"]["status"] == "evidence-insufficient"
    assert layer["coverage"]["A319/tables"]["status"] == "evidence-insufficient"


@pytest.mark.external_oracle
def test_cross_version_only_emits_discrepancy_categories_and_identity():
    raw = [{"metric": "rocd", "project": 101.0, "oracle": 100.0},
           {"metric": "fuel", "project": 1.0, "oracle": 2.0}]
    layer = aggregate_cross_version(raw, version="3.16", commit="d" * 40,
                                    code_tree="e" * 64, data_tree="f" * 64,
                                    request_digest="1" * 64)
    assert layer["status"] == "informational"
    assert layer["identity"]["execution_trust"] == "trusted-local-code"
    assert layer["identity"]["isolation"] == "environment-hygiene-only"
    assert {x["relation"] for x in layer["aggregates"]} <= {"higher", "lower", "equal"}
    assert not any("pass" in str(x).lower() or "fail" in str(x).lower() for x in layer["aggregates"])
    privacy_scan(layer)


@pytest.mark.observational
def test_adsbiq_accepts_verified_summary_only_and_current_release_is_insufficient():
    with pytest.raises(ValueError, match="rows"):
        aggregate_adsbiq_reference({"verified": True, "rows": []})
    layer = aggregate_adsbiq_reference({"verified": True, "digest": "2" * 64,
                                        "status": "input-insufficient", "counts": {"eligible": 0}})
    assert layer["status"] == "evidence-insufficient"


@pytest.mark.invariant
def test_privacy_and_semantic_verifier_reject_resealed_tampering():
    report = build_report(same_version_records=[], point_manifest=empty_manifest(), pybada_raw=None, adsbiq_summary=None,
                          identities={"code_tree": "3" * 64, "data_tree": "4" * 64})
    with pytest.raises(ValueError, match="authority|trusted|digest"):
        validate_report(report, point_manifest=empty_manifest())
    for payload in ({"path": "/Users/example/data"}, {"reference": 123.0},
                    {"coefficient": 0.2}, {"records": [{"status": "pass"}]},
                    {"oracle_raw": {"x": 1}}):
        with pytest.raises(ValueError, match="privacy"):
            privacy_scan(payload)
    tampered = copy.deepcopy(report)
    tampered["summary"]["total_records"] = 999
    tampered = seal_report(tampered)
    with pytest.raises(ValueError, match="summary"):
        validate_report(tampered, point_manifest=empty_manifest())
    tampered = copy.deepcopy(report)
    tampered["layers"]["same_version_bada_381"]["status"] = "pass"
    tampered["summary"] = {"total_records": 0, "status_counts": {"pass": 1},
                           "overall_status": "pass"}
    tampered = seal_report(tampered)
    with pytest.raises(ValueError, match="layer|identity|summary"):
        validate_report(tampered, point_manifest=empty_manifest())
    assert report["contract"] == REPORT_CONTRACT
    assert report["content_digest"] == strict_digest({k: v for k, v in report.items() if k != "content_digest"})


@pytest.mark.invariant
def test_nonempty_same_version_result_semantics_revalidate():
    identity = {"aircraft": "A321", "table": "PTD", "phase": "climb", "mass": "NOMINAL",
                "pressure_altitude": "FL200", "delta_isa": "ISA", "configuration": "CLEAN",
                "speed_law": "CAS"}
    record = compare_aligned_point(identity, point_hash_value=sample_point_id(), reference=100.0, calculated=100.0,
                                   tolerance_components=components(), source_digest="a" * 64)
    record["coverage_key"] = "A321/PTD"
    record["field_hash"] = strict_digest("tas")
    record["result_hash"] = strict_digest({k: v for k, v in record.items() if k != "result_hash"})
    manifest = build_point_manifest([sample_point_id()], expected_point_count=1, report_salt="8" * 64)
    report = build_report(same_version_records=[record], point_manifest=manifest, pybada_raw=None, adsbiq_summary=None,
                          identities={"code_tree": "b" * 64, "data_tree": "c" * 64})
    validate_report(report, point_manifest=manifest, expected_manifest_digest=manifest["manifest_digest"],
                    expected_identities={"code_tree": report["identity"]["code_tree"],
                                         "data_tree": report["identity"]["data_tree"]})


@pytest.mark.formula
def test_centered_jacobian_uses_input_resolution_and_linear_half_quantization():
    result = centered_quantization_bound(
        lambda inputs: 3.0 * inputs["mass"] - 2.0 * inputs["altitude"],
        {"mass": 10.0, "altitude": 20.0},
        {"mass": 0.2, "altitude": 0.5},
    )
    assert result == pytest.approx(0.5 * (3.0 * 0.2 + 2.0 * 0.5))


@pytest.mark.formula
def test_centered_jacobian_rejects_unstable_or_missing_resolution():
    with pytest.raises(ValueError, match="resolution"):
        centered_quantization_bound(lambda x: x["mass"], {"mass": 1.0}, {})
    with pytest.raises(ValueError, match="stable"):
        centered_quantization_bound(
            lambda x: 1.0 if x["mass"] >= 1.0 else -1.0,
            {"mass": 1.0},
            {"mass": 0.2},
        )


@pytest.mark.formula
def test_table_field_evaluator_builds_display_jacobian_and_float_components():
    identity = {"aircraft": "A321", "table": "PTD", "phase": "climb",
                "mass": "NOMINAL", "pressure_altitude": "FL200", "delta_isa": "ISA",
                "configuration": "CLEAN", "speed_law": "CAS"}
    result = evaluate_table_field(
        identity, point_hash_value=sample_point_id(), field="tas", reference=100.0, display_resolution=0.1,
        inputs={"mass": 10.0, "altitude": 20.0},
        input_resolutions={"mass": 0.2, "altitude": 0.5},
        evaluator=lambda values: 3.0 * values["mass"] + 2.0 * values["altitude"] + 30.0,
        source_digest="a" * 64, coverage_key="A321/PTD",
    )
    assert result["status"] == "pass"
    assert set(result) == {"coverage_key", "point_hash", "field_hash", "source_digest",
                           "normalized_residual_bucket", "status", "reason", "result_hash"}


@pytest.mark.invariant
def test_failure_reason_classification_is_semantically_verified():
    identity = {"aircraft": "A321", "table": "PTD", "phase": "climb",
                "mass": "NOMINAL", "pressure_altitude": "FL200", "delta_isa": "ISA",
                "configuration": "CLEAN", "speed_law": "CAS"}
    result = evaluate_table_field(
        identity, point_hash_value=sample_point_id(), field="rocd", reference=10.0, display_resolution=0.1,
        inputs={"mass": 10.0}, input_resolutions={"mass": 0.2},
        evaluator=lambda _: -10.0, source_digest="a" * 64, coverage_key="A321/PTD",
    )
    assert result["status"] == "fail"
    assert result["reason"] == "SIGN_DISCREPANCY"


@pytest.mark.invariant
def test_coverage_preserves_fail_precedence_over_later_insufficient_records():
    identity = {"aircraft": "A321", "table": "PTD", "phase": "climb",
                "mass": "NOMINAL", "pressure_altitude": "FL200", "delta_isa": "ISA",
                "configuration": "CLEAN", "speed_law": "CAS"}
    failed = evaluate_table_field(
        identity, point_hash_value=sample_point_id(), field="rocd", reference=10.0, display_resolution=0.1,
        inputs={"mass": 10.0}, input_resolutions={"mass": 0.2},
        evaluator=lambda _: -10.0, source_digest="a" * 64, coverage_key="A321/PTD",
    )
    gap = dict(failed)
    gap.update(status="evidence-insufficient", reason="UNAVAILABLE",
               normalized_residual_bucket="unavailable")
    gap["field_hash"] = strict_digest("tas")
    gap["result_hash"] = strict_digest({k: v for k, v in gap.items() if k != "result_hash"})
    manifest = build_point_manifest([sample_point_id()], expected_point_count=1, report_salt="8" * 64,
                                    required_field_hashes={sample_point_id(): [failed["field_hash"], gap["field_hash"]]})
    report = build_report(same_version_records=[failed, gap], point_manifest=manifest, pybada_raw=None,
                          adsbiq_summary=None, identities={"code_tree": "b" * 64,
                                                          "data_tree": "c" * 64})
    assert report["layers"]["same_version_bada_381"]["coverage"]["A321/PTD"]["status"] == "fail"
    validate_report(report, point_manifest=manifest, expected_manifest_digest=manifest["manifest_digest"],
                    expected_identities={"code_tree": report["identity"]["code_tree"],
                                         "data_tree": report["identity"]["data_tree"]})


@pytest.mark.invariant
def test_point_identity_binds_hidden_inputs_and_tamper_shapes():
    salt = "9" * 64
    hidden_a = {"flight_level": 200.0, "actual_mass": 70000.0, "phase": "climb",
                "speed_target_identity": {"law": "CAS", "target": 292.0}}
    hidden_b = {**hidden_a, "actual_mass": 70001.0}
    first = point_hash(hidden_a, report_salt=salt)
    assert first != point_hash(hidden_b, report_salt=salt)
    assert not any(token in first for token in ("200", "70000", "292"))


@pytest.mark.invariant
def test_manifest_rejects_duplicate_missing_swap_and_point_hash_tampering():
    salt = "8" * 64
    hidden = [
        {"flight_level": 200.0, "actual_mass": 70000.0, "phase": "climb",
         "speed_target_identity": {"law": "CAS", "target": 292.0}},
        {"flight_level": 210.0, "actual_mass": 69000.0, "phase": "climb",
         "speed_target_identity": {"law": "MACH", "target": 0.74}},
    ]
    hashes = [point_hash(item, report_salt=salt) for item in hidden]
    manifest = build_point_manifest(hashes, expected_point_count=2, report_salt=salt)
    identity = {"aircraft": "A321", "table": "PTD", "phase": "climb", "mass": "NOMINAL",
                "pressure_altitude": "displayed-FL", "delta_isa": "ISA",
                "configuration": "CLEAN", "speed_law": "CAS"}
    records = []
    for point_id in hashes:
        record = compare_aligned_point(identity, point_hash_value=point_id, reference=100.0,
                                       calculated=100.0, tolerance_components=components(),
                                       source_digest="a" * 64)
        record.update(coverage_key="A321/PTD", field_hash=strict_digest("tas"))
        record["result_hash"] = strict_digest({k: v for k, v in record.items() if k != "result_hash"})
        records.append(record)
    report = build_report(same_version_records=records, point_manifest=manifest, pybada_raw=None,
                          adsbiq_summary=None, identities={"code_tree": "b" * 64,
                                                          "data_tree": "c" * 64})
    validate_report(report, point_manifest=manifest, expected_manifest_digest=manifest["manifest_digest"],
                    expected_identities={"code_tree": report["identity"]["code_tree"],
                                         "data_tree": report["identity"]["data_tree"]})
    for changed in ([records[0], records[0]], records[:1], list(reversed(records))):
        with pytest.raises(ValueError, match="point|manifest|sequence|duplicate|count"):
            bad = build_report(same_version_records=changed, point_manifest=manifest, pybada_raw=None,
                               adsbiq_summary=None, identities={"code_tree": "b" * 64,
                                                               "data_tree": "c" * 64})
            validate_report(bad, point_manifest=manifest)


@pytest.mark.invariant
def test_summary_separates_unique_points_from_field_comparisons():
    salt = "7" * 64
    point_id = point_hash({"flight_level": 200.0, "actual_mass": 70000.0, "phase": "climb",
                           "speed_target_identity": {"law": "CAS", "target": 292.0}},
                          report_salt=salt)
    manifest = build_point_manifest([point_id], expected_point_count=1, report_salt=salt)
    identity = {"aircraft": "A321", "table": "PTD", "phase": "climb", "mass": "NOMINAL",
                "pressure_altitude": "displayed-FL", "delta_isa": "ISA",
                "configuration": "CLEAN", "speed_law": "CAS"}
    rows = []
    for field, calculated in (("tas", 100.0), ("rocd", -100.0)):
        item = compare_aligned_point(identity, point_hash_value=point_id, reference=100.0,
                                     calculated=calculated, tolerance_components=components(),
                                     source_digest="a" * 64)
        item.update(coverage_key="A321/PTD", field_hash=strict_digest(field))
        item["result_hash"] = strict_digest({k: v for k, v in item.items() if k != "result_hash"})
        rows.append(item)
    report = build_report(same_version_records=rows, point_manifest=manifest, pybada_raw=None,
                          adsbiq_summary=None, identities={"code_tree": "b" * 64,
                                                          "data_tree": "c" * 64})
    assert report["summary"]["points"] == {"total_points": 1, "status_counts": {"fail": 1}}
    assert report["summary"]["field_comparisons"]["total"] == 2
