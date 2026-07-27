import hashlib
import math
from pathlib import Path

import pytest
from Home.BadaAircraftPerformance.BadaAircraftDatabaseFile import (
    BadaAircraftDatabase,
    BadaSynonymAircraft,
)
from Home.BadaAircraftPerformance.BadaAirlineProcedureFile import (
    MassCategory,
    _crossover_altitude_feet,
    build_speed_schedule,
    load_airline_procedure_schedule,
    parse_airline_procedure_file,
)
from Home.Environment.AtmosphereModel import (
    G0,
    GAMMA,
    R_AIR,
    STANDARD_SEA_LEVEL_TEMPERATURE_K,
)
from Home.Guidance.SpeedScheduleFile import SpeedScheduleUnavailableError


def _line(category, values, stem="TEST__", engine="JET"):
    prefix = f"CD 321 {engine} {category}" if engine else f"CD 321 {category}"
    return f"{prefix} {' '.join(map(str, values))} 0 0 0 {stem} /"


def _apf(tmp_path, *, stem="TEST__", rows=None, headers=True):
    rows = rows or {
        "LO": (211, 281, 70, 221, 291, 72, 73, 271, 241),
        "AV": (222, 292, 74, 232, 302, 76, 77, 282, 252),
        "HI": (233, 303, 78, 243, 313, 80, 81, 293, 263),
    }
    header = ""
    if headers:
        header = "CC LO MASS M < 55 tons\nCC AV MASS 55 <= M < 85 tons\nCC HI MASS 85 <= M tons\n"
    path = tmp_path / f"{stem}.APF"
    lines = [_line("LO", rows["LO"]), _line("AV", rows["AV"], engine=""), _line("HI", rows["HI"])]
    path.write_text(header + "CD COMPANY HEADER THAT MUST BE IGNORED\n" + "\n".join(lines))
    return path


def test_parses_real_17_and_18_token_layout_and_maps_fields(tmp_path):
    data = parse_airline_procedure_file(_apf(tmp_path))
    climb, cruise, descent = data.profile(MassCategory.AV)
    assert (climb.v1_cas_knots, climb.v2_cas_knots, climb.mach) == (222, 292, 0.74)
    assert (cruise.v1_cas_knots, cruise.v2_cas_knots, cruise.mach) == (232, 302, 0.76)
    assert (descent.mach, descent.v2_cas_knots, descent.v1_cas_knots) == (0.77, 282, 252)
    assert data.provenance.path == "TEST__.APF"
    assert climb.v2_cas_resolution_knots == 1.0
    assert climb.mach_resolution == 0.01


@pytest.mark.parametrize(
    ("mass", "expected"), [(54.999, MassCategory.LO), (55, MassCategory.AV), (85, MassCategory.HI)]
)
def test_selects_only_from_declared_apf_ranges(tmp_path, mass, expected):
    result = build_speed_schedule(parse_airline_procedure_file(_apf(tmp_path)), current_mass=mass)
    assert result.mass_category is expected


def test_parses_compact_real_bada_mass_header(tmp_path):
    path = _apf(tmp_path, headers=False)
    path.write_text(
        "CC LO= 40.00 to ---.-- / AV= ---.-- to ---.-- / HI= ---.-- to 80.00 /\n" + path.read_text()
    )
    data = parse_airline_procedure_file(path)
    assert data.mass_range("LO").minimum_tons == 40
    assert data.mass_range("LO").maximum_tons is None
    assert data.mass_range("AV").minimum_tons is None
    assert data.mass_range("HI").minimum_tons is None
    assert data.mass_range("HI").maximum_tons == 80
    assert data.ranges_selectable is False

    with pytest.warns(RuntimeWarning, match="unavailable"):
        result = build_speed_schedule(data, current_mass=60)
    assert result.mass_category is MassCategory.AV
    assert result.provenance.reason == "apf-mass-range-unavailable"
    assert build_speed_schedule(data, mass_category="LO").mass_category is MassCategory.LO
    assert build_speed_schedule(data, mass_category="HI").mass_category is MassCategory.HI


def test_open_and_equivalent_mass_ranges(tmp_path):
    path = _apf(tmp_path, headers=False)
    content = path.read_text()
    path.write_text(
        "CC LO MASS M < 60 tons\nCC AV MASS M = 60 tons equivalent\nCC HI MASS 60 < M tons\n"
        + content
    )
    data = parse_airline_procedure_file(path)
    assert data.mass_range("LO").contains(59.9)
    assert not data.mass_range("LO").contains(60)
    assert data.mass_range("AV").contains(60)
    assert data.mass_range("HI").contains(60.1)
    assert data.ranges_selectable is True


def test_unreliable_range_defaults_av_without_opf_midpoint(tmp_path):
    data = parse_airline_procedure_file(_apf(tmp_path, headers=False))
    with pytest.warns(RuntimeWarning, match="defaulting"):
        result = build_speed_schedule(
            data, current_mass=999, reference_mass=70, minimum_mass=40, maximum_mass=100
        )
    assert result.mass_category is MassCategory.AV
    assert result.provenance.reason == "apf-mass-range-unavailable"


def _all_band_configuration():
    bands = (
        "climb-below-1500",
        "climb-1500-3000",
        "climb-3000-4000",
        "climb-4000-5000",
        "climb-5000-6000",
        "descent-below-1000",
        "descent-1000-1500",
        "descent-1500-2000",
        "descent-2000-3000",
    )
    return {
        band: {"target_cas_knots": 110.0 + index, "source_role": "synthetic-fixture", "ruleset_id": "test-low-alt-v1"}
        for index, band in enumerate(bands)
    }


def test_explicit_category_and_complete_arpm_jet_altitude_bands(tmp_path):
    result = build_speed_schedule(
        parse_airline_procedure_file(_apf(tmp_path)),
        mass_category="AV",
        arpm_band_speeds_knots=_all_band_configuration(),
    )
    schedule = result.schedule
    climb_cross = result.climb_crossover_altitude_feet
    descent_cross = result.descent_crossover_altitude_feet
    low_target = schedule.target_before_step("climb", 500 * 0.3048)
    assert low_target.value == 110
    assert low_target.source_role == "synthetic-fixture"
    assert low_target.ruleset_id == "test-low-alt-v1"
    assert schedule.target_before_step("climb", 2000 * 0.3048).value == 111
    assert schedule.target_before_step("climb", 3500 * 0.3048).value == 112
    assert schedule.target_before_step("climb", 4500 * 0.3048).value == 113
    assert schedule.target_before_step("climb", 5500 * 0.3048).value == 114
    assert schedule.target_before_step("climb", 7000 * 0.3048).value == 222
    assert schedule.target_before_step("climb", 11000 * 0.3048).value == 292
    assert schedule.target_before_step("climb", (climb_cross + 1) * 0.3048).mode == "MACH"

    assert schedule.target_before_step("descent", 500 * 0.3048).value == 115
    assert schedule.target_before_step("descent", 1200 * 0.3048).value == 116
    assert schedule.target_before_step("descent", 1700 * 0.3048).value == 117
    assert schedule.target_before_step("descent", 2500 * 0.3048).value == 118
    assert schedule.target_before_step("descent", 5000 * 0.3048).value == 220
    assert schedule.target_before_step("descent", 7000 * 0.3048).value == 250
    assert schedule.target_before_step("descent", 11000 * 0.3048).value == 282
    assert schedule.target_before_step("descent", (descent_cross + 1) * 0.3048).mode == "MACH"


@pytest.mark.parametrize(
    ("phase", "boundary"),
    [
        ("descent", 1000.0),
        ("climb", 1500.0),
        ("descent", 1500.0),
        ("descent", 2000.0),
        ("climb", 3000.0),
        ("descent", 3000.0),
        ("climb", 4000.0),
        ("climb", 5000.0),
        ("climb", 6000.0),
        ("descent", 6000.0),
        ("climb", 10000.0),
        ("descent", 10000.0),
    ],
)
def test_arpm_boundaries_are_half_open(tmp_path, phase, boundary):
    result = build_speed_schedule(
        parse_airline_procedure_file(_apf(tmp_path)),
        mass_category="AV",
        arpm_band_speeds_knots=_all_band_configuration(),
    )
    epsilon = 1e-6
    below = result.schedule.target_before_step(phase, (boundary - epsilon) * 0.3048)
    at = result.schedule.target_before_step(phase, boundary * 0.3048)
    assert (below.mode, below.value, below.source) != (at.mode, at.value, at.source)


@pytest.mark.parametrize("phase", ["climb", "descent"])
def test_crossover_boundary_is_half_open(tmp_path, phase):
    result = build_speed_schedule(parse_airline_procedure_file(_apf(tmp_path)), mass_category="AV")
    crossover = (
        result.climb_crossover_altitude_feet
        if phase == "climb"
        else result.descent_crossover_altitude_feet
    )
    below = result.schedule.target_before_step(phase, (crossover - 1e-6) * 0.3048)
    at = result.schedule.target_before_step(phase, crossover * 0.3048)
    assert below.mode == "CAS"
    assert at.mode == "MACH"


@pytest.mark.parametrize(
    ("band", "phase", "altitude_feet"),
    [
        ("climb-below-1500", "climb", 500),
        ("climb-1500-3000", "climb", 2000),
        ("climb-3000-4000", "climb", 3500),
        ("climb-4000-5000", "climb", 4500),
        ("climb-5000-6000", "climb", 5500),
        ("descent-below-1000", "descent", 500),
        ("descent-1000-1500", "descent", 1200),
        ("descent-1500-2000", "descent", 1700),
        ("descent-2000-3000", "descent", 2500),
    ],
)
def test_each_missing_low_band_fails_closed(tmp_path, band, phase, altitude_feet):
    bands = _all_band_configuration()
    del bands[band]
    result = build_speed_schedule(
        parse_airline_procedure_file(_apf(tmp_path)),
        mass_category="AV",
        arpm_band_speeds_knots=bands,
    )
    assert result.missing_bands == (band,)
    with pytest.raises(SpeedScheduleUnavailableError) as caught:
        result.schedule.target_before_step(phase, altitude_feet * 0.3048)
    assert caught.value.band == band
    assert caught.value.provenance == "bada3-gpf"
    assert caught.value.reason == "BADA_GPF_RULES_UNAVAILABLE"
    assert caught.value.logical_id == "BADA.GPF"
    assert caught.value.required_family == "BADA3"
    assert caught.value.required_version == "3.8.1"


@pytest.mark.parametrize(
    "config",
    [
        {"stall_speed_knots": 120.0},
        {"gpf_increment_knots": 10.0},
        {"target_cas_knots": float("nan")},
    ],
)
def test_incomplete_or_invalid_band_target_fails_closed(tmp_path, config):
    bands = _all_band_configuration()
    bands["climb-below-1500"] = config
    result = build_speed_schedule(
        parse_airline_procedure_file(_apf(tmp_path)),
        mass_category="AV",
        arpm_band_speeds_knots=bands,
    )
    assert result.missing_bands == ("climb-below-1500",)
    with pytest.raises(SpeedScheduleUnavailableError) as caught:
        result.schedule.target_before_step("climb", 500 * 0.3048)
    expected = (
        "AMBIGUOUS_LOW_ALTITUDE_RULE_INPUT:climb-below-1500"
        if {"stall_speed_knots", "gpf_increment_knots"} & set(config)
        else "INVALID_EXPLICIT_LOW_ALTITUDE_TARGET:climb-below-1500"
    )
    assert caught.value.reason == expected


def test_missing_band_does_not_disable_independent_high_altitude_targets(tmp_path):
    result = build_speed_schedule(parse_airline_procedure_file(_apf(tmp_path)), mass_category="AV")
    assert set(result.missing_bands) == set(_all_band_configuration())
    with pytest.raises(SpeedScheduleUnavailableError, match="climb-below-1500"):
        result.schedule.target_before_step("climb", 500 * 0.3048)
    assert result.schedule.target_before_step("climb", 7000 * 0.3048).value == 222
    assert result.schedule.target_before_step("climb", 12000 * 0.3048).value == 292


def test_generic_apf_fallback_is_explicit_and_low_altitude_fails_closed():
    with pytest.warns(RuntimeWarning, match="generic"):
        result = build_speed_schedule(None, fallback_reason="apf-missing")
    assert result.provenance.source == "generic-bada3-fallback"
    assert result.provenance.reason == "apf-missing"
    with pytest.raises(SpeedScheduleUnavailableError) as caught:
        result.schedule.target_before_step("climb", 500 * 0.3048)
    assert caught.value.provenance == "bada3-gpf"
    assert caught.value.reason == "BADA_GPF_RULES_UNAVAILABLE"
    assert result.schedule.target_before_step("climb", 7000 * 0.3048).value == 250
    assert result.schedule.target_before_step("climb", 12000 * 0.3048).value == 300


def test_nonjet_is_unavailable_for_every_phase(tmp_path):
    with pytest.warns(RuntimeWarning, match="unsupported"):
        result = build_speed_schedule(
            parse_airline_procedure_file(_apf(tmp_path)),
            mass_category="AV",
            engine_type="TURBOPROP",
        )
    assert result.provenance.source == "arpm-unavailable"
    for phase in ("climb", "cruise", "descent"):
        with pytest.raises(SpeedScheduleUnavailableError) as caught:
            result.schedule.target_before_step(phase, 12000 * 0.3048)
        assert caught.value.band == phase
        assert caught.value.provenance == "arpm-unavailable"
        assert caught.value.reason == "arpm-engine-type-unsupported:turboprop"


@pytest.mark.local_bada
@pytest.mark.licensed_data
def test_real_a320_a321_default_low_altitude_fails_closed_and_high_altitude_works():
    bada_root = Path(__file__).parents[1] / "FlightDynamics" / "Home" / "Bada381DataFiles"
    for aircraft in ("A320__", "A321__"):
        result = load_airline_procedure_schedule(bada_root / f"{aircraft}.APF")
        with pytest.raises(SpeedScheduleUnavailableError, match="climb-below-1500"):
            result.schedule.target_before_step("climb", 500 * 0.3048)
        assert result.schedule.target_before_step("climb", 7000 * 0.3048).mode == "CAS"
        assert result.schedule.target_before_step("climb", 12000 * 0.3048).mode == "CAS"


def test_loader_distinguishes_missing_unreadable_and_parse_error(tmp_path, monkeypatch):
    with pytest.warns(RuntimeWarning):
        missing = load_airline_procedure_schedule(tmp_path / "missing.APF")
    assert missing.provenance.reason == "apf-missing"

    bad = tmp_path / "bad.APF"
    bad.write_text("CD 321 LO broken /")
    with pytest.warns(RuntimeWarning):
        invalid = load_airline_procedure_schedule(bad, expected_opf_stem="TEST__")
    assert invalid.provenance.reason == "apf-parse-error"

    unreadable = tmp_path / "unreadable.APF"
    unreadable.write_text("placeholder")
    original = Path.read_bytes

    def fail_read(self, *args, **kwargs):
        if self == unreadable.resolve():
            raise PermissionError("denied")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", fail_read)
    with pytest.warns(RuntimeWarning):
        failed = load_airline_procedure_schedule(unreadable)
    assert failed.provenance.reason == "apf-unreadable"


def test_provenance_never_exposes_absolute_path(tmp_path):
    data = parse_airline_procedure_file(_apf(tmp_path))
    assert data.provenance.path == "TEST__.APF"
    assert not Path(data.provenance.path).is_absolute()


def test_apf_hash_tracks_exact_bytes_and_propagates_to_speed_target(tmp_path):
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    first_path = _apf(first_dir)
    rows = {
        "LO": (211, 281, 70, 221, 291, 72, 73, 271, 241),
        "AV": (222, 292, 74, 232, 303, 76, 77, 282, 252),
        "HI": (233, 303, 78, 243, 313, 80, 81, 293, 263),
    }
    second_path = _apf(second_dir, rows=rows)
    first = parse_airline_procedure_file(first_path)
    second = parse_airline_procedure_file(second_path)

    assert first.provenance.sha256 == hashlib.sha256(first_path.read_bytes()).hexdigest()
    assert second.provenance.sha256 == hashlib.sha256(second_path.read_bytes()).hexdigest()
    assert first.provenance.sha256 != second.provenance.sha256
    target = build_speed_schedule(first, mass_category="AV").schedule.phase_targets["cruise"]
    assert target.source_logical_id == "TEST__.APF"
    assert target.source_sha256 == first.provenance.sha256
    assert target.source_generator_version == first.provenance.generator_version


def test_apf_parser_reads_bytes_once_without_text_reopen(tmp_path, monkeypatch):
    path = _apf(tmp_path)
    payload = path.read_bytes()
    calls = 0

    def read_once(self):
        nonlocal calls
        assert self == path.resolve()
        calls += 1
        return payload

    def reject_text(*_args, **_kwargs):
        raise AssertionError("APF parser must not reopen text")

    monkeypatch.setattr(Path, "read_bytes", read_once)
    monkeypatch.setattr(Path, "read_text", reject_text)
    data = parse_airline_procedure_file(path)
    assert calls == 1
    assert data.provenance.sha256 == hashlib.sha256(payload).hexdigest()


def test_fallback_target_has_ruleset_provenance_without_hash():
    with pytest.warns(RuntimeWarning):
        result = build_speed_schedule(None, fallback_reason="apf-missing")
    target = result.schedule.phase_targets["cruise"]
    assert target.source_logical_id == "generic-bada3-ruleset-v1"
    assert target.source_sha256 is None
    assert target.reason == "apf-missing"
    assert result.provenance.reason == "apf-missing"


def test_crossover_uses_project_standard_atmosphere_constants():
    cas_knots, mach = 292.0, 0.74
    a0 = math.sqrt(GAMMA * R_AIR * STANDARD_SEA_LEVEL_TEMPERATURE_K)
    cas = cas_knots * 0.514444444
    delta = ((1 + 0.5 * (GAMMA - 1) * (cas / a0) ** 2) ** (GAMMA / (GAMMA - 1)) - 1) / (
        (1 + 0.5 * (GAMMA - 1) * mach**2) ** (GAMMA / (GAMMA - 1)) - 1
    )
    theta = delta ** (0.0065 * R_AIR / G0)
    expected = STANDARD_SEA_LEVEL_TEMPERATURE_K / (0.3048 * 0.0065) * (1 - theta)
    assert _crossover_altitude_feet(cas_knots, mach) == pytest.approx(expected)


def test_rejects_malformed_duplicate_and_opf_mismatch(tmp_path):
    malformed = tmp_path / "malformed.APF"
    malformed.write_text("CD 321 LO 1 2 TEST__ /")
    with pytest.raises(ValueError, match="malformed"):
        parse_airline_procedure_file(malformed, expected_opf_stem="TEST__")

    duplicate = tmp_path / "TEST__.APF"
    values = (211, 281, 70, 221, 291, 72, 73, 271, 241)
    duplicate.write_text(
        "\n".join(
            [_line("LO", values), _line("LO", values), _line("AV", values), _line("HI", values)]
        )
    )
    with pytest.raises(ValueError, match="duplicate"):
        parse_airline_procedure_file(duplicate)

    mismatch = tmp_path / "TESTX_.APF"
    mismatch.write_text(
        "\n".join(_line(category, values, "OTHER_") for category in ("LO", "AV", "HI"))
    )
    with pytest.raises(ValueError, match="expected"):
        parse_airline_procedure_file(mismatch)


def test_database_apf_lookup_is_exact_sibling_without_cross_directory_fallback(tmp_path):
    authority = tmp_path / "authority"
    elsewhere = tmp_path / "elsewhere"
    authority.mkdir()
    elsewhere.mkdir()
    (authority / "TEST__.OPF").write_text("opf")
    (elsewhere / "TEST__.APF").write_text("not authority")
    database = object.__new__(BadaAircraftDatabase)
    database.aircraftFilesFolder = str(authority)
    database.aircraftDict = {"TEST": BadaSynonymAircraft("TEST", "Test", "TEST__", False)}
    database.OPFfileExtension = ".OPF"
    assert Path(database.getAircraftAirlineProcedureFile("TEST")) == authority / "TEST__.APF"
    assert not Path(database.getAircraftAirlineProcedureFile("TEST")).exists()


def test_gpf_family_or_version_metadata_cannot_enable_production_target(tmp_path):
    procedure = parse_airline_procedure_file(_apf(tmp_path))
    for metadata in (
        {"source_role": "runtime-authority", "ruleset_id": "BADA.GPF",
         "ruleset_family": "BADA4", "ruleset_version": "4.2", "target_cas_knots": 150.0},
        {"source_role": "runtime-authority", "ruleset_id": "BADA.GPF",
         "ruleset_family": "BADA3", "ruleset_version": "3.16", "target_cas_knots": 150.0},
    ):
        bands = _all_band_configuration()
        bands["climb-below-1500"] = metadata
        result = build_speed_schedule(procedure, mass_category="AV", arpm_band_speeds_knots=bands)
        with pytest.raises(SpeedScheduleUnavailableError) as caught:
            result.schedule.target_before_step("climb", 500 * 0.3048)
        assert caught.value.reason == "INVALID_EXPLICIT_LOW_ALTITUDE_TARGET:climb-below-1500"
        assert caught.value.required_version == "3.8.1"


def test_stall_plus_increment_is_rejected_even_when_both_are_present(tmp_path):
    bands = _all_band_configuration()
    bands["climb-below-1500"] = {
        "stall_speed_knots": 100.0, "gpf_increment_knots": 10.0
    }
    result = build_speed_schedule(
        parse_airline_procedure_file(_apf(tmp_path)),
        mass_category="AV", arpm_band_speeds_knots=bands,
    )
    with pytest.raises(SpeedScheduleUnavailableError) as caught:
        result.schedule.target_before_step("climb", 500 * 0.3048)
    assert caught.value.reason.startswith("AMBIGUOUS_LOW_ALTITUDE_RULE_INPUT")
