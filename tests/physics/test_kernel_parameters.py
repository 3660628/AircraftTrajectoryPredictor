import hashlib
from dataclasses import FrozenInstanceError

import pytest
from Home.BadaAircraftPerformance.BadaAircraftPerformanceFile import AircraftPerformance
from Home.BadaAircraftPerformance.BadaKernelParametersFile import (
    BadaKernelParameters,
    UnsupportedKernelAircraftError,
)
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
    AerodynamicConfiguration,
)


def _synthetic_opf(tmp_path, *, engine="Jet", duplicate=False, nan_mass=False):
    phases = ["CR", "IC", "TO", "AP", "LD"]
    if duplicate:
        phases[-1] = "AP"
    lines = [
        f"CD X 2 X {engine} M /",
        f"CD {'nan' if nan_mass else '60'} 40 80 20 0.14 /",
        "CD 300 .82 39000 35000 -60 /",
        "CD 5 122.6 1.5 1.0 0 /",
    ]
    polars = [(0.020, 0.040), (0.030, 0.050), (0.040, 0.060), (0.050, 0.070), (0.060, 0.080)]
    lines.extend(
        f"CD {i} {phase} NAME {100 + i} {cd0} {cd2} 0 /"
        for i, (phase, (cd0, cd2)) in enumerate(zip(phases, polars), 1)
    )
    lines.extend(["CD 0 /", "CD 0 /", "CD 0 /", "CD 2 DOWN .025 0 0 /", "CD 0 /", "CD 0 /"])
    lines.extend([
        "CD 120000 40000 1e-9 6.5 .004 /",
        "CD .08 .12 8000 .20 .30 /",
        "CD 280 .79 0 0 0 /",
        "CD .7 500 /",
        "CD 12 30000 /",
        "CD 1.1 0 0 0 0 /",
        "CD 2200 1400 34 38 0 /",
    ])
    path = tmp_path / "SYNTH_.OPF"
    path.write_text("\n".join(lines + ["FI /"]) + "\n", encoding="ascii")
    return path


def test_factory_normalizes_units_and_records_fingerprint(tmp_path):
    path = _synthetic_opf(tmp_path)
    parameters = BadaKernelParameters.from_opf_path(path, aircraft_id="SYN")

    assert parameters.aircraft_id == "SYN"
    assert parameters.engine_type == "Jet"
    assert parameters.mass.minimum_kg == 40_000
    assert parameters.mass.reference_kg == 60_000
    assert parameters.mass.maximum_kg == 80_000
    assert parameters.envelope.vmo_mps == pytest.approx(300 * 0.514444444)
    assert parameters.envelope.maximum_pressure_altitude_m == pytest.approx(39000 * 0.3048)
    assert parameters.jet_thrust.climb_ctc2_pressure_altitude_m == pytest.approx(40000 * 0.3048)
    assert parameters.jet_thrust.climb_ctc3_per_pressure_altitude_m2 == pytest.approx(1e-9 / 0.3048**2)
    assert parameters.jet_thrust.climb_ctc4_kelvin == 6.5
    assert parameters.jet_thrust.climb_ctc5_per_kelvin == .004
    assert parameters.jet_thrust.descent_transition_pressure_altitude_m == pytest.approx(8000 * 0.3048)
    assert parameters.fuel.nominal_base_kg_per_second_per_newton == pytest.approx(.7 / 60000)
    assert parameters.fuel.nominal_speed_scale_mps == pytest.approx(500 * 0.514444444)
    assert parameters.fuel.descent_base_kgps == pytest.approx(12 / 60)
    assert parameters.fuel.descent_pressure_altitude_scale_m == pytest.approx(30000 * 0.3048)
    assert parameters.ground_movement.takeoff_length_m == 2200
    assert parameters.source_logical_id == "SYNTH_.OPF"
    assert parameters.file_sha256 == hashlib.sha256(path.read_bytes()).hexdigest()


def test_configuration_mapping_is_unique_immutable_and_gear_specific(tmp_path):
    parameters = BadaKernelParameters.from_opf_path(_synthetic_opf(tmp_path))
    assert len(parameters.drag_polars) == 5
    assert parameters.polar_for(AerodynamicConfiguration.CLEAN).cd0 == .020
    assert parameters.polar_for(AerodynamicConfiguration.APPROACH).cd2 == .070
    assert parameters.polar_for(AerodynamicConfiguration.LANDING).gear_delta_cd0 == .025
    assert parameters.polar_for(AerodynamicConfiguration.CLEAN).gear_delta_cd0 is None
    with pytest.raises(TypeError):
        parameters.drag_polars[AerodynamicConfiguration.CLEAN] = None
    with pytest.raises(FrozenInstanceError):
        parameters.wing_area_m2 = 1


def test_factory_rejects_nonjet_duplicate_and_invalid_values(tmp_path):
    with pytest.raises(UnsupportedKernelAircraftError, match="Turboprop"):
        BadaKernelParameters.from_opf_path(_synthetic_opf(tmp_path, engine="Turboprop"))
    with pytest.raises(ValueError, match="exactly once"):
        BadaKernelParameters.from_opf_path(_synthetic_opf(tmp_path, duplicate=True))
    with pytest.raises(ValueError, match="finite"):
        BadaKernelParameters.from_opf_path(_synthetic_opf(tmp_path, nan_mass=True))


def test_factory_reads_opf_once_and_hashes_the_parsed_snapshot(tmp_path, monkeypatch):
    path = _synthetic_opf(tmp_path)
    snapshot = path.read_bytes()
    calls = 0

    def read_once(candidate):
        nonlocal calls
        if candidate == path:
            calls += 1
            if calls > 1:
                raise AssertionError("OPF path was read more than once")
            return snapshot
        return original_read_bytes(candidate)

    original_read_bytes = type(path).read_bytes
    monkeypatch.setattr(type(path), "read_bytes", read_once)
    parameters = BadaKernelParameters.from_opf_path(path)

    assert calls == 1
    assert parameters.mass.reference_kg == 60_000
    assert parameters.file_sha256 == hashlib.sha256(snapshot).hexdigest()
    assert parameters.source_logical_id == path.name


def test_aircraft_performance_factory_uses_only_explicit_snapshot_after_file_replacement(tmp_path):
    path = _synthetic_opf(tmp_path)
    original_snapshot = path.read_bytes()
    performance = AircraftPerformance(str(path))
    path.write_bytes(original_snapshot.replace(b"CD 60 40 80 20", b"CD 70 40 80 20"))

    parameters = BadaKernelParameters.from_aircraft_performance(
        performance, source_bytes=original_snapshot
    )

    assert parameters.mass.reference_kg == 60_000
    assert parameters.file_sha256 == hashlib.sha256(original_snapshot).hexdigest()
    assert parameters.source_logical_id == path.name


def test_aircraft_performance_factory_reuses_validated_snapshot(tmp_path):
    performance = AircraftPerformance(str(_synthetic_opf(tmp_path)))
    parameters = BadaKernelParameters.from_aircraft_performance(performance)

    assert parameters.file_sha256 == performance.snapshot.sha256
    with pytest.raises(TypeError, match="source_bytes must be bytes"):
        BadaKernelParameters.from_aircraft_performance(performance, source_bytes="not bytes")


def test_factory_requires_ascii_opf_snapshot(tmp_path):
    path = tmp_path / "NONASCII.OPF"
    path.write_bytes(b"CD X 2 X Jet M /\n\xff")
    with pytest.raises(ValueError, match="strict ASCII"):
        BadaKernelParameters.from_opf_path(path)
