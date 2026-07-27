"""Reusable numerical integration primitives for aircraft dynamics."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol


class IntegrationError(ValueError):
    """Base error for an invalid or unsafe integration step."""


class NonFiniteIntegrationError(IntegrationError):
    """An integration input or intermediate result is not finite."""


class InvalidPhysicalStateError(IntegrationError):
    """An integration state violates a required physical invariant."""


@dataclass(frozen=True, slots=True, init=False)
class NumericState:
    """Immutable corrected state with explicit geometric and pressure altitudes.

    The four-positional-argument constructor is retained only as a safe legacy
    mapping that assigns the same altitude to both datums. New code must use
    :meth:`from_dynamics` so a five-positional-field migration cannot silently
    shift TAS, distance, or mass.
    """

    geometric_altitude_m: float
    pressure_altitude_geopotential_m: float
    tas_mps: float
    distance_m: float
    mass_kg: float

    def __init__(self, *args: float, **kwargs: float) -> None:
        legacy = {"altitude", "tas", "distance", "mass"}
        explicit = {
            "geometric_altitude_m", "pressure_altitude_geopotential_m",
            "tas_mps", "distance_m", "mass_kg",
        }
        if args:
            if len(args) != 4 or kwargs:
                raise TypeError("legacy NumericState construction requires exactly four positional values")
            geometric, tas, distance, mass = args
            pressure = geometric
        elif set(kwargs) == legacy:
            geometric = kwargs["altitude"]
            pressure = geometric
            tas, distance, mass = kwargs["tas"], kwargs["distance"], kwargs["mass"]
        elif set(kwargs).issuperset(explicit) and set(kwargs).issubset(explicit | legacy):
            geometric = kwargs.get("altitude", kwargs["geometric_altitude_m"])
            pressure = kwargs.get("altitude", kwargs["pressure_altitude_geopotential_m"])
            tas = kwargs.get("tas", kwargs["tas_mps"])
            distance = kwargs.get("distance", kwargs["distance_m"])
            mass = kwargs.get("mass", kwargs["mass_kg"])
        else:
            raise TypeError("NumericState requires legacy four fields or all explicit dynamics fields")
        object.__setattr__(self, "geometric_altitude_m", geometric)
        object.__setattr__(self, "pressure_altitude_geopotential_m", pressure)
        object.__setattr__(self, "tas_mps", tas)
        object.__setattr__(self, "distance_m", distance)
        object.__setattr__(self, "mass_kg", mass)


    @classmethod
    def from_legacy(cls, *, altitude: float, tas: float, distance: float, mass: float) -> "NumericState":
        return cls(altitude, tas, distance, mass)

    @classmethod
    def from_dynamics(
        cls, *, geometric_altitude_m: float, pressure_altitude_geopotential_m: float,
        tas_mps: float, distance_m: float, mass_kg: float,
    ) -> "NumericState":
        return cls(
            geometric_altitude_m=geometric_altitude_m,
            pressure_altitude_geopotential_m=pressure_altitude_geopotential_m,
            tas_mps=tas_mps, distance_m=distance_m, mass_kg=mass_kg,
        )

    @property
    def altitude(self) -> float:
        """Legacy alias for geometric altitude."""
        return self.geometric_altitude_m

    @property
    def tas(self) -> float:
        return self.tas_mps

    @property
    def distance(self) -> float:
        return self.distance_m

    @property
    def mass(self) -> float:
        return self.mass_kg


@dataclass(frozen=True, slots=True, init=False)
class StateDerivative:
    """Rates corresponding to both independent altitude state components."""

    geometric_altitude_rate_mps: float
    pressure_altitude_geopotential_rate_mps: float
    tas_acceleration_mps2: float
    distance_rate_mps: float
    mass_rate_kgps: float

    def __init__(self, *args: float, **kwargs: float) -> None:
        legacy = {"altitude", "tas", "distance", "mass"}
        explicit = {
            "geometric_altitude_rate_mps", "pressure_altitude_geopotential_rate_mps",
            "tas_acceleration_mps2", "distance_rate_mps", "mass_rate_kgps",
        }
        if args:
            if len(args) != 4 or kwargs:
                raise TypeError("legacy StateDerivative construction requires exactly four positional values")
            geometric_rate, tas_rate, distance_rate, mass_rate = args
            pressure_rate = geometric_rate
        elif set(kwargs) == legacy:
            geometric_rate = kwargs["altitude"]
            pressure_rate = geometric_rate
            tas_rate, distance_rate, mass_rate = kwargs["tas"], kwargs["distance"], kwargs["mass"]
        elif set(kwargs).issuperset(explicit) and set(kwargs).issubset(explicit | legacy):
            geometric_rate = kwargs.get("altitude", kwargs["geometric_altitude_rate_mps"])
            pressure_rate = kwargs.get("altitude", kwargs["pressure_altitude_geopotential_rate_mps"])
            tas_rate = kwargs.get("tas", kwargs["tas_acceleration_mps2"])
            distance_rate = kwargs.get("distance", kwargs["distance_rate_mps"])
            mass_rate = kwargs.get("mass", kwargs["mass_rate_kgps"])
        else:
            raise TypeError("StateDerivative requires legacy four rates or all explicit dynamics rates")
        object.__setattr__(self, "geometric_altitude_rate_mps", geometric_rate)
        object.__setattr__(self, "pressure_altitude_geopotential_rate_mps", pressure_rate)
        object.__setattr__(self, "tas_acceleration_mps2", tas_rate)
        object.__setattr__(self, "distance_rate_mps", distance_rate)
        object.__setattr__(self, "mass_rate_kgps", mass_rate)


    @classmethod
    def from_legacy(cls, *, altitude: float, tas: float, distance: float, mass: float) -> "StateDerivative":
        return cls(altitude, tas, distance, mass)

    @classmethod
    def from_dynamics(
        cls, *, geometric_altitude_rate_mps: float,
        pressure_altitude_geopotential_rate_mps: float, tas_acceleration_mps2: float,
        distance_rate_mps: float, mass_rate_kgps: float,
    ) -> "StateDerivative":
        return cls(
            geometric_altitude_rate_mps=geometric_altitude_rate_mps,
            pressure_altitude_geopotential_rate_mps=pressure_altitude_geopotential_rate_mps,
            tas_acceleration_mps2=tas_acceleration_mps2,
            distance_rate_mps=distance_rate_mps, mass_rate_kgps=mass_rate_kgps,
        )

    @property
    def altitude(self) -> float:
        return self.geometric_altitude_rate_mps

    @property
    def tas(self) -> float:
        return self.tas_acceleration_mps2

    @property
    def distance(self) -> float:
        return self.distance_rate_mps

    @property
    def mass(self) -> float:
        return self.mass_rate_kgps


class DerivativeFunction(Protocol):
    """Compute all state derivatives from one consistent state snapshot."""

    def __call__(self, state: NumericState) -> StateDerivative: ...


class StateValidator(Protocol):
    """Validate a named RK2 stage or raise a typed integration error."""

    def __call__(self, stage: str, state: NumericState) -> None: ...


@dataclass(frozen=True, slots=True)
class IntegrationDiagnostics:
    """Stage derivatives and the time span actually integrated."""

    k1: StateDerivative
    k2: StateDerivative
    effective_dt: float


@dataclass(frozen=True, slots=True)
class IntegrationResult:
    state: NumericState
    diagnostics: IntegrationDiagnostics


def _components(value: NumericState | StateDerivative) -> tuple[float, float, float, float, float]:
    if isinstance(value, NumericState):
        return (
            value.geometric_altitude_m, value.pressure_altitude_geopotential_m,
            value.tas_mps, value.distance_m, value.mass_kg,
        )
    return (
        value.geometric_altitude_rate_mps,
        value.pressure_altitude_geopotential_rate_mps,
        value.tas_acceleration_mps2, value.distance_rate_mps, value.mass_rate_kgps,
    )


def _require_finite(value: NumericState | StateDerivative, label: str) -> None:
    if not all(math.isfinite(component) for component in _components(value)):
        raise NonFiniteIntegrationError(f"{label} contains a non-finite component")


def _offset(state: NumericState, derivative: StateDerivative, elapsed: float) -> NumericState:
    return NumericState.from_dynamics(
        geometric_altitude_m=(state.geometric_altitude_m + elapsed * derivative.geometric_altitude_rate_mps),
        pressure_altitude_geopotential_m=(state.pressure_altitude_geopotential_m + elapsed * derivative.pressure_altitude_geopotential_rate_mps),
        tas_mps=state.tas_mps + elapsed * derivative.tas_acceleration_mps2,
        distance_m=state.distance_m + elapsed * derivative.distance_rate_mps,
        mass_kg=state.mass_kg + elapsed * derivative.mass_rate_kgps,
    )


def midpoint_step(
    state: NumericState,
    dt: float,
    derivative: DerivativeFunction,
    *,
    require_positive_mass: bool = True,
    prevent_distance_regression: bool = True,
    distance_tolerance: float = 0.0,
    state_validator: StateValidator | None = None,
) -> IntegrationResult:
    """Advance ``state`` with the explicit midpoint (RK2) method.

    Both derivative evaluations use complete immutable snapshots, so coupled
    components are advanced synchronously rather than sequentially.
    """

    if not math.isfinite(dt) or dt <= 0.0:
        raise IntegrationError("dt must be finite and greater than zero")
    if not math.isfinite(distance_tolerance) or distance_tolerance < 0.0:
        raise IntegrationError("distance_tolerance must be finite and non-negative")

    _require_finite(state, "input state")
    if require_positive_mass and state.mass <= 0.0:
        raise InvalidPhysicalStateError("mass must be greater than zero")
    if state_validator is not None:
        state_validator("input", state)

    k1 = derivative(state)
    if not isinstance(k1, StateDerivative):
        raise IntegrationError("derivative must return StateDerivative")
    _require_finite(k1, "k1 derivative")

    midpoint = _offset(state, k1, 0.5 * dt)
    _require_finite(midpoint, "midpoint state")
    if require_positive_mass and midpoint.mass <= 0.0:
        raise InvalidPhysicalStateError("midpoint mass must be greater than zero")
    if prevent_distance_regression and midpoint.distance < state.distance - distance_tolerance:
        raise InvalidPhysicalStateError("midpoint distance must not decrease")
    if state_validator is not None:
        state_validator("midpoint", midpoint)

    k2 = derivative(midpoint)
    if not isinstance(k2, StateDerivative):
        raise IntegrationError("derivative must return StateDerivative")
    _require_finite(k2, "k2 derivative")

    output = _offset(state, k2, dt)
    _require_finite(output, "output state")
    if require_positive_mass and output.mass <= 0.0:
        raise InvalidPhysicalStateError("output mass must be greater than zero")
    if prevent_distance_regression and output.distance < state.distance - distance_tolerance:
        raise InvalidPhysicalStateError("distance must not decrease")
    if state_validator is not None:
        state_validator("output", output)

    return IntegrationResult(
        state=output,
        diagnostics=IntegrationDiagnostics(k1=k1, k2=k2, effective_dt=dt),
    )
