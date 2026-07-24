"""Phase-aware speed targets applied before each integration step."""

import math
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping

KNOTS_TO_METERS_PER_SECOND = 0.514444444
FEET_TO_METERS = 0.3048


@dataclass(frozen=True)
class SpeedTarget:
    """One pre-step target; exactly one of CAS or Mach is populated."""

    mode: str
    value: float
    source: str = "schedule"

    def __post_init__(self):
        if self.mode not in ("CAS", "MACH"):
            raise ValueError("speed target mode must be CAS or MACH")
        if not math.isfinite(self.value) or self.value <= 0.0:
            raise ValueError("speed target value must be finite and positive")

    @property
    def cas_knots(self):
        return self.value if self.mode == "CAS" else None

    @property
    def mach(self):
        return self.value if self.mode == "MACH" else None


@dataclass(frozen=True)
class SpeedConstraint:
    """Altitude-bounded target override; highest priority wins."""

    target: SpeedTarget
    minimum_altitude_feet: float | None = None
    maximum_altitude_feet: float | None = None
    phases: tuple[str, ...] = ()
    priority: int = 0

    def applies(self, phase, altitude_feet):
        return (
            (not self.phases or phase in self.phases)
            and (self.minimum_altitude_feet is None or altitude_feet >= self.minimum_altitude_feet)
            and (self.maximum_altitude_feet is None or altitude_feet <= self.maximum_altitude_feet)
        )


@dataclass(frozen=True)
class SpeedSchedule:
    """Resolve phase CAS/Mach targets without mutating aircraft state."""

    phase_targets: Mapping[str, SpeedTarget] = field(default_factory=dict)
    crossover_altitude_feet: float | None = None
    below_10000_limit_knots: float = 250.0
    constraints: tuple[SpeedConstraint, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "phase_targets", MappingProxyType(dict(self.phase_targets)))
        object.__setattr__(self, "constraints", tuple(self.constraints))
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
            return max(applicable, key=lambda item: (item[0], item[1]))[2].target

        target = self.phase_targets.get(phase)
        if target is None:
            return None
        if target.mode == "CAS" and altitude_feet < 10000.0:
            return SpeedTarget("CAS", min(target.value, self.below_10000_limit_knots), "10000ft-limit")
        if (
            target.mode == "MACH"
            and self.crossover_altitude_feet is not None
            and altitude_feet < self.crossover_altitude_feet
        ):
            cas = self.phase_targets.get(phase + "-CAS")
            if cas is not None:
                return SpeedTarget("CAS", min(cas.value, self.below_10000_limit_knots
                                                if altitude_feet < 10000.0 else cas.value),
                                   "crossover")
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
