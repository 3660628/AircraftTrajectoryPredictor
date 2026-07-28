"""USSA-1976 atmosphere profiles and subsonic airspeed conversions.

The default ``bada_isa_deviation`` mode preserves BADA's operational convention:
delta ISA changes temperature but pressure remains on the reference-scaled ISA
profile. ``hydrostatic_delta_isa`` instead integrates the shifted temperature
column. Pressure altitude always inverts the bounded standard 101325 Pa ISA.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

G0 = 9.80665
R_AIR = 287.05287
GAMMA = 1.4
EARTH_RADIUS_M = 6_356_766.0
STANDARD_SEA_LEVEL_PRESSURE_PA = 101_325.0
STANDARD_SEA_LEVEL_TEMPERATURE_K = 288.15
FEET_TO_METERS = 0.3048
FIFTY_FEET_METERS = 50 * FEET_TO_METERS
MIN_GEOPOTENTIAL_ALTITUDE_M = (
    -2_000.0 * EARTH_RADIUS_M / (EARTH_RADIUS_M - 2_000.0)
)
MAX_GEOPOTENTIAL_ALTITUDE_M = 84_852.0
MAX_GEOMETRIC_ALTITUDE_M = (
    EARTH_RADIUS_M * MAX_GEOPOTENTIAL_ALTITUDE_M
    / (EARTH_RADIUS_M - MAX_GEOPOTENTIAL_ALTITUDE_M)
)
STANDARD_SEA_LEVEL_DENSITY_KG_M3 = (
    STANDARD_SEA_LEVEL_PRESSURE_PA / (R_AIR * STANDARD_SEA_LEVEL_TEMPERATURE_K)
)

# US Standard Atmosphere 1976 geopotential layer bases and lapse rates.
_LAYER_BASES_M = (0.0, 11_000.0, 20_000.0, 32_000.0, 47_000.0, 51_000.0, 71_000.0, 84_852.0)
_LAPSE_RATES_K_PER_M = (-0.0065, 0.0, 0.001, 0.0028, 0.0, -0.0028, -0.002)
_LAYER_NAMES = (
    "troposphere",
    "tropopause",
    "lower_stratosphere",
    "upper_stratosphere",
    "stratopause",
    "lower_mesosphere",
    "upper_mesosphere",
)


class AtmosphereProfileMode(StrEnum):
    """Supported pressure/temperature profile semantics."""

    STANDARD_ISA = "standard_isa"
    BADA_ISA_DEVIATION = "bada_isa_deviation"
    HYDROSTATIC_DELTA_ISA = "hydrostatic_delta_isa"


class AtmosphereDomainError(ValueError):
    """Raised when an atmospheric input is non-finite or outside the model domain."""


@dataclass(frozen=True, slots=True)
class AtmosphereState:
    geometric_altitude_m: float
    geopotential_altitude_m: float
    pressure_altitude_geopotential_m: float
    pressure_altitude_extrapolated: bool
    temperature_k: float
    isa_temperature_k: float
    pressure_pa: float
    density_kg_m3: float
    speed_of_sound_mps: float
    theta: float
    delta: float
    sigma: float
    layer: str
    pressure_profile_mode: AtmosphereProfileMode
    hydrostatic_consistent: bool

    @property
    def pressure_altitude_m(self) -> float:
        """Read-only compatibility alias; pressure altitude is geopotential."""
        return self.pressure_altitude_geopotential_m


def _finite(name: str, value: float) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise AtmosphereDomainError(f"{name} must be a finite real number") from exc
    if not math.isfinite(result):
        raise AtmosphereDomainError(f"{name} must be finite")
    return result


def geometric_agl_m(
    geometric_altitude_m: float, surface_geometric_altitude_m: float
) -> float:
    """Return geometric height above a geometric-MSL surface elevation."""
    altitude = _finite("geometric_altitude_m", geometric_altitude_m)
    surface = _finite("surface_geometric_altitude_m", surface_geometric_altitude_m)
    return altitude - surface


def geometric_agl_at_or_above(
    geometric_altitude_m: float,
    surface_geometric_altitude_m: float,
    threshold_m: float,
) -> bool:
    """Compare geometric AGL with an inclusive, roundoff-safe threshold."""
    agl = geometric_agl_m(geometric_altitude_m, surface_geometric_altitude_m)
    threshold = _finite("threshold_m", threshold_m)
    return agl > threshold or math.isclose(agl, threshold, rel_tol=0.0, abs_tol=1e-12)


def geometric_to_geopotential(geometric_altitude_m: float) -> float:
    """Convert geometric altitude to geopotential altitude using the USSA Earth radius."""
    altitude = _finite("geometric_altitude_m", geometric_altitude_m)
    if altitude <= -EARTH_RADIUS_M:
        raise AtmosphereDomainError("geometric altitude must exceed minus Earth radius")
    return EARTH_RADIUS_M * altitude / (EARTH_RADIUS_M + altitude)


def geopotential_to_geometric(geopotential_altitude_m: float) -> float:
    """Convert geopotential altitude to geometric altitude."""
    altitude = _finite("geopotential_altitude_m", geopotential_altitude_m)
    if altitude >= EARTH_RADIUS_M:
        raise AtmosphereDomainError("geopotential altitude must be below Earth radius")
    return EARTH_RADIUS_M * altitude / (EARTH_RADIUS_M - altitude)


def _layer_index(geopotential_altitude_m: float) -> int:
    if geopotential_altitude_m < 0.0:
        return 0
    for index, upper in enumerate(_LAYER_BASES_M[1:]):
        if geopotential_altitude_m < upper and not math.isclose(
            geopotential_altitude_m, upper, abs_tol=1e-9
        ):
            return index
    return len(_LAPSE_RATES_K_PER_M) - 1


def _standard_bases() -> tuple[tuple[float, ...], tuple[float, ...]]:
    temperatures = [STANDARD_SEA_LEVEL_TEMPERATURE_K]
    pressures = [STANDARD_SEA_LEVEL_PRESSURE_PA]
    for index, lapse in enumerate(_LAPSE_RATES_K_PER_M):
        lower = _LAYER_BASES_M[index]
        upper = _LAYER_BASES_M[index + 1]
        base_temperature = temperatures[-1]
        base_pressure = pressures[-1]
        next_temperature = base_temperature + lapse * (upper - lower)
        if lapse == 0.0:
            next_pressure = base_pressure * math.exp(
                -G0 * (upper - lower) / (R_AIR * base_temperature)
            )
        else:
            next_pressure = base_pressure * (next_temperature / base_temperature) ** (
                -G0 / (R_AIR * lapse)
            )
        temperatures.append(next_temperature)
        pressures.append(next_pressure)
    return tuple(temperatures), tuple(pressures)


_BASE_TEMPERATURES_K, _BASE_PRESSURES_PA = _standard_bases()


def _isa_temperature_pressure(geopotential_altitude_m: float) -> tuple[float, float, int]:
    if not MIN_GEOPOTENTIAL_ALTITUDE_M <= geopotential_altitude_m <= MAX_GEOPOTENTIAL_ALTITUDE_M:
        raise AtmosphereDomainError(
            f"geopotential altitude must be in [{MIN_GEOPOTENTIAL_ALTITUDE_M}, "
            f"{MAX_GEOPOTENTIAL_ALTITUDE_M}] m"
        )
    index = _layer_index(geopotential_altitude_m)
    base_altitude = _LAYER_BASES_M[index]
    base_temperature = _BASE_TEMPERATURES_K[index]
    base_pressure = _BASE_PRESSURES_PA[index]
    lapse = _LAPSE_RATES_K_PER_M[index]
    temperature = base_temperature + lapse * (geopotential_altitude_m - base_altitude)
    if temperature <= 0.0:
        raise AtmosphereDomainError("ISA extrapolation produced a non-positive temperature")
    if lapse == 0.0:
        pressure = base_pressure * math.exp(
            -G0 * (geopotential_altitude_m - base_altitude) / (R_AIR * base_temperature)
        )
    else:
        pressure = base_pressure * (temperature / base_temperature) ** (-G0 / (R_AIR * lapse))
    return temperature, pressure, index


def pressure_altitude_from_pressure(
    pressure_pa: float, *, extrapolate: bool = False
) -> float:
    """Invert pressure against standard ISA to geopotential pressure altitude.

    The default inversion is strict to the supported USSA-1976 domain. With
    ``extrapolate=True``, only the first or last standard layer is extended
    analytically; pressure altitude is never clamped to a model boundary.
    """
    pressure = _finite("pressure_pa", pressure_pa)
    if pressure <= 0.0:
        raise AtmosphereDomainError("pressure_pa must be positive")
    maximum_pressure = _isa_temperature_pressure(MIN_GEOPOTENTIAL_ALTITUDE_M)[1]
    minimum_pressure = _BASE_PRESSURES_PA[-1]
    if not minimum_pressure <= pressure <= maximum_pressure and not extrapolate:
        raise AtmosphereDomainError(
            "pressure_pa is outside the supported ISA inversion domain"
        )

    if pressure > STANDARD_SEA_LEVEL_PRESSURE_PA:
        index = 0
    else:
        index = len(_LAPSE_RATES_K_PER_M) - 1
        for candidate in range(len(_LAPSE_RATES_K_PER_M)):
            upper_pressure = _BASE_PRESSURES_PA[candidate + 1]
            if pressure >= upper_pressure:
                index = candidate
                break

    base_altitude = _LAYER_BASES_M[index]
    base_temperature = _BASE_TEMPERATURES_K[index]
    base_pressure = _BASE_PRESSURES_PA[index]
    lapse = _LAPSE_RATES_K_PER_M[index]
    if lapse == 0.0:
        altitude = base_altitude - (R_AIR * base_temperature / G0) * math.log(
            pressure / base_pressure
        )
    else:
        temperature_ratio = (pressure / base_pressure) ** (-R_AIR * lapse / G0)
        extrapolated_temperature = base_temperature * temperature_ratio
        if (
            not math.isfinite(extrapolated_temperature)
            or extrapolated_temperature <= 0.0
        ):
            raise AtmosphereDomainError(
                "pressure extrapolation produced a non-positive or non-finite temperature"
            )
        altitude = (
            base_altitude
            + base_temperature * (temperature_ratio - 1.0) / lapse
        )
    if not math.isfinite(altitude):
        raise AtmosphereDomainError(
            "pressure extrapolation produced a non-finite altitude"
        )
    return altitude


def pressure_from_pressure_altitude(pressure_altitude_m: float) -> float:
    """Return standard ISA pressure at a geopotential pressure altitude."""
    altitude = _finite("pressure_altitude_m", pressure_altitude_m)
    return _isa_temperature_pressure(altitude)[1]


@dataclass(frozen=True, slots=True)
class AtmosphereModel:
    """USSA-1976 atmosphere with explicit BADA and hydrostatic delta-ISA modes."""

    reference_sea_level_pressure_pa: float = STANDARD_SEA_LEVEL_PRESSURE_PA
    delta_isa_k: float = 0.0
    pressure_profile_mode: AtmosphereProfileMode = AtmosphereProfileMode.BADA_ISA_DEVIATION
    min_geometric_altitude_m: float = -2_000.0
    max_geometric_altitude_m: float = MAX_GEOMETRIC_ALTITUDE_M

    def __post_init__(self) -> None:
        pressure = _finite(
            "reference_sea_level_pressure_pa", self.reference_sea_level_pressure_pa
        )
        delta_isa = _finite("delta_isa_k", self.delta_isa_k)
        minimum = _finite("min_geometric_altitude_m", self.min_geometric_altitude_m)
        maximum = _finite("max_geometric_altitude_m", self.max_geometric_altitude_m)
        if pressure <= 0.0:
            raise AtmosphereDomainError("reference_sea_level_pressure_pa must be positive")
        if minimum >= maximum:
            raise AtmosphereDomainError("minimum altitude must be below maximum altitude")
        try:
            profile_mode = AtmosphereProfileMode(self.pressure_profile_mode)
        except ValueError as exc:
            raise AtmosphereDomainError("unsupported pressure_profile_mode") from exc
        if profile_mode is AtmosphereProfileMode.STANDARD_ISA:
            if delta_isa != 0.0:
                raise AtmosphereDomainError("standard_isa requires delta_isa_k == 0")
            if not math.isclose(
                pressure, STANDARD_SEA_LEVEL_PRESSURE_PA, rel_tol=0.0, abs_tol=1e-6
            ):
                raise AtmosphereDomainError(
                    "standard_isa requires reference_sea_level_pressure_pa == 101325"
                )
        if maximum > MAX_GEOMETRIC_ALTITUDE_M:
            raise AtmosphereDomainError(
                f"maximum altitude cannot exceed {MAX_GEOMETRIC_ALTITUDE_M} m"
            )
        object.__setattr__(self, "reference_sea_level_pressure_pa", pressure)
        object.__setattr__(self, "pressure_profile_mode", profile_mode)
        object.__setattr__(self, "delta_isa_k", delta_isa)
        object.__setattr__(self, "min_geometric_altitude_m", minimum)
        object.__setattr__(self, "max_geometric_altitude_m", maximum)

    def state_for_dynamics(
        self,
        geometric_altitude_m: float,
        pressure_altitude_geopotential_m: float,
    ) -> AtmosphereState:
        """Build the corrected-dynamics atmosphere from independent altitudes.

        Static pressure and ISA temperature are selected by geopotential
        pressure altitude. Physical geopotential altitude is derived only from
        geometric altitude. This is the production entry point for corrected
        BADA state evaluation.
        """
        geometric = _finite("geometric_altitude_m", geometric_altitude_m)
        pressure_altitude = _finite(
            "pressure_altitude_geopotential_m", pressure_altitude_geopotential_m
        )
        if not self.min_geometric_altitude_m <= geometric <= self.max_geometric_altitude_m:
            raise AtmosphereDomainError(
                f"geometric altitude must be in [{self.min_geometric_altitude_m}, "
                f"{self.max_geometric_altitude_m}] m"
            )
        physical_geopotential = geometric_to_geopotential(geometric)
        isa_temperature, standard_pressure, layer_index = _isa_temperature_pressure(
            pressure_altitude
        )
        if self.pressure_profile_mode is AtmosphereProfileMode.HYDROSTATIC_DELTA_ISA:
            pressure = self._hydrostatic_pressure(pressure_altitude)
            hydrostatic_consistent = True
        else:
            pressure = standard_pressure * (
                self.reference_sea_level_pressure_pa / STANDARD_SEA_LEVEL_PRESSURE_PA
            )
            hydrostatic_consistent = self.delta_isa_k == 0.0
        temperature = isa_temperature + self.delta_isa_k
        if temperature <= 0.0:
            raise AtmosphereDomainError("delta_isa_k produces a non-positive temperature")
        density = pressure / (R_AIR * temperature)
        return AtmosphereState(
            geometric_altitude_m=geometric,
            geopotential_altitude_m=physical_geopotential,
            pressure_altitude_geopotential_m=pressure_altitude,
            pressure_altitude_extrapolated=False,
            temperature_k=temperature,
            isa_temperature_k=isa_temperature,
            pressure_pa=pressure,
            density_kg_m3=density,
            speed_of_sound_mps=math.sqrt(GAMMA * R_AIR * temperature),
            theta=temperature / STANDARD_SEA_LEVEL_TEMPERATURE_K,
            delta=pressure / STANDARD_SEA_LEVEL_PRESSURE_PA,
            sigma=density / STANDARD_SEA_LEVEL_DENSITY_KG_M3,
            layer=_LAYER_NAMES[layer_index],
            pressure_profile_mode=self.pressure_profile_mode,
            hydrostatic_consistent=hydrostatic_consistent,
        )

    def state_at(self, geometric_altitude_m: float) -> AtmosphereState:
        altitude = _finite("geometric_altitude_m", geometric_altitude_m)
        if not self.min_geometric_altitude_m <= altitude <= self.max_geometric_altitude_m:
            raise AtmosphereDomainError(
                f"geometric altitude must be in [{self.min_geometric_altitude_m}, "
                f"{self.max_geometric_altitude_m}] m"
            )
        geopotential = geometric_to_geopotential(altitude)
        isa_temperature, standard_pressure, layer_index = _isa_temperature_pressure(geopotential)
        pressure_scale = (
            self.reference_sea_level_pressure_pa / STANDARD_SEA_LEVEL_PRESSURE_PA
        )
        temperature = isa_temperature + self.delta_isa_k
        if self.pressure_profile_mode is AtmosphereProfileMode.HYDROSTATIC_DELTA_ISA:
            pressure = self._hydrostatic_pressure(geopotential)
            hydrostatic_consistent = True
        else:
            # BADA operational convention: delta ISA changes temperature/density,
            # while pressure remains on the reference-scaled standard profile.
            pressure = standard_pressure * pressure_scale
            hydrostatic_consistent = self.delta_isa_k == 0.0
        if temperature <= 0.0:
            raise AtmosphereDomainError("delta_isa_k produces a non-positive temperature")
        density = pressure / (R_AIR * temperature)
        speed_of_sound = math.sqrt(GAMMA * R_AIR * temperature)
        minimum_inversion_pressure = _BASE_PRESSURES_PA[-1]
        maximum_inversion_pressure = _isa_temperature_pressure(
            MIN_GEOPOTENTIAL_ALTITUDE_M
        )[1]
        pressure_altitude_extrapolated = not (
            minimum_inversion_pressure <= pressure <= maximum_inversion_pressure
        )
        return AtmosphereState(
            geometric_altitude_m=altitude,
            geopotential_altitude_m=geopotential,
            pressure_altitude_geopotential_m=pressure_altitude_from_pressure(
                pressure, extrapolate=True
            ),
            pressure_altitude_extrapolated=pressure_altitude_extrapolated,
            temperature_k=temperature,
            isa_temperature_k=isa_temperature,
            pressure_pa=pressure,
            density_kg_m3=density,
            speed_of_sound_mps=speed_of_sound,
            theta=temperature / STANDARD_SEA_LEVEL_TEMPERATURE_K,
            delta=pressure / STANDARD_SEA_LEVEL_PRESSURE_PA,
            sigma=density / STANDARD_SEA_LEVEL_DENSITY_KG_M3,
            layer=_LAYER_NAMES[layer_index],
            pressure_profile_mode=self.pressure_profile_mode,
            hydrostatic_consistent=hydrostatic_consistent,
        )

    def _hydrostatic_pressure(self, geopotential_altitude_m: float) -> float:
        pressure = self.reference_sea_level_pressure_pa
        target = geopotential_altitude_m
        if target < 0.0:
            base_temperature = STANDARD_SEA_LEVEL_TEMPERATURE_K + self.delta_isa_k
            temperature = base_temperature + _LAPSE_RATES_K_PER_M[0] * target
            return pressure * (temperature / base_temperature) ** (
                -G0 / (R_AIR * _LAPSE_RATES_K_PER_M[0])
            )
        for index, lapse in enumerate(_LAPSE_RATES_K_PER_M):
            lower = _LAYER_BASES_M[index]
            upper = min(target, _LAYER_BASES_M[index + 1])
            base_temperature = _BASE_TEMPERATURES_K[index] + self.delta_isa_k
            temperature = base_temperature + lapse * (upper - lower)
            if temperature <= 0.0 or base_temperature <= 0.0:
                raise AtmosphereDomainError("delta_isa_k produces a non-positive temperature")
            if lapse == 0.0:
                pressure *= math.exp(-G0 * (upper - lower) / (R_AIR * base_temperature))
            else:
                pressure *= (temperature / base_temperature) ** (-G0 / (R_AIR * lapse))
            if target <= _LAYER_BASES_M[index + 1]:
                break
        return pressure

    __call__ = state_at


def _validate_state(state: AtmosphereState) -> None:
    if not isinstance(state, AtmosphereState):
        raise AtmosphereDomainError("state must be an AtmosphereState")
    for name in ("pressure_pa", "temperature_k", "speed_of_sound_mps"):
        if _finite(name, getattr(state, name)) <= 0.0:
            raise AtmosphereDomainError(f"state.{name} must be positive")


def mach_to_tas(mach: float, state: AtmosphereState) -> float:
    _validate_state(state)
    value = _finite("mach", mach)
    if not 0.0 <= value < 1.0:
        raise AtmosphereDomainError("mach must satisfy 0 <= Mach < 1")
    return value * state.speed_of_sound_mps


def tas_to_mach(tas_mps: float, state: AtmosphereState) -> float:
    _validate_state(state)
    tas = _finite("tas_mps", tas_mps)
    if tas < 0.0:
        raise AtmosphereDomainError("tas_mps must be non-negative")
    mach = tas / state.speed_of_sound_mps
    if mach >= 1.0:
        raise AtmosphereDomainError("TAS must be subsonic at the supplied atmospheric state")
    return mach


def mach_to_cas(mach: float, pressure_pa: float) -> float:
    value = _finite("mach", mach)
    pressure = _finite("pressure_pa", pressure_pa)
    if not 0.0 <= value < 1.0:
        raise AtmosphereDomainError("mach must satisfy 0 <= Mach < 1")
    if pressure <= 0.0:
        raise AtmosphereDomainError("pressure_pa must be positive")
    impact_pressure = pressure * (
        (1.0 + 0.5 * (GAMMA - 1.0) * value * value) ** (GAMMA / (GAMMA - 1.0)) - 1.0
    )
    sea_level_sound = math.sqrt(GAMMA * R_AIR * STANDARD_SEA_LEVEL_TEMPERATURE_K)
    return sea_level_sound * math.sqrt(
        2.0
        / (GAMMA - 1.0)
        * ((1.0 + impact_pressure / STANDARD_SEA_LEVEL_PRESSURE_PA) ** ((GAMMA - 1.0) / GAMMA) - 1.0)
    )


def cas_to_mach(cas_mps: float, pressure_pa: float) -> float:
    cas = _finite("cas_mps", cas_mps)
    pressure = _finite("pressure_pa", pressure_pa)
    if cas < 0.0:
        raise AtmosphereDomainError("cas_mps must be non-negative")
    if pressure <= 0.0:
        raise AtmosphereDomainError("pressure_pa must be positive")
    sea_level_sound = math.sqrt(GAMMA * R_AIR * STANDARD_SEA_LEVEL_TEMPERATURE_K)
    sea_level_mach = cas / sea_level_sound
    if sea_level_mach >= 1.0:
        raise AtmosphereDomainError("CAS must be subsonic under standard sea-level calibration")
    impact_pressure = STANDARD_SEA_LEVEL_PRESSURE_PA * (
        (1.0 + 0.5 * (GAMMA - 1.0) * sea_level_mach**2) ** (GAMMA / (GAMMA - 1.0)) - 1.0
    )
    mach = math.sqrt(
        2.0
        / (GAMMA - 1.0)
        * ((1.0 + impact_pressure / pressure) ** ((GAMMA - 1.0) / GAMMA) - 1.0)
    )
    if mach >= 1.0:
        raise AtmosphereDomainError("CAS corresponds to supersonic flow at the supplied pressure")
    return mach


def tas_to_cas(tas_mps: float, state: AtmosphereState) -> float:
    _validate_state(state)
    return mach_to_cas(tas_to_mach(tas_mps, state), state.pressure_pa)


def cas_to_tas(cas_mps: float, state: AtmosphereState) -> float:
    _validate_state(state)
    return mach_to_tas(cas_to_mach(cas_mps, state.pressure_pa), state)


__all__ = [
    "AtmosphereDomainError",
    "AtmosphereModel",
    "AtmosphereProfileMode",
    "AtmosphereState",
    "cas_to_mach",
    "cas_to_tas",
    "FEET_TO_METERS",
    "FIFTY_FEET_METERS",
    "MAX_GEOMETRIC_ALTITUDE_M",
    "MAX_GEOPOTENTIAL_ALTITUDE_M",
    "MIN_GEOPOTENTIAL_ALTITUDE_M",
    "geometric_agl_at_or_above",
    "geometric_agl_m",
    "geometric_to_geopotential",
    "geopotential_to_geometric",
    "mach_to_cas",
    "mach_to_tas",
    "pressure_altitude_from_pressure",
    "pressure_from_pressure_altitude",
    "tas_to_cas",
    "tas_to_mach",
]
