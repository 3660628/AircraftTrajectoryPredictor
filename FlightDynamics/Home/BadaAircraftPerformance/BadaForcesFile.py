"""Pure SI force and fuel equations for the corrected BADA jet kernel."""

from __future__ import annotations

import math
from enum import Enum

from Home.BadaAircraftPerformance.BadaKernelParametersFile import BadaKernelParameters
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import AerodynamicConfiguration


class FuelFlowMode(Enum):
    NOMINAL = "nominal"
    CRUISE = "cruise"
    DESCENT = "descent"


def corrected_drag_newtons(
    parameters: BadaKernelParameters,
    configuration: AerodynamicConfiguration,
    mass_kg: float,
    true_airspeed_mps: float,
    air_density_kgpm3: float,
    *,
    bank_angle_degrees: float = 0.0,
    flight_path_angle_degrees: float = 0.0,
    gravity_mps2: float = 9.80665,
    gear_down: bool = False,
) -> float:
    """Return drag, including coordinated-turn lift and the selected OPF polar."""
    _parameters(parameters)
    if not isinstance(configuration, AerodynamicConfiguration):
        raise TypeError("configuration must be an AerodynamicConfiguration")
    _positive("mass_kg", mass_kg)
    _positive("true_airspeed_mps", true_airspeed_mps)
    _positive("air_density_kgpm3", air_density_kgpm3)
    _positive("gravity_mps2", gravity_mps2)
    _finite("bank_angle_degrees", bank_angle_degrees)
    _finite("flight_path_angle_degrees", flight_path_angle_degrees)
    if not isinstance(gear_down, bool):
        raise TypeError("gear_down must be bool")
    if abs(bank_angle_degrees) >= 90.0:
        raise ValueError("bank angle must remain between -90 and 90 degrees")
    cosine_bank = math.cos(math.radians(bank_angle_degrees))
    if cosine_bank <= 0.0:
        raise ValueError("bank angle must remain between -90 and 90 degrees")

    dynamic_pressure = 0.5 * air_density_kgpm3 * true_airspeed_mps**2
    required_lift = (
        mass_kg
        * gravity_mps2
        * math.cos(math.radians(flight_path_angle_degrees))
        / cosine_bank
    )
    lift_coefficient = required_lift / (dynamic_pressure * parameters.wing_area_m2)
    polar = parameters.polar_for(configuration)
    gear_delta = 0.0
    if gear_down:
        if polar.gear_delta_cd0 is None:
            raise ValueError("gear-down drag is only defined for the landing configuration")
        gear_delta = polar.gear_delta_cd0
    drag_coefficient = polar.cd0 + gear_delta + polar.cd2 * lift_coefficient**2
    return dynamic_pressure * parameters.wing_area_m2 * drag_coefficient


def max_climb_thrust_newtons(
    parameters: BadaKernelParameters,
    pressure_altitude_m: float,
    delta_isa_k: float,
) -> float:
    """Return BADA 3 maximum climb thrust at pressure altitude and delta ISA."""
    _parameters(parameters)
    _finite("pressure_altitude_m", pressure_altitude_m)
    _finite("delta_isa_k", delta_isa_k)
    thrust = parameters.jet_thrust
    isa_thrust = thrust.climb_ctc1_newtons * (
        1.0
        - pressure_altitude_m / thrust.climb_ctc2_pressure_altitude_m
        + thrust.climb_ctc3_per_pressure_altitude_m2 * pressure_altitude_m**2
    )
    if isa_thrust < 0.0:
        raise ValueError("OPF maximum climb thrust is negative at this pressure altitude")
    delta_effective = max(0.0, delta_isa_k - thrust.climb_ctc4_kelvin)
    correction = min(0.4, max(0.0, thrust.climb_ctc5_per_kelvin * delta_effective))
    return isa_thrust * (1.0 - correction)


def descent_thrust_newtons(
    parameters: BadaKernelParameters,
    pressure_altitude_m: float,
    configuration: AerodynamicConfiguration = AerodynamicConfiguration.CLEAN,
    *,
    delta_isa_k: float = 0.0,
) -> float:
    """Return descent thrust; altitude is geopotential pressure altitude, never MSL."""
    _parameters(parameters)
    if not isinstance(configuration, AerodynamicConfiguration):
        raise TypeError("configuration must be an AerodynamicConfiguration")
    climb = max_climb_thrust_newtons(parameters, pressure_altitude_m, delta_isa_k)
    thrust = parameters.jet_thrust
    if configuration is AerodynamicConfiguration.APPROACH:
        ratio = thrust.descent_approach_ratio
    elif configuration is AerodynamicConfiguration.LANDING:
        ratio = thrust.descent_landing_ratio
    elif configuration is AerodynamicConfiguration.CLEAN:
        ratio = (
            thrust.descent_high_ratio
            if pressure_altitude_m > thrust.descent_transition_pressure_altitude_m
            else thrust.descent_low_ratio
        )
    else:
        raise ValueError("descent thrust supports clean, approach, or landing configuration")
    return ratio * climb


def jet_fuel_flow_kgps(
    parameters: BadaKernelParameters,
    mode: FuelFlowMode | str,
    *,
    true_airspeed_mps: float | None = None,
    thrust_newtons: float | None = None,
    pressure_altitude_m: float | None = None,
) -> float:
    """Return jet fuel mass flow in kg/s for nominal, cruise, or descent BADA branches."""
    _parameters(parameters)
    try:
        selected = mode if isinstance(mode, FuelFlowMode) else FuelFlowMode(mode)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"unsupported fuel flow mode: {mode!r}") from exc
    fuel = parameters.fuel
    if selected is FuelFlowMode.DESCENT:
        if pressure_altitude_m is None:
            raise ValueError("pressure_altitude_m is required for descent fuel flow")
        _finite("pressure_altitude_m", pressure_altitude_m)
        return max(
            0.0,
            fuel.descent_base_kgps
            * (1.0 - pressure_altitude_m / fuel.descent_pressure_altitude_scale_m),
        )
    if true_airspeed_mps is None or thrust_newtons is None:
        raise ValueError("true_airspeed_mps and thrust_newtons are required")
    _positive("true_airspeed_mps", true_airspeed_mps)
    _nonnegative("thrust_newtons", thrust_newtons)
    nominal = (
        fuel.nominal_base_kg_per_second_per_newton
        * (1.0 + true_airspeed_mps / fuel.nominal_speed_scale_mps)
        * thrust_newtons
    )
    return fuel.cruise_multiplier * nominal if selected is FuelFlowMode.CRUISE else nominal


def _parameters(value: BadaKernelParameters) -> None:
    if not isinstance(value, BadaKernelParameters):
        raise TypeError("parameters must be BadaKernelParameters")


def _finite(name: str, value: float) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite real number")


def _positive(name: str, value: float) -> None:
    _finite(name, value)
    if value <= 0.0:
        raise ValueError(f"{name} must be positive")


def _nonnegative(name: str, value: float) -> None:
    _finite(name, value)
    if value < 0.0:
        raise ValueError(f"{name} must be non-negative")


__all__ = [
    "FuelFlowMode",
    "corrected_drag_newtons",
    "descent_thrust_newtons",
    "jet_fuel_flow_kgps",
    "max_climb_thrust_newtons",
]
