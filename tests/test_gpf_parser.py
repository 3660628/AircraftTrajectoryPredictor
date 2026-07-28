import hashlib

import pytest
from Home.BadaAircraftPerformance.BadaAirlineProcedureFile import build_speed_schedule
from Home.BadaAircraftPerformance.BadaGpfFile import (
    GPF_PARSER_VERSION,
    SUPPORTED_BANDS,
    BadaGpfParseError,
    BadaGpfRuleUnavailableError,
    BadaGpfSourceError,
    load_bada_gpf_from_registry,
    parse_bada_gpf_bytes,
)
from Home.Research import BadaDataRegistry, BadaSourceDescriptor

CONFIGURATIONS = {
    "climb-below-1500": "TO", "climb-1500-3000": "IC",
    "climb-3000-4000": "IC", "climb-4000-5000": "IC",
    "climb-5000-6000": "CR", "descent-below-1000": "LD",
    "descent-1000-1500": "AP", "descent-1500-2000": "AP",
    "descent-2000-3000": "CR",
}


def _bytes():
    return ("\n".join(
        f"CD LOW_ALT {band} STALL_PLUS {CONFIGURATIONS[band]} {10 + index}.0 /"
        for index, band in enumerate(SUPPORTED_BANDS)
    ) + "\nFI /\n").encode("ascii")


def _parse(payload=None, **overrides):
    payload = _bytes() if payload is None else payload
    args = dict(logical_id="BADA.GPF", family="BADA3", version="3.8.1",
                source_authority="licensed-test-authority", source_role="runtime-authority",
                expected_sha256=hashlib.sha256(payload).hexdigest())
    args.update(overrides)
    return parse_bada_gpf_bytes(payload, **args)


def test_freezes_bytes_ascii_hash_parser_and_authority_provenance():
    payload = _bytes()
    parsed = _parse(payload)
    assert parsed.provenance.sha256 == hashlib.sha256(payload).hexdigest()
    assert parsed.provenance.parser_version == GPF_PARSER_VERSION
    assert (parsed.provenance.logical_id, parsed.provenance.family, parsed.provenance.version) == (
        "BADA.GPF", "BADA3", "3.8.1")
    assert parsed.provenance.source_authority == "licensed-test-authority"
    assert parsed.provenance.source_role == "runtime-authority"


@pytest.mark.parametrize("field,value", [("family", "BADA4"), ("version", "3.16"),
                                           ("source_role", "synthetic-fixture")])
def test_apf_other_versions_and_synthetic_cannot_substitute_production(field, value):
    with pytest.raises(BadaGpfSourceError):
        _parse(**{field: value})


def test_hash_non_ascii_missing_ambiguous_and_unsupported_fail_closed():
    with pytest.raises(BadaGpfSourceError, match="SHA256"):
        _parse(expected_sha256="0" * 64)
    payload = _bytes() + b"\xff"
    with pytest.raises(BadaGpfParseError, match="strict ASCII"):
        _parse(payload)
    missing = b"\n".join(_bytes().splitlines()[:-2]) + b"\nFI /\n"
    with pytest.raises(BadaGpfRuleUnavailableError, match="missing"):
        _parse(missing)
    duplicate = _bytes().replace(b"FI /", _bytes().splitlines()[0] + b"\nFI /")
    with pytest.raises(BadaGpfParseError, match="duplicate"):
        _parse(duplicate)
    unsupported = _bytes().replace(b"STALL_PLUS", b"DIRECT_CAS", 1)
    with pytest.raises(BadaGpfRuleUnavailableError, match="unsupported"):
        _parse(unsupported)


def test_registry_binding_rechecks_frozen_hash(tmp_path, monkeypatch):
    root = tmp_path / "authority"
    root.mkdir()
    path = root / "BADA.GPF"
    path.write_bytes(_bytes())
    registry = BadaDataRegistry.scan([
        BadaSourceDescriptor("authority", "BADA3", "3.8.1", root, "runtime-authority")
    ])
    parsed = load_bada_gpf_from_registry(registry, "authority")
    assert parsed.provenance.source_authority == "authority"
    path.write_bytes(_bytes().replace(b"10.0", b"10.1", 1))
    with pytest.raises(BadaGpfSourceError, match="SHA256"):
        load_bada_gpf_from_registry(registry, "authority")


def test_production_targets_are_opf_stall_plus_gpf_and_boundaries_are_half_open():
    gpf = _parse()
    stalls = {"TO": 100.0, "IC": 110.0, "CR": 120.0, "AP": 105.0, "LD": 95.0}
    result = build_speed_schedule(None, fallback_reason="synthetic-apf-only",
                                  gpf_data=gpf, opf_stall_speeds_knots=stalls)
    schedule = result.schedule
    below = schedule.target_before_step("climb", (1500.0 - 1e-6) * 0.3048)
    at = schedule.target_before_step("climb", 1500.0 * 0.3048)
    assert below.value == 110.0
    assert at.value == 121.0
    assert below.source == at.source == "bada3-gpf"
    assert below.source_role == at.source_role == "runtime-authority"
    assert below.source_sha256 == gpf.provenance.sha256
    assert below.source_generator_version == GPF_PARSER_VERSION
    assert below.ruleset_family == "BADA3" and below.ruleset_version == "3.8.1"


def test_synthetic_fixture_is_isolated_from_production_provenance():
    fixture = {band: {"target_cas_knots": 150.0, "source_role": "synthetic-fixture",
                      "ruleset_id": "test-only"} for band in SUPPORTED_BANDS}
    result = build_speed_schedule(None, fallback_reason="fixture", arpm_band_speeds_knots=fixture)
    target = result.schedule.target_before_step("climb", 500 * 0.3048)
    assert target.source == "synthetic-fixture"
    assert target.source_role == "synthetic-fixture"
    assert target.ruleset_family is None and target.ruleset_version is None
    with pytest.raises(ValueError, match="mutually exclusive"):
        build_speed_schedule(None, gpf_data=_parse(), opf_stall_speeds_knots={"TO": 100},
                             arpm_band_speeds_knots=fixture)
