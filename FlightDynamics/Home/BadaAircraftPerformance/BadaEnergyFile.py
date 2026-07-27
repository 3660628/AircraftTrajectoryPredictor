"""Corrected, side-effect-free BADA 3 total-energy equations.

The equations below restate the public total-energy model semantics without
embedding aircraft-performance data.  SI units are used throughout.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


class BadaEnergyDomainError(ValueError):
    """Raised when an energy-equation input is outside its physical domain."""


def _finite(name: str, value: float) -> float:
    if isinstance(value, bool):
        raise BadaEnergyDomainError(f"{name} must be a finite real number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise BadaEnergyDomainError(f"{name} must be a finite real number") from exc
    if not math.isfinite(result):
        raise BadaEnergyDomainError(f"{name} must be finite")
    return result


def corrected_energy_share_factor(
    speed_law,
    mach: float,
    temperature_k: float,
    temperature_lapse_rate_k_per_m: float,
    gravity_mps2: float,
    gas_constant_j_per_kg_k: float,
    gamma: float,
    atmosphere_layer=None,
    *,
    isa_temperature_k: float,
) -> float:
    """Return the BADA total-energy share assigned to altitude change.

    This is the share of excess power assigned to *physical geopotential*
    potential energy. From ``(T-D)V = mg dh/dt + mV dV/dt``, imposing
    constant CAS or constant Mach gives ``ESF = (1 + (V/g) dV/dh)^-1``.
    Substitution of compressible CAS and sound-speed relations gives:

    * CAS/lapse: ``[1 + gamma*R*beta*M²*Tisa/(2g*T) + Q(M)]^-1``
    * CAS/isothermal: ``[1 + Q(M)]^-1``
    * Mach/lapse: ``[1 + gamma*R*beta*M²*Tisa/(2g*T)]^-1``
    * Mach/isothermal: ``1``

    where ``Q=(1+aM²)^(-1/(gamma-1))*((1+aM²)^(gamma/(gamma-1))-1)``
    and ``a=(gamma-1)/2``.  Keeping both parentheses in Q corrects the
    legacy above-tropopause CAS transcription error. ``Tisa/T`` converts the
    ISA lapse with pressure altitude into the physical-geopotential gradient
    under non-standard temperature. It is absent in an isothermal layer. Both
    temperatures are required explicitly so legacy calls cannot silently treat
    ambient temperature as ISA temperature. ``atmosphere_layer`` may explicitly
    select the lapse or isothermal branch; if omitted, zero lapse selects it.
    """
    from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
        AtmosphereLayer,
        SpeedLaw,
    )

    if not isinstance(speed_law, SpeedLaw):
        raise BadaEnergyDomainError("speed_law must be a SpeedLaw")
    m = _finite("mach", mach)
    temperature = _finite("temperature_k", temperature_k)
    isa_temperature = _finite("isa_temperature_k", isa_temperature_k)
    beta = _finite("temperature_lapse_rate_k_per_m", temperature_lapse_rate_k_per_m)
    gravity = _finite("gravity_mps2", gravity_mps2)
    gas_constant = _finite("gas_constant_j_per_kg_k", gas_constant_j_per_kg_k)
    heat_ratio = _finite("gamma", gamma)
    if m < 0.0:
        raise BadaEnergyDomainError("mach must be non-negative")
    if (
        temperature <= 0.0
        or isa_temperature <= 0.0
        or gravity <= 0.0
        or gas_constant <= 0.0
        or heat_ratio <= 1.0
    ):
        raise BadaEnergyDomainError(
            "ambient/ISA temperature, gravity, gas constant, and gamma domain invalid"
        )
    if atmosphere_layer is None:
        layer = AtmosphereLayer.ISOTHERMAL_OR_ABOVE if beta == 0.0 else AtmosphereLayer.TROPOSPHERE
    elif isinstance(atmosphere_layer, AtmosphereLayer):
        layer = atmosphere_layer
    else:
        raise BadaEnergyDomainError("atmosphere_layer must be an AtmosphereLayer")
    if layer is AtmosphereLayer.ISOTHERMAL_OR_ABOVE and beta != 0.0:
        raise BadaEnergyDomainError("isothermal layer requires zero temperature lapse rate")

    a = 0.5 * (heat_ratio - 1.0)
    base = 1.0 + a * m * m
    compressibility = base ** (-1.0 / (heat_ratio - 1.0)) * (
        base ** (heat_ratio / (heat_ratio - 1.0)) - 1.0
    )
    lapse_term = (
        heat_ratio * gas_constant * beta * m * m * isa_temperature
        / (2.0 * gravity * temperature)
    )
    denominator = 1.0
    if speed_law is SpeedLaw.CAS:
        denominator += compressibility
    if layer is AtmosphereLayer.TROPOSPHERE:
        denominator += lapse_term
    if denominator <= 0.0 or not math.isfinite(denominator):
        raise BadaEnergyDomainError("ESF denominator must be finite and positive")
    return 1.0 / denominator


def excess_power_watts(thrust_newtons: float, drag_newtons: float, tas_mps: float) -> float:
    """Return ``(thrust - drag) * TAS``; sign is preserved."""
    thrust = _finite("thrust_newtons", thrust_newtons)
    drag = _finite("drag_newtons", drag_newtons)
    tas = _finite("tas_mps", tas_mps)
    if thrust < 0.0 or drag < 0.0 or tas < 0.0:
        raise BadaEnergyDomainError("thrust, drag, and TAS must be non-negative")
    return (thrust - drag) * tas


@dataclass(frozen=True, slots=True)
class IsaPressureAltitudeProperties:
    """USSA properties selected by geopotential pressure altitude."""

    temperature_k: float
    temperature_lapse_rate_k_per_m: float
    layer: str
    is_isothermal: bool


def isa_properties_at_pressure_altitude(
    pressure_altitude_m: float,
) -> IsaPressureAltitudeProperties:
    """Return USSA-1976 properties at geopotential pressure altitude.

    Layer boundaries follow the same lower-inclusive convention as standard
    pressure inversion. The first and last layers extend beyond the table.
    """
    altitude = _finite("pressure_altitude_m", pressure_altitude_m)
    layer_bases_m = (
        0.0, 11_000.0, 20_000.0, 32_000.0, 47_000.0, 51_000.0, 71_000.0,
    )
    base_temperatures_k = (
        288.15, 216.65, 216.65, 228.65, 270.65, 270.65, 214.65,
    )
    lapse_rates_k_per_m = (-0.0065, 0.0, 0.001, 0.0028, 0.0, -0.0028, -0.002)
    layer_names = (
        "troposphere", "tropopause", "lower_stratosphere", "upper_stratosphere",
        "stratopause", "lower_mesosphere", "upper_mesosphere",
    )
    index = 0
    if altitude >= 0.0:
        index = len(layer_bases_m) - 1
        for candidate, upper in enumerate(layer_bases_m[1:]):
            if altitude < upper and not math.isclose(altitude, upper, abs_tol=1e-9):
                index = candidate
                break
    lapse = lapse_rates_k_per_m[index]
    temperature = base_temperatures_k[index] + lapse * (
        altitude - layer_bases_m[index]
    )
    if not math.isfinite(temperature) or temperature <= 0.0:
        raise BadaEnergyDomainError(
            "pressure altitude ISA extrapolation produced a non-positive temperature"
        )
    return IsaPressureAltitudeProperties(
        temperature_k=temperature,
        temperature_lapse_rate_k_per_m=lapse,
        layer=layer_names[index],
        is_isothermal=lapse == 0.0,
    )


def isa_temperature_at_pressure_altitude(pressure_altitude_m: float) -> float:
    """Return USSA-1976 temperature at geopotential pressure altitude."""
    return isa_properties_at_pressure_altitude(pressure_altitude_m).temperature_k


def bada_temperature_correction(temperature_k: float, delta_temperature_k: float) -> float:
    """Return the explicit BADA non-standard-atmosphere factor ``(T-ΔT)/T``.

    ``T`` is ambient static temperature and ``ΔT`` is the signed ISA
    temperature deviation at the same pressure altitude.  No value is inferred.
    """
    temperature = _finite("temperature_k", temperature_k)
    delta = _finite("delta_temperature_k", delta_temperature_k)
    if temperature <= 0.0 or temperature - delta <= 0.0:
        raise BadaEnergyDomainError("ambient and corresponding ISA temperature must be positive")
    return (temperature - delta) / temperature


def pressure_altitude_rate_mps(
    excess_power_w: float,
    energy_share_factor: float,
    mass_kg: float,
    gravity_mps2: float,
    temperature_k: float,
    delta_temperature_k: float,
) -> float:
    """Return pressure-coordinate rate ``P*ESF/(m*g)*Tisa/T``.

    ESF partitions physical mechanical energy. The temperature ratio here is
    only the conversion from physical geopotential rate to pressure-altitude
    rate; it is not an additional potential-energy correction.
    """
    power = _finite("excess_power_w", excess_power_w)
    esf = _finite("energy_share_factor", energy_share_factor)
    mass = _finite("mass_kg", mass_kg)
    gravity = _finite("gravity_mps2", gravity_mps2)
    if mass <= 0.0 or gravity <= 0.0 or esf < 0.0:
        raise BadaEnergyDomainError("mass/gravity must be positive and ESF non-negative")
    return power * esf * bada_temperature_correction(temperature_k, delta_temperature_k) / (mass * gravity)



def rocd_mps(
    excess_power_w: float,
    energy_share_factor: float,
    mass_kg: float,
    gravity_mps2: float,
    temperature_k: float,
    delta_temperature_k: float,
) -> float:
    """Deprecated compatibility alias for :func:`pressure_altitude_rate_mps`."""
    return pressure_altitude_rate_mps(
        excess_power_w, energy_share_factor, mass_kg, gravity_mps2,
        temperature_k, delta_temperature_k,
    )

def tas_acceleration_mps2(
    excess_power_w: float,
    energy_share_factor: float,
    mass_kg: float,
    tas_mps: float,
) -> float:
    """Return TAS acceleration ``P*(1-ESF)/(m*V)`` without temperature correction."""
    power = _finite("excess_power_w", excess_power_w)
    esf = _finite("energy_share_factor", energy_share_factor)
    mass = _finite("mass_kg", mass_kg)
    tas = _finite("tas_mps", tas_mps)
    if mass <= 0.0 or tas <= 0.0 or esf < 0.0:
        raise BadaEnergyDomainError("mass/TAS must be positive and ESF non-negative")
    return power * (1.0 - esf) / (mass * tas)



@dataclass(frozen=True, slots=True)
class CorrectedEnergyRates:
    energy_share_factor: float
    pressure_altitude_geopotential_rate_mps: float
    physical_geopotential_altitude_rate_mps: float
    geometric_altitude_rate_mps: float
    tas_acceleration_mps2: float


def corrected_airborne_energy_rates(
    *, speed_law, mach: float, temperature_k: float, isa_temperature_k: float,
    temperature_lapse_rate_k_per_m: float, physical_geopotential_altitude_m: float,
    excess_power_w: float, mass_kg: float, tas_mps: float, gravity_mps2: float,
    gas_constant_j_per_kg_k: float, gamma: float, atmosphere_layer, earth_radius_m: float,
) -> CorrectedEnergyRates:
    """Single production interface for corrected airborne BADA energy rates."""
    esf = corrected_energy_share_factor(
        speed_law, mach, temperature_k, temperature_lapse_rate_k_per_m,
        gravity_mps2, gas_constant_j_per_kg_k, gamma, atmosphere_layer,
        isa_temperature_k=isa_temperature_k,
    )
    pressure_rate = pressure_altitude_rate_mps(
        excess_power_w, esf, mass_kg, gravity_mps2, temperature_k,
        temperature_k - isa_temperature_k,
    )
    physical_geopotential_rate = pressure_rate * temperature_k / isa_temperature_k
    geometric_rate = physical_geopotential_rate * (
        earth_radius_m / (earth_radius_m - physical_geopotential_altitude_m)
    ) ** 2
    acceleration = tas_acceleration_mps2(excess_power_w, esf, mass_kg, tas_mps)
    return CorrectedEnergyRates(
        esf, pressure_rate, physical_geopotential_rate, geometric_rate, acceleration
    )

def specific_energy_residual_j_per_kg(
    initial_tas_mps: float,
    final_tas_mps: float,
    altitude_change_m: float,
    gravity_mps2: float,
    specific_work_j_per_kg: float,
) -> float:
    """Return ``Δ(g h + V²/2) - specific_work`` in J/kg."""
    v0 = _finite("initial_tas_mps", initial_tas_mps)
    v1 = _finite("final_tas_mps", final_tas_mps)
    dh = _finite("altitude_change_m", altitude_change_m)
    gravity = _finite("gravity_mps2", gravity_mps2)
    work = _finite("specific_work_j_per_kg", specific_work_j_per_kg)
    if v0 < 0.0 or v1 < 0.0 or gravity <= 0.0:
        raise BadaEnergyDomainError("speeds must be non-negative and gravity positive")
    return gravity * dh + 0.5 * (v1 * v1 - v0 * v0) - work


def mechanical_energy_residual_joules(
    mass_kg: float,
    initial_tas_mps: float,
    final_tas_mps: float,
    altitude_change_m: float,
    gravity_mps2: float,
    work_joules: float,
) -> float:
    """Return constant-mass point-mechanical-energy residual in joules."""
    mass = _finite("mass_kg", mass_kg)
    if mass <= 0.0:
        raise BadaEnergyDomainError("mass_kg must be positive")
    return mass * specific_energy_residual_j_per_kg(
        initial_tas_mps, final_tas_mps, altitude_change_m, gravity_mps2, work_joules / mass
    )


__all__ = [
    "BadaEnergyDomainError", "CorrectedEnergyRates", "IsaPressureAltitudeProperties", "bada_temperature_correction",
    "corrected_airborne_energy_rates", "corrected_energy_share_factor", "excess_power_watts", "isa_properties_at_pressure_altitude",
    "isa_temperature_at_pressure_altitude", "mechanical_energy_residual_joules",
    "pressure_altitude_rate_mps", "rocd_mps",
    "specific_energy_residual_j_per_kg", "tas_acceleration_mps2",
]
