"""Validated physics configuration shared by simulation entry points."""

from __future__ import annotations

import math
import warnings
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any, Literal, Mapping


def _finite(name: str, value: float, minimum: float, maximum: float) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")


@dataclass(frozen=True)
class AtmosphereConfig:
    delta_isa_kelvin: float = 0.0
    reference_sea_level_pressure_pascal: float = 101325.0
    pressure_profile_mode: Literal[
        "standard_isa", "bada_isa_deviation", "hydrostatic_delta_isa"
    ] = "bada_isa_deviation"

    def __post_init__(self) -> None:
        _finite("delta_isa_kelvin", self.delta_isa_kelvin, -100.0, 100.0)
        _finite(
            "reference_sea_level_pressure_pascal",
            self.reference_sea_level_pressure_pascal,
            10_000.0,
            120_000.0,
        )
        if self.pressure_profile_mode not in {
            "standard_isa", "bada_isa_deviation", "hydrostatic_delta_isa"
        }:
            raise ValueError("unsupported pressure_profile_mode")
        if self.pressure_profile_mode == "standard_isa":
            if self.delta_isa_kelvin != 0.0:
                raise ValueError("standard_isa requires delta_isa_kelvin == 0")
            if not math.isclose(
                self.reference_sea_level_pressure_pascal,
                101_325.0,
                rel_tol=0.0,
                abs_tol=1e-6,
            ):
                raise ValueError(
                    "standard_isa requires "
                    "reference_sea_level_pressure_pascal == 101325"
                )


class HybridRejectionReason(StrEnum):
    EXPERIMENTAL_DISABLED = "experimental_hybrid_disabled"
    CORRECTED_CAPABILITY = "corrected_capability_unavailable"
    UNSUPPORTED_AIRCRAFT = "corrected_aircraft_unsupported"
    SPEED_SCHEDULE_UNAVAILABLE = "corrected_speed_schedule_unavailable"


class HybridPhysicsError(RuntimeError):
    """Auditable fail-closed rejection of hybrid physics execution."""

    def __init__(self, reason: HybridRejectionReason, detail: str):
        self.reason = reason
        super().__init__(f"hybrid physics rejected [{reason.value}]: {detail}")


@dataclass(frozen=True)
class PhysicsConfig:
    mode: Literal["corrected", "legacy", "hybrid"] = "legacy"
    integrator: Literal["midpoint"] = "midpoint"
    event_tolerance_seconds: float = 1e-6
    event_tolerance_meters: float = 1e-3
    event_max_iterations: int = 40
    atmosphere: AtmosphereConfig = field(default_factory=AtmosphereConfig)
    experimental_hybrid_enabled: bool = False

    def __post_init__(self) -> None:
        if self.mode not in {"corrected", "legacy", "hybrid"}:
            raise ValueError("mode must be corrected, legacy, or hybrid")
        if not isinstance(self.experimental_hybrid_enabled, bool):
            raise TypeError("experimental_hybrid_enabled must be a boolean")
        if self.experimental_hybrid_enabled and self.mode != "hybrid":
            raise ValueError("experimental_hybrid_enabled requires mode hybrid")
        if self.integrator != "midpoint":
            raise ValueError("integrator must be midpoint")
        _finite("event_tolerance_seconds", self.event_tolerance_seconds, 1e-12, 1.0)
        _finite("event_tolerance_meters", self.event_tolerance_meters, 1e-9, 1_000.0)
        if (
            isinstance(self.event_max_iterations, bool)
            or not isinstance(self.event_max_iterations, int)
            or not 1 <= self.event_max_iterations <= 10_000
        ):
            raise ValueError("event_max_iterations must be an integer between 1 and 10000")
        if not isinstance(self.atmosphere, AtmosphereConfig):
            raise TypeError("atmosphere must be an AtmosphereConfig")
        if self.mode in {"legacy", "hybrid"}:
            standard_pressure = math.isclose(
                self.atmosphere.reference_sea_level_pressure_pascal,
                101_325.0,
                rel_tol=0.0,
                abs_tol=1e-6,
            )
            supported_profile = self.atmosphere.pressure_profile_mode in {
                "standard_isa", "bada_isa_deviation",
            }
            if (
                self.atmosphere.delta_isa_kelvin != 0.0
                or not standard_pressure
                or not supported_profile
            ):
                raise ValueError(
                    f"{self.mode} physics uses the fixed standard ISA atmosphere and "
                    "requires delta_isa_kelvin == 0, "
                    "reference_sea_level_pressure_pascal == 101325, and "
                    "pressure_profile_mode standard_isa or bada_isa_deviation"
                )

    @property
    def implementation(self) -> str:
        return self.mode

    @property
    def availability(self) -> str:
        return "available"

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["implementation"] = self.implementation
        value["availability"] = self.availability
        return value

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any] | None) -> "PhysicsConfig":
        if value is None:
            return cls()
        if not isinstance(value, Mapping):
            raise TypeError("physics must be an object")
        allowed = {
            "mode", "experimental_hybrid_enabled", "integrator", "event_tolerance_seconds",
            "event_tolerance_meters", "event_max_iterations", "atmosphere",
        }
        unknown = set(value) - allowed
        if unknown:
            raise ValueError(f"unknown physics properties: {sorted(unknown)}")
        kwargs = dict(value)
        atmosphere = kwargs.get("atmosphere")
        if atmosphere is not None:
            if not isinstance(atmosphere, Mapping):
                raise TypeError("physics.atmosphere must be an object")
            atmosphere_allowed = {
                "delta_isa_kelvin", "reference_sea_level_pressure_pascal",
                "sea_level_pressure_pascal", "pressure_profile_mode",
            }
            atmosphere_unknown = set(atmosphere) - atmosphere_allowed
            if atmosphere_unknown:
                raise ValueError(
                    f"unknown atmosphere properties: {sorted(atmosphere_unknown)}"
                )
            atmosphere_kwargs = dict(atmosphere)
            if {
                "reference_sea_level_pressure_pascal",
                "sea_level_pressure_pascal",
            } <= atmosphere_kwargs.keys():
                raise ValueError(
                    "atmosphere cannot specify both reference and legacy sea-level pressure"
                )
            if "sea_level_pressure_pascal" in atmosphere_kwargs:
                legacy_pressure = atmosphere_kwargs.pop("sea_level_pressure_pascal")
                warnings.warn(
                    "physics.atmosphere.sea_level_pressure_pascal is deprecated; use "
                    "reference_sea_level_pressure_pascal",
                    DeprecationWarning,
                    stacklevel=2,
                )
                atmosphere_kwargs["reference_sea_level_pressure_pascal"] = legacy_pressure
            kwargs["atmosphere"] = AtmosphereConfig(**atmosphere_kwargs)
        return cls(**kwargs)
