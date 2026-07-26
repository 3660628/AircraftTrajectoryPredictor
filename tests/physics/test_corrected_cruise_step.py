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
from Home.Environment.AtmosphereModel import AtmosphereModel, mach_to_tas
from Home.Environment.GroundSpeedWind import Wind
from Home.Guidance.SpeedScheduleFile import SpeedSchedule, SpeedTarget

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
