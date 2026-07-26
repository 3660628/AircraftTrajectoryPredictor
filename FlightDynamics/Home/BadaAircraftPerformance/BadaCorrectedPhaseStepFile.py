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
    CorrectedEnvelopeError,
    CorrectedMode,
)
from Home.BadaAircraftPerformance.BadaEventsFile import PhysicsEvent
from Home.BadaAircraftPerformance.BadaForcesFile import (
    FuelFlowMode,
    corrected_drag_newtons,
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
from Home.Environment.AtmosphereModel import AtmosphereModel, tas_to_cas, tas_to_mach
from Home.Environment.GroundSpeedWind import GroundSpeed, Wind
from Home.Guidance.SpeedScheduleFile import KNOTS_TO_METERS_PER_SECOND, SpeedSchedule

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
    speed_time_constant_s: float = 20.0
    max_acceleration_mps2: float = 1.5
    descent_angle_degrees: float = 3.0
    rolling_friction: float = 0.02
    braking_deceleration_mps2: float = 1.5
    taxi_stop_mps: float = 5.0 * KNOTS_TO_METERS_PER_SECOND


@dataclass(frozen=True, slots=True)
class PhaseEvaluation:
    derivative: StateDerivative
    forces: ForceSnapshot
    fuel_flow_kgps: float
    cas_mps: float
    mach: float
    target_speed_mps: float
    energy_residual_watts: float


def _schedule_phase(phase: FlightPhase) -> str:
    if phase in {FlightPhase.DEPARTURE_GROUND_RUN, FlightPhase.TAKEOFF,
                 FlightPhase.INITIAL_CLIMB, FlightPhase.CLIMB}:
        return "climb"
    if phase is FlightPhase.CRUISE:
        return "cruise"
    return "descent"


def _target_speed(state: NumericState, mode: CorrectedMode,
                  context: CorrectedPhaseContext, atmosphere) -> tuple[float, SpeedLaw]:
    phase = _schedule_phase(mode.phase)
    altitude_ft = state.altitude / FT
    crossover = context.schedule.crossover_altitudes_feet.get(
        phase, context.schedule.crossover_altitude_feet)
    if crossover is not None and altitude_ft >= crossover:
        target = context.schedule.phase_targets.get(phase)
    else:
        target = context.schedule.phase_targets.get(phase + "-CAS")
        if target is None:
            target = context.schedule.phase_targets.get(phase)
    if target is None or target.value is None or target.mode == "UNAVAILABLE":
        raise CorrectedCapabilityError(f"complete {phase} APF target is unavailable")
    if target.mode == "MACH":
        return target.value * atmosphere.speed_of_sound_mps, SpeedLaw.MACH
    cas_knots = min(target.value, 250.0) if altitude_ft < 10_000.0 else target.value
    # Solve CAS->TAS through the project atmosphere adapter's pressure ratios.
    from Home.Environment.AtmosphereModel import cas_to_tas
    return cas_to_tas(cas_knots * KNOTS_TO_METERS_PER_SECOND, atmosphere), SpeedLaw.CAS


def evaluate_phase_derivative(state: NumericState, mode: CorrectedMode,
                              context: CorrectedPhaseContext) -> PhaseEvaluation:
    if context.parameters.engine_type.casefold() != "jet":
        raise CorrectedCapabilityError("experimental full-phase kernel supports jet OPF only")
    if state.mass <= context.minimum_mass_kg:
        raise CorrectedEnvelopeError("minimum aircraft mass reached")
    atmosphere = context.atmosphere.state_at(state.altitude)
    cas = tas_to_cas(state.tas, atmosphere)
    mach = tas_to_mach(state.tas, atmosphere)
    parameters = context.parameters
    if cas > parameters.envelope.vmo_mps or mach > parameters.envelope.mmo:
        raise CorrectedEnvelopeError("VMO/MMO envelope exceeded")
    if atmosphere.pressure_altitude_geopotential_m > parameters.envelope.maximum_pressure_altitude_m:
        raise CorrectedEnvelopeError("maximum pressure altitude exceeded")
    target_tas, _ = _target_speed(state, mode, context, atmosphere)
    wind_solution = GroundSpeed(context.wind).solveForTrack(state.tas, context.track_degrees)
    ground_speed = max(0.0, wind_solution.groundSpeedMetersPerSecond)
    phase = mode.phase

    if phase in {FlightPhase.DEPARTURE_GROUND_RUN, FlightPhase.ARRIVAL_GROUND_RUN}:
        q = 0.5 * atmosphere.density_kg_m3 * state.tas**2
        polar = parameters.polar_for(
            AerodynamicConfiguration.TAKEOFF if phase is FlightPhase.DEPARTURE_GROUND_RUN
            else AerodynamicConfiguration.LANDING)
        gear = polar.gear_delta_cd0 or 0.0
        drag = q * parameters.wing_area_m2 * (polar.cd0 + gear)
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

    gear_down = mode.configuration is AerodynamicConfiguration.LANDING
    drag = corrected_drag_newtons(
        parameters, mode.configuration, state.mass, state.tas,
        atmosphere.density_kg_m3, bank_angle_degrees=context.bank_degrees,
        gravity_mps2=G0, gear_down=gear_down)
    if phase in {FlightPhase.TAKEOFF, FlightPhase.INITIAL_CLIMB, FlightPhase.CLIMB}:
        thrust = max_climb_thrust_newtons(
            parameters, atmosphere.pressure_altitude_geopotential_m,
            context.atmosphere.delta_isa_k)
        fuel_mode = FuelFlowMode.NOMINAL
    elif phase is FlightPhase.CRUISE:
        maximum = 0.95 * max_climb_thrust_newtons(
            parameters, atmosphere.pressure_altitude_geopotential_m,
            context.atmosphere.delta_isa_k)
        thrust = min(maximum, drag + state.mass * G0 * max(
            -0.02, min(0.02, (context.cruise_altitude_m - state.altitude) / 50_000.0)))
        fuel_mode = FuelFlowMode.CRUISE
    else:
        thrust = descent_thrust_newtons(
            parameters, atmosphere.pressure_altitude_geopotential_m,
            mode.configuration, delta_isa_k=context.atmosphere.delta_isa_k)
        fuel_mode = FuelFlowMode.DESCENT
    desired_acceleration = max(
        -context.max_acceleration_mps2,
        min(context.max_acceleration_mps2,
            (target_tas - state.tas) / context.speed_time_constant_s))
    specific_excess_power = (thrust - drag) * state.tas / state.mass
    if phase in {FlightPhase.APPROACH, FlightPhase.LANDING}:
        altitude_rate = -ground_speed * math.tan(math.radians(context.descent_angle_degrees))
        acceleration = (specific_excess_power - G0 * altitude_rate) / state.tas
        acceleration = max(-context.max_acceleration_mps2, min(context.max_acceleration_mps2, acceleration))
    else:
        acceleration = desired_acceleration
        altitude_rate = (specific_excess_power - state.tas * acceleration) / G0
        if phase is FlightPhase.CRUISE:
            altitude_rate = max(-5.0, min(5.0,
                (context.cruise_altitude_m - state.altitude) / 20.0))
            acceleration = (specific_excess_power - G0 * altitude_rate) / state.tas
        elif phase is FlightPhase.DESCENT:
            altitude_rate = min(-0.1, altitude_rate)
    fuel = jet_fuel_flow_kgps(
        parameters, fuel_mode, true_airspeed_mps=state.tas,
        thrust_newtons=thrust,
        pressure_altitude_m=atmosphere.pressure_altitude_geopotential_m)
    power = (thrust - drag) * state.tas
    residual = power - state.mass * (state.tas * acceleration + G0 * altitude_rate)
    return PhaseEvaluation(
        StateDerivative(altitude_rate, acceleration, ground_speed, -fuel),
        ForceSnapshot(thrust, drag, power), fuel, cas, mach, target_tas, residual)


class CorrectedPhaseModel:
    def __init__(self, context: CorrectedPhaseContext):
        self.context = context

    def derivative(self, state: NumericState, mode: CorrectedMode) -> StateDerivative:
        return evaluate_phase_derivative(state, mode, self.context).derivative

    def state_validator(self, _stage: str, state: CoordinatedState[CorrectedMode]) -> None:
        if state.numeric.tas <= 0.0:
            raise CorrectedEnvelopeError("TAS must remain positive")
        evaluate_phase_derivative(state.numeric, state.mode, self.context)

    @staticmethod
    def _mode(snapshot, phase, configuration=None, speed_law=None):
        return CoordinatedState(snapshot.numeric, CorrectedMode(
            phase, configuration or snapshot.mode.configuration,
            speed_law or snapshot.mode.speed_law))

    def events(self, state: NumericState, mode: CorrectedMode) -> Sequence[PhysicsEvent]:
        c = self.context
        p = c.parameters
        phase = mode.phase
        events = [
            PhysicsEvent("fuel-envelope", lambda s: s.numeric.mass - c.minimum_mass_kg,
                         direction=0, terminal=True, priority=-100, event_id="fuel-envelope"),
        ]
        if phase is FlightPhase.DEPARTURE_GROUND_RUN:
            stall = p.stall_cas_mps[AerodynamicConfiguration.TAKEOFF] * math.sqrt(
                state.mass / p.mass.reference_kg)
            events.append(PhysicsEvent(
                "liftoff", lambda s, v=1.2 * stall: tas_to_cas(
                    s.numeric.tas, c.atmosphere.state_at(s.numeric.altitude)) - v,
                direction=0, event_id="liftoff",
                apply=lambda s: self._mode(s, FlightPhase.TAKEOFF,
                                            AerodynamicConfiguration.TAKEOFF, SpeedLaw.CAS)))
        elif phase is FlightPhase.TAKEOFF:
            events.append(PhysicsEvent(
                "initial-climb", lambda s: s.numeric.altitude - c.departure_elevation_m - 50 * FT,
                direction=0, event_id="initial-climb",
                apply=lambda s: self._mode(s, FlightPhase.INITIAL_CLIMB,
                                            AerodynamicConfiguration.INITIAL_CLIMB, SpeedLaw.CAS)))
        elif phase is FlightPhase.INITIAL_CLIMB:
            events.append(PhysicsEvent(
                "clean-climb", lambda s: s.numeric.altitude - c.departure_elevation_m - 2000 * FT,
                direction=0, event_id="clean-climb",
                apply=lambda s: self._mode(s, FlightPhase.CLIMB,
                                            AerodynamicConfiguration.CLEAN, SpeedLaw.CAS)))
        elif phase is FlightPhase.CLIMB:
            crossover = c.schedule.crossover_altitudes_feet.get("climb")
            if mode.speed_law is SpeedLaw.CAS and crossover is not None:
                events.append(PhysicsEvent(
                    "cas-mach-crossover", lambda s, h=crossover * FT: s.numeric.altitude - h,
                    direction=0, event_id="cas-mach-crossover",
                    apply=lambda s: self._mode(s, phase, speed_law=SpeedLaw.MACH)))
            events.append(PhysicsEvent(
                "top-of-climb", lambda s: s.numeric.altitude - c.cruise_altitude_m,
                direction=0, event_id="top-of-climb",
                apply=lambda s: self._mode(s, FlightPhase.CRUISE,
                                            AerodynamicConfiguration.CLEAN, SpeedLaw.MACH)))
        elif phase is FlightPhase.CRUISE:
            descent_distance = max(15_000.0,
                (state.altitude - c.approach_altitude_m) /
                math.tan(math.radians(c.descent_angle_degrees)))
            events.append(PhysicsEvent(
                "top-of-descent",
                lambda s, d=descent_distance: c.destination_distance_m - s.numeric.distance - d,
                direction=0, event_id="top-of-descent",
                apply=lambda s: self._mode(s, FlightPhase.DESCENT,
                                            AerodynamicConfiguration.CLEAN, SpeedLaw.MACH)))
        elif phase is FlightPhase.DESCENT:
            crossover = c.schedule.crossover_altitudes_feet.get("descent")
            if mode.speed_law is SpeedLaw.MACH and crossover is not None:
                events.append(PhysicsEvent(
                    "mach-cas-crossover", lambda s, h=crossover * FT: s.numeric.altitude - h,
                    direction=0, event_id="mach-cas-crossover",
                    apply=lambda s: self._mode(s, phase, speed_law=SpeedLaw.CAS)))
            events.append(PhysicsEvent(
                "approach-configuration", lambda s: s.numeric.altitude - c.approach_altitude_m,
                direction=0, event_id="approach-configuration",
                apply=lambda s: self._mode(s, FlightPhase.APPROACH,
                                            AerodynamicConfiguration.APPROACH, SpeedLaw.CAS)))
        elif phase is FlightPhase.APPROACH:
            events.append(PhysicsEvent(
                "landing-configuration", lambda s: s.numeric.altitude - (
                    c.touchdown_elevation_m + 3000 * FT), direction=0,
                event_id="landing-configuration",
                apply=lambda s: self._mode(s, FlightPhase.LANDING,
                                            AerodynamicConfiguration.LANDING, SpeedLaw.CAS)))
        elif phase is FlightPhase.LANDING:
            events.append(PhysicsEvent(
                "touchdown", lambda s: s.numeric.altitude - c.touchdown_elevation_m,
                direction=0, event_id="touchdown",
                apply=lambda s: CoordinatedState(
                    replace(s.numeric, altitude=c.touchdown_elevation_m),
                    CorrectedMode(FlightPhase.ARRIVAL_GROUND_RUN,
                                  AerodynamicConfiguration.LANDING, SpeedLaw.CAS))))
        elif phase is FlightPhase.ARRIVAL_GROUND_RUN:
            events.append(PhysicsEvent(
                "taxi-stop", lambda s: s.numeric.tas - c.taxi_stop_mps,
                direction=0, terminal=True, event_id="taxi-stop"))
        return tuple(events)


def advance_phase(initial: CoordinatedState[CorrectedMode], dt: float,
                  context: CorrectedPhaseContext, *, time_tolerance=1e-6,
                  value_tolerance=1e-6, max_iterations=40) -> CoordinatedStepResult[CorrectedMode]:
    model = CorrectedPhaseModel(context)
    return BadaStepCoordinator(
        model, time_tolerance=time_tolerance, value_tolerance=value_tolerance,
        max_event_iterations=max_iterations, scan_subintervals=32,
        state_validator=model.state_validator).advance(initial, dt)


__all__ = ["CorrectedPhaseContext", "CorrectedPhaseModel", "PhaseEvaluation",
           "advance_phase", "evaluate_phase_derivative"]
