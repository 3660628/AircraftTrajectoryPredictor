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


@dataclass(frozen=True, slots=True)
class NumericState:
    """Minimal immutable state shared by corrected flight-dynamics kernels."""

    altitude: float
    tas: float
    distance: float
    mass: float


@dataclass(frozen=True, slots=True)
class StateDerivative:
    """Time derivatives corresponding component-for-component to ``NumericState``."""

    altitude: float
    tas: float
    distance: float
    mass: float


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


def _components(value: NumericState | StateDerivative) -> tuple[float, float, float, float]:
    return value.altitude, value.tas, value.distance, value.mass


def _require_finite(value: NumericState | StateDerivative, label: str) -> None:
    if not all(math.isfinite(component) for component in _components(value)):
        raise NonFiniteIntegrationError(f"{label} contains a non-finite component")


def _offset(state: NumericState, derivative: StateDerivative, elapsed: float) -> NumericState:
    return NumericState(
        altitude=state.altitude + elapsed * derivative.altitude,
        tas=state.tas + elapsed * derivative.tas,
        distance=state.distance + elapsed * derivative.distance,
        mass=state.mass + elapsed * derivative.mass,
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
