"""Pure corrected BADA derivative evaluation for high-altitude clean jet cruise."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Protocol

from Home.BadaAircraftPerformance.BadaEnergyFile import (
    corrected_energy_share_factor,
    excess_power_watts,
    isa_properties_at_pressure_altitude,
    pressure_altitude_rate_mps,
    tas_acceleration_mps2,
)
from Home.BadaAircraftPerformance.BadaForcesFile import (
    FuelFlowMode,
    corrected_drag_newtons,
    jet_fuel_flow_kgps,
    max_climb_thrust_newtons,
)
from Home.BadaAircraftPerformance.BadaIntegratorFile import NumericState, StateDerivative
from Home.BadaAircraftPerformance.BadaKernelParametersFile import BadaKernelParameters
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
    AerodynamicConfiguration,
    AtmosphereLayer,
    FlightPhase,
    ForceSnapshot,
    SpeedLaw,
)
from Home.Environment.AtmosphereModel import (
    EARTH_RADIUS_M,
    GAMMA,
    R_AIR,
    AtmosphereModel,
    AtmosphereProfileMode,
    AtmosphereState,
    tas_to_cas,
    tas_to_mach,
)
from Home.Environment.GroundSpeedWind import GroundSpeed, Wind, WindTriangleResult
from Home.Guidance.SpeedScheduleFile import KNOTS_TO_METERS_PER_SECOND, SpeedSchedule, SpeedTarget

MINIMUM_CORRECTED_CRUISE_ALTITUDE_M = 10_000.0 * 0.3048


class CorrectedDynamicsError(ValueError):
    """Base error for a rejected corrected derivative evaluation."""


class CorrectedCapabilityError(CorrectedDynamicsError):
    """The requested phase/configuration/aircraft is outside this first slice."""


class CorrectedEnvelopeError(CorrectedDynamicsError):
    """The state violates the OPF flight or mass envelope."""


class CorrectedScheduleError(CorrectedDynamicsError):
    """The state and frozen speed-law mode disagree with the active schedule."""


@dataclass(frozen=True, slots=True)
class CorrectedMode:
    phase: FlightPhase
    configuration: AerodynamicConfiguration
    speed_law: SpeedLaw

    def __post_init__(self) -> None:
        if not isinstance(self.phase, FlightPhase):
            raise TypeError("phase must be a FlightPhase")
        if not isinstance(self.configuration, AerodynamicConfiguration):
            raise TypeError("configuration must be an AerodynamicConfiguration")
        if not isinstance(self.speed_law, SpeedLaw):
            raise TypeError("speed_law must be a SpeedLaw")


class WindInput(Protocol):
    def __call__(self, state: NumericState) -> Wind: ...


class GroundSpeedSolver(Protocol):
    def __call__(self, tas_mps: float, track_degrees: float, wind: Wind) -> WindTriangleResult: ...


class CruiseThrustPolicy(Protocol):
    def __call__(
        self,
        state: NumericState,
        atmosphere: AtmosphereState,
        drag_newtons: float,
        maximum_cruise_thrust_newtons: float,
    ) -> float: ...


def still_air(_: NumericState) -> Wind:
    return Wind()


def solve_ground_track(tas_mps: float, track_degrees: float, wind: Wind) -> WindTriangleResult:
    return GroundSpeed(wind).solveForTrack(tas_mps, track_degrees)


def trim_cruise_thrust(
    state: NumericState,
    atmosphere: AtmosphereState,
    drag_newtons: float,
    maximum_cruise_thrust_newtons: float,
) -> float:
    del state, atmosphere
    if drag_newtons > maximum_cruise_thrust_newtons:
        raise CorrectedEnvelopeError("trim drag exceeds maximum available cruise thrust")
    return drag_newtons


@dataclass(frozen=True, slots=True)
class CorrectedDynamicsContext:
    parameters: BadaKernelParameters
    atmosphere_model: AtmosphereModel
    speed_schedule: SpeedSchedule
    latitude: float
    bank: float = 0.0
    track_degrees: float = 0.0
    wind_input: WindInput = still_air
    ground_speed_solver: GroundSpeedSolver = solve_ground_track
    local_gravity_mps2: float | None = None
    speed_tolerance_mps: float = 0.5
    mach_tolerance: float = 0.002
    cruise_thrust_policy: CruiseThrustPolicy = trim_cruise_thrust

    def __post_init__(self) -> None:
        if not isinstance(self.parameters, BadaKernelParameters):
            raise TypeError("parameters must be BadaKernelParameters")
        if not isinstance(self.atmosphere_model, AtmosphereModel):
            raise TypeError("atmosphere_model must be an AtmosphereModel")
        if not isinstance(self.speed_schedule, SpeedSchedule):
            raise TypeError("speed_schedule must be a SpeedSchedule")
        for name in ("latitude", "bank", "track_degrees", "speed_tolerance_mps", "mach_tolerance"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"{name} must be finite")
        if not -90.0 <= self.latitude <= 90.0:
            raise ValueError("latitude must be in [-90, 90]")
        if abs(self.bank) >= 90.0:
            raise ValueError("bank must remain between -90 and 90 degrees")
        if self.speed_tolerance_mps < 0.0 or self.mach_tolerance < 0.0:
            raise ValueError("speed tolerances must be non-negative")
        if self.local_gravity_mps2 is not None and not (
            math.isfinite(self.local_gravity_mps2) and 9.0 <= self.local_gravity_mps2 <= 10.0
        ):
            raise ValueError("local_gravity_mps2 must be finite and in [9, 10]")
        if not callable(self.wind_input) or not callable(self.ground_speed_solver):
            raise TypeError("wind_input and ground_speed_solver must be callable pure interfaces")
        if not callable(self.cruise_thrust_policy):
            raise TypeError("cruise_thrust_policy must be callable")


@dataclass(frozen=True, slots=True)
class EnergyRates:
    energy_share_factor: float
    pressure_altitude_rate_mps: float
    geopotential_altitude_rate_mps: float
    geometric_altitude_rate_mps: float
    tas_acceleration_mps2: float


@dataclass(frozen=True, slots=True)
class DerivativeEvaluation:
    derivative: StateDerivative
    atmosphere: AtmosphereState
    target: SpeedTarget
    cas_mps: float
    mach: float
    mass_adjusted_stall_cas_mps: float
    gravity_mps2: float
    forces: ForceSnapshot
    fuel_flow_kgps: float
    rates: EnergyRates
    wind: Wind
    ground_solution: WindTriangleResult


def _local_gravity(latitude_degrees: float, geometric_altitude_m: float) -> float:
    latitude = math.radians(latitude_degrees)
    sin2 = math.sin(latitude) ** 2
    surface = 9.7803253359 * (1.0 + 0.00193185265241 * sin2) / math.sqrt(
        1.0 - 0.00669437999013 * sin2
    )
    return surface * (6_378_135.0 / (6_378_135.0 + geometric_altitude_m)) ** 2


def _validate_capability(state: NumericState, mode: CorrectedMode, context: CorrectedDynamicsContext) -> None:
    if mode.phase is not FlightPhase.CRUISE:
        raise CorrectedCapabilityError("corrected derivative currently supports CRUISE only")
    if mode.configuration is not AerodynamicConfiguration.CLEAN:
        raise CorrectedCapabilityError("corrected derivative currently supports CLEAN only")
    if state.altitude < MINIMUM_CORRECTED_CRUISE_ALTITUDE_M:
        raise CorrectedCapabilityError("corrected cruise requires geometric MSL altitude >= 10000 ft")
    if context.parameters.engine_type.casefold() != "jet":
        raise CorrectedCapabilityError("corrected derivative currently supports jet aircraft only")


def _active_target(
    state: NumericState,
    mode: CorrectedMode,
    context: CorrectedDynamicsContext,
    atmosphere: AtmosphereState,
    cas_mps: float,
    mach: float,
) -> SpeedTarget:
    target = context.speed_schedule.target_before_step(mode.phase.value, state.altitude)
    if target is None:
        raise CorrectedScheduleError("cruise speed schedule has no active target")
    expected_law = SpeedLaw.CAS if target.mode == "CAS" else SpeedLaw.MACH
    if mode.speed_law is not expected_law:
        raise CorrectedScheduleError(
            f"active schedule requires {expected_law.value}; coordinator must switch frozen mode"
        )
    if target.mode == "CAS":
        target_mps = target.value * KNOTS_TO_METERS_PER_SECOND
        error = abs(cas_mps - target_mps)
        tolerance = context.speed_tolerance_mps
    else:
        target_mps = target.value
        error = abs(mach - target_mps)
        tolerance = context.mach_tolerance
    if error > tolerance:
        raise CorrectedScheduleError(
            f"steady-speed cruise target error {error:.6g} exceeds tolerance {tolerance:.6g}"
        )
    return target


def evaluate_corrected_derivative(
    state: NumericState, mode: CorrectedMode, context: CorrectedDynamicsContext
) -> DerivativeEvaluation:
    """Evaluate one immutable corrected derivative snapshot; altitude is geometric MSL."""
    if not isinstance(state, NumericState):
        raise TypeError("state must be a NumericState")
    if not isinstance(mode, CorrectedMode) or not isinstance(context, CorrectedDynamicsContext):
        raise TypeError("mode and context must use corrected dynamics DTOs")
    if not all(math.isfinite(value) for value in (state.altitude, state.tas, state.distance, state.mass)):
        raise CorrectedEnvelopeError("state components must be finite")
    if state.tas <= 0.0:
        raise CorrectedEnvelopeError("TAS must be positive")
    _validate_capability(state, mode, context)

    parameters = context.parameters
    if not parameters.mass.minimum_kg <= state.mass <= parameters.mass.maximum_kg:
        raise CorrectedEnvelopeError("mass is outside OPF bounds")
    atmosphere = context.atmosphere_model.state_at(state.altitude)
    if atmosphere.pressure_profile_mode is not AtmosphereProfileMode.BADA_ISA_DEVIATION:
        raise CorrectedCapabilityError("corrected BADA dynamics requires BADA_ISA_DEVIATION")
    pressure_altitude = atmosphere.pressure_altitude_geopotential_m
    if pressure_altitude > parameters.envelope.maximum_pressure_altitude_m:
        raise CorrectedEnvelopeError("pressure altitude exceeds OPF maximum")

    mach = tas_to_mach(state.tas, atmosphere)
    cas_mps = tas_to_cas(state.tas, atmosphere)
    if not math.isfinite(cas_mps) or not math.isfinite(mach):
        raise CorrectedEnvelopeError("CAS and Mach must be finite")
    if cas_mps > parameters.envelope.vmo_mps:
        raise CorrectedEnvelopeError("CAS exceeds VMO")
    if mach > parameters.envelope.mmo:
        raise CorrectedEnvelopeError("Mach exceeds MMO")
    try:
        reference_stall = parameters.stall_cas_mps[mode.configuration]
    except KeyError as exc:
        raise CorrectedCapabilityError("OPF clean stall speed is unavailable") from exc
    adjusted_stall = reference_stall * math.sqrt(state.mass / parameters.mass.reference_kg)
    if cas_mps <= adjusted_stall:
        raise CorrectedEnvelopeError("CAS is at or below mass-adjusted clean stall speed")

    target = _active_target(state, mode, context, atmosphere, cas_mps, mach)
    gravity = context.local_gravity_mps2 or _local_gravity(context.latitude, state.altitude)
    drag = corrected_drag_newtons(
        parameters,
        mode.configuration,
        state.mass,
        state.tas,
        atmosphere.density_kg_m3,
        bank_angle_degrees=context.bank,
        gravity_mps2=gravity,
    )
    maximum_cruise_thrust = 0.95 * max_climb_thrust_newtons(
        parameters, pressure_altitude, context.atmosphere_model.delta_isa_k
    )
    thrust = context.cruise_thrust_policy(state, atmosphere, drag, maximum_cruise_thrust)
    if not math.isfinite(thrust) or thrust < 0.0 or thrust > maximum_cruise_thrust:
        raise CorrectedEnvelopeError("cruise thrust policy returned unavailable thrust")
    power = excess_power_watts(thrust, drag, state.tas)
    fuel = jet_fuel_flow_kgps(
        parameters,
        FuelFlowMode.CRUISE,
        true_airspeed_mps=state.tas,
        thrust_newtons=thrust,
    )

    isa = isa_properties_at_pressure_altitude(pressure_altitude)
    layer = AtmosphereLayer.ISOTHERMAL_OR_ABOVE if isa.is_isothermal else AtmosphereLayer.TROPOSPHERE
    esf = corrected_energy_share_factor(
        mode.speed_law,
        mach,
        atmosphere.temperature_k,
        isa.temperature_lapse_rate_k_per_m,
        gravity,
        R_AIR,
        GAMMA,
        layer,
    )
    pressure_rate = pressure_altitude_rate_mps(
        power,
        esf,
        state.mass,
        gravity,
        atmosphere.temperature_k,
        atmosphere.temperature_k - isa.temperature_k,
    )
    geopotential_rate = pressure_rate * atmosphere.temperature_k / isa.temperature_k
    geometric_rate = geopotential_rate * (
        EARTH_RADIUS_M / (EARTH_RADIUS_M - atmosphere.geopotential_altitude_m)
    ) ** 2
    acceleration = tas_acceleration_mps2(power, esf, state.mass, state.tas)

    wind = context.wind_input(state)
    if not isinstance(wind, Wind):
        raise TypeError("wind_input must return Wind")
    ground = context.ground_speed_solver(state.tas, context.track_degrees, wind)
    if not isinstance(ground, WindTriangleResult) or not math.isfinite(
        ground.groundSpeedMetersPerSecond
    ):
        raise CorrectedDynamicsError("ground speed solver returned an invalid solution")
    derivative = StateDerivative(
        altitude=geometric_rate,
        tas=acceleration,
        distance=ground.groundSpeedMetersPerSecond,
        mass=-fuel,
    )
    rates = EnergyRates(esf, pressure_rate, geopotential_rate, geometric_rate, acceleration)
    return DerivativeEvaluation(
        derivative,
        atmosphere,
        target,
        cas_mps,
        mach,
        adjusted_stall,
        gravity,
        ForceSnapshot(thrust, drag, power),
        fuel,
        rates,
        wind,
        ground,
    )


def make_derivative(
    mode: CorrectedMode, context: CorrectedDynamicsContext
) -> Callable[[NumericState], StateDerivative]:
    """Project the rich pure evaluation to the integrator derivative interface."""
    def derivative(state: NumericState) -> StateDerivative:
        return evaluate_corrected_derivative(state, mode, context).derivative

    return derivative


__all__ = [
    "CorrectedCapabilityError",
    "CorrectedDynamicsContext",
    "CorrectedDynamicsError",
    "CorrectedEnvelopeError",
    "CorrectedMode",
    "CorrectedScheduleError",
    "CruiseThrustPolicy",
    "DerivativeEvaluation",
    "EnergyRates",
    "GroundSpeedSolver",
    "WindInput",
    "evaluate_corrected_derivative",
    "make_derivative",
    "solve_ground_track",
    "still_air",
    "trim_cruise_thrust",
]
