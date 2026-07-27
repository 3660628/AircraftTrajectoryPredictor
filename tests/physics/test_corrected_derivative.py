from dataclasses import FrozenInstanceError, replace
from types import MappingProxyType

import pytest
from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import (
    CorrectedCapabilityError,
    CorrectedDynamicsContext,
    CorrectedEnvelopeError,
    CorrectedMode,
    CorrectedScheduleError,
    evaluate_corrected_derivative,
    make_derivative,
)
from Home.BadaAircraftPerformance.BadaIntegratorFile import NumericState, midpoint_step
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
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
    FlightPhase,
    SpeedLaw,
)
from Home.Environment.AtmosphereModel import (
    AtmosphereModel,
    AtmosphereProfileMode,
    cas_to_tas,
    mach_to_tas,
)
from Home.Environment.GroundSpeedWind import Wind
from Home.Guidance.SpeedScheduleFile import (
    SpeedConstraint,
    SpeedSchedule,
    SpeedScheduleUnavailableError,
    SpeedTarget,
)

KNOT = 0.514444444


@pytest.fixture
def parameters():
    polars = {config: DragPolar(.02, .04) for config in Config}
    stalls = {config: 100.0 * KNOT for config in Config}
    return BadaKernelParameters(
        "SYN", "Jet", 100.0, MassParameters(40_000, 60_000, 80_000),
        Envelope(180.0, .86, 14_000.0), MappingProxyType(polars),
        JetThrustParameters(200_000, 20_000, 0.0, 0.0, 0.0, .08, .12, 2_400, .20, .30),
        FuelParameters(1e-5, 250.0, .2, 9_000.0, 1.1, 0.0),
        GroundMovement(2200, 1400), "SYNTH_.OPF", "0" * 64, MappingProxyType(stalls),
    )


def context_for(parameters, altitude=10_000.0, *, law=SpeedLaw.MACH, wind=Wind()):
    atmosphere_model = AtmosphereModel()
    atmosphere = atmosphere_model.state_at(altitude)
    if law is SpeedLaw.MACH:
        target = SpeedTarget("MACH", .75)
        tas = mach_to_tas(.75, atmosphere)
    else:
        target = SpeedTarget("CAS", 280.0)
        tas = cas_to_tas(280.0 * KNOT, atmosphere)
    schedule = SpeedSchedule({"cruise": target})
    context = CorrectedDynamicsContext(
        parameters, atmosphere_model, schedule, 45.0, track_degrees=90.0,
        wind_input=lambda _: wind,
    )
    return context, NumericState(altitude, tas, 0.0, 60_000.0)


def mode(law=SpeedLaw.MACH):
    return CorrectedMode(FlightPhase.CRUISE, Config.CLEAN, law)


def test_trim_cruise_is_level_steady_and_burns_fuel(parameters):
    context, state = context_for(parameters)
    result = evaluate_corrected_derivative(state, mode(), context)

    assert result.forces.thrust_newtons == pytest.approx(result.forces.drag_newtons)
    assert result.derivative.altitude == pytest.approx(0.0, abs=1e-12)
    assert result.derivative.tas == pytest.approx(0.0, abs=1e-12)
    assert result.derivative.mass == pytest.approx(-result.fuel_flow_kgps)
    assert result.derivative.mass < 0.0
    assert result.derivative.distance == pytest.approx(state.tas)
    assert result.atmosphere.geometric_altitude_m == state.altitude
    assert result.target.mode == "MACH"


def test_each_evaluation_recomputes_atmosphere_drag_and_fuel(parameters):
    context, low = context_for(parameters, 9_000.0)
    high_atmosphere = context.atmosphere_model.state_at(10_000.0)
    high = replace(low, altitude=10_000.0, tas=mach_to_tas(.75, high_atmosphere), mass=55_000.0)

    k1 = evaluate_corrected_derivative(low, mode(), context)
    k2 = evaluate_corrected_derivative(high, mode(), context)

    assert k1.atmosphere.density_kg_m3 != k2.atmosphere.density_kg_m3
    assert k1.atmosphere.pressure_altitude_m != k2.atmosphere.pressure_altitude_m
    assert k1.forces.drag_newtons != k2.forces.drag_newtons
    assert k1.fuel_flow_kgps != k2.fuel_flow_kgps


@pytest.mark.parametrize(
    ("wind", "expected_relation"),
    [(Wind(20, 270), "tail"), (Wind(20, 90), "head"), (Wind(20, 180), "cross")],
)
def test_distance_uses_track_ground_solution(parameters, wind, expected_relation):
    context, state = context_for(parameters, wind=wind)
    result = evaluate_corrected_derivative(state, mode(), context)
    ground = result.derivative.distance
    if expected_relation == "tail":
        assert ground > state.tas
    elif expected_relation == "head":
        assert ground < state.tas
    else:
        assert ground < state.tas
        assert result.ground_solution.windCorrectionAngleDegrees != 0.0
    assert result.rates.geometric_altitude_rate_mps == 0.0
    assert result.rates.tas_acceleration_mps2 == 0.0


def test_mode_capability_schedule_and_unavailable_are_typed(parameters):
    context, state = context_for(parameters)
    with pytest.raises(CorrectedCapabilityError, match="CRUISE"):
        evaluate_corrected_derivative(state, replace(mode(), phase=FlightPhase.CLIMB), context)
    with pytest.raises(CorrectedCapabilityError, match="CLEAN"):
        evaluate_corrected_derivative(state, replace(mode(), configuration=Config.APPROACH), context)
    with pytest.raises(CorrectedCapabilityError, match="10000"):
        evaluate_corrected_derivative(replace(state, altitude=3000.0), mode(), context)
    with pytest.raises(CorrectedScheduleError, match="switch frozen mode"):
        evaluate_corrected_derivative(state, mode(SpeedLaw.CAS), context)
    with pytest.raises(CorrectedScheduleError, match="target error"):
        evaluate_corrected_derivative(replace(state, tas=state.tas + 2.0), mode(), context)

    unavailable = replace(
        context,
        speed_schedule=SpeedSchedule({"cruise": SpeedTarget("UNAVAILABLE", None, "APF", "missing-band")}),
    )
    with pytest.raises(SpeedScheduleUnavailableError, match="missing-band"):
        evaluate_corrected_derivative(state, mode(), unavailable)


def test_envelope_mass_stall_vmo_mmo_and_pressure_altitude(parameters):
    context, state = context_for(parameters)
    with pytest.raises(CorrectedEnvelopeError, match="mass"):
        evaluate_corrected_derivative(replace(state, mass=39_999), mode(), context)

    cas_context, cas_state = context_for(parameters, law=SpeedLaw.CAS)
    stalled_parameters = replace(
        parameters,
        stall_cas_mps=MappingProxyType({config: 290 * KNOT for config in Config}),
    )
    with pytest.raises(CorrectedEnvelopeError, match="stall"):
        evaluate_corrected_derivative(
            cas_state, mode(SpeedLaw.CAS), replace(cas_context, parameters=stalled_parameters)
        )

    fast_parameters = replace(parameters, envelope=Envelope(130.0, .86, 14_000.0))
    with pytest.raises(CorrectedEnvelopeError, match="VMO"):
        evaluate_corrected_derivative(state, mode(), replace(context, parameters=fast_parameters))
    mach_parameters = replace(parameters, envelope=Envelope(180.0, .70, 14_000.0))
    with pytest.raises(CorrectedEnvelopeError, match="MMO"):
        evaluate_corrected_derivative(state, mode(), replace(context, parameters=mach_parameters))
    low_ceiling = replace(parameters, envelope=Envelope(180.0, .86, 8_000.0))
    with pytest.raises(CorrectedEnvelopeError, match="pressure altitude"):
        evaluate_corrected_derivative(state, mode(), replace(context, parameters=low_ceiling))




def test_turning_cruise_stall_envelope_includes_bank_load(parameters):
    cas_context, cas_state = context_for(parameters, law=SpeedLaw.CAS)
    turning_parameters = replace(
        parameters,
        stall_cas_mps=MappingProxyType({config: 220 * KNOT for config in Config}),
    )
    turning_context = replace(cas_context, parameters=turning_parameters, bank=60.0)

    with pytest.raises(CorrectedEnvelopeError) as exc_info:
        evaluate_corrected_derivative(cas_state, mode(SpeedLaw.CAS), turning_context)

    assert exc_info.value.reason_code == "STALL_CAS_ENVELOPE"
    assert exc_info.value.diagnostic["configuration"] == Config.CLEAN.value
    assert exc_info.value.diagnostic["load_factor"] == pytest.approx(2.0)

def test_hot_day_drag_above_corrected_available_thrust_is_typed(parameters):
    hot_parameters = replace(
        parameters,
        jet_thrust=replace(
            parameters.jet_thrust,
            climb_ctc1_newtons=60_000.0,
            climb_ctc4_kelvin=0.0,
            climb_ctc5_per_kelvin=0.02,
        ),
    )
    context, state = context_for(hot_parameters)
    hot_context = replace(context, atmosphere_model=AtmosphereModel(delta_isa_k=25.0))
    hot_atmosphere = hot_context.atmosphere_model.state_at(state.altitude)
    hot_state = replace(state, tas=mach_to_tas(.75, hot_atmosphere))

    with pytest.raises(CorrectedEnvelopeError, match="drag exceeds"):
        evaluate_corrected_derivative(hot_state, mode(), hot_context)


def test_derivative_is_pure_and_dtos_are_frozen(parameters):
    context, state = context_for(parameters)
    first = evaluate_corrected_derivative(state, mode(), context)
    second = evaluate_corrected_derivative(state, mode(), context)
    assert first == second
    assert state == NumericState(state.altitude, state.tas, 0.0, 60_000.0)
    assert make_derivative(mode(), context)(state) == first.derivative
    with pytest.raises(FrozenInstanceError):
        first.fuel_flow_kgps = 0.0


def test_midpoint_recomputes_nontrim_command_at_k2(parameters):
    context, state = context_for(parameters)

    def controlled_thrust(snapshot, atmosphere, drag, maximum):
        del atmosphere
        return min(maximum, drag + 2.0 * (snapshot.mass - 59_900.0))

    controlled = replace(
        context,
        speed_tolerance_mps=100.0,
        mach_tolerance=1.0,
        cruise_thrust_policy=controlled_thrust,
    )
    result = midpoint_step(state, 10.0, make_derivative(mode(), controlled))
    assert result.diagnostics.k1 != result.diagnostics.k2
    assert result.diagnostics.k1.mass != result.diagnostics.k2.mass
    assert result.diagnostics.k1.tas != result.diagnostics.k2.tas


def test_corrected_cruise_schedule_uses_pressure_altitude_for_active_band(parameters):
    atmosphere_model = AtmosphereModel(
        reference_sea_level_pressure_pa=95_000.0,
    )
    geometric_altitude = 3_060.0
    atmosphere = atmosphere_model.state_at(geometric_altitude)
    assert atmosphere.pressure_altitude_geopotential_m > 3_500.0
    target = SpeedTarget("CAS", 280.0)
    schedule = SpeedSchedule(
        {"cruise": target},
        constraints=(
            SpeedConstraint(
                SpeedTarget("UNAVAILABLE", None, "ARPM", "blocked-pressure-band", "pressure-band"),
                minimum_altitude_feet=10_000.0,
                phases=("cruise",),
                priority=50,
            ),
        ),
    )
    context = CorrectedDynamicsContext(parameters, atmosphere_model, schedule, 45.0)
    state = NumericState(
        geometric_altitude, cas_to_tas(280.0 * KNOT, atmosphere), 0.0, 60_000.0
    )

    with pytest.raises(SpeedScheduleUnavailableError, match="blocked-pressure-band"):
        evaluate_corrected_derivative(state, mode(SpeedLaw.CAS), context)


def test_corrected_derivative_rejects_hydrostatic_profile_explicitly(parameters):
    context, state = context_for(parameters)
    hydrostatic = replace(
        context,
        atmosphere_model=AtmosphereModel(
            delta_isa_k=10.0,
            pressure_profile_mode=AtmosphereProfileMode.HYDROSTATIC_DELTA_ISA,
        ),
    )

    with pytest.raises(CorrectedCapabilityError, match="BADA_ISA_DEVIATION"):
        evaluate_corrected_derivative(state, mode(), hydrostatic)
