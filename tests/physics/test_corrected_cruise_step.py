import math
from dataclasses import FrozenInstanceError, replace
from types import MappingProxyType

import pytest
from Home.BadaAircraftPerformance.BadaCorrectedCruiseStepFile import (
    CorrectedCruiseStepEngine,
    CorrectedCruiseStepError,
    CruiseSegmentModel,
    CruiseStepBoundaryReached,
)
from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import (
    CorrectedCapabilityError,
    CorrectedDynamicsContext,
    CorrectedMode,
    evaluate_corrected_derivative,
    stall_cas_envelope_mps,
)
from Home.BadaAircraftPerformance.BadaCorrectedPhaseStepFile import (
    CorrectedPhaseContext,
    CorrectedPhaseModel,
    advance_phase,
    evaluate_phase_derivative,
)
from Home.BadaAircraftPerformance.BadaIntegratorFile import NumericState
from Home.BadaAircraftPerformance.BadaKernelParametersFile import (
    BadaKernelParameters,
    DragPolar,
    Envelope,
    FuelParameters,
    GroundMovement,
    JetThrustParameters,
    MassParameters,
)
from Home.BadaAircraftPerformance.BadaStepCoordinatorFile import CoordinatedState
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
    AerodynamicConfiguration as Config,
)
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
    FlightPhase,
    SpeedLaw,
)
from Home.Environment.AtmosphereModel import AtmosphereModel, cas_to_tas, mach_to_tas
from Home.Environment.GroundSpeedWind import Wind
from Home.Guidance.SpeedScheduleFile import SpeedConstraint, SpeedSchedule, SpeedTarget

KNOT = 0.514444444


@pytest.fixture
def parameters():
    polars = {config: DragPolar(0.02, 0.04) for config in Config}
    stalls = {config: 100.0 * KNOT for config in Config}
    return BadaKernelParameters(
        "SYN",
        "Jet",
        100.0,
        MassParameters(40_000, 60_000, 80_000),
        Envelope(180.0, 0.86, 14_000.0),
        MappingProxyType(polars),
        JetThrustParameters(200_000, 20_000, 0.0, 0.0, 0.0, 0.08, 0.12, 2_400, 0.20, 0.30),
        FuelParameters(1e-5, 250.0, 0.2, 9_000.0, 1.1, 0.0),
        GroundMovement(2200, 1400),
        "SYNTH_.OPF",
        "a" * 64,
        MappingProxyType(stalls),
    )


def setup(parameters, *, wind=Wind(), altitude=10_000.0, thrust_policy=None):
    atmosphere_model = AtmosphereModel()
    tas = mach_to_tas(0.75, atmosphere_model.state_at(altitude))
    context = CorrectedDynamicsContext(
        parameters,
        atmosphere_model,
        SpeedSchedule(
            {
                "cruise": SpeedTarget(
                    "MACH",
                    0.75,
                    "bada3-apf",
                    source_logical_id="SYNTH_.APF",
                    source_sha256="b" * 64,
                    source_generator_version="bada3-apf-parser-v1",
                )
            },
            30_000.0,
        ),
        45.0,
        track_degrees=90.0,
        wind_input=lambda _state: wind,
        mach_tolerance=1.0 if thrust_policy else 0.002,
        speed_tolerance_mps=100.0 if thrust_policy else 0.5,
        cruise_thrust_policy=thrust_policy
        or CorrectedDynamicsContext.__dataclass_fields__["cruise_thrust_policy"].default,
    )
    mode = CorrectedMode(FlightPhase.CRUISE, Config.CLEAN, SpeedLaw.MACH)
    state = CoordinatedState(NumericState(altitude, tas, 1_000.0, 60_000.0), mode)
    return context, state


def test_full_step_returns_conserved_runtime_accounting_and_provenance(parameters):
    context, initial = setup(parameters)
    result = CorrectedCruiseStepEngine().preview(initial, 20.0, context)

    assert result.effective_dt == 20.0
    assert result.termination_reason == "completed"
    assert not result.boundary_reached
    assert not result.simulation_ended
    assert result.delta_ground_distance == pytest.approx(
        result.final_state.numeric.distance - initial.numeric.distance
    )
    assert result.fuel_burn_kg == pytest.approx(
        initial.numeric.mass - result.final_state.numeric.mass
    )
    assert sum(segment.effective_dt for segment in result.segment_diagnostics) == pytest.approx(
        20.0
    )
    assert result.provenance.opf_logical_id == "SYNTH_.OPF"
    assert result.provenance.opf_sha256 == "a" * 64
    assert result.provenance.apf_source == "bada3-apf"
    assert result.provenance.apf_logical_id == "SYNTH_.APF"
    assert result.provenance.apf_sha256 == "b" * 64
    assert result.provenance.apf_generator_version == "bada3-apf-parser-v1"
    assert result.final_evaluation.atmosphere.geometric_altitude_m == pytest.approx(
        result.final_state.numeric.altitude
    )


def test_distance_bound_returns_one_canonical_event_state(parameters):
    context, initial = setup(parameters)
    result = CorrectedCruiseStepEngine().preview(initial, 20.0, context, 1_000.0)

    assert result.boundary_reached
    assert result.termination_reason == "ground-distance-bound"
    assert not result.simulation_ended
    assert result.effective_dt < 20.0
    assert abs(result.distance_residual_m) <= 1.0e-4
    assert result.delta_ground_distance == pytest.approx(1_000.0 + result.distance_residual_m)
    event = result.event_records[-1]
    assert event.event_id == "maximum-ground-distance"
    assert result.final_state == event.state_after
    assert result.segment_diagnostics[-1].end_state == event.state_before
    assert event.state_before == event.state_after
    assert result.effective_dt == pytest.approx(event.time)
    assert result.fuel_burn_kg == pytest.approx(
        initial.numeric.mass - event.state_after.numeric.mass
    )
    assert result.fuel_burn_kg == pytest.approx(
        initial.numeric.mass - result.final_state.numeric.mass
    )


@pytest.mark.parametrize("wind", [Wind(20.0, 270.0), Wind(20.0, 90.0)])
def test_head_and_tailwind_bound_use_effective_time_for_fuel(parameters, wind):
    still_context, initial = setup(parameters)
    wind_context, wind_initial = setup(parameters, wind=wind)
    still = CorrectedCruiseStepEngine().preview(initial, 20.0, still_context, 2_000.0)
    result = CorrectedCruiseStepEngine().preview(wind_initial, 20.0, wind_context, 2_000.0)

    if wind.windDirectionDegrees == 270.0:
        assert result.effective_dt < still.effective_dt
        assert result.fuel_burn_kg < still.fuel_burn_kg
    else:
        assert result.effective_dt > still.effective_dt
        assert result.fuel_burn_kg > still.fuel_burn_kg
    assert abs(result.distance_residual_m) <= 1.0e-4
    assert result.delta_ground_distance == pytest.approx(2_000.0 + result.distance_residual_m)


def test_extreme_tailwind_distance_bound_refines_to_distance_tolerance(parameters):
    context, initial = setup(parameters, wind=Wind(1_200.0, 270.0))
    requested_dt = 2.0

    result = CorrectedCruiseStepEngine(time_tolerance=1.0e-3).preview(
        initial, requested_dt, context, 1_000.0
    )

    assert result.boundary_reached
    assert 0.0 < result.effective_dt <= requested_dt
    assert abs(result.distance_residual_m) <= 1.0e-4
    assert result.distance_residual_m <= 0.0
    event = result.event_records[-1]
    segment = result.segment_diagnostics[-1]
    assert result.final_state == event.state_before == event.state_after == segment.end_state
    assert result.effective_dt == pytest.approx(event.time)
    assert result.delta_ground_distance == pytest.approx(
        result.final_state.numeric.distance - initial.numeric.distance
    )


def test_unreachable_crosswind_is_rejected(parameters):
    context, initial = setup(parameters, wind=Wind(initial_speed := 300.0, 180.0))
    assert initial_speed > initial.numeric.tas
    with pytest.raises(ValueError, match="unreachable"):
        CorrectedCruiseStepEngine().preview(initial, 10.0, context)


def test_diagnostics_re_evaluate_distinct_k1_k2_states(parameters):
    def thrust_policy(state, _atmosphere, drag, maximum):
        return min(maximum, drag + 5_000.0 + 2.0 * (state.mass - 60_000.0))

    context, initial = setup(parameters, thrust_policy=thrust_policy)
    result = CorrectedCruiseStepEngine().preview(initial, 10.0, context)
    segment = result.segment_diagnostics[0]

    assert segment.k1.derivative == result.segment_diagnostics[0].k1.derivative
    assert segment.k1.derivative.mass != segment.k2.derivative.mass
    assert segment.k1.atmosphere.geometric_altitude_m != segment.k2.atmosphere.geometric_altitude_m
    assert segment.k1.forces != segment.k2.forces


def test_state_dependent_wind_is_queried_at_midpoint_without_affecting_air_energy(parameters):
    def thrust_policy(state, _atmosphere, drag, maximum):
        return min(maximum, drag + 4_000.0)

    still_context, initial = setup(parameters, thrust_policy=thrust_policy)
    queried_altitudes = []

    def altitude_wind(state):
        queried_altitudes.append(state.altitude)
        speed = 5.0 + 0.0002 * (state.altitude - initial.numeric.altitude) ** 2
        return Wind(speed, 270.0)

    wind_context = replace(still_context, wind_input=altitude_wind)
    wind_result = CorrectedCruiseStepEngine().preview(initial, 5.0, wind_context)
    still_result = CorrectedCruiseStepEngine().preview(initial, 5.0, still_context)
    segment = wind_result.segment_diagnostics[0]

    assert segment.k1.wind != segment.k2.wind
    assert initial.numeric.altitude in queried_altitudes
    assert segment.k2.atmosphere.geometric_altitude_m in queried_altitudes
    assert wind_result.final_state.numeric.altitude == pytest.approx(
        still_result.final_state.numeric.altitude
    )
    assert wind_result.final_state.numeric.tas == pytest.approx(
        still_result.final_state.numeric.tas
    )
    assert wind_result.final_state.numeric.mass == pytest.approx(
        still_result.final_state.numeric.mass
    )
    assert wind_result.final_state.numeric.distance != pytest.approx(
        still_result.final_state.numeric.distance
    )
    with pytest.raises(FrozenInstanceError):
        wind_result.effective_dt = 0.0


def test_first_scope_capabilities_and_trim_target_are_rejected(parameters):
    context, initial = setup(parameters)
    engine = CorrectedCruiseStepEngine()
    with pytest.raises(CorrectedCapabilityError, match="CRUISE"):
        engine.preview(
            replace(initial, mode=replace(initial.mode, phase=FlightPhase.CLIMB)), 1.0, context
        )
    with pytest.raises(CorrectedCapabilityError, match="CLEAN"):
        engine.preview(
            replace(initial, mode=replace(initial.mode, configuration=Config.APPROACH)),
            1.0,
            context,
        )
    with pytest.raises(CorrectedCapabilityError, match="MACH"):
        engine.preview(
            replace(initial, mode=replace(initial.mode, speed_law=SpeedLaw.CAS)), 1.0, context
        )
    with pytest.raises(CorrectedCapabilityError, match="crossover"):
        engine.preview(
            replace(initial, numeric=replace(initial.numeric, altitude=8_000.0)), 1.0, context
        )
    with pytest.raises(ValueError, match="target error"):
        engine.preview(
            replace(initial, numeric=replace(initial.numeric, tas=initial.numeric.tas + 2.0)),
            1.0,
            context,
        )


def test_zero_none_negative_and_nonfinite_distance_contract(parameters):
    context, initial = setup(parameters)
    engine = CorrectedCruiseStepEngine()
    zero = engine.preview(initial, 10.0, context, 0.0)
    assert isinstance(zero, CruiseStepBoundaryReached)
    assert zero.final_state == initial
    assert zero.effective_dt == zero.fuel_burn_kg == zero.delta_ground_distance == 0.0
    assert not engine.preview(initial, 1.0, context, None).boundary_reached
    for value in (-1.0, math.inf, math.nan):
        with pytest.raises(CorrectedCruiseStepError, match="max_ground_distance"):
            engine.preview(initial, 1.0, context, value)


def test_cruise_segment_mach_scope_has_no_speed_transition(parameters):
    context, initial = setup(parameters)
    model = CruiseSegmentModel(
        context, step_initial_distance=initial.numeric.distance, maximum_ground_distance=None
    )
    assert model.events(initial.numeric, initial.mode) == ()


def _integrate_mass(parameters, step):
    def thrust_policy(state, _atmosphere, drag, maximum):
        return min(maximum, drag + 10.0 * (state.mass - 59_000.0))

    context, current = setup(parameters, thrust_policy=thrust_policy)
    engine = CorrectedCruiseStepEngine()
    for _ in range(round(20.0 / step)):
        current = engine.preview(current, step, context).final_state
    return current.numeric.mass


def test_midpoint_runtime_has_second_order_mass_convergence(parameters):
    reference = _integrate_mass(parameters, 0.078125)
    coarse_error = abs(_integrate_mass(parameters, 1.25) - reference)
    fine_error = abs(_integrate_mass(parameters, 0.625) - reference)
    assert coarse_error / fine_error > 3.5


def test_crossover_event_uses_pressure_altitude_not_geometric_altitude(parameters):
    context, initial = setup(parameters, altitude=9_100.0)
    shifted = replace(
        context,
        atmosphere_model=AtmosphereModel(reference_sea_level_pressure_pa=95_000.0),
        speed_schedule=SpeedSchedule(
            {"cruise": SpeedTarget("MACH", 0.75)},
            crossover_altitudes_feet={"cruise": 30_000.0},
        ),
    )
    snapshot = shifted.atmosphere_model.state_at(initial.numeric.altitude)
    assert snapshot.pressure_altitude_geopotential_m > 30_000.0 * 0.3048
    model = CruiseSegmentModel(
        shifted, step_initial_distance=initial.numeric.distance, maximum_ground_distance=None
    )
    cas_mode = replace(initial.mode, speed_law=SpeedLaw.CAS)
    dual_numeric = NumericState.from_dynamics(
        geometric_altitude_m=initial.numeric.geometric_altitude_m,
        pressure_altitude_geopotential_m=snapshot.pressure_altitude_geopotential_m,
        tas_mps=initial.numeric.tas_mps, distance_m=initial.numeric.distance_m,
        mass_kg=initial.numeric.mass_kg,
    )
    dual = CoordinatedState(dual_numeric, cas_mode)
    event = model.events(dual.numeric, cas_mode)[0]

    assert event.event_id == "speed-law-crossover"
    assert event.value(dual) > 0.0


def test_production_phase_path_calls_arpm_authoritative_target(parameters):
    atmosphere_model = AtmosphereModel()
    altitude = 300.0
    atmosphere = atmosphere_model.state_at(altitude)
    schedule = SpeedSchedule(
        {"climb": SpeedTarget("MACH", 0.75), "climb-CAS": SpeedTarget("CAS", 250.0)},
        constraints=(
            SpeedConstraint(
                SpeedTarget("CAS", 180.0, "ARPM", band="climb-below-1500"),
                0.0,
                1500.0,
                ("climb",),
                50,
            ),
        ),
    )
    context = CorrectedPhaseContext(
        parameters, atmosphere_model, schedule, 45.0, 90.0, Wind(), 0.0,
        0.0, 0.0, 10_000.0, 900.0, 100_000.0, parameters.mass.minimum_kg,
    )
    state = NumericState(altitude, cas_to_tas(180.0 * KNOT, atmosphere), 0.0, 60_000.0)
    climb_mode = CorrectedMode(FlightPhase.CLIMB, Config.CLEAN, SpeedLaw.CAS)

    result = evaluate_phase_derivative(state, climb_mode, context)

    assert result.target_speed_mps == pytest.approx(state.tas)


def _phase_context(parameters, *, minimum_mass=None):
    atmosphere = AtmosphereModel()
    schedule = SpeedSchedule(
        {
            "climb": SpeedTarget("MACH", 0.75),
            "climb-CAS": SpeedTarget("CAS", 180.0),
            "cruise": SpeedTarget("MACH", 0.75),
            "cruise-CAS": SpeedTarget("CAS", 250.0),
            "descent": SpeedTarget("MACH", 0.70),
            "descent-CAS": SpeedTarget("CAS", 180.0),
        },
        crossover_altitudes_feet={"climb": 30_000.0, "descent": 28_000.0},
    )
    return CorrectedPhaseContext(
        parameters, atmosphere, schedule, 45.0, 90.0, Wind(), 0.0,
        0.0, 0.0, 10_000.0, 900.0, 100_000.0,
        parameters.mass.minimum_kg if minimum_mass is None else minimum_mass,
    )


def test_minimum_mass_coarse_step_locates_terminal_without_trial_exception(parameters):
    context = _phase_context(parameters, minimum_mass=59_999.99)
    atmosphere = context.atmosphere.state_at(10_000.0)
    initial = CoordinatedState(
        NumericState(10_000.0, mach_to_tas(0.75, atmosphere), 0.0, 60_000.0),
        CorrectedMode(FlightPhase.CRUISE, Config.CLEAN, SpeedLaw.MACH),
    )

    result = advance_phase(
        initial, 100.0, context, time_tolerance=1e-10, value_tolerance=1e-7
    )

    assert result.termination == "terminal"
    assert result.event_records[-1].event_id == "fuel-envelope"
    assert result.final_state.numeric.mass >= context.minimum_mass_kg
    assert result.final_state.numeric.mass - context.minimum_mass_kg <= 1e-7


def test_accelerating_distance_bound_locates_root_and_keeps_phase_events(parameters):
    context = replace(_phase_context(parameters), cruise_altitude_m=9_999.0)
    atmosphere = context.atmosphere.state_at(9_999.0)
    initial = CoordinatedState(
        NumericState(9_999.0, mach_to_tas(0.75, atmosphere), 0.0, 60_000.0),
        CorrectedMode(FlightPhase.CLIMB, Config.CLEAN, SpeedLaw.MACH),
    )

    result = advance_phase(
        initial, 30.0, context, maximum_ground_distance_m=2_000.0,
        value_tolerance=1e-4,
    )

    assert result.termination == "terminal"
    assert result.final_state.numeric.distance <= 2_000.0
    assert 2_000.0 - result.final_state.numeric.distance <= 2e-4
    assert result.event_records[-1].event_id == "maximum-ground-distance"
    assert [record.event_id for record in result.event_records] == [
        "top-of-climb", "maximum-ground-distance"
    ]


@pytest.mark.parametrize("reference_pressure", [95_000.0, 104_000.0])
def test_liftoff_guard_uses_dual_pressure_altitude_and_shared_ground_stall(
    parameters, reference_pressure
):
    base = _phase_context(parameters)
    atmosphere_model = AtmosphereModel(reference_sea_level_pressure_pa=reference_pressure)
    context = replace(base, atmosphere=atmosphere_model)
    geometric_altitude = 600.0
    pressure_altitude = 1_900.0
    mass = 60_000.0
    atmosphere = atmosphere_model.state_for_dynamics(geometric_altitude, pressure_altitude)
    stall, load = stall_cas_envelope_mps(
        parameters, Config.TAKEOFF, mass, 0.0, flight_path_angle_degrees=0.0
    )
    target_cas = 1.2 * stall
    initial = CoordinatedState(
        NumericState.from_dynamics(
            geometric_altitude_m=geometric_altitude,
            pressure_altitude_geopotential_m=pressure_altitude,
            tas_mps=cas_to_tas(target_cas - 1.0, atmosphere),
            distance_m=0.0,
            mass_kg=mass,
        ),
        CorrectedMode(FlightPhase.DEPARTURE_GROUND_RUN, Config.TAKEOFF, SpeedLaw.CAS),
    )
    model = CorrectedPhaseModel(context)
    liftoff = next(event for event in model.events(initial.numeric, initial.mode)
                   if event.event_id == "liftoff")
    at_threshold = replace(
        initial,
        numeric=replace(initial.numeric, tas_mps=cas_to_tas(target_cas, atmosphere)),
    )

    assert load == pytest.approx(1.0)
    assert liftoff.value(initial) < 0.0
    assert liftoff.value(at_threshold) == pytest.approx(0.0, abs=1e-10)
    assert at_threshold.numeric.geometric_altitude_m != pressure_altitude


@pytest.mark.parametrize("delta_isa_k", [-20.0, 0.0, 20.0])
@pytest.mark.parametrize("bank_degrees", [0.0, 25.0])
def test_full_phase_and_cruise_share_identical_airborne_point_math(
    parameters, delta_isa_k, bank_degrees
):
    atmosphere_model = AtmosphereModel(delta_isa_k=delta_isa_k)
    geometric_altitude = 10_000.0
    pressure_altitude = 10_350.0
    atmosphere = atmosphere_model.state_for_dynamics(
        geometric_altitude, pressure_altitude
    )
    schedule = SpeedSchedule({"cruise": SpeedTarget("MACH", 0.75)})
    numeric = NumericState.from_dynamics(
        geometric_altitude_m=geometric_altitude,
        pressure_altitude_geopotential_m=pressure_altitude,
        tas_mps=mach_to_tas(0.75, atmosphere),
        distance_m=1234.0,
        mass_kg=60_000.0,
    )
    mode = CorrectedMode(FlightPhase.CRUISE, Config.CLEAN, SpeedLaw.MACH)
    cruise_context = CorrectedDynamicsContext(
        parameters, atmosphere_model, schedule, 45.0, bank=bank_degrees
    )
    phase_context = CorrectedPhaseContext(
        parameters, atmosphere_model, schedule, 45.0, 0.0, Wind(), bank_degrees,
        0.0, 0.0, geometric_altitude, 900.0, 100_000.0,
        parameters.mass.minimum_kg,
    )

    cruise = evaluate_corrected_derivative(numeric, mode, cruise_context)
    full_phase = evaluate_phase_derivative(numeric, mode, phase_context)

    assert full_phase.atmosphere == cruise.atmosphere
    assert full_phase.gravity_mps2 == cruise.gravity_mps2
    assert full_phase.cas_mps == cruise.cas_mps
    assert full_phase.mach == cruise.mach
    assert full_phase.forces == cruise.forces
    assert full_phase.fuel_flow_kgps == cruise.fuel_flow_kgps
    assert full_phase.rates == cruise.rates
    assert full_phase.derivative == cruise.derivative
    assert full_phase.energy_residual_watts == cruise.energy_residual_watts


def test_production_callers_do_not_reimplement_airborne_force_or_energy_math():
    import inspect

    import Home.BadaAircraftPerformance.BadaCorrectedCruiseStepFile as cruise_module
    import Home.BadaAircraftPerformance.BadaCorrectedPhaseStepFile as phase_module

    forbidden = (
        "corrected_drag_newtons",
        "max_climb_thrust_newtons",
        "descent_thrust_newtons",
        "jet_fuel_flow_kgps",
        "corrected_airborne_energy_rates",
        "excess_power_watts",
    )
    cruise_source = inspect.getsource(cruise_module)
    phase_source = inspect.getsource(phase_module.evaluate_phase_derivative)
    phase_airborne_source = phase_source[phase_source.index("dynamics_context ="):]
    for symbol in forbidden:
        assert symbol not in cruise_source
        assert symbol not in phase_airborne_source
