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
        self.datum = "pressure" if units == "FL" else "msl"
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
            if qnhHectoPascals is None:
                raise ConstraintUnreachableError(
                    "MSL altitude constraint requires an explicit QNH datum")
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
    """Check reachability before commanding a constraint target."""

    def prepareLeg(self, aircraft, constraintItem, legDistanceMeters, *,
                   wind=None, commandedGroundTrackDegrees=None,
                   turnDistanceMeters=0.0):
        from Home.Environment.GroundSpeedWind import GroundSpeed, Wind

        usable_distance = float(legDistanceMeters) + float(turnDistanceMeters)
        if usable_distance <= 0.0:
            raise ConstraintUnreachableError("constraint leg has no usable distance")
        tas = float(aircraft.getCurrentTrueAirSpeedMetersSecond())
        altitude = float(aircraft.getCurrentAltitudeSeaLevelMeters())
        if tas <= 0.0:
            raise ConstraintUnreachableError("constraint ETA requires positive TAS")
        if wind is None:
            wind = Wind()
        if commandedGroundTrackDegrees is None:
            if wind.windSpeedMetersPerSecond > 0.0:
                raise ConstraintUnreachableError(
                    "wind-aware constraint ETA requires commanded ground-track datum")
            ground_speed = tas
        else:
            try:
                ground_speed = GroundSpeed(wind).solveForTrack(
                    tas, commandedGroundTrackDegrees).groundSpeedMetersPerSecond
            except ValueError as exc:
                raise ConstraintUnreachableError(
                    "constraint ground track is unreachable in current wind") from exc
        nominalSeconds = usable_distance / ground_speed

        speed = constraintItem.get("speed")
        level = constraintItem.get("level")
        speed_command = None
        mach_command = None
        altitude_command = None
        if speed is not None:
            if speed.units == "knots":
                converter = getattr(getattr(aircraft, "atmosphere", None), "cas2tas", None)
                if converter is None:
                    target_tas = speed.targetSpeedKnots * 0.514444444
                else:
                    target_tas = converter(
                        cas=speed.targetSpeedKnots * 0.514444444,
                        altitudeMeters=altitude, speed_units="m/s", altitude_units="m")
                speed_command = float(target_tas)
            else:
                atmosphere = getattr(aircraft, "atmosphere", None)
                if atmosphere is None or not hasattr(
                        atmosphere, "getSpeedOfSoundMetersPerSecond"):
                    raise ConstraintUnreachableError(
                        "Mach constraint requires atmospheric speed-of-sound datum")
                speed_command = (speed.targetSpeedMach *
                                 atmosphere.getSpeedOfSoundMetersPerSecond(altitude))
                mach_command = speed.targetSpeedMach
            maximum = float(getattr(aircraft, "maximumConstraintAcceleration", 0.0))
            if abs(speed_command - tas) / nominalSeconds > maximum:
                raise ConstraintUnreachableError(
                    f"speed constraint at {speed.fixName!r} cannot be controlled "
                    f"within {usable_distance:.0f} m")
            max_cas = getattr(aircraft, "getMaxOpSpeedCasKnots", lambda: None)()
            if speed.units == "knots" and max_cas and speed.targetSpeedKnots > max_cas:
                raise ConstraintUnreachableError(
                    f"speed constraint at {speed.fixName!r} exceeds CAS envelope")
            setter = "setConstraintMach" if mach_command is not None else "setConstraintTrueAirSpeed"
            if not hasattr(aircraft, setter):
                raise ConstraintUnreachableError(
                    f"speed constraint at {speed.fixName!r} has no controller")

        if level is not None:
            if level.datum == "pressure":
                pressure_altitude = getattr(aircraft, "currentPressureAltitudeMeters", None)
                if pressure_altitude is None:
                    raise ConstraintUnreachableError(
                        "flight-level constraint requires explicit pressure-altitude datum")
                initial_level = float(pressure_altitude)
            elif level.datum == "msl":
                initial_level = altitude
            else:
                raise ConstraintUnreachableError(f"unsupported altitude datum {level.datum!r}")
            maximum = float(getattr(aircraft, "maximumConstraintVerticalSpeed", 0.0))
            if abs(level.targetLevelMeters - initial_level) / nominalSeconds > maximum:
                raise ConstraintUnreachableError(
                    f"level constraint at {level.fixName!r} cannot be controlled "
                    f"within {usable_distance:.0f} m")
            if level.datum == "pressure":
                raise ConstraintUnreachableError(
                    "flight-level constraint cannot use the generic geometric-MSL "
                    "altitude controller")
            if not hasattr(aircraft, "setConstraintAltitude"):
                raise ConstraintUnreachableError(
                    f"level constraint at {level.fixName!r} has no controller")
            altitude_command = level.targetLevelMeters

        # Mutate commands only after all reachability checks have passed.
        if mach_command is not None:
            aircraft.setConstraintMach(mach_command)
        elif speed_command is not None:
            aircraft.setConstraintTrueAirSpeed(speed_command)
        if altitude_command is not None:
            aircraft.setConstraintAltitude(altitude_command)
        return nominalSeconds
