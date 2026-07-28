import hashlib

import pytest
from Home.BadaAircraftPerformance.BadaAircraftPerformanceFile import (
    AircraftPerformance,
    OpfParseError,
    OpfSnapshot,
)


def _valid_opf_bytes() -> bytes:
    lines = [
        "CD TEST 2 engines Jet M /",
        "CD 60 40 80 0 0.14 /",
        "CD 300 .82 39000 35000 -60 /",
        "CD 5 122.6 1.5 1.0 0 /",
        "CD 1 CR Clean 139 .02 .04 0 /",
        "CD 2 IC 1 113 .03 .05 0 /",
        "CD 3 TO 1+F 104 .04 .06 0 /",
        "CD 4 AP 2 100 .05 .07 0 /",
        "CD 5 LD FULL 94 .06 .08 0 /",
        "CD 0 /", "CD 0 /", "CD 0 /",
        "CD 2 DOWN 0 0 0 /",
        "CD 0 /", "CD 0 /",
        "CD 120000 40000 1e-9 6.5 0 /",
        "CD 0 .12 8000 .20 .30 /",
        "CD 280 .79 0 0 0 /",
        "CD 0 500 /",
        "CD 0 30000 /",
        "CD 1.1 0 0 0 0 /",
        "CD 0 0 34 38 0 /",
        "FI /",
    ]
    return ("\n".join(lines) + "\n").encode("ascii")


def test_snapshot_is_ascii_fingerprinted_and_preserves_legal_zero_values():
    source = _valid_opf_bytes()
    snapshot = OpfSnapshot.from_bytes(source, "SYNTH.OPF")
    performance = AircraftPerformance.from_snapshot(snapshot)

    assert snapshot.sha256 == hashlib.sha256(source).hexdigest()
    assert performance.getMaximumPayLoadMassKilograms() == 0.0
    assert performance.getMassGradientFeetPerKilogram() == pytest.approx(0.14)
    assert performance.getMaxAltitudeAtMaximumMassFeet() == 35_000.0
    assert performance.getTemperatureGradientFeetPerCelsius() == -60.0
    assert snapshot.grammar_variant == "BADA3_OPF_SIX_PARAMETER_ENVELOPE"
    assert performance.getLandingGearDragCoeff() == 0.0
    assert performance.getMaxClimbThrustCoeff(4) == 0.0
    assert performance.getTakeOffLengthMeters() == 0.0



def test_snapshot_accepts_fixed_width_fi_spacing():
    source = _valid_opf_bytes().replace(b"FI /", b"FI          /")

    snapshot = OpfSnapshot.from_bytes(source, "SYNTH.OPF")

    assert len(snapshot.data_lines) == 22


@pytest.mark.parametrize("terminator", [b"FI EXTRA /", b"FI   EXTRA /", b"FI"])
def test_snapshot_rejects_extra_or_incomplete_fi_record(terminator):
    source = _valid_opf_bytes().replace(b"FI /", terminator)

    with pytest.raises(OpfParseError, match="final 'FI /'"):
        OpfSnapshot.from_bytes(source, "BAD.OPF")

def test_snapshot_rejects_non_ascii_before_parsing():
    with pytest.raises(OpfParseError, match="strict ASCII"):
        OpfSnapshot.from_bytes(_valid_opf_bytes() + b"\xff", "SYNTH.OPF")


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda rows: rows.__setitem__(0, rows[0].removesuffix(" /")), "must end with"),
        (lambda rows: rows.pop(10), "exactly 22 CD records"),
        (lambda rows: rows.__setitem__(8, rows[8].replace("5 LD", "5 AP")), "configurations"),
        (lambda rows: rows.__setitem__(-1, "CC no terminator /"), "final 'FI /'"),
        (lambda rows: rows.__setitem__(1, "CD " + "0" * 78), "80-column"),
        (lambda rows: rows.__setitem__(1, "CD 60 40 80 0 /"), "record 2"),
        (lambda rows: rows.__setitem__(2, "CD 300 .82 39000 /"), "record 3"),
        (lambda rows: rows.__setitem__(2, rows[2].replace("-60", "60")), "non-positive"),
    ],
)
def test_snapshot_rejects_malformed_fixed_blocks(mutate, message):
    rows = _valid_opf_bytes().decode("ascii").splitlines()
    mutate(rows)
    with pytest.raises(OpfParseError, match=message):
        OpfSnapshot.from_bytes(("\n".join(rows) + "\n").encode("ascii"), "BAD.OPF")


def test_getter_never_converts_a_missing_field_to_zero():
    performance = AircraftPerformance.from_source_bytes(_valid_opf_bytes(), "SYNTH.OPF")
    performance.dataLines[1] = "CD 60 40 /"

    with pytest.raises(OpfParseError, match="maximum mass"):
        performance.getMaximumMassTons()
