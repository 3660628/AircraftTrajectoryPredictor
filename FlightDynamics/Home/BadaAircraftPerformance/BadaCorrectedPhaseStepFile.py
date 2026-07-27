"""Experimental full-phase corrected BADA 3 jet step model.

Airborne motion uses the BADA total-energy balance with OPF thrust, drag and
fuel equations. Ground motion is an independent runway-axis point-mass model.
All transitions are event reducers; no legacy AircraftConfiguration.fly code is
called. The model is regression-tested, not validated against observed flights.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Sequence

from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import (
    CorrectedCapabilityError,
    CorrectedDynamicsContext,
    CorrectedEnvelopeError,
    CorrectedMode,
    CorrectedScheduleError,
    EnergyRates,
    evaluate_corrected_airborne_point,
    stall_cas_envelope_mps,
    trim_cruise_thrust,
    validate_stall_cas_envelope,
)
from Home.BadaAircraftPerformance.BadaEventsFile import PhysicsEvent
from Home.BadaAircraftPerformance.BadaForcesFile import (
    FuelFlowMode,
    descent_thrust_newtons,
    jet_fuel_flow_kgps,
    max_climb_thrust_newtons,
)
from Home.BadaAircraftPerformance.BadaIntegratorFile import NumericState, StateDerivative
from Home.BadaAircraftPerformance.BadaKernelParametersFile import BadaKernelParameters
from Home.BadaAircraftPerformance.BadaStepCoordinatorFile import (
    BadaStepCoordinator,
    CoordinatedState,
    CoordinatedStepResult,
)
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
    AerodynamicConfiguration,
    FlightPhase,
    ForceSnapshot,
    SpeedLaw,
)
from Home.Environment.AtmosphereModel import (
    AtmosphereModel,
    tas_to_cas,
    tas_to_mach,
)
from Home.Environment.GroundSpeedWind import Wind
from Home.Guidance.SpeedScheduleFile import (
    KNOTS_TO_METERS_PER_SECOND,
    SpeedSchedule,
    SpeedScheduleUnavailableError,
)

G0 = 9.80665
FT = 0.3048


@dataclass(frozen=True, slots=True)
class CorrectedPhaseContext:
    parameters: BadaKernelParameters
    atmosphere: AtmosphereModel
    schedule: SpeedSchedule
    latitude_degrees: float
    track_degrees: float
    wind: Wind
    bank_degrees: float
    departure_elevation_m: float
    touchdown_elevation_m: float
    cruise_altitude_m: float
    approach_altitude_m: float
    destination_distance_m: float
    minimum_mass_kg: float
    descent_angle_degrees: float = 3.0
    rolling_friction: float = 0.02
    braking_deceleration_mps2: float = 1.5
    taxi_stop_mps: float = 5.0 * KNOTS_TO_METERS_PER_SECOND
    maximum_ground_distance_m: float | None = None
    step_initial_distance_m: float = 0.0


@dataclass(frozen=True, slots=True)
class PhaseEvaluation:
    derivative: StateDerivative
    forces: ForceSnapshot
    fuel_flow_kgps: float
    cas_mps: float
    mach: float
    target_speed_mps: float
    energy_residual_watts: float
    atmosphere: object | None = None
    gravity_mps2: float | None = None
    rates: EnergyRates | None = None


def _schedule_phase(phase: FlightPhase) -> str:
    if phase in {FlightPhase.DEPARTURE_GROUND_RUN, FlightPhase.TAKEOFF,
                 FlightPhase.INITIAL_CLIMB, FlightPhase.CLIMB}:
        return "climb"
    if phase is FlightPhase.CRUISE:
        return "cruise"
    return "descent"


def _target_speed(
    state: NumericState,
    mode: CorrectedMode,
    context: CorrectedPhaseContext,
    atmosphere,
    *,
    allow_speed_law_transition_trial: bool = False,
) -> tuple[float, SpeedLaw]:
    phase = _schedule_phase(mode.phase)
    try:
        target = context.schedule.target_before_step(
            phase, atmosphere.pressure_altitude_geopotential_m
        )
    except SpeedScheduleUnavailableError:
        raise
    if target is None:
        raise CorrectedCapabilityError(f"complete {phase} APF target is unavailable")
    expected_law = SpeedLaw.MACH if target.mode == "MACH" else SpeedLaw.CAS
    if mode.speed_law is not expected_law:
        if allow_speed_law_transition_trial:
            trial_target = context.schedule.phase_targets.get(
                phase if mode.speed_law is SpeedLaw.MACH else phase + "-CAS"
            )
            if trial_target is not None and trial_target.mode == mode.speed_law.value:
                target = trial_target
                expected_law = mode.speed_law
            else:
                raise CorrectedScheduleError(
                    f"active {phase} target requires {expected_law.value} speed law",
                    reason_code="BADA_SPEED_LAW_TARGET_MISMATCH",
                )
        else:
            raise CorrectedScheduleError(
                f"active {phase} target requires {expected_law.value} speed law",
                reason_code="BADA_SPEED_LAW_TARGET_MISMATCH",
            )
    if target.mode == "MACH":
        error = abs(tas_to_mach(state.tas, atmosphere) - target.value)
        tolerance = 0.002
        target_tas = target.value * atmosphere.speed_of_sound_mps
    else:
        from Home.Environment.AtmosphereModel import cas_to_tas
        target_cas = target.value * KNOTS_TO_METERS_PER_SECOND
        error = abs(tas_to_cas(state.tas, atmosphere) - target_cas)
        tolerance = 0.5
        target_tas = cas_to_tas(target_cas, atmosphere)
    if error > tolerance:
        raise CorrectedScheduleError(
            f"active {target.mode} hold error {error:.6g} exceeds tolerance {tolerance:.6g}"
        )
    return target_tas, expected_law


def _phase_target_policy(state, mode, dynamics_context, atmosphere, cas, mach):
    del cas, mach
    phase_context = dynamics_context.airborne_policy_context
    _target_speed(
        state, mode, phase_context, atmosphere,
        allow_speed_law_transition_trial=dynamics_context.allow_speed_law_transition_trial,
    )
    target = phase_context.schedule.target_before_step(
        _schedule_phase(mode.phase), atmosphere.pressure_altitude_geopotential_m
    )
    if target is None:
        raise CorrectedCapabilityError("active phase target is unavailable")
    return target


def _phase_thrust_policy(state, mode, dynamics_context, atmosphere, drag):
    context = dynamics_context.airborne_policy_context
    parameters = context.parameters
    phase = mode.phase
    pressure_altitude = atmosphere.pressure_altitude_geopotential_m
    if phase in {FlightPhase.TAKEOFF, FlightPhase.INITIAL_CLIMB, FlightPhase.CLIMB}:
        return max_climb_thrust_newtons(
            parameters, pressure_altitude, context.atmosphere.delta_isa_k
        ), FuelFlowMode.NOMINAL
    if phase is FlightPhase.CRUISE:
        maximum = 0.95 * max_climb_thrust_newtons(
            parameters, pressure_altitude, context.atmosphere.delta_isa_k
        )
        if drag > maximum:
            raise CorrectedEnvelopeError("trim drag exceeds maximum available cruise thrust")
        return drag, FuelFlowMode.CRUISE
    return descent_thrust_newtons(
        parameters, pressure_altitude, mode.configuration,
        delta_isa_k=context.atmosphere.delta_isa_k,
    ), FuelFlowMode.DESCENT


def _airborne_dynamics_context(
    context: CorrectedPhaseContext, *, allow_speed_law_transition_trial: bool
) -> CorrectedDynamicsContext:
    dynamics = CorrectedDynamicsContext(
        context.parameters, context.atmosphere, context.schedule,
        context.latitude_degrees, bank=context.bank_degrees,
        track_degrees=context.track_degrees,
        wind_input=lambda _state: context.wind,
        cruise_thrust_policy=trim_cruise_thrust,
        airborne_policy_context=context,
        allow_speed_law_transition_trial=allow_speed_law_transition_trial,
    )
    return dynamics


def evaluate_phase_derivative(
    state: NumericState,
    mode: CorrectedMode,
    context: CorrectedPhaseContext,
    *,
    allow_speed_law_transition_trial: bool = False,
) -> PhaseEvaluation:
    if context.parameters.engine_type.casefold() != "jet":
        raise CorrectedCapabilityError("experimental full-phase kernel supports jet OPF only")
    atmosphere = context.atmosphere.state_for_dynamics(
        state.geometric_altitude_m, state.pressure_altitude_geopotential_m
    )
    if atmosphere.pressure_profile_mode.value != "bada_isa_deviation":
        raise CorrectedCapabilityError(
            "corrected BADA dynamics requires BADA_ISA_DEVIATION"
        )
    evaluated_tas = max(state.tas, 0.0) if mode.phase is FlightPhase.ARRIVAL_GROUND_RUN else state.tas
    cas = tas_to_cas(evaluated_tas, atmosphere)
    mach = tas_to_mach(evaluated_tas, atmosphere)
    parameters = context.parameters
    if (mode.phase not in {
        FlightPhase.DEPARTURE_GROUND_RUN, FlightPhase.ARRIVAL_GROUND_RUN
    } and (cas > parameters.envelope.vmo_mps or mach > parameters.envelope.mmo)):
        raise CorrectedEnvelopeError("VMO/MMO envelope exceeded")
    if atmosphere.pressure_altitude_geopotential_m > parameters.envelope.maximum_pressure_altitude_m:
        raise CorrectedEnvelopeError("maximum pressure altitude exceeded")
    ground_phase = mode.phase in {
        FlightPhase.DEPARTURE_GROUND_RUN, FlightPhase.ARRIVAL_GROUND_RUN
    }
    target_tas = state.tas if ground_phase else _target_speed(
        state,
        mode,
        context,
        atmosphere,
        allow_speed_law_transition_trial=allow_speed_law_transition_trial,
    )[0]
    if mode.phase not in {
        FlightPhase.DEPARTURE_GROUND_RUN, FlightPhase.ARRIVAL_GROUND_RUN
    }:
        validate_stall_cas_envelope(
            cas, parameters, mode.configuration, state.mass, context.bank_degrees,
            flight_path_angle_degrees=0.0,
        )
    phase = mode.phase

    if phase in {FlightPhase.DEPARTURE_GROUND_RUN, FlightPhase.ARRIVAL_GROUND_RUN}:
        q = 0.5 * atmosphere.density_kg_m3 * state.tas**2
        polar = parameters.polar_for(
            AerodynamicConfiguration.TAKEOFF if phase is FlightPhase.DEPARTURE_GROUND_RUN
            else AerodynamicConfiguration.LANDING)
        gear = polar.gear_delta_cd0 or 0.0
        drag = q * parameters.wing_area_m2 * (polar.cd0 + gear)
        # Configuration heights below are repository operational policy, not BADA 3.8.1 GPF evidence.
        if phase is FlightPhase.DEPARTURE_GROUND_RUN:
            thrust = max_climb_thrust_newtons(
                parameters, atmosphere.pressure_altitude_geopotential_m,
                context.atmosphere.delta_isa_k)
            rolling = context.rolling_friction * state.mass * G0
            acceleration = max(0.0, (thrust - drag - rolling) / state.mass)
            fuel_mode = FuelFlowMode.NOMINAL
        else:
            thrust = descent_thrust_newtons(
                parameters, atmosphere.pressure_altitude_geopotential_m,
                AerodynamicConfiguration.LANDING,
                delta_isa_k=context.atmosphere.delta_isa_k)
            acceleration = -context.braking_deceleration_mps2
            fuel_mode = FuelFlowMode.DESCENT
        fuel = jet_fuel_flow_kgps(
            parameters, fuel_mode,
            true_airspeed_mps=state.tas, thrust_newtons=thrust,
            pressure_altitude_m=atmosphere.pressure_altitude_geopotential_m)
        power = (thrust - drag) * state.tas
        return PhaseEvaluation(
            StateDerivative(0.0, acceleration, max(state.tas, 0.1), -fuel),
            ForceSnapshot(thrust, drag, power), fuel, cas, mach, target_tas, 0.0)

    dynamics_context = _airborne_dynamics_context(
        context,
        allow_speed_law_transition_trial=allow_speed_law_transition_trial,
    )
    airborne = evaluate_corrected_airborne_point(
        state, mode, dynamics_context,
        target_policy=_phase_target_policy,
        thrust_policy=_phase_thrust_policy,
    )
    target_tas = _target_speed(
        state, mode, context, airborne.atmosphere,
        allow_speed_law_transition_trial=allow_speed_law_transition_trial,
    )[0]
    return PhaseEvaluation(
        airborne.derivative, airborne.forces, airborne.fuel_flow_kgps,
        airborne.cas_mps, airborne.mach, target_tas,
        airborne.energy_residual_watts, airborne.atmosphere,
        airborne.gravity_mps2, airborne.rates,
    )

class CorrectedPhaseModel:
    def __init__(self, context: CorrectedPhaseContext):
        self.context = context

    def derivative(self, state: NumericState, mode: CorrectedMode) -> StateDerivative:
        return evaluate_phase_derivative(
            state,
            mode,
            self.context,
            allow_speed_law_transition_trial=True,
        ).derivative

    def state_validator(self, stage: str, state: CoordinatedState[CorrectedMode]) -> None:
        if state.numeric.tas <= 0.0 and stage in {"input", "event"}:
            raise CorrectedEnvelopeError("TAS must remain positive")
        # Midpoint/output are locator trials and may cross terminal guards.
        # Input and post-event states remain strictly protected.
        if stage in {"input", "event"}:
            if state.numeric.mass < self.context.minimum_mass_kg:
                raise CorrectedEnvelopeError(
                    "minimum aircraft mass exceeded", reason_code="MINIMUM_MASS"
                )
            try:
                evaluate_phase_derivative(state.numeric, state.mode, self.context)
            except CorrectedScheduleError as exc:
                if stage != "event":
                    raise
                raise CorrectedScheduleError(
                    str(exc), reason_code="BADA_EVENT_TARGET_DISCREPANCY"
                ) from exc

    @staticmethod
    def _mode(snapshot, phase, configuration=None, speed_law=None):
        return CoordinatedState(snapshot.numeric, CorrectedMode(
            phase, configuration or snapshot.mode.configuration,
            speed_law or snapshot.mode.speed_law))

    def _speed_law_mode(self, snapshot, phase, speed_law, pressure_altitude_m):
        numeric = replace(
            snapshot.numeric,
            pressure_altitude_geopotential_m=pressure_altitude_m,
        )
        return self._mode(
            CoordinatedState(numeric, snapshot.mode), phase, speed_law=speed_law
        )

    def _scheduled_mode(self, snapshot, phase, configuration):
        atmosphere = self.context.atmosphere.state_for_dynamics(
            snapshot.numeric.geometric_altitude_m,
            snapshot.numeric.pressure_altitude_geopotential_m,
        )
        target = self.context.schedule.target_before_step(
            _schedule_phase(phase), atmosphere.pressure_altitude_geopotential_m
        )
        if target is None:
            raise CorrectedCapabilityError("phase transition has no active speed target")
        law = SpeedLaw.MACH if target.mode == "MACH" else SpeedLaw.CAS
        return self._mode(snapshot, phase, configuration, law)

    def events(self, state: NumericState, mode: CorrectedMode) -> Sequence[PhysicsEvent]:
        c = self.context
        p = c.parameters
        phase = mode.phase
        events = [
            PhysicsEvent("fuel-envelope", lambda s: s.numeric.mass - c.minimum_mass_kg,
                         direction=-1, terminal=True, priority=-100, event_id="fuel-envelope"),
        ]
        if c.maximum_ground_distance_m is not None:
            boundary = c.step_initial_distance_m + c.maximum_ground_distance_m
            events.append(PhysicsEvent(
                "maximumGroundDistance", lambda s, bound=boundary: s.numeric.distance - bound,
                direction=1, terminal=True, priority=-90,
                event_id="maximum-ground-distance",
            ))
        # Configuration heights below are repository operational policy, not BADA 3.8.1 GPF evidence.
        if phase is FlightPhase.DEPARTURE_GROUND_RUN:
            stall, _ = stall_cas_envelope_mps(
                p, AerodynamicConfiguration.TAKEOFF, state.mass, 0.0,
                flight_path_angle_degrees=0.0,
            )
            events.append(PhysicsEvent(
                "liftoff", lambda s, v=1.2 * stall: tas_to_cas(
                    s.numeric.tas, c.atmosphere.state_for_dynamics(
                        s.numeric.geometric_altitude_m,
                        s.numeric.pressure_altitude_geopotential_m,
                    )) - v,
                direction=1, event_id="liftoff",
                apply=lambda s: self._mode(s, FlightPhase.TAKEOFF,
                                            AerodynamicConfiguration.TAKEOFF, SpeedLaw.CAS)))
        elif phase is FlightPhase.TAKEOFF:
            events.append(PhysicsEvent(
                "initial-climb", lambda s: s.numeric.altitude - c.departure_elevation_m - 50 * FT,
                direction=1, event_id="initial-climb",
                apply=lambda s: self._mode(s, FlightPhase.INITIAL_CLIMB,
                                            AerodynamicConfiguration.INITIAL_CLIMB, SpeedLaw.CAS)))
        elif phase is FlightPhase.INITIAL_CLIMB:
            events.append(PhysicsEvent(
                "clean-climb", lambda s: s.numeric.altitude - c.departure_elevation_m - 2000 * FT,
                direction=1, event_id="clean-climb",
                apply=lambda s: self._mode(s, FlightPhase.CLIMB,
                                            AerodynamicConfiguration.CLEAN, SpeedLaw.CAS)))
        elif phase is FlightPhase.CLIMB:
            crossover = c.schedule.crossover_altitudes_feet.get("climb")
            if mode.speed_law is SpeedLaw.CAS and crossover is not None:
                events.append(PhysicsEvent(
                    "cas-mach-crossover", lambda s, h=crossover * FT: (
                        s.numeric.pressure_altitude_geopotential_m - h
                    ),
                    direction=1, event_id="cas-mach-crossover",
                    apply=lambda s, h=crossover * FT: self._speed_law_mode(
                        s, phase, SpeedLaw.MACH, h
                    )))
            events.append(PhysicsEvent(
                "top-of-climb", lambda s: s.numeric.altitude - c.cruise_altitude_m,
                direction=1, event_id="top-of-climb",
                apply=lambda s: self._scheduled_mode(
                    s, FlightPhase.CRUISE, AerodynamicConfiguration.CLEAN)))
        elif phase is FlightPhase.CRUISE:
            descent_distance = max(15_000.0,
                (state.altitude - c.approach_altitude_m) /
                math.tan(math.radians(c.descent_angle_degrees)))
            events.append(PhysicsEvent(
                "top-of-descent",
                lambda s, d=descent_distance: c.destination_distance_m - s.numeric.distance - d,
                direction=-1, event_id="top-of-descent",
                apply=lambda s: self._scheduled_mode(
                    s, FlightPhase.DESCENT, AerodynamicConfiguration.CLEAN)))
        elif phase is FlightPhase.DESCENT:
            crossover = c.schedule.crossover_altitudes_feet.get("descent")
            if mode.speed_law is SpeedLaw.MACH and crossover is not None:
                events.append(PhysicsEvent(
                    "mach-cas-crossover", lambda s, h=crossover * FT: (
                        s.numeric.pressure_altitude_geopotential_m - h
                    ),
                    direction=-1, event_id="mach-cas-crossover",
                    apply=lambda s, h=crossover * FT: self._speed_law_mode(
                        s, phase, SpeedLaw.CAS, math.nextafter(h, -math.inf)
                    )))
            events.append(PhysicsEvent(
                "approach-configuration", lambda s: s.numeric.altitude - c.approach_altitude_m,
                direction=-1, event_id="approach-configuration",
                apply=lambda s: self._mode(s, FlightPhase.APPROACH,
                                            AerodynamicConfiguration.APPROACH, SpeedLaw.CAS)))
        elif phase is FlightPhase.APPROACH:
            events.append(PhysicsEvent(
                "landing-configuration", lambda s: s.numeric.altitude - (
                    c.touchdown_elevation_m + 3000 * FT), direction=-1,
                event_id="landing-configuration",
                apply=lambda s: self._mode(s, FlightPhase.LANDING,
                                            AerodynamicConfiguration.LANDING, SpeedLaw.CAS)))
        elif phase is FlightPhase.LANDING:
            events.append(PhysicsEvent(
                "touchdown", lambda s: s.numeric.altitude - c.touchdown_elevation_m,
                direction=-1, event_id="touchdown",
                apply=lambda s: CoordinatedState(
                    replace(s.numeric, geometric_altitude_m=c.touchdown_elevation_m),
                    CorrectedMode(FlightPhase.ARRIVAL_GROUND_RUN,
                                  AerodynamicConfiguration.LANDING, SpeedLaw.CAS))))
        elif phase is FlightPhase.ARRIVAL_GROUND_RUN:
            events.append(PhysicsEvent(
                "taxi-stop", lambda s: s.numeric.tas - c.taxi_stop_mps,
                direction=-1, terminal=True, event_id="taxi-stop"))
        return tuple(events)


def advance_phase(initial: CoordinatedState[CorrectedMode], dt: float,
                  context: CorrectedPhaseContext, *, time_tolerance=1e-6,
                  value_tolerance=1e-6, max_iterations=40,
                  maximum_ground_distance_m: float | None = None,
                  scan_subintervals: int = 32) -> CoordinatedStepResult[CorrectedMode]:
    if maximum_ground_distance_m is not None:
        if not math.isfinite(maximum_ground_distance_m) or maximum_ground_distance_m < 0.0:
            raise ValueError("maximum_ground_distance_m must be finite and non-negative")
        context = replace(
            context,
            maximum_ground_distance_m=maximum_ground_distance_m,
            step_initial_distance_m=initial.numeric.distance,
        )
    model = CorrectedPhaseModel(context)
    return BadaStepCoordinator(
        model, time_tolerance=time_tolerance, value_tolerance=value_tolerance,
        max_event_iterations=max_iterations, scan_subintervals=scan_subintervals,
        state_validator=model.state_validator).advance(initial, dt)


__all__ = ["CorrectedPhaseContext", "CorrectedPhaseModel", "PhaseEvaluation",
           "advance_phase", "evaluate_phase_derivative"]
