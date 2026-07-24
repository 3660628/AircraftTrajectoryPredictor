from pathlib import Path

import pytest
from Home.BadaAircraftPerformance.BadaAircraftPerformanceFile import (
    AircraftPerformance,
    fortran_float,
)
from Home.BadaAircraftPerformance.BadaPhysicsFile import (
    compute_energy_share_factor,
    compute_load_factor,
    flight_level_to_msl_meters,
    mass_adjusted_stall_speed,
    meters_per_second_to_feet_per_minute,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
FLIGHT_DYNAMICS = REPO_ROOT / "FlightDynamics"

A320_OPF = FLIGHT_DYNAMICS / "Home" / "Bada381DataFiles" / "A320__.OPF"


def test_fortran_float_accepts_missing_exponent_marker():
    assert fortran_float(".31674-103") == pytest.approx(0.31674e-103)


def test_energy_share_factor_is_computed_not_constant():
    mach = 0.5
    esf1 = 1.0 + (1.4 * 287.05287 * -0.0065 * mach**2) / (2.0 * 9.80665)
    esf2 = (1.0 + ((1.4 - 1.0) / 2.0) * mach**2) ** (-1.0 / (1.4 - 1.0))
    esf3 = (1.0 + ((1.4 - 1.0) / 2.0) * mach**2) ** (1.4 / (1.4 - 1.0)) - 1.0
    expected = (esf1 + esf2 * esf3) ** -1.0
    assert compute_energy_share_factor(0, mach) == pytest.approx(expected)
    assert expected != pytest.approx(0.85)


def test_vertical_speed_conversion_mps_to_feet_per_minute():
    assert meters_per_second_to_feet_per_minute(1.0) == pytest.approx(196.848)


def test_load_factor_is_lift_over_weight():
    mass = 10_000.0
    assert compute_load_factor(mass * 9.80665, mass) == pytest.approx(1.0)


def test_flight_level_altitude_preserves_departure_elevation_correction():
    assert flight_level_to_msl_meters(100.0, 500.0) == pytest.approx(3548.0)


def test_approach_and_landing_stall_values_keep_their_opf_phases():
    performance = AircraftPerformance(str(A320_OPF))
    stalls = performance.getVstallKcasKnots()

    assert mass_adjusted_stall_speed(stalls["AP"], 64_000.0, 64_000.0) == pytest.approx(107.0)
    assert mass_adjusted_stall_speed(stalls["LD"], 64_000.0, 64_000.0) == pytest.approx(101.0)


def test_a320_opf_parsing_and_configuration_values_are_not_reversed():
    performance = AircraftPerformance(str(A320_OPF))

    assert performance.getNumberOfEngines() == 2
    assert performance.getStrEngineType() == "Jet"
    assert performance.getWakeTurbulenceCategory() == "M"
    assert performance.getReferenceMassTons() == pytest.approx(64.0)
    assert performance.getWingAreaSurfaceSquareMeters() == pytest.approx(122.6)
    assert performance.getVstallKcasKnots()["AP"] == pytest.approx(107.0)
    assert performance.getVstallKcasKnots()["LD"] == pytest.approx(101.0)
    assert performance.getDragCoeff()["CD0"]["AP"] == pytest.approx(0.0456)
    assert performance.getDragCoeff()["CD0"]["LD"] == pytest.approx(0.0838)
    assert performance.getDescentThrustCoeff(3) == pytest.approx(0.13981)
    assert performance.getDescentThrustCoeff(4) == pytest.approx(0.34750)


def test_aircraft_performance_instances_do_not_share_parsed_lines(tmp_path):
    first = AircraftPerformance(str(A320_OPF))
    minimal_opf = tmp_path / "minimal.OPF"
    minimal_opf.write_text("CD TEST 1 engines Jet L /\n")
    second = AircraftPerformance(str(minimal_opf))

    assert len(first.dataLines) == 22
    assert second.dataLines == {0: "CD TEST 1 engines Jet L /"}
