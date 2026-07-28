"""Pure corrected BADA derivative evaluation for high-altitude clean jet cruise."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Protocol

from Home.BadaAircraftPerformance.BadaEnergyFile import (
    corrected_airborne_energy_rates,
    excess_power_watts,
    isa_properties_at_pressure_altitude,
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
BADA_REFERENCE_GRAVITY_MPS2 = 9.80665


class CorrectedDynamicsError(ValueError):
    """Base error for a rejected corrected derivative evaluation."""


class CorrectedCapabilityError(CorrectedDynamicsError):
    """The requested phase/configuration/aircraft is outside this first slice."""


class CorrectedEnvelopeError(CorrectedDynamicsError):
    """The state violates the OPF flight or mass envelope."""

    def __init__(self, message: str, *, reason_code: str = "ENVELOPE_VIOLATION", diagnostic=None):
        self.reason_code = reason_code
        self.diagnostic = dict(diagnostic or {})
        super().__init__(message)


class CorrectedScheduleError(CorrectedDynamicsError):
    """The state and frozen speed-law mode disagree with the active schedule."""

    def __init__(self, message: str, *, reason_code: str = "BADA_SPEED_INITIALIZATION_MISMATCH"):
        self.reason_code = reason_code
        super().__init__(message)


class SpeedControlMode(Enum):
    CAPTURE = "capture"
    HOLD = "hold"


@dataclass(frozen=True, slots=True)
class CorrectedMode:
    phase: FlightPhase
    configuration: AerodynamicConfiguration
    speed_law: SpeedLaw
    speed_control: SpeedControlMode = SpeedControlMode.HOLD
    speed_capture_direction: int = 0
    speed_target_mode: str | None = None
    speed_target_value: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.phase, FlightPhase):
            raise TypeError("phase must be a FlightPhase")
        if not isinstance(self.configuration, AerodynamicConfiguration):
            raise TypeError("configuration must be an AerodynamicConfiguration")
        if not isinstance(self.speed_law, SpeedLaw):
            raise TypeError("speed_law must be a SpeedLaw")
        if not isinstance(self.speed_control, SpeedControlMode):
            raise TypeError("speed_control must be a SpeedControlMode")
        if self.speed_capture_direction not in {-1, 0, 1}:
            raise ValueError("speed_capture_direction must be -1, 0, or 1")
        if (self.speed_control is SpeedControlMode.CAPTURE
                and self.speed_capture_direction == 0):
            raise ValueError("CAPTURE requires a non-zero speed_capture_direction")
        if self.speed_target_mode not in {None, "CAS", "MACH"}:
            raise ValueError("speed_target_mode must be CAS, MACH, or None")
        if (self.speed_target_mode is None) != (self.speed_target_value is None):
            raise ValueError("speed target mode and value must be provided together")
        if (self.speed_target_value is not None
                and (not math.isfinite(self.speed_target_value)
                     or self.speed_target_value <= 0.0)):
            raise ValueError("speed_target_value must be finite and positive")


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


class AirborneTargetPolicy(Protocol):
    def __call__(
        self, state: NumericState, mode: "CorrectedMode",
        context: "CorrectedDynamicsContext", atmosphere: AtmosphereState,
        cas_mps: float, mach: float,
    ) -> SpeedTarget: ...


class AirborneThrustPolicy(Protocol):
    def __call__(
        self, state: NumericState, mode: "CorrectedMode",
        context: "CorrectedDynamicsContext", atmosphere: AtmosphereState,
        drag_newtons: float,
    ) -> tuple[float, FuelFlowMode]: ...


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
    airborne_policy_context: object | None = None
    allow_speed_law_transition_trial: bool = False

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
    energy_residual_watts: float



def coordinated_load_factor(bank_degrees: float, flight_path_angle_degrees: float = 0.0) -> float:
    """Return the BADA coordinated-flight normal load factor."""
    bank = math.radians(bank_degrees)
    gamma = math.radians(flight_path_angle_degrees)
    denominator = math.cos(bank)
    if denominator <= 0.0:
        raise CorrectedEnvelopeError(
            "coordinated load factor is undefined", reason_code="LOAD_FACTOR_UNAVAILABLE"
        )
    return max(1.0, math.cos(gamma) / denominator)


def stall_cas_envelope_mps(
    parameters: BadaKernelParameters,
    configuration: AerodynamicConfiguration,
    mass_kg: float,
    bank_degrees: float,
    flight_path_angle_degrees: float = 0.0,
) -> tuple[float, float]:
    """Return mass/load-adjusted stall CAS and coordinated load factor."""
    try:
        reference = parameters.stall_cas_mps[configuration]
    except KeyError as exc:
        raise CorrectedCapabilityError(
            f"OPF stall speed unavailable for {configuration.value}"
        ) from exc
    load_factor = coordinated_load_factor(bank_degrees, flight_path_angle_degrees)
    adjusted = reference * math.sqrt(
        mass_kg / parameters.mass.reference_kg * load_factor
    )
    return adjusted, load_factor


def validate_stall_cas_envelope(
    cas_mps: float,
    parameters: BadaKernelParameters,
    configuration: AerodynamicConfiguration,
    mass_kg: float,
    bank_degrees: float,
    flight_path_angle_degrees: float = 0.0,
) -> tuple[float, float]:
    adjusted, load_factor = stall_cas_envelope_mps(
        parameters, configuration, mass_kg, bank_degrees, flight_path_angle_degrees
    )
    if cas_mps <= adjusted:
        raise CorrectedEnvelopeError(
            "CAS is at or below mass/load-adjusted stall speed",
            reason_code="STALL_CAS_ENVELOPE",
            diagnostic={
                "configuration": configuration.value,
                "load_factor": load_factor,
                "margin_mps": cas_mps - adjusted,
            },
        )
    return adjusted, load_factor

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
    target = context.speed_schedule.target_before_step(
        mode.phase.value, atmosphere.pressure_altitude_geopotential_m
    )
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


def _cruise_airborne_thrust_policy(
    state: NumericState,
    mode: CorrectedMode,
    context: CorrectedDynamicsContext,
    atmosphere: AtmosphereState,
    drag_newtons: float,
) -> tuple[float, FuelFlowMode]:
    del mode
    maximum = 0.95 * max_climb_thrust_newtons(
        context.parameters,
        atmosphere.pressure_altitude_geopotential_m,
        context.atmosphere_model.delta_isa_k,
    )
    thrust = context.cruise_thrust_policy(state, atmosphere, drag_newtons, maximum)
    if not math.isfinite(thrust) or thrust < 0.0 or thrust > maximum:
        raise CorrectedEnvelopeError("cruise thrust policy returned unavailable thrust")
    return thrust, FuelFlowMode.CRUISE


def evaluate_corrected_airborne_point(
    state: NumericState,
    mode: CorrectedMode,
    context: CorrectedDynamicsContext,
    *,
    target_policy: AirborneTargetPolicy = _active_target,
    thrust_policy: AirborneThrustPolicy = _cruise_airborne_thrust_policy,
    validate_cruise_capability: bool = False,
) -> DerivativeEvaluation:
    """Authoritative corrected BADA airborne point evaluator.

    BADA 3 PTD/total-energy equations use the standard reference gravity g0.
    The dual geometric/pressure-altitude atmosphere, forces, fuel, ESF, rates,
    wind projection, and residual are therefore produced once in this function.
    """
    if not isinstance(state, NumericState):
        raise TypeError("state must be a NumericState")
    if not isinstance(mode, CorrectedMode) or not isinstance(context, CorrectedDynamicsContext):
        raise TypeError("mode and context must use corrected dynamics DTOs")
    if not all(math.isfinite(value) for value in (state.altitude, state.tas, state.distance, state.mass)):
        raise CorrectedEnvelopeError("state components must be finite")
    if state.tas <= 0.0:
        raise CorrectedEnvelopeError("TAS must be positive")
    if validate_cruise_capability:
        _validate_capability(state, mode, context)

    parameters = context.parameters
    if parameters.engine_type.casefold() != "jet":
        raise CorrectedCapabilityError("corrected airborne evaluator supports jet aircraft only")
    if not parameters.mass.minimum_kg <= state.mass <= parameters.mass.maximum_kg:
        raise CorrectedEnvelopeError("mass is outside OPF bounds")
    atmosphere = context.atmosphere_model.state_for_dynamics(
        state.geometric_altitude_m, state.pressure_altitude_geopotential_m
    )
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
    adjusted_stall, _ = validate_stall_cas_envelope(
        cas_mps, parameters, mode.configuration, state.mass, context.bank
    )
    target = target_policy(state, mode, context, atmosphere, cas_mps, mach)

    # BADA PTD and total-energy equations are defined with standard g0, not
    # latitude/altitude-varying geodetic gravity. local_gravity_mps2 remains a
    # source-compatible context field but does not alter corrected BADA math.
    gravity = BADA_REFERENCE_GRAVITY_MPS2
    drag = corrected_drag_newtons(
        parameters, mode.configuration, state.mass, state.tas,
        atmosphere.density_kg_m3, bank_angle_degrees=context.bank,
        gravity_mps2=gravity,
        gear_down=mode.configuration is AerodynamicConfiguration.LANDING,
    )
    thrust, fuel_mode = thrust_policy(state, mode, context, atmosphere, drag)
    if not math.isfinite(thrust) or thrust < 0.0:
        raise CorrectedEnvelopeError("airborne thrust policy returned invalid thrust")
    power = excess_power_watts(thrust, drag, state.tas)
    fuel = jet_fuel_flow_kgps(
        parameters, fuel_mode, true_airspeed_mps=state.tas,
        thrust_newtons=thrust, pressure_altitude_m=pressure_altitude,
    )

    isa = isa_properties_at_pressure_altitude(pressure_altitude)
    layer = AtmosphereLayer.ISOTHERMAL_OR_ABOVE if isa.is_isothermal else AtmosphereLayer.TROPOSPHERE
    energy = corrected_airborne_energy_rates(
        speed_law=mode.speed_law, mach=mach, temperature_k=atmosphere.temperature_k,
        isa_temperature_k=atmosphere.isa_temperature_k,
        temperature_lapse_rate_k_per_m=isa.temperature_lapse_rate_k_per_m,
        physical_geopotential_altitude_m=atmosphere.geopotential_altitude_m,
        excess_power_w=power, mass_kg=state.mass, tas_mps=state.tas,
        gravity_mps2=gravity, gas_constant_j_per_kg_k=R_AIR, gamma=GAMMA,
        atmosphere_layer=layer, earth_radius_m=EARTH_RADIUS_M,
    )
    wind = context.wind_input(state)
    if not isinstance(wind, Wind):
        raise TypeError("wind_input must return Wind")
    ground = context.ground_speed_solver(state.tas, context.track_degrees, wind)
    if not isinstance(ground, WindTriangleResult) or not math.isfinite(ground.groundSpeedMetersPerSecond):
        raise CorrectedDynamicsError("ground speed solver returned an invalid solution")
    derivative = StateDerivative.from_dynamics(
        geometric_altitude_rate_mps=energy.geometric_altitude_rate_mps,
        pressure_altitude_geopotential_rate_mps=energy.pressure_altitude_geopotential_rate_mps,
        tas_acceleration_mps2=energy.tas_acceleration_mps2,
        distance_rate_mps=ground.groundSpeedMetersPerSecond,
        mass_rate_kgps=-fuel,
    )
    rates = EnergyRates(
        energy.energy_share_factor, energy.pressure_altitude_geopotential_rate_mps,
        energy.physical_geopotential_altitude_rate_mps,
        energy.geometric_altitude_rate_mps, energy.tas_acceleration_mps2,
    )
    residual = power - state.mass * (
        state.tas * energy.tas_acceleration_mps2
        + gravity * energy.physical_geopotential_altitude_rate_mps
    )
    return DerivativeEvaluation(
        derivative, atmosphere, target, cas_mps, mach, adjusted_stall, gravity,
        ForceSnapshot(thrust, drag, power), fuel, rates, wind, ground, residual,
    )


def evaluate_corrected_derivative(
    state: NumericState, mode: CorrectedMode, context: CorrectedDynamicsContext
) -> DerivativeEvaluation:
    """Compatibility cruise/CLEAN adapter to the authoritative airborne evaluator."""
    return evaluate_corrected_airborne_point(
        state, mode, context, validate_cruise_capability=True
    )


def make_derivative(
    mode: CorrectedMode, context: CorrectedDynamicsContext
) -> Callable[[NumericState], StateDerivative]:
    """Project the rich pure evaluation to the integrator derivative interface."""
    def derivative(state: NumericState) -> StateDerivative:
        return evaluate_corrected_derivative(state, mode, context).derivative

    return derivative


__all__ = [
    "AirborneTargetPolicy",
    "AirborneThrustPolicy",
    "BADA_REFERENCE_GRAVITY_MPS2",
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
    "SpeedControlMode",
    "WindInput",
    "evaluate_corrected_airborne_point",
    "evaluate_corrected_derivative",
    "make_derivative",
    "solve_ground_track",
    "still_air",
    "trim_cruise_thrust",
    "coordinated_load_factor",
    "stall_cas_envelope_mps",
    "validate_stall_cas_envelope",
]
