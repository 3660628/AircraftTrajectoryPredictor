import pytest
from Home.BadaAircraftPerformance.BadaEnergyFile import (
    isa_temperature_at_pressure_altitude,
)
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
    AerodynamicConfiguration,
    BadaStepCommand,
    BadaStepEnvironment,
    BadaStepState,
    FlightPhase,
    SpeedLaw,
    evaluate_point_mass_step,
)
from Home.Environment.AtmosphereModel import (
    AtmosphereModel,
    cas_to_mach,
    geopotential_to_geometric,
    tas_to_cas,
)


def _run(
    delta_isa_k,
    law,
    dt=0.1,
    geometric_altitude_m=8_000.0,
    reference_sea_level_pressure_pa=101_325.0,
):
    model = AtmosphereModel(
        reference_sea_level_pressure_pa=reference_sea_level_pressure_pa,
        delta_isa_k=delta_isa_k,
    )
    mapped = model.state_at(geometric_altitude_m)
    atmosphere = model.state_for_dynamics(
        mapped.geometric_altitude_m, mapped.pressure_altitude_geopotential_m,
    )
    state = BadaStepState(
        60_000.0, 230.0, atmosphere.geometric_altitude_m,
        atmosphere.geopotential_altitude_m, atmosphere.pressure_altitude_geopotential_m,
    )
    command = BadaStepCommand(
        FlightPhase.CLIMB, AerodynamicConfiguration.CLEAN, law,
        120_000.0, 80_000.0,
    )
    environment = BadaStepEnvironment(atmosphere)
    return model, evaluate_point_mass_step(state, command, environment, dt)


@pytest.mark.parametrize("delta_isa_k", [-20.0, 0.0, 20.0])
@pytest.mark.parametrize("pressure_altitude_m", [8_000.0, 12_000.0])
@pytest.mark.parametrize("law", [SpeedLaw.CAS, SpeedLaw.MACH])
def test_speed_law_acceleration_matches_independent_pressure_altitude_finite_difference(
    delta_isa_k, pressure_altitude_m, law,
):
    model = AtmosphereModel(delta_isa_k=delta_isa_k)
    geometric_altitude_m = geopotential_to_geometric(pressure_altitude_m)
    atmosphere = model.state_for_dynamics(geometric_altitude_m, pressure_altitude_m)
    state = BadaStepState(
        60_000.0, 230.0, atmosphere.geometric_altitude_m,
        atmosphere.geopotential_altitude_m, atmosphere.pressure_altitude_geopotential_m,
    )
    command = BadaStepCommand(
        FlightPhase.CLIMB, AerodynamicConfiguration.CLEAN, law,
        120_000.0, 80_000.0,
    )
    result = evaluate_point_mass_step(state, command, BadaStepEnvironment(atmosphere), 0.1)

    dh_pressure = 0.05
    physical_per_pressure = atmosphere.temperature_k / atmosphere.isa_temperature_k
    atmospheres = []
    for direction in (-1.0, 1.0):
        perturbed_pressure = pressure_altitude_m + direction * dh_pressure
        perturbed_geopotential = (
            atmosphere.geopotential_altitude_m
            + direction * dh_pressure * physical_per_pressure
        )
        atmospheres.append(model.state_for_dynamics(
            geopotential_to_geometric(perturbed_geopotential), perturbed_pressure,
        ))

    if law is SpeedLaw.CAS:
        scheduled_cas = tas_to_cas(state.tas_mps, atmosphere)
        perturbed_tas = [
            cas_to_mach(scheduled_cas, sample.pressure_pa) * sample.speed_of_sound_mps
            for sample in atmospheres
        ]
    else:
        perturbed_tas = [
            result.diagnostics.mach * sample.speed_of_sound_mps
            for sample in atmospheres
        ]
    dv_dh_pressure = (perturbed_tas[1] - perturbed_tas[0]) / (2.0 * dh_pressure)
    expected_acceleration = dv_dh_pressure * result.diagnostics.pressure_altitude_rate_mps
    assert result.diagnostics.tas_acceleration_mps2 == pytest.approx(
        expected_acceleration, rel=3e-5, abs=2e-7,
    )
    assert (
        result.diagnostics.geopotential_vertical_rate_mps
        / result.diagnostics.pressure_altitude_rate_mps
    ) == pytest.approx(physical_per_pressure)
    reconstructed_power = state.mass_kg * (
        9.80665 * result.diagnostics.geopotential_vertical_rate_mps
        + state.tas_mps * result.diagnostics.tas_acceleration_mps2
    )
    assert reconstructed_power == pytest.approx(result.forces.excess_power_watts, rel=2e-15)


@pytest.mark.parametrize("delta_isa_k", [-20.0, 20.0])
def test_altitude_increments_have_bada_and_earth_geometry_ratios(delta_isa_k):
    _, result = _run(delta_isa_k, SpeedLaw.CAS, dt=0.25)
    initial, final, diagnostic = result.initial_state, result.final_state, result.diagnostics
    d_pressure = final.pressure_altitude_geopotential_m - initial.pressure_altitude_geopotential_m
    d_geopotential = final.geopotential_altitude_m - initial.geopotential_altitude_m
    d_geometric = final.geometric_altitude_m - initial.geometric_altitude_m
    atmosphere = AtmosphereModel(delta_isa_k=delta_isa_k).state_at(initial.geometric_altitude_m)
    assert d_geopotential / d_pressure == pytest.approx(
        atmosphere.temperature_k
        / isa_temperature_at_pressure_altitude(
            atmosphere.pressure_altitude_geopotential_m
        ),
    )
    assert d_geometric / d_geopotential == pytest.approx(
        diagnostic.geometric_vertical_rate_mps / diagnostic.geopotential_vertical_rate_mps,
    )
    assert d_pressure != pytest.approx(d_geopotential) if delta_isa_k else True


def test_euler_preview_final_altitudes_follow_atmosphere_mapping_to_first_order():
    model, result = _run(20.0, SpeedLaw.CAS, dt=1e-3)
    mapped = model.state_at(result.final_state.geometric_altitude_m)
    assert result.final_state.geopotential_altitude_m == pytest.approx(
        mapped.geopotential_altitude_m, abs=2e-10,
    )
    # Geometric/geopotential mapping remains physical. Pressure altitude follows
    # the explicit BADA operational T/Tisa convention, not state_at()'s standard
    # pressure-profile mapping under non-zero delta ISA.
    assert result.final_state.pressure_altitude_geopotential_m != pytest.approx(
        mapped.pressure_altitude_geopotential_m, abs=1e-6,
    )
    d_pressure = (
        result.final_state.pressure_altitude_geopotential_m
        - result.initial_state.pressure_altitude_geopotential_m
    )
    d_geopotential = (
        result.final_state.geopotential_altitude_m
        - result.initial_state.geopotential_altitude_m
    )
    initial_atmosphere = model.state_at(result.initial_state.geometric_altitude_m)
    assert d_geopotential / d_pressure == pytest.approx(
        initial_atmosphere.temperature_k
        / isa_temperature_at_pressure_altitude(
            initial_atmosphere.pressure_altitude_geopotential_m
        )
    )


@pytest.mark.parametrize("delta_isa_k", [-20.0, 20.0])
def test_total_energy_rate_residual_is_independent_of_preview_outputs(delta_isa_k):
    _, result = _run(delta_isa_k, SpeedLaw.CAS)
    d = result.diagnostics
    mass = result.initial_state.mass_kg
    tas = result.initial_state.tas_mps
    power_from_forces = (
        result.forces.thrust_newtons - result.forces.drag_newtons
    ) * tas
    independently_reconstructed_power = mass * (
        9.80665 * d.geopotential_vertical_rate_mps
        + tas * d.tas_acceleration_mps2
    )
    assert independently_reconstructed_power == pytest.approx(power_from_forces, rel=2e-15)


def test_euler_preview_residual_is_documented_non_independent_math_diagnostic():
    _, coarse = _run(20.0, SpeedLaw.CAS, dt=1.0)
    _, fine = _run(20.0, SpeedLaw.CAS, dt=0.5)
    assert abs(fine.diagnostics.euler_preview_specific_energy_residual_j_per_kg) < (
        abs(coarse.diagnostics.euler_preview_specific_energy_residual_j_per_kg) / 3.9
    )


@pytest.mark.parametrize("delta_isa_k", [-20.0, 20.0])
def test_nonstandard_reference_slp_uses_pressure_altitude_temperature_baseline(
    delta_isa_k,
):
    _, result = _run(
        delta_isa_k,
        SpeedLaw.CAS,
        reference_sea_level_pressure_pa=100_000.0,
    )
    atmosphere = result.initial_state
    pressure_altitude = atmosphere.pressure_altitude_geopotential_m
    expected_isa_temperature = 288.15 - 0.0065 * pressure_altitude
    ambient_temperature = expected_isa_temperature + delta_isa_k

    diagnostics = result.diagnostics
    physical_rate = (
        result.forces.excess_power_watts
        * diagnostics.energy_share_factor
        / (60_000.0 * 9.80665)
    )
    assert diagnostics.pressure_altitude_rate_mps == pytest.approx(
        physical_rate * expected_isa_temperature / ambient_temperature
    )
    assert (
        diagnostics.geopotential_vertical_rate_mps
        / diagnostics.pressure_altitude_rate_mps
    ) == pytest.approx(ambient_temperature / expected_isa_temperature)
    reconstructed_power = 60_000.0 * (
        9.80665 * diagnostics.geopotential_vertical_rate_mps
        + 230.0 * diagnostics.tas_acceleration_mps2
    )
    assert reconstructed_power == pytest.approx(
        result.forces.excess_power_watts, rel=2e-15
    )
