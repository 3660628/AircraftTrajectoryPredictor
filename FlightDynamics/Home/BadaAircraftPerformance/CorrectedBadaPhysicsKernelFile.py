"""Independent corrected BADA 3 commercial fixed-wing local derivative kernel."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from Home.BadaAircraftPerformance.BadaEnergyFile import (
    corrected_energy_share_factor,
    excess_power_watts,
    isa_properties_at_pressure_altitude,
    mechanical_energy_residual_joules,
    pressure_altitude_rate_mps,
    tas_acceleration_mps2,
)
from Home.Environment.AtmosphereModel import (
    EARTH_RADIUS_M,
    GAMMA,
    R_AIR,
    AtmosphereProfileMode,
    AtmosphereState,
    tas_to_mach,
)


class FlightPhase(Enum):
    DEPARTURE_GROUND_RUN = "departure-ground-run"
    TAKEOFF = "take-off"
    INITIAL_CLIMB = "initial-climb"
    CLIMB = "climb"
    CRUISE = "cruise"
    DESCENT = "descent"
    APPROACH = "approach"
    LANDING = "landing"
    ARRIVAL_GROUND_RUN = "arrival-ground-run"


class AerodynamicConfiguration(Enum):
    CLEAN = "clean"
    INITIAL_CLIMB = "initial_climb"
    TAKEOFF = "takeoff"
    APPROACH = "approach"
    LANDING = "landing"


class SpeedLaw(Enum):
    CAS = "cas"
    MACH = "mach"


class AtmosphereLayer(Enum):
    TROPOSPHERE = "troposphere"
    ISOTHERMAL_OR_ABOVE = "isothermal_or_above"


def _number(name: str, value: float, *, positive: bool = False, nonnegative: bool = False) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite real number")
    if positive and value <= 0.0:
        raise ValueError(f"{name} must be positive")
    if nonnegative and value < 0.0:
        raise ValueError(f"{name} must be non-negative")


@dataclass(frozen=True, slots=True)
class BadaStepState:
    """Point state with distinct geometric, geopotential, and pressure altitudes."""

    mass_kg: float
    tas_mps: float
    geometric_altitude_m: float
    geopotential_altitude_m: float
    pressure_altitude_geopotential_m: float

    def __post_init__(self) -> None:
        _number("mass_kg", self.mass_kg, positive=True)
        _number("tas_mps", self.tas_mps, positive=True)
        _number("geometric_altitude_m", self.geometric_altitude_m)
        _number("geopotential_altitude_m", self.geopotential_altitude_m)
        _number("pressure_altitude_geopotential_m", self.pressure_altitude_geopotential_m)

    @property
    def pressure_altitude_m(self) -> float:
        """Read-only compatibility alias; pressure altitude is geopotential."""
        return self.pressure_altitude_geopotential_m


@dataclass(frozen=True, slots=True)
class BadaStepCommand:
    flight_phase: FlightPhase
    aerodynamic_configuration: AerodynamicConfiguration
    speed_law: SpeedLaw
    thrust_newtons: float
    drag_newtons: float
    fuel_flow_kgps: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.flight_phase, FlightPhase):
            raise TypeError("flight_phase must be a FlightPhase")
        if not isinstance(self.aerodynamic_configuration, AerodynamicConfiguration):
            raise TypeError("aerodynamic_configuration must be an AerodynamicConfiguration")
        if not isinstance(self.speed_law, SpeedLaw):
            raise TypeError("speed_law must be a SpeedLaw")
        _number("thrust_newtons", self.thrust_newtons, nonnegative=True)
        _number("drag_newtons", self.drag_newtons, nonnegative=True)
        _number("fuel_flow_kgps", self.fuel_flow_kgps, nonnegative=True)


@dataclass(frozen=True, slots=True)
class BadaStepEnvironment:
    """One coherent local atmosphere state with optional local Earth gravity."""

    atmosphere_state: AtmosphereState
    gravity_mps2: float = 9.80665

    def __post_init__(self) -> None:
        if not isinstance(self.atmosphere_state, AtmosphereState):
            raise TypeError("atmosphere_state must be an AtmosphereState")
        if self.atmosphere_state.pressure_profile_mode is not AtmosphereProfileMode.BADA_ISA_DEVIATION:
            raise ValueError("corrected BADA kernel only supports BADA_ISA_DEVIATION")
        _number("gravity_mps2", self.gravity_mps2, positive=True)
        if not 9.0 <= self.gravity_mps2 <= 10.0:
            raise ValueError("gravity_mps2 must be a reasonable local Earth gravity in [9, 10]")


@dataclass(frozen=True, slots=True)
class ForceSnapshot:
    thrust_newtons: float
    drag_newtons: float
    excess_power_watts: float


@dataclass(frozen=True, slots=True)
class StepDiagnostics:
    """Local derivatives and an explicit-Euler preview residual; not RK2 output."""

    mach: float
    energy_share_factor: float
    pressure_altitude_rate_mps: float
    geopotential_vertical_rate_mps: float
    geometric_vertical_rate_mps: float
    tas_acceleration_mps2: float
    euler_preview_specific_energy_residual_j_per_kg: float
    euler_preview_mechanical_energy_residual_joules: float

    @property
    def rocd_mps(self) -> float:
        """Deprecated alias for pressure_altitude_rate_mps."""
        return self.pressure_altitude_rate_mps

    @property
    def specific_energy_residual_j_per_kg(self) -> float:
        return self.euler_preview_specific_energy_residual_j_per_kg

    @property
    def mechanical_energy_residual_joules(self) -> float:
        return self.euler_preview_mechanical_energy_residual_joules


@dataclass(frozen=True, slots=True)
class StepResult:
    initial_state: BadaStepState
    final_state: BadaStepState
    forces: ForceSnapshot
    diagnostics: StepDiagnostics
    dt_seconds: float


def evaluate_point_mass_step(
    state: BadaStepState,
    command: BadaStepCommand,
    environment: BadaStepEnvironment,
    dt_seconds: float,
) -> StepResult:
    """Evaluate local derivatives and return an explicit-Euler preview, not a final RK2 step."""
    if not isinstance(state, BadaStepState) or not isinstance(command, BadaStepCommand) or not isinstance(environment, BadaStepEnvironment):
        raise TypeError("state, command, and environment must use corrected BADA DTOs")
    _number("dt_seconds", dt_seconds, positive=True)
    atmosphere = environment.atmosphere_state
    for name in ("geometric_altitude_m", "geopotential_altitude_m", "pressure_altitude_geopotential_m"):
        if not math.isclose(getattr(state, name), getattr(atmosphere, name), rel_tol=0.0, abs_tol=1e-6):
            raise ValueError(f"state.{name} is inconsistent with atmosphere_state")

    mach = tas_to_mach(state.tas_mps, atmosphere)
    isa = isa_properties_at_pressure_altitude(
        state.pressure_altitude_geopotential_m
    )
    layer = (
        AtmosphereLayer.ISOTHERMAL_OR_ABOVE
        if isa.is_isothermal
        else AtmosphereLayer.TROPOSPHERE
    )
    delta_temperature = atmosphere.temperature_k - atmosphere.isa_temperature_k
    power = excess_power_watts(command.thrust_newtons, command.drag_newtons, state.tas_mps)
    esf = corrected_energy_share_factor(
        command.speed_law, mach, atmosphere.temperature_k,
        isa.temperature_lapse_rate_k_per_m, environment.gravity_mps2,
        R_AIR, GAMMA, layer, isa_temperature_k=atmosphere.isa_temperature_k,
    )
    pressure_rate = pressure_altitude_rate_mps(
        power, esf, state.mass_kg, environment.gravity_mps2,
        atmosphere.temperature_k, delta_temperature,
    )
    geopotential_rate = (
        pressure_rate
        * atmosphere.temperature_k
        / atmosphere.isa_temperature_k
    )
    geometric_rate = geopotential_rate * (
        EARTH_RADIUS_M / (EARTH_RADIUS_M - state.geopotential_altitude_m)
    ) ** 2
    acceleration = tas_acceleration_mps2(power, esf, state.mass_kg, state.tas_mps)

    final_mass = state.mass_kg - command.fuel_flow_kgps * dt_seconds
    final_tas = state.tas_mps + acceleration * dt_seconds
    if final_mass <= 0.0 or final_tas <= 0.0:
        raise ValueError("step would produce non-positive mass or TAS")
    pressure_change = pressure_rate * dt_seconds
    geopotential_change = geopotential_rate * dt_seconds
    geometric_change = geometric_rate * dt_seconds
    final = BadaStepState(
        final_mass,
        final_tas,
        state.geometric_altitude_m + geometric_change,
        state.geopotential_altitude_m + geopotential_change,
        state.pressure_altitude_geopotential_m + pressure_change,
    )
    work = power * dt_seconds
    mechanical_residual = mechanical_energy_residual_joules(
        state.mass_kg, state.tas_mps, final_tas, geopotential_change,
        environment.gravity_mps2, work,
    )
    diagnostics = StepDiagnostics(
        mach, esf, pressure_rate, geopotential_rate, geometric_rate, acceleration,
        mechanical_residual / state.mass_kg, mechanical_residual,
    )
    return StepResult(
        state, final, ForceSnapshot(command.thrust_newtons, command.drag_newtons, power),
        diagnostics, dt_seconds,
    )


__all__ = [
    "AerodynamicConfiguration", "AtmosphereLayer", "BadaStepCommand", "BadaStepEnvironment",
    "BadaStepState", "FlightPhase", "ForceSnapshot", "SpeedLaw", "StepDiagnostics",
    "StepResult", "evaluate_point_mass_step",
]
