from types import MappingProxyType

import pytest
from Home.BadaAircraftPerformance.BadaForcesFile import (
    FuelFlowMode,
    corrected_drag_newtons,
    descent_thrust_newtons,
    jet_fuel_flow_kgps,
    max_climb_thrust_newtons,
)
from Home.BadaAircraftPerformance.BadaKernelParametersFile import (
    BadaKernelParameters,
    DragPolar,
    Envelope,
    FuelParameters,
    GroundMovement,
    JetThrustParameters,
    MassParameters,
)
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
    AerodynamicConfiguration as Config,
)


@pytest.fixture
def parameters():
    polars = {
        Config.CLEAN: DragPolar(.02, .04),
        Config.INITIAL_CLIMB: DragPolar(.03, .05),
        Config.TAKEOFF: DragPolar(.04, .06),
        Config.APPROACH: DragPolar(.05, .07),
        Config.LANDING: DragPolar(.06, .08, .025),
    }
    return BadaKernelParameters(
        "SYN", "Jet", 100.0, MassParameters(40_000, 60_000, 80_000),
        Envelope(150, .82, 12_000), MappingProxyType(polars),
        JetThrustParameters(120_000, 12_000, 1e-8, 6.5, .004, .08, .12, 2_400, .20, .30),
        FuelParameters(1e-5, 250, .2, 9_000, 1.1, 0),
        GroundMovement(2200, 1400), "SYNTH_.OPF", "0" * 64,
    )


def test_drag_matches_hand_calculation_and_bank_load(parameters):
    base = corrected_drag_newtons(parameters, Config.CLEAN, 10_000, 100, 1.0)
    q = .5 * 1.0 * 100**2
    cl = 10_000 * 9.80665 / (q * 100)
    assert base == pytest.approx(q * 100 * (.02 + .04 * cl**2))

    banked = corrected_drag_newtons(
        parameters, Config.CLEAN, 10_000, 100, 1.0, bank_angle_degrees=60
    )
    bank_cl = cl / .5
    assert banked == pytest.approx(q * 100 * (.02 + .04 * bank_cl**2))
    assert banked > base


def test_drag_selects_phase_polar_and_gear_delta(parameters):
    clean = corrected_drag_newtons(parameters, Config.CLEAN, 10_000, 100, 1.0)
    approach = corrected_drag_newtons(parameters, Config.APPROACH, 10_000, 100, 1.0)
    landing_up = corrected_drag_newtons(parameters, Config.LANDING, 10_000, 100, 1.0)
    landing_down = corrected_drag_newtons(
        parameters, Config.LANDING, 10_000, 100, 1.0, gear_down=True
    )
    assert approach > clean
    assert landing_down - landing_up == pytest.approx(.5 * 1.0 * 100**2 * 100 * .025)
    with pytest.raises(ValueError, match="only defined"):
        corrected_drag_newtons(parameters, Config.CLEAN, 10_000, 100, 1.0, gear_down=True)


def test_climb_and_descent_thrust_vectors_use_pressure_altitude(parameters):
    altitude = 3_000.0
    expected_climb = 120_000 * (1 - altitude / 12_000 + 1e-8 * altitude**2)
    assert max_climb_thrust_newtons(parameters, altitude, 0.0) == pytest.approx(expected_climb)
    assert descent_thrust_newtons(parameters, 2_400, Config.CLEAN) == pytest.approx(
        .08 * max_climb_thrust_newtons(parameters, 2_400, 0.0)
    )
    assert descent_thrust_newtons(parameters, 2_400.01, Config.CLEAN) == pytest.approx(
        .12 * max_climb_thrust_newtons(parameters, 2_400.01, 0.0)
    )
    assert descent_thrust_newtons(parameters, altitude, Config.APPROACH) == pytest.approx(.20 * expected_climb)
    assert descent_thrust_newtons(parameters, altitude, Config.LANDING) == pytest.approx(.30 * expected_climb)
    with pytest.raises(ValueError, match="supports"):
        descent_thrust_newtons(parameters, altitude, Config.TAKEOFF)


@pytest.mark.parametrize(
    ("delta_isa_k", "expected_factor"),
    [(-20.0, 1.0), (6.5, 1.0), (16.5, 0.96), (200.0, 0.6)],
)
def test_max_climb_thrust_applies_bada_temperature_correction(
    parameters, delta_isa_k, expected_factor
):
    altitude = 3_000.0
    isa_thrust = 120_000 * (1 - altitude / 12_000 + 1e-8 * altitude**2)
    assert max_climb_thrust_newtons(parameters, altitude, delta_isa_k) == pytest.approx(
        isa_thrust * expected_factor
    )


def test_nominal_cruise_and_descent_fuel_are_kg_per_second(parameters):
    nominal = 1e-5 * (1 + 125 / 250) * 40_000
    assert jet_fuel_flow_kgps(
        parameters, FuelFlowMode.NOMINAL, true_airspeed_mps=125, thrust_newtons=40_000
    ) == pytest.approx(nominal)
    assert jet_fuel_flow_kgps(
        parameters, "cruise", true_airspeed_mps=125, thrust_newtons=40_000
    ) == pytest.approx(1.1 * nominal)
    assert jet_fuel_flow_kgps(
        parameters, "descent", pressure_altitude_m=4_500
    ) == pytest.approx(.1)
    assert jet_fuel_flow_kgps(
        parameters, "descent", pressure_altitude_m=12_000
    ) == 0


def test_force_functions_reject_invalid_or_wrong_signed_inputs(parameters):
    with pytest.raises(ValueError, match="positive"):
        corrected_drag_newtons(parameters, Config.CLEAN, -1, 100, 1)
    with pytest.raises(ValueError, match="bank angle"):
        corrected_drag_newtons(parameters, Config.CLEAN, 10_000, 100, 1, bank_angle_degrees=90)
    with pytest.raises(ValueError, match="non-negative"):
        jet_fuel_flow_kgps(parameters, "nominal", true_airspeed_mps=100, thrust_newtons=-1)
    with pytest.raises(ValueError, match="required"):
        jet_fuel_flow_kgps(parameters, "descent")
