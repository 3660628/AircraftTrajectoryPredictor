import math

import pytest
from Home.BadaAircraftPerformance.BadaEnergyFile import (
    BadaEnergyDomainError,
    corrected_energy_share_factor,
    excess_power_watts,
    isa_properties_at_pressure_altitude,
    isa_temperature_at_pressure_altitude,
    pressure_altitude_rate_mps,
    rocd_mps,
    tas_acceleration_mps2,
)
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
    AerodynamicConfiguration,
    AtmosphereLayer,
    BadaStepCommand,
    BadaStepEnvironment,
    BadaStepState,
    FlightPhase,
    SpeedLaw,
    evaluate_point_mass_step,
)
from Home.Environment.AtmosphereModel import AtmosphereModel, AtmosphereProfileMode


@pytest.mark.parametrize(
    "law,layer,lapse,expected",
    [
        (SpeedLaw.CAS, AtmosphereLayer.TROPOSPHERE, -0.0065, 0.8448789828470841),
        (SpeedLaw.CAS, AtmosphereLayer.ISOTHERMAL_OR_ABOVE, 0.0, 0.8119863708815347),
        (SpeedLaw.MACH, AtmosphereLayer.TROPOSPHERE, -0.0065, 1.0503609218110268),
        (SpeedLaw.MACH, AtmosphereLayer.ISOTHERMAL_OR_ABOVE, 0.0, 1.0),
    ],
)
def test_four_bada_esf_reference_vectors(law, layer, lapse, expected):
    assert corrected_energy_share_factor(
        law, 0.6, 250.0, lapse, 9.80665, 287.05287, 1.4, layer,
        isa_temperature_k=250.0,
    ) == pytest.approx(expected, rel=2e-15)


def test_esf_requires_explicit_isa_temperature_for_fail_safe_nonstandard_use():
    with pytest.raises(TypeError, match="isa_temperature_k"):
        corrected_energy_share_factor(
            SpeedLaw.MACH, 0.6, 250.0, -0.0065, 9.80665, 287.05287, 1.4,
            AtmosphereLayer.TROPOSPHERE,
        )


@pytest.mark.parametrize("law", [SpeedLaw.CAS, SpeedLaw.MACH])
@pytest.mark.parametrize("ambient_temperature_k", [196.65, 216.65, 236.65])
def test_isothermal_esf_is_independent_of_delta_isa(law, ambient_temperature_k):
    actual = corrected_energy_share_factor(
        law, 0.6, ambient_temperature_k, 0.0, 9.80665, 287.05287, 1.4,
        AtmosphereLayer.ISOTHERMAL_OR_ABOVE, isa_temperature_k=216.65,
    )
    standard = corrected_energy_share_factor(
        law, 0.6, 216.65, 0.0, 9.80665, 287.05287, 1.4,
        AtmosphereLayer.ISOTHERMAL_OR_ABOVE, isa_temperature_k=216.65,
    )
    assert actual == pytest.approx(standard, rel=0.0, abs=0.0)


def test_energy_rate_formulas_keep_temperature_correction_out_of_acceleration():
    power, esf, mass, gravity, tas = 9_200_000.0, 0.8, 60_000.0, 9.80665, 230.0
    warm_rate = pressure_altitude_rate_mps(power, esf, mass, gravity, 256.15, 20.0)
    cold_rate = pressure_altitude_rate_mps(power, esf, mass, gravity, 216.15, -20.0)
    acceleration = tas_acceleration_mps2(power, esf, mass, tas)
    assert warm_rate == pytest.approx(power * esf / (mass * gravity) * 236.15 / 256.15)
    assert cold_rate == pytest.approx(power * esf / (mass * gravity) * 236.15 / 216.15)
    assert acceleration == pytest.approx(power * (1.0 - esf) / (mass * tas))
    assert rocd_mps(power, esf, mass, gravity, 256.15, 20.0) == warm_rate


def _step(delta_isa_k=0.0, law=SpeedLaw.CAS, thrust=120_000.0, drag=80_000.0):
    atmosphere = AtmosphereModel(delta_isa_k=delta_isa_k).state_at(8_000.0)
    state = BadaStepState(
        60_000.0, 230.0, atmosphere.geometric_altitude_m,
        atmosphere.geopotential_altitude_m, atmosphere.pressure_altitude_geopotential_m,
    )
    environment = BadaStepEnvironment(atmosphere)
    command = BadaStepCommand(
        FlightPhase.CLIMB, AerodynamicConfiguration.CLEAN, law, thrust, drag,
    )
    return evaluate_point_mass_step(state, command, environment, 1.0)


def test_mach_is_derived_from_tas_and_single_atmosphere_state():
    result = _step(delta_isa_k=20.0)
    expected = result.initial_state.tas_mps / AtmosphereModel(delta_isa_k=20.0).state_at(8_000.0).speed_of_sound_mps
    assert result.diagnostics.mach == pytest.approx(expected)


def test_excess_power_controls_all_derivative_signs():
    climb = _step(thrust=120_000.0, drag=80_000.0)
    descent = _step(thrust=60_000.0, drag=80_000.0)
    level = _step(thrust=80_000.0, drag=80_000.0)
    assert climb.diagnostics.pressure_altitude_rate_mps > 0.0
    assert descent.diagnostics.pressure_altitude_rate_mps < 0.0
    assert level.diagnostics.pressure_altitude_rate_mps == 0.0
    assert level.diagnostics.tas_acceleration_mps2 == 0.0
    assert excess_power_watts(80_000.0, 80_000.0, 230.0) == 0.0


def test_non_bada_profile_and_inconsistent_state_are_rejected():
    hydrostatic = AtmosphereModel(
        delta_isa_k=20.0,
        pressure_profile_mode=AtmosphereProfileMode.HYDROSTATIC_DELTA_ISA,
    ).state_at(8_000.0)
    with pytest.raises(ValueError, match="only supports BADA_ISA_DEVIATION"):
        BadaStepEnvironment(hydrostatic)

    atmosphere = AtmosphereModel().state_at(8_000.0)
    environment = BadaStepEnvironment(atmosphere)
    command = BadaStepCommand(
        FlightPhase.CLIMB, AerodynamicConfiguration.CLEAN, SpeedLaw.CAS,
        120_000.0, 80_000.0,
    )
    inconsistent = BadaStepState(
        60_000.0, 230.0, atmosphere.geometric_altitude_m + 1.0,
        atmosphere.geopotential_altitude_m, atmosphere.pressure_altitude_geopotential_m,
    )
    with pytest.raises(ValueError, match="inconsistent"):
        evaluate_point_mass_step(inconsistent, command, environment, 1.0)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_nonfinite_energy_inputs_are_rejected(bad):
    with pytest.raises(BadaEnergyDomainError):
        corrected_energy_share_factor(
            SpeedLaw.CAS, bad, 250.0, -0.0065, 9.80665, 287.05287, 1.4,
            AtmosphereLayer.TROPOSPHERE, isa_temperature_k=250.0,
        )


@pytest.mark.parametrize(
    "keyword,value",
    [
        ("isa_temperature_at_pressure_altitude_k", 999.0),
        ("temperature_lapse_rate_k_per_m", 0.123),
        ("gas_constant_j_per_kg_k", 1.0),
        ("gamma", 2.0),
        ("atmosphere_layer", AtmosphereLayer.ISOTHERMAL_OR_ABOVE),
    ],
)
def test_environment_rejects_removed_environment_injection(keyword, value):
    atmosphere = AtmosphereModel().state_at(8_000.0)
    with pytest.raises(TypeError, match="unexpected keyword argument"):
        BadaStepEnvironment(atmosphere, **{keyword: value})


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, 0.0, 8.999, 10.001])
def test_environment_rejects_unreasonable_local_gravity(bad):
    atmosphere = AtmosphereModel().state_at(8_000.0)
    with pytest.raises(ValueError, match="gravity_mps2"):
        BadaStepEnvironment(atmosphere, gravity_mps2=bad)


def test_pressure_altitude_isa_temperature_uses_last_layer_for_high_extrapolation():
    altitude = 90_000.0
    expected = 214.65 - 0.002 * (altitude - 71_000.0)
    assert isa_temperature_at_pressure_altitude(altitude) == pytest.approx(expected)


@pytest.mark.parametrize(
    "altitude,expected_layer,expected_lapse",
    [
        (10_999.999, "troposphere", -0.0065),
        (11_000.0, "tropopause", 0.0),
        (20_000.0, "lower_stratosphere", 0.001),
        (47_000.0, "stratopause", 0.0),
        (51_000.0, "lower_mesosphere", -0.0028),
        (71_000.0, "upper_mesosphere", -0.002),
    ],
)
def test_pressure_altitude_isa_properties_select_lower_inclusive_layer(
    altitude, expected_layer, expected_lapse,
):
    properties = isa_properties_at_pressure_altitude(altitude)
    assert properties.layer == expected_layer
    assert properties.temperature_lapse_rate_k_per_m == expected_lapse
    assert properties.is_isothermal is (expected_lapse == 0.0)
    assert properties.temperature_k == pytest.approx(
        isa_temperature_at_pressure_altitude(altitude)
    )
