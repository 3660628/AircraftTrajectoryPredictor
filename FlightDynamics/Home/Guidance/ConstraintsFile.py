"""ICAO route speed/level constraints and verifiable evaluation."""

from __future__ import annotations

import re
from dataclasses import dataclass

feet2Meters = 0.3048
Meters2Feet = 3.2808399
_PATTERN = re.compile(r"^(?:(N\d{4}|M\d{3}))?(?:(F\d{3}|A\d{3}))?$")


class ConstraintUnreachableError(ValueError):
    pass


@dataclass(frozen=True)
class ConstraintEvaluation:
    satisfied: bool
    message: str


class Constraints:
    def __init__(self, fixIndex, fixName=None):
        if not isinstance(fixIndex, int):
            raise TypeError("fixIndex must be an int")
        self.fixIndex = fixIndex
        self.fixName = fixName

    def bind(self, fixIndex, fixName):
        self.fixIndex = fixIndex
        self.fixName = fixName
        return self


class SpeedConstraint(Constraints):
    def __init__(self, fixIndex, speed, units, fixName=None):
        super().__init__(fixIndex, fixName)
        if units not in ("knots", "mach"):
            raise ValueError("speed units must be knots or mach")
        self.units = units
        self.targetSpeed = float(speed)
        self.targetSpeedKnots = self.targetSpeed if units == "knots" else 0.0
        self.targetSpeedMach = self.targetSpeed / 100.0 if units == "mach" else 0.0

    def evaluate(self, speedKnots=None, mach=None, toleranceKnots=1.0, toleranceMach=0.005):
        actual = speedKnots if self.units == "knots" else mach
        if actual is None:
            return ConstraintEvaluation(False, "missing speed observation")
        target = self.targetSpeedKnots if self.units == "knots" else self.targetSpeedMach
        tolerance = toleranceKnots if self.units == "knots" else toleranceMach
        return ConstraintEvaluation(abs(actual-target) <= tolerance,
                                    f"actual {actual:.3f}, target {target:.3f} {self.units}")


class LevelConstraint(Constraints):
    def __init__(self, fixIndex, level, units, fixName=None):
        super().__init__(fixIndex, fixName)
        if units not in ("FL", "feet"):
            raise ValueError("level units must be FL or feet")
        self.units = units
        self.datum = "pressure" if units == "FL" else "altitude"
        self.targetLevelMeters = float(level) * 100.0 * feet2Meters

    def evaluate(self, altitudeMeters=None, pressureAltitudeMeters=None,
                 toleranceMeters=30.48, qnhHectoPascals=1013.25):
        """Evaluate F against pressure altitude and A against ISA MSL altitude.

        Non-standard QNH conversion is intentionally unsupported until an
        atmospheric observation is carried through the production state.
        """
        if self.datum == "pressure":
            actual = pressureAltitudeMeters
        else:
            if qnhHectoPascals != 1013.25:
                raise ConstraintUnreachableError(
                    "A-level constraints currently support ISA QNH 1013.25 only")
            actual = altitudeMeters
        if actual is None:
            return ConstraintEvaluation(False, f"missing {self.datum} altitude observation")
        return ConstraintEvaluation(abs(actual-self.targetLevelMeters) <= toleranceMeters,
                                    f"actual {actual:.1f} m, target {self.targetLevelMeters:.1f} m ({self.datum})")


def analyseConstraint(fixIndex, fix):
    token = str(fix).strip().upper()
    match = _PATTERN.fullmatch(token)
    if not match or not any(match.groups()):
        return False, None, None
    speedToken, levelToken = match.groups()
    speed = None
    level = None
    if speedToken:
        speed = SpeedConstraint(fixIndex, speedToken[1:],
                                "knots" if speedToken[0] == "N" else "mach")
    if levelToken:
        level = LevelConstraint(fixIndex, levelToken[1:],
                                "FL" if levelToken[0] == "F" else "feet")
    return True, level, speed


def enforceConstraints(constraints, observations):
    """Evaluate bound constraints; raise rather than silently accepting misses."""
    evaluations = []
    for item in constraints:
        observation = observations.get(item.get("fixName"))
        if observation is None:
            raise ConstraintUnreachableError(f"no observation for constrained waypoint {item.get('fixName')!r}")
        for constraint in (item.get("speed"), item.get("level")):
            if constraint is None:
                continue
            result = (constraint.evaluate(speedKnots=observation.get("speedKnots"), mach=observation.get("mach")) if isinstance(constraint, SpeedConstraint)
                      else constraint.evaluate(
                          altitudeMeters=observation.get("altitudeMeters"),
                          pressureAltitudeMeters=observation.get("pressureAltitudeMeters"),
                          qnhHectoPascals=observation.get("qnhHectoPascals", 1013.25)))
            evaluations.append(result)
            if not result.satisfied:
                raise ConstraintUnreachableError(
                    f"constraint unreachable at {constraint.fixName!r}: {result.message}")
    return evaluations


class ConstraintController:
    """Prepare an aircraft early enough to meet a constraint at the leg end."""

    def prepareLeg(self, aircraft, constraintItem, legDistanceMeters):
        if legDistanceMeters <= 0.0:
            raise ConstraintUnreachableError("constraint leg has no usable distance")
        speed = constraintItem.get("speed")
        level = constraintItem.get("level")
        tas = aircraft.getCurrentTrueAirSpeedMetersSecond()
        altitude = aircraft.getCurrentAltitudeSeaLevelMeters()
        nominalSeconds = legDistanceMeters / max(tas, 1.0)
        if speed is not None:
            if speed.units == "knots":
                targetTas = speed.targetSpeedKnots * 0.514444444
                required = abs(targetTas - tas) / nominalSeconds
                maximum = float(getattr(aircraft, "maximumConstraintAcceleration", 0.0))
                if required > maximum or not hasattr(aircraft, "setConstraintTrueAirSpeed"):
                    raise ConstraintUnreachableError(
                        f"speed constraint at {speed.fixName!r} cannot be controlled "
                        f"within {legDistanceMeters:.0f} m")
                aircraft.setConstraintTrueAirSpeed(targetTas)
            else:
                targetTas = speed.targetSpeedMach * aircraft.atmosphere.getSpeedOfSoundMetersPerSecond(altitude)
                required = abs(targetTas - tas) / nominalSeconds
                maximum = float(getattr(aircraft, "maximumConstraintAcceleration", 0.0))
                if required > maximum or not hasattr(aircraft, "setConstraintMach"):
                    raise ConstraintUnreachableError(
                        f"Mach constraint at {speed.fixName!r} cannot be controlled "
                        f"within {legDistanceMeters:.0f} m")
                aircraft.setConstraintMach(speed.targetSpeedMach)
        if level is not None:
            required = abs(level.targetLevelMeters - altitude) / nominalSeconds
            maximum = float(getattr(aircraft, "maximumConstraintVerticalSpeed", 0.0))
            if required > maximum or not hasattr(aircraft, "setConstraintAltitude"):
                raise ConstraintUnreachableError(
                    f"level constraint at {level.fixName!r} cannot be controlled "
                    f"within {legDistanceMeters:.0f} m")
            aircraft.setConstraintAltitude(level.targetLevelMeters)
        return nominalSeconds
