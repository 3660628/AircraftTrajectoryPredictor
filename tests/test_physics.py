import math
from pathlib import Path

import pytest
from Home.BadaAircraftPerformance.BadaAircraftConfigurationFile import (
    AircraftConfiguration,
    EnergyShareFactor,
)
from Home.BadaAircraftPerformance.BadaAircraftPerformanceFile import (
    AircraftPerformance,
    fortran_float,
)
from Home.BadaAircraftPerformance.BadaEnergyFile import corrected_energy_share_factor
from Home.BadaAircraftPerformance.BadaPhysicsFile import (
    compute_energy_share_factor,
    compute_load_factor,
    flight_level_to_msl_meters,
    mass_adjusted_stall_speed,
    meters_per_second_to_feet_per_minute,
)
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
    AtmosphereLayer,
    SpeedLaw,
)
from Home.Environment.AtmosphereModel import geopotential_to_geometric

REPO_ROOT = Path(__file__).resolve().parents[1]


def _synthetic_opf(tmp_path: Path) -> Path:
    """Create a project-owned parser fixture; no EUROCONTROL data is embedded."""
    lines = [
        "CD TEST 2 engines Jet M /",
        "CD 64.0 39.0 77.0 20.0 /",
        "CD 350.0 0.82 39000.0 /",
        "CD 1 122.6 /",
        "CD 1 CR Clean 139.0 0.0259 0.0258 /",
        "CD 2 IC 1 113.0 0.0284 0.0376 /",
        "CD 3 TO 1+F 104.0 0.0445 0.0328 /",
        "CD 4 AP 2 107.0 0.0456 0.0358 /",
        "CD 5 LD FULL 101.0 0.0838 0.0367 /",
        "CD 0 /", "CD 0 /", "CD 0 /",
        "CD 2 DOWN 0.0235 0.0 0.0 /",
        "CD 0 /", "CD 0 /",
        "CD 1.0 2.0 3.0 4.0 5.0 6.0 /",
        "CD 0.10 0.20 0.30 0.13981 0.34750 0.60 /",
        "CD 0 /",
        "CD 0.63330 859.03 /",
        "CD 9.1340 79668.0 /",
        "CD 0.95423 0.0 /",
        "CD 2362.0 1555.0 44.84 54.08 0.0 /",
    ]
    path = tmp_path / "SYNTHETIC.OPF"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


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


def test_flight_level_altitude_does_not_add_departure_elevation():
    assert flight_level_to_msl_meters(100.0, 500.0) == pytest.approx(3048.0)


def test_approach_and_landing_stall_values_keep_their_opf_phases(tmp_path):
    performance = AircraftPerformance(str(_synthetic_opf(tmp_path)))
    stalls = performance.getVstallKcasKnots()

    assert mass_adjusted_stall_speed(stalls["AP"], 64_000.0, 64_000.0) == pytest.approx(107.0)
    assert mass_adjusted_stall_speed(stalls["LD"], 64_000.0, 64_000.0) == pytest.approx(101.0)


def test_synthetic_opf_parsing_and_configuration_values_are_not_reversed(tmp_path):
    performance = AircraftPerformance(str(_synthetic_opf(tmp_path)))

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
    first = AircraftPerformance(str(_synthetic_opf(tmp_path)))
    minimal_opf = tmp_path / "minimal.OPF"
    minimal_opf.write_text("CD TEST 1 engines Jet L /\n")
    second = AircraftPerformance(str(minimal_opf))

    assert len(first.dataLines) == 22
    assert second.dataLines == {0: "CD TEST 1 engines Jet L /"}


@pytest.mark.parametrize(
    "index,speed_law,layer,lapse_rate",
    [
        (0, SpeedLaw.CAS, AtmosphereLayer.TROPOSPHERE, -0.0065),
        (1, SpeedLaw.CAS, AtmosphereLayer.ISOTHERMAL_OR_ABOVE, 0.0),
        (2, SpeedLaw.MACH, AtmosphereLayer.TROPOSPHERE, -0.0065),
        (3, SpeedLaw.MACH, AtmosphereLayer.ISOTHERMAL_OR_ABOVE, 0.0),
    ],
)
def test_legacy_energy_share_factor_matches_corrected_standard_isa(
        index, speed_law, layer, lapse_rate):
    mach = 0.78
    expected = corrected_energy_share_factor(
        speed_law,
        mach,
        216.65 if layer is AtmosphereLayer.ISOTHERMAL_OR_ABOVE else 288.15,
        lapse_rate,
        9.80665,
        287.05287,
        1.4,
        layer,
        isa_temperature_k=(
            216.65 if layer is AtmosphereLayer.ISOTHERMAL_OR_ABOVE else 288.15
        ),
    )
    assert compute_energy_share_factor(index, mach) == pytest.approx(expected)


def test_above_tropopause_cas_parentheses_regression_at_mach_point_78():
    mach = 0.78
    base = 1.0 + 0.2 * mach**2
    expected = 1.0 / (
        1.0 + base ** -2.5 * (base ** 3.5 - 1.0)
    )
    assert compute_energy_share_factor(1, mach) == pytest.approx(expected)


@pytest.mark.parametrize(
    "altitude,speed_law,expected",
    [
        (10_999.0, "CAS", 0),
        (11_000.0, "CAS", 1),
        (11_001.0, "CAS", 1),
        (10_999.0, "Mach", 2),
        (11_000.0, "Mach", 3),
        (11_001.0, "Mach", 3),
    ],
)
def test_energy_share_factor_selects_tropopause_branch(
        altitude, speed_law, expected):
    selector = EnergyShareFactor()
    assert selector.configurationIndexFor(altitude, speed_law) == expected


def test_legacy_production_selector_converts_geometric_altitude_to_geopotential():
    aircraft = AircraftConfiguration.__new__(AircraftConfiguration)
    aircraft.energyShareFactor = EnergyShareFactor()
    transition_geometric = geopotential_to_geometric(11_000.0)

    aircraft._computeEnergyShareFactorForGeometricAltitudeAndSpeedLaw(
        0.78, 11_000.0, "CAS"
    )
    assert aircraft.energyShareFactor.currentSpeedConfiguration == (
        "constant-CAS-below-tropopause"
    )

    aircraft._computeEnergyShareFactorForGeometricAltitudeAndSpeedLaw(
        0.78, transition_geometric, "CAS"
    )
    assert aircraft.energyShareFactor.currentSpeedConfiguration == (
        "constant-CAS-above-tropopause"
    )
    assert transition_geometric == pytest.approx(11_019.067832000108)


@pytest.mark.parametrize(
    "mach", [-0.01, float("nan"), float("inf"), "0.78", True]
)
def test_energy_share_factor_rejects_invalid_mach(mach):
    with pytest.raises(ValueError, match="mach"):
        compute_energy_share_factor(0, mach)


def test_energy_share_factor_rejects_invalid_result_domain():
    with pytest.raises(ValueError, match="denominator"):
        compute_energy_share_factor(0, 1e200)


@pytest.mark.parametrize(
    "mass,bank,expected_load",
    [
        (64_000.0, 0.0, 1.0),
        (48_000.0, 30.0, 1.0 / math.cos(math.radians(30.0))),
        (64_000.0, 60.0, 2.0),
    ],
)
def test_stall_speed_combines_mass_and_coordinated_load(mass, bank, expected_load):
    load_factor = AircraftConfiguration._coordinatedLoadFactor(bank, 0.0)
    assert load_factor == pytest.approx(expected_load)
    assert mass_adjusted_stall_speed(100.0, mass, 64_000.0, load_factor) == pytest.approx(
        100.0 * math.sqrt(mass / 64_000.0 * expected_load)
    )


@pytest.mark.parametrize(
    "values",
    [
        (0.0, 64_000.0, 64_000.0, 1.0),
        (100.0, 0.0, 64_000.0, 1.0),
        (100.0, 64_000.0, 0.0, 1.0),
        (100.0, 64_000.0, 64_000.0, 0.0),
        (100.0, float("nan"), 64_000.0, 1.0),
    ],
)
def test_stall_speed_rejects_nonpositive_or_nonfinite_inputs(values):
    with pytest.raises(ValueError, match="finite positive"):
        mass_adjusted_stall_speed(*values)


def test_coordinated_stall_envelope_rejects_nonpositive_bank_cosine():
    with pytest.raises(ValueError, match="cosine"):
        AircraftConfiguration._coordinatedLoadFactor(90.0, 0.0)
