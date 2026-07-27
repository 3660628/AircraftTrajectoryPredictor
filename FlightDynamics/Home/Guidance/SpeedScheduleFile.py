"""Phase-aware speed targets applied before each integration step."""

import math
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping

KNOTS_TO_METERS_PER_SECOND = 0.514444444
FEET_TO_METERS = 0.3048


@dataclass(frozen=True)
class SpeedTarget:
    """One pre-step target with explicit source and optional unavailability reason."""

    mode: str
    value: float | None
    source: str = "schedule"
    reason: str | None = None
    band: str | None = None
    source_logical_id: str | None = None
    source_sha256: str | None = None
    source_generator_version: str | None = None
    source_role: str | None = None
    ruleset_id: str | None = None
    ruleset_family: str | None = None
    ruleset_version: str | None = None

    def __post_init__(self):
        if self.mode not in ("CAS", "MACH", "UNAVAILABLE"):
            raise ValueError("speed target mode must be CAS, MACH, or UNAVAILABLE")
        if self.mode == "UNAVAILABLE":
            if self.value is not None:
                raise ValueError("unavailable speed target must not have a value")
            if not self.reason:
                raise ValueError("unavailable speed target must include a reason")
        elif self.value is None or not math.isfinite(self.value) or self.value <= 0.0:
            raise ValueError("speed target value must be finite and positive")

    @property
    def cas_knots(self):
        return self.value if self.mode == "CAS" else None

    @property
    def mach(self):
        return self.value if self.mode == "MACH" else None


BADA_GPF_RULES_UNAVAILABLE = "BADA_GPF_RULES_UNAVAILABLE"


class SpeedScheduleUnavailableError(RuntimeError):
    """Raised when the active schedule band has no executable speed target."""

    def __init__(
        self, *, band: str | None, provenance: str, reason: str,
        logical_id: str | None = None, required_family: str | None = None,
        required_version: str | None = None,
    ):
        self.band = band
        self.provenance = provenance
        self.reason = reason
        self.logical_id = logical_id
        self.required_family = required_family
        self.required_version = required_version
        requirement = "; ".join(
            item for item in (
                f"logical_id={logical_id}" if logical_id else None,
                f"required_family={required_family}" if required_family else None,
                f"required_version={required_version}" if required_version else None,
            ) if item is not None
        )
        super().__init__(
            f"speed schedule unavailable: band={band or 'phase'}; "
            f"provenance={provenance}; reason={reason}"
            + (f"; {requirement}" if requirement else "")
        )


@dataclass(frozen=True)
class SpeedConstraint:
    """Altitude-bounded target override; highest priority wins."""

    target: SpeedTarget
    minimum_altitude_feet: float | None = None
    maximum_altitude_feet: float | None = None
    phases: tuple[str, ...] = ()
    priority: int = 0
    include_minimum: bool = True
    include_maximum: bool = False

    def applies(self, phase, altitude_feet):
        minimum_ok = self.minimum_altitude_feet is None or (
            altitude_feet >= self.minimum_altitude_feet
            if self.include_minimum
            else altitude_feet > self.minimum_altitude_feet
        )
        maximum_ok = self.maximum_altitude_feet is None or (
            altitude_feet <= self.maximum_altitude_feet
            if self.include_maximum
            else altitude_feet < self.maximum_altitude_feet
        )
        return (not self.phases or phase in self.phases) and minimum_ok and maximum_ok


@dataclass(frozen=True)
class SpeedSchedule:
    """Resolve phase CAS/Mach targets without mutating aircraft state."""

    phase_targets: Mapping[str, SpeedTarget] = field(default_factory=dict)
    crossover_altitude_feet: float | None = None
    crossover_altitudes_feet: Mapping[str, float] = field(default_factory=dict)
    below_10000_limit_knots: float = 250.0
    constraints: tuple[SpeedConstraint, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "phase_targets", MappingProxyType(dict(self.phase_targets)))
        object.__setattr__(self, "constraints", tuple(self.constraints))
        object.__setattr__(
            self, "crossover_altitudes_feet", MappingProxyType(dict(self.crossover_altitudes_feet))
        )
        if any(value < 0.0 for value in self.crossover_altitudes_feet.values()):
            raise ValueError("phase crossover altitudes must not be negative")
        if self.crossover_altitude_feet is not None and self.crossover_altitude_feet < 0.0:
            raise ValueError("crossover altitude must not be negative")
        if self.below_10000_limit_knots <= 0.0:
            raise ValueError("10000 ft speed limit must be positive")

    def target_before_step(self, phase, altitude_meters):
        """Return the effective target for the state at the start of a step."""
        altitude_feet = float(altitude_meters) / FEET_TO_METERS
        applicable = [
            (constraint.priority, index, constraint)
            for index, constraint in enumerate(self.constraints)
            if constraint.applies(phase, altitude_feet)
        ]
        if applicable:
            target = max(applicable, key=lambda item: (item[0], item[1]))[2].target
            if target.mode == "UNAVAILABLE":
                raise SpeedScheduleUnavailableError(
                    band=target.band, provenance=target.source, reason=target.reason,
                    logical_id=target.source_logical_id,
                    required_family=target.ruleset_family,
                    required_version=target.ruleset_version,
                )
            return target

        target = self.phase_targets.get(phase)
        if target is None:
            return None
        if target.mode == "UNAVAILABLE":
            raise SpeedScheduleUnavailableError(
                band=target.band, provenance=target.source, reason=target.reason,
                logical_id=target.source_logical_id,
                required_family=target.ruleset_family,
                required_version=target.ruleset_version,
            )
        if target.mode == "CAS" and altitude_feet < 10000.0:
            return SpeedTarget(
                "CAS",
                min(target.value, self.below_10000_limit_knots),
                target.source,
                target.reason,
                target.band,
                target.source_logical_id,
                target.source_sha256,
                target.source_generator_version,
                target.source_role,
                target.ruleset_id,
                target.ruleset_family,
                target.ruleset_version,
            )
        if (
            target.mode == "MACH"
            and (
                crossover_altitude := self.crossover_altitudes_feet.get(
                    phase, self.crossover_altitude_feet
                )
            )
            is not None
            and altitude_feet < crossover_altitude
        ):
            cas = self.phase_targets.get(phase + "-CAS")
            if cas is not None:
                return SpeedTarget(
                    "CAS",
                    min(cas.value, self.below_10000_limit_knots)
                    if altitude_feet < 10000.0
                    else cas.value,
                    cas.source,
                    cas.reason,
                    cas.band,
                    cas.source_logical_id,
                    cas.source_sha256,
                    cas.source_generator_version,
                    cas.source_role,
                    cas.ruleset_id,
                    cas.ruleset_family,
                    cas.ruleset_version,
                )
        return target

    def target_true_air_speed(self, phase, altitude_meters, atmosphere):
        target = self.target_before_step(phase, altitude_meters)
        if target is None:
            return None
        if target.mode == "MACH":
            return target.value * atmosphere.getSpeedOfSoundMetersPerSecond(altitude_meters)
        return atmosphere.cas2tas(
            cas=target.value * KNOTS_TO_METERS_PER_SECOND,
            altitude=altitude_meters,
            speed_units="m/s",
            alt_units="m",
        )
