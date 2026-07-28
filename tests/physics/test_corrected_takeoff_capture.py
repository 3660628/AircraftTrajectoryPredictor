from dataclasses import replace
from types import MappingProxyType

import pytest
from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import (
    CorrectedEnvelopeError,
    CorrectedMode,
    CorrectedScheduleError,
    SpeedControlMode,
)
from Home.BadaAircraftPerformance.BadaCorrectedPhaseStepFile import (
    CorrectedPhaseContext,
    advance_phase,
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
    AerodynamicConfiguration,
    FlightPhase,
    SpeedLaw,
)
from Home.Environment.AtmosphereModel import AtmosphereModel, cas_to_tas, tas_to_cas
from Home.Environment.GroundSpeedWind import Wind
from Home.Guidance.SpeedScheduleFile import (
    KNOTS_TO_METERS_PER_SECOND,
    SpeedConstraint,
    SpeedSchedule,
    SpeedTarget,
)


@pytest.fixture
def synthetic_takeoff_capture():
    polars = {config: DragPolar(0.02, 0.04) for config in AerodynamicConfiguration}
    stalls = {config: 100.0 * KNOTS_TO_METERS_PER_SECOND
              for config in AerodynamicConfiguration}
    parameters = BadaKernelParameters(
        "SYN", "Jet", 100.0, MassParameters(40_000, 60_000, 80_000),
        Envelope(180.0, 0.86, 14_000.0), MappingProxyType(polars),
        JetThrustParameters(
            200_000, 20_000, 0.0, 0.0, 0.0, 0.08, 0.12, 2_400, 0.20, 0.30,
        ),
        FuelParameters(1e-5, 250.0, 0.2, 9_000.0, 1.1, 0.0),
        GroundMovement(2200, 1400), "SYNTH_.OPF", "a" * 64,
        MappingProxyType(stalls),
    )
    schedule = SpeedSchedule(
        {
            "climb": SpeedTarget("MACH", 0.70),
            "climb-CAS": SpeedTarget("CAS", 150.0),
        },
        crossover_altitudes_feet={"climb": 30_000.0},
    )
    context = CorrectedPhaseContext(
        parameters, AtmosphereModel(), schedule, 45.0, 90.0, Wind(), 0.0,
        -1_000.0, 0.0, 10_000.0, 900.0, 100_000.0, parameters.mass.minimum_kg,
    )
    return parameters, context


def _capture_state(context, cas_knots, *, altitude=10.0):
    atmosphere = context.atmosphere.state_at(altitude)
    return CoordinatedState(
        NumericState.from_dynamics(
            geometric_altitude_m=altitude,
            pressure_altitude_geopotential_m=atmosphere.pressure_altitude_geopotential_m,
            tas_mps=cas_to_tas(cas_knots * KNOTS_TO_METERS_PER_SECOND, atmosphere),
            distance_m=0.0,
            mass_kg=60_000.0,
        ),
        CorrectedMode(
            FlightPhase.TAKEOFF, AerodynamicConfiguration.TAKEOFF, SpeedLaw.CAS,
            SpeedControlMode.CAPTURE, 1 if cas_knots <= 150.0 else -1,
        ),
    )


@pytest.mark.parametrize("initial_cas", [140.0, 150.0, 160.0])
def test_takeoff_capture_reaches_strict_target_from_both_sides(
    synthetic_takeoff_capture, initial_cas
):
    _, context = synthetic_takeoff_capture
    initial = _capture_state(context, initial_cas)
    result = advance_phase(initial, 20.0, context, value_tolerance=1e-8)
    ids = [record.event_id for record in result.event_records]
    if initial_cas == 150.0:
        assert ids[0] == "speed-captured"
    else:
        assert "speed-captured" in ids
    captured = next(record.state_after for record in result.event_records
                    if record.event_id == "speed-captured")
    atmosphere = context.atmosphere.state_for_dynamics(
        captured.numeric.geometric_altitude_m,
        captured.numeric.pressure_altitude_geopotential_m,
    )
    assert tas_to_cas(captured.numeric.tas, atmosphere) == pytest.approx(
        150.0 * KNOTS_TO_METERS_PER_SECOND, abs=1e-8,
    )
    assert captured.mode.speed_control is SpeedControlMode.HOLD


def test_takeoff_capture_is_monotone_without_overshoot(synthetic_takeoff_capture):
    _, context = synthetic_takeoff_capture
    current = _capture_state(context, 130.0)
    samples = []
    for _ in range(20):
        result = advance_phase(current, 0.5, context)
        current = result.final_state
        atmosphere = context.atmosphere.state_for_dynamics(
            current.numeric.geometric_altitude_m,
            current.numeric.pressure_altitude_geopotential_m,
        )
        samples.append(tas_to_cas(current.numeric.tas, atmosphere))
        if current.mode.speed_control is SpeedControlMode.HOLD:
            break
    assert samples == sorted(samples)
    assert max(samples) <= 150.0 * KNOTS_TO_METERS_PER_SECOND + 1e-8


def test_capture_precedes_simultaneous_fifty_foot_transition(synthetic_takeoff_capture):
    _, context = synthetic_takeoff_capture
    context = replace(context, departure_elevation_m=0.0)
    initial = _capture_state(context, 150.0, altitude=50.0 * 0.3048)
    result = advance_phase(initial, 0.1, context, value_tolerance=1e-8)
    assert [record.event_id for record in result.event_records[:2]] == [
        "speed-captured", "initial-climb",
    ]
    assert result.final_state.mode.phase is FlightPhase.INITIAL_CLIMB
    assert result.final_state.mode.speed_control is SpeedControlMode.HOLD


def test_capture_dt_refinement_is_stable(synthetic_takeoff_capture):
    _, context = synthetic_takeoff_capture
    initial = _capture_state(context, 140.0)
    coarse = advance_phase(initial, 20.0, context)
    fine = initial
    fine_events = []
    elapsed = 0.0
    for _ in range(40):
        result = advance_phase(fine, 0.5, context)
        fine_events.extend(record.event_id for record in result.event_records)
        fine = result.final_state
        elapsed += result.effective_dt
    assert [record.event_id for record in coarse.event_records].count("speed-captured") == 1
    assert fine_events.count("speed-captured") == 1
    assert coarse.final_state.numeric.tas == pytest.approx(fine.numeric.tas, abs=0.1)
    assert coarse.final_state.numeric.mass == pytest.approx(fine.numeric.mass, abs=0.2)


def test_failed_capture_trial_is_atomic(synthetic_takeoff_capture):
    _, context = synthetic_takeoff_capture
    initial = _capture_state(context, 140.0)
    impossible = replace(context, minimum_mass_kg=initial.numeric.mass + 1.0)
    with pytest.raises(CorrectedEnvelopeError):
        advance_phase(initial, 10.0, impossible)
    assert initial.numeric.mass == 60_000.0
    assert initial.numeric.distance == 0.0
    assert initial.mode.speed_control is SpeedControlMode.CAPTURE


def test_fifty_foot_target_change_reenters_capture(synthetic_takeoff_capture):
    _, context = synthetic_takeoff_capture
    schedule = replace(
        context.schedule,
        constraints=(
            SpeedConstraint(
                SpeedTarget("CAS", 150.0), 0.0, 50.0, ("climb",), 10,
            ),
            SpeedConstraint(
                SpeedTarget("CAS", 160.0), 50.0, 1500.0, ("climb",), 10,
            ),
        ),
    )
    context = replace(context, schedule=schedule, departure_elevation_m=0.0)
    initial = _capture_state(context, 150.0, altitude=50.0 * 0.3048)
    initial = replace(
        initial,
        mode=replace(
            initial.mode, speed_target_mode="CAS", speed_target_value=150.0,
        ),
    )
    result = advance_phase(initial, 0.1, context, value_tolerance=1e-8)
    records = {record.event_id: record for record in result.event_records}
    assert records["speed-captured"].state_after.mode.speed_control is SpeedControlMode.HOLD
    transitioned = records["initial-climb"].state_after.mode
    assert transitioned.phase is FlightPhase.INITIAL_CLIMB
    assert transitioned.speed_control is SpeedControlMode.CAPTURE
    assert transitioned.speed_capture_direction == 1
    assert transitioned.speed_target_mode == "CAS"
    assert transitioned.speed_target_value == 160.0


def test_phase_target_change_within_hold_tolerance_stays_hold(synthetic_takeoff_capture):
    _, context = synthetic_takeoff_capture
    schedule = replace(
        context.schedule,
        constraints=(
            SpeedConstraint(
                SpeedTarget("CAS", 150.0), 0.0, 50.0, ("climb",), 10,
            ),
            SpeedConstraint(
                SpeedTarget("CAS", 150.5), 50.0, 1500.0, ("climb",), 10,
            ),
        ),
    )
    context = replace(context, schedule=schedule, departure_elevation_m=0.0)
    initial = _capture_state(context, 150.0, altitude=50.0 * 0.3048)
    initial = replace(
        initial,
        mode=replace(
            initial.mode, speed_target_mode="CAS", speed_target_value=150.0,
        ),
    )
    result = advance_phase(initial, 0.1, context, value_tolerance=1e-8)
    transitioned = next(
        record.state_after for record in result.event_records
        if record.event_id == "initial-climb"
    )
    assert transitioned.mode.speed_control is SpeedControlMode.HOLD
    assert transitioned.mode.speed_capture_direction == 0
    assert transitioned.mode.speed_target_value == 150.5


def test_cas_to_mach_target_transition_freezes_converted_direction(
    synthetic_takeoff_capture,
):
    _, context = synthetic_takeoff_capture
    schedule = replace(
        context.schedule,
        constraints=(
            SpeedConstraint(
                SpeedTarget("CAS", 150.0), 0.0, 50.0, ("climb",), 10,
            ),
            SpeedConstraint(
                SpeedTarget("MACH", 0.30), 50.0, 1500.0, ("climb",), 10,
            ),
        ),
    )
    context = replace(context, schedule=schedule, departure_elevation_m=0.0)
    initial = _capture_state(context, 150.0, altitude=50.0 * 0.3048)
    initial = replace(
        initial,
        mode=replace(
            initial.mode, speed_target_mode="CAS", speed_target_value=150.0,
        ),
    )
    result = advance_phase(initial, 0.1, context, value_tolerance=1e-8)
    transitioned = next(
        record.state_after for record in result.event_records
        if record.event_id == "initial-climb"
    )
    assert transitioned.mode.speed_law is SpeedLaw.MACH
    assert transitioned.mode.speed_control is SpeedControlMode.CAPTURE
    assert transitioned.mode.speed_capture_direction == 1
    assert transitioned.mode.speed_target_mode == "MACH"
    assert transitioned.mode.speed_target_value == pytest.approx(0.30)


def test_hold_remains_strict_after_phase_target_transition(synthetic_takeoff_capture):
    _, context = synthetic_takeoff_capture
    atmosphere = context.atmosphere.state_at(100.0)
    invalid_hold = CoordinatedState(
        NumericState.from_dynamics(
            geometric_altitude_m=100.0,
            pressure_altitude_geopotential_m=atmosphere.pressure_altitude_geopotential_m,
            tas_mps=cas_to_tas(140.0 * KNOTS_TO_METERS_PER_SECOND, atmosphere),
            distance_m=0.0,
            mass_kg=60_000.0,
        ),
        CorrectedMode(
            FlightPhase.INITIAL_CLIMB,
            AerodynamicConfiguration.INITIAL_CLIMB,
            SpeedLaw.CAS,
            SpeedControlMode.HOLD,
            0,
            "CAS",
            150.0,
        ),
    )
    with pytest.raises(CorrectedScheduleError):
        advance_phase(invalid_hold, 1.0, context)
