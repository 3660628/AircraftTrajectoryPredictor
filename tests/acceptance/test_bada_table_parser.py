from __future__ import annotations

from dataclasses import FrozenInstanceError
from hashlib import sha256
from pathlib import Path

import pytest
from support.bada_table_parser import (
    MalformedRowError,
    RowWidthError,
    SourceExpectation,
    parse_ptd,
    parse_ptd_unverified,
    parse_ptf,
    parse_ptf_unverified,
    require_verified,
)

PTD = """# BADA VERSION: 3.8-SYNTHETIC
# AIRCRAFT: TEST
[MASS LOW CLIMBS]
FL T p rho a TAS CAS Mach mass thrust drag fuel ESF ROC TDC PWC gamma
10 271.25 89876.5 1.154 336.4 123.40 119.2 0.367 42000 81234 23567 21.50 0.91 8.25 0.12 0.34 3.84
[MASS NOMINAL DESCENTS]
20 269.31 79498.2 1.029 335.2 137.0 128.6 0.409 51000 10000 13200 8.00 1.03 6.50 0.10 0.20 -2.75
"""

PTF = """# BADA VERSION: 3.8-SYNTHETIC
# AIRCRAFT: TEST
FL cruise_tas cruise_fuel_low cruise_fuel_nominal cruise_fuel_high climb_tas climb_roc_low climb_roc_nominal climb_roc_high climb_fuel descent_tas descent_rod_low descent_rod_nominal descent_rod_high descent_fuel
10 123.40 15.0 16.25 18.0 121.0 7.5 8.25 9.0 21.5 118.0 4.0 4.50 5.0 8.0
20 - - - - 132.0 6.0 6.75 7.4 20.0 128.0 - - 3.25 7.5
"""


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="ascii")
    return path


def _expect(path: Path, text: str) -> SourceExpectation:
    return SourceExpectation(path.name, "3.8-SYNTHETIC", sha256(text.encode("ascii")).hexdigest(), path.parent)


def test_ptd_sections_units_sign_resolution_and_evidence(tmp_path):
    path = _write(tmp_path / "TEST__.PTD", PTD)
    table = parse_ptd(path, _expect(path, PTD))

    assert len(table.records) == 2
    climb, descent = table.records
    assert (climb.mass_category, climb.section) == ("LOW", "CLIMBS")
    assert climb.fl.unit == "FL" and climb.fl.resolution == 1.0
    assert climb.tas.unit == "m/s" and climb.tas.resolution == 0.01
    assert climb.fuel.unit == "kg/min" and climb.roc_rod.value == 8.25
    assert descent.roc_rod.value == -6.5
    assert descent.gamma.value == -2.75
    assert table.evidence.logical_filename == "TEST__.PTD"
    assert table.evidence.version == "3.8-SYNTHETIC"
    assert len(table.evidence.sha256) == 64
    assert str(tmp_path) not in repr(table)
    assert "271.25" not in repr(table.evidence)
    assert not hasattr(climb, "raw_line")
    with pytest.raises(FrozenInstanceError):
        climb.section = "DESCENTS"  # type: ignore[misc]


def test_ptf_named_phases_blanks_sign_resolution_and_metadata(tmp_path):
    path = _write(tmp_path / "TEST__.PTF", PTF)
    table = parse_ptf(path, _expect(path, PTF))

    first, second = table.records
    assert table.aircraft == "TEST" and table.evidence.version == "3.8-SYNTHETIC"
    assert first.cruise.tas.value == 123.4
    assert first.cruise.tas.resolution == 0.01
    assert first.climb.roc_nominal.value == 8.25
    assert first.descent.rod_nominal.value == -4.5
    assert second.cruise is None
    assert second.descent.rod_low is None and second.descent.rod_high.value == -3.25
    assert second.fl.unit == "FL"


def test_fingerprint_changes_with_source_bytes(tmp_path):
    path = _write(tmp_path / "TEST__.PTD", PTD)
    first = parse_ptd_unverified(path).evidence.sha256
    _write(path, PTD.replace("123.40", "123.41"))
    assert parse_ptd_unverified(path).evidence.sha256 != first


@pytest.mark.parametrize(
    "parser,suffix", [(parse_ptd_unverified, "PTD"), (parse_ptf_unverified, "PTF")]
)
def test_explicit_existing_regular_file_is_required(parser, suffix, tmp_path):
    with pytest.raises(FileNotFoundError):
        parser(tmp_path / f"missing.{suffix}")
    with pytest.raises(ValueError, match="regular file"):
        parser(tmp_path)
    wrong = _write(tmp_path / "table.txt", PTD if suffix == "PTD" else PTF)
    with pytest.raises(ValueError, match=suffix):
        parser(wrong)


def test_malformed_numeric_token_and_row_width_fail_typed(tmp_path):
    malformed = PTD.replace("123.40", "not-a-number")
    with pytest.raises(MalformedRowError):
        parse_ptd_unverified(_write(tmp_path / "bad.PTD", malformed))

    short = PTF.replace("10 123.40 15.0", "10 123.40")
    with pytest.raises(RowWidthError):
        parse_ptf_unverified(_write(tmp_path / "bad.PTF", short))


def test_unverified_parse_is_structural_only_and_acceptance_rejects_it(tmp_path):
    path = _write(tmp_path / "TEST__.PTD", PTD)
    table = parse_ptd_unverified(path)
    assert not table.evidence.verified
    assert table.evidence.version is None
    assert table.evidence.reported_version == "3.8-SYNTHETIC"
    with pytest.raises(ValueError, match="verified"):
        require_verified(table)


def test_trusted_expectation_rejects_filename_hash_and_version_mismatches(tmp_path):
    path = _write(tmp_path / "TEST__.PTD", PTD)
    digest = sha256(PTD.encode("ascii")).hexdigest()
    for expectation in (
        SourceExpectation("OTHER.PTD", "3.8-SYNTHETIC", digest, tmp_path),
        SourceExpectation(path.name, "3.8-SYNTHETIC", "0" * 64, tmp_path),
        SourceExpectation(path.name, "3.8.1", digest, tmp_path),
    ):
        with pytest.raises(ValueError):
            parse_ptd(path, expectation)


def test_trusted_path_rejects_final_and_ancestor_symlinks(tmp_path):
    real_root = tmp_path / "real"
    real_root.mkdir()
    path = _write(real_root / "TEST__.PTD", PTD)
    expectation = _expect(path, PTD)

    final_link = real_root / "LINK.PTD"
    final_link.symlink_to(path)
    with pytest.raises(ValueError, match="symlink"):
        parse_ptd(
            final_link,
            SourceExpectation(final_link.name, expectation.version, expectation.sha256, real_root),
        )

    nested = real_root / "nested"
    nested.mkdir()
    nested_path = _write(nested / "TEST__.PTD", PTD)
    ancestor_link = real_root / "alias"
    ancestor_link.symlink_to(nested, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        parse_ptd(
            ancestor_link / nested_path.name,
            SourceExpectation(nested_path.name, expectation.version, expectation.sha256, real_root),
        )

    root_link = tmp_path / "root-link"
    root_link.symlink_to(real_root, target_is_directory=True)
    with pytest.raises(ValueError, match="trusted_root"):
        parse_ptd(
            root_link / path.name,
            SourceExpectation(path.name, expectation.version, expectation.sha256, root_link),
        )
