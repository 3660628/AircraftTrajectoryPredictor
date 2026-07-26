from __future__ import annotations

import math

import pytest
from Home.Environment.GroundSpeedWind import ConstantWindField, GroundSpeed, Wind
from Home.Guidance.ConstraintsFile import (
    ConstraintController,
    ConstraintUnreachableError,
    analyseConstraint,
)
from Home.Guidance.GreatCircleRouteFile import GreatCircleRoute
from Home.Guidance.TurnLegFile import TurnLeg
from Home.Guidance.WayPointFile import WayPoint


@pytest.mark.parametrize(("wind", "expected_gs"), [
    (Wind(), 100.0),
    (Wind(20.0, 270.0), 120.0),
    (Wind(20.0, 90.0), 80.0),
])
def test_wind_triangle_straight_tracks_are_explicit(wind, expected_gs):
    result = GroundSpeed(wind).solveForTrack(100.0, 90.0)
    assert result.trueAirSpeedMetersPerSecond == 100.0
    assert result.commandedGroundTrackDegrees == 90.0
    assert result.resultingGroundTrackDegrees == pytest.approx(90.0)
    assert result.groundSpeedMetersPerSecond == pytest.approx(expected_gs)
    assert math.hypot(result.groundVelocityEastMetersPerSecond,
                      result.groundVelocityNorthMetersPerSecond) == pytest.approx(expected_gs)


def test_crosswind_has_air_heading_and_unreachable_zero_commit():
    result = GroundSpeed(Wind(30.0, 180.0)).solveForTrack(100.0, 90.0)
    assert result.airHeadingDegrees != result.commandedGroundTrackDegrees
    with pytest.raises(ValueError, match="unreachable"):
        GroundSpeed(Wind(101.0, 180.0)).solveForTrack(100.0, 90.0)


class _RouteAircraft:
    def __init__(self, *, cruise=True):
        self.cruise = cruise
        self.speed = 100.0
        self.calls = []

    def isCruiseSpeedReached(self):
        return self.cruise

    def getCurrentTrueAirSpeedMetersSecond(self):
        return self.speed

    def fly(self, **kwargs):
        self.calls.append(kwargs)
        self.lastFlyDeltaTimeSeconds = kwargs["deltaTimeSeconds"]
        solution = GroundSpeed(kwargs["wind"]).solveForTrack(
            self.speed, kwargs["targetTrackDegrees"])
        distance = min(solution.groundSpeedMetersPerSecond * self.lastFlyDeltaTimeSeconds,
                       kwargs["maximumGroundDistanceMeters"])
        return False, distance, 1000.0


def test_great_circle_keeps_configured_dt_and_clips_endpoint():
    aircraft = _RouteAircraft(cruise=True)
    start = WayPoint("A", 0.0, 0.0, 1000.0)
    end = WayPoint("B", 0.0, 0.01, 1000.0)
    route = GreatCircleRoute(start, end, aircraft, ConstantWindField(Wind()))
    route.computeGreatCircle(2.5, 0.0, 1e6, 1e6)
    assert all(call["deltaTimeSeconds"] <= 2.5 for call in aircraft.calls)
    assert all(call["boundaryEventId"] == "guidance.leg-distance-boundary"
               for call in aircraft.calls)
    assert route.getLastVertex().getWeight().getDistanceMetersTo(end) <= 1e-3


class _TurnAircraft:
    def __init__(self):
        self.speed = 100.0
        self.altitude = 1000.0
        self.calls = []

    def getCurrentTrueAirSpeedMetersSecond(self): return self.speed
    def getCurrentAltitudeSeaLevelMeters(self): return self.altitude

    def fly(self, **kwargs):
        self.calls.append(kwargs)
        self.lastFlyDeltaTimeSeconds = kwargs["deltaTimeSeconds"]
        solution = GroundSpeed(kwargs["wind"]).solve(
            self.speed, kwargs["airHeadingDegrees"])
        return False, solution.groundSpeedMetersPerSecond * self.lastFlyDeltaTimeSeconds, self.altitude


def _turn(wind):
    aircraft = _TurnAircraft()
    start = WayPoint("A", 0.0, 0.0, 1000.0)
    target = start.getWayPointAtDistanceBearing("B", 10000.0, 90.0)
    turn = TurnLeg(start, target, 0.0, aircraft, windField=ConstantWindField(wind))
    turn.buildTurnLeg(1.0, 0.0, 100000.0, 100000.0, bankAngleDegrees=25.0)
    return turn, aircraft


def test_turn_rate_uses_tas_and_strong_wind_only_changes_ground_path():
    calm_turn, calm = _turn(Wind())
    windy_turn, windy = _turn(Wind(70.0, 270.0))
    expected_rate = math.degrees(9.80665 * math.tan(math.radians(25.0)) / 100.0)
    assert calm.calls[0]["airHeadingDegrees"] == pytest.approx(expected_rate / 2.0)
    assert windy.calls[0]["airHeadingDegrees"] == pytest.approx(expected_rate / 2.0)
    assert all(call["deltaTimeSeconds"] <= 1.0 for call in windy.calls)
    assert calm_turn.getLastVertex().getWeight().getName().startswith("turn-end-")
    assert windy_turn.computeLengthMeters() != pytest.approx(calm_turn.computeLengthMeters())


class _ConstraintAircraft:
    maximumConstraintAcceleration = 2.0
    maximumConstraintVerticalSpeed = 20.0

    def __init__(self):
        self.speed = 100.0
        self.altitude = 1000.0
        self.commands = []
        self.currentPressureAltitudeMeters = 1000.0

    def getCurrentTrueAirSpeedMetersSecond(self): return self.speed
    def getCurrentAltitudeSeaLevelMeters(self): return self.altitude
    def setConstraintTrueAirSpeed(self, value): self.commands.append(("tas", value))
    def setConstraintAltitude(self, value): self.commands.append(("alt", value))


def test_constraint_eta_uses_wind_and_rejects_ambiguous_or_unreachable():
    _, level, speed = analyseConstraint(1, "N0250A020")
    speed.bind(1, "FIX")
    level.bind(1, "FIX")
    aircraft = _ConstraintAircraft()
    tail_eta = ConstraintController().prepareLeg(
        aircraft, {"speed": speed, "level": level}, 20000.0,
        wind=Wind(20.0, 270.0), commandedGroundTrackDegrees=90.0)
    assert tail_eta == pytest.approx(20000.0 / 120.0)
    ambiguous = _ConstraintAircraft()
    with pytest.raises(ConstraintUnreachableError, match="ground-track datum"):
        ConstraintController().prepareLeg(
            ambiguous, {"speed": speed, "level": None}, 20000.0,
            wind=Wind(20.0, 270.0))
    assert ambiguous.commands == []
    unreachable = _ConstraintAircraft()
    with pytest.raises(ConstraintUnreachableError, match="unreachable"):
        ConstraintController().prepareLeg(
            unreachable, {"speed": speed, "level": None}, 20000.0,
            wind=Wind(120.0, 180.0), commandedGroundTrackDegrees=90.0)
    assert unreachable.commands == []


def test_level_datums_are_explicit():
    _, flight_level, _ = analyseConstraint(1, "F080")
    _, msl, _ = analyseConstraint(1, "A080")
    assert flight_level.datum == "pressure"
    assert msl.datum == "msl"
