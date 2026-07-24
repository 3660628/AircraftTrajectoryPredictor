from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

# The dynamics smoke tests do not export spreadsheets. Avoid importing the optional
# writer while exercising synthetic aircraft and guidance integration.
sys.modules.setdefault("xlsxwriter", SimpleNamespace(Workbook=object))

from Home.Environment.GroundSpeedWind import ConstantWindField, GroundSpeed, Wind
from Home.Guidance.ConstraintsFile import ConstraintController, ConstraintUnreachableError, analyseConstraint
from Home.Guidance.FlightPathFile import FlightPath
from Home.Guidance.GreatCircleRouteFile import GreatCircleRoute
from Home.Guidance.SimulationResultFile import SimulationResult
from Home.Guidance.WayPointFile import WayPoint


class IntegratingAircraft:
    def __init__(self, speed=100.0):
        self.speed = speed
        self.altitude = 1000.0
        self.fuel = 0.0

    def isCruiseSpeedReached(self):
        return False

    def getCurrentTrueAirSpeedMetersSecond(self):
        return self.speed

    def getCurrentAltitudeSeaLevelMeters(self):
        return self.altitude

    def fly(self, *, deltaTimeSeconds, wind, targetTrackDegrees, **kwargs):
        self.fuel += deltaTimeSeconds
        ground = GroundSpeed(wind).solveForTrack(self.speed, targetTrackDegrees)
        return False, ground.groundSpeedMetersPerSecond * deltaTimeSeconds, self.altitude


def integrate(wind):
    aircraft = IntegratingAircraft()
    start = WayPoint('START', 0.0, 0.0, 1000.0)
    end = WayPoint('END', 0.0, 0.1, 1000.0)
    route = GreatCircleRoute(start, end, aircraft, ConstantWindField(wind))
    route.computeGreatCircle(1.0, 0.0, 100000.0, 100000.0)
    final = route.getLastVertex().getWeight()
    return final.getElapsedTimeSeconds(), aircraft.fuel, final


def test_headwind_changes_integrated_eta_and_fuel_but_not_endpoint():
    tail_time, tail_fuel, tail_end = integrate(Wind(20.0, 270.0))
    head_time, head_fuel, head_end = integrate(Wind(20.0, 90.0))
    assert head_time > tail_time
    assert head_fuel > tail_fuel
    assert head_end.getLatitudeDegrees() == pytest.approx(0.0)
    assert head_end.getLongitudeDegrees() == pytest.approx(0.1)


def test_crosswind_solver_holds_track_and_rejects_unreachable_track():
    solution = GroundSpeed(Wind(30.0, 180.0)).solveForTrack(100.0, 90.0)
    assert solution.groundTrackDegrees == 90.0
    assert solution.headingDegrees != 90.0
    with pytest.raises(ValueError, match='unreachable'):
        GroundSpeed(Wind(120.0, 180.0)).solveForTrack(100.0, 90.0)


class ControlledAircraft:
    maximumConstraintAcceleration = 2.0
    maximumConstraintVerticalSpeed = 20.0

    def __init__(self):
        self.speed = 100.0
        self.altitude = 1000.0

    def getCurrentTrueAirSpeedMetersSecond(self): return self.speed
    def getCurrentAltitudeSeaLevelMeters(self): return self.altitude
    def setConstraintTrueAirSpeed(self, value): self.speed = value
    def setConstraintAltitude(self, value): self.altitude = value


def test_constraint_controller_commands_targets_before_leg():
    _, level, speed = analyseConstraint(1, 'N0250A020')
    speed.bind(1, 'FIX'); level.bind(1, 'FIX')
    aircraft = ControlledAircraft()
    ConstraintController().prepareLeg(
        aircraft, {'speed': speed, 'level': level}, 20000.0)
    assert aircraft.speed == pytest.approx(250.0 * 0.514444444)
    assert aircraft.altitude == pytest.approx(2000.0 * 0.3048)


def test_constraint_controller_fails_before_short_unreachable_leg():
    _, level, speed = analyseConstraint(1, 'N0450F300')
    speed.bind(1, 'FIX'); level.bind(1, 'FIX')
    with pytest.raises(ConstraintUnreachableError, match='cannot be controlled'):
        ConstraintController().prepareLeg(
            ControlledAircraft(), {'speed': speed, 'level': level}, 100.0)


class AcceleratingBoundedAircraft:
    def __init__(self):
        self.speed = 10.0
        self.altitude = 1000.0
        self.elapsed = 0.0
        self.distance = 0.0
        self.fuel = 0.0
        self.lastFlyDeltaTimeSeconds = 0.0

    def isCruiseSpeedReached(self): return False
    def getCurrentTrueAirSpeedMetersSecond(self): return self.speed
    def getCurrentAltitudeSeaLevelMeters(self): return self.altitude

    def fly(self, *, deltaTimeSeconds, maximumGroundDistanceMeters=None, **kwargs):
        acceleration = 10.0
        effective = deltaTimeSeconds
        distance = self.speed * effective + 0.5 * acceleration * effective ** 2
        if maximumGroundDistanceMeters is not None and distance > maximumGroundDistanceMeters:
            effective = (-self.speed + (self.speed ** 2 + 2.0 * acceleration * maximumGroundDistanceMeters) ** 0.5) / acceleration
            distance = maximumGroundDistanceMeters
        self.speed += acceleration * effective
        self.elapsed += effective
        self.distance += distance
        self.fuel += effective
        self.lastFlyDeltaTimeSeconds = effective
        return False, distance, self.altitude


def test_accelerating_final_step_commits_one_consistent_effective_step():
    aircraft = AcceleratingBoundedAircraft()
    start = WayPoint('START', 0.0, 0.0, 1000.0)
    end = WayPoint('END', 0.0, 0.0001, 1000.0)
    route = GreatCircleRoute(start, end, aircraft, ConstantWindField(Wind()))
    route.computeGreatCircle(1.0, 0.0, 1000.0, 1000.0)
    final = route.getLastVertex().getWeight()
    expected_distance = start.getDistanceMetersTo(end)
    assert final.getDistanceMetersTo(end) == pytest.approx(0.0, abs=1e-6)
    assert final.getElapsedTimeSeconds() == pytest.approx(aircraft.elapsed)
    assert aircraft.distance == pytest.approx(expected_distance, rel=1e-6)
    assert aircraft.fuel == pytest.approx(aircraft.elapsed)


def test_level_constraints_keep_pressure_and_altitude_datums_distinct():
    _, flight_level, _ = analyseConstraint(1, 'F080')
    _, altitude, _ = analyseConstraint(1, 'A080')
    assert flight_level.datum == 'pressure'
    assert altitude.datum == 'altitude'
    assert flight_level.evaluate(altitudeMeters=2000.0, pressureAltitudeMeters=2438.4).satisfied
    assert altitude.evaluate(altitudeMeters=2438.4, pressureAltitudeMeters=2000.0).satisfied


class FlightFlowHarness(FlightPath):
    def __init__(self, flight_type):
        self._type = flight_type
        self.className = 'FlightFlowHarness'
        self.aircraft = SimpleNamespace(
            StateVector=SimpleNamespace(aircraftStateHistory=[]),
            initStateVector=lambda *args: None,
            initializeAirborneState=lambda *args, **kwargs: None,
            getAircraftInitialMassKilograms=lambda: 1000.0,
            getAircraftCurrentMassKilograms=lambda: 999.0,
        )
        self.fixList = ['A', 'B']
        self.wayPointsDict = {
            'A': WayPoint('A', 0.0, 0.0), 'B': WayPoint('B', 0.0, 1.0)}
        self.departureAirport = object() if flight_type == 'outbound' else None
        self.departureRunway = object() if flight_type == 'outbound' else None
        self.arrivalAirport = object() if flight_type == 'inbound' else None
        self.arrivalRunway = object() if flight_type == 'inbound' else None
        self.events = []
        self.initialAltitudeMeters = 3000.0 if flight_type == 'inbound' else None
        self.initialTrueAirSpeedMetersSecond = 120.0 if flight_type == 'inbound' else None

    def getFlightType(self): return self._type
    def isDomestic(self): return False
    def isOutBound(self): return self._type == 'outbound'
    def isInBound(self): return self._type == 'inbound'
    def getFirstWayPoint(self): return self.wayPointsDict['A']
    def buildDeparturePhase(self):
        self.events.append('departure')
        return 90.0, self.wayPointsDict['A']
    def buildSimulatedArrivalPhase(self): self.events.append('arrival-prepare')
    def loopThroughFixList(self, initialHeadingDegrees, elapsedTimeSeconds):
        self.events.append('route')
        return False, initialHeadingDegrees
    def buildArrivalPhase(self, heading):
        self.events.append('arrival')
        return True, 'completed'
    def _buildSimulationResult(self, completed, terminationReason=None):
        return SimulationResult(completed, self._type, 0, 0, 0, 0,
                                terminationReason='completed')


def test_compute_flight_smoke_outbound_initializes_and_terminates():
    flight = FlightFlowHarness('outbound')
    result = flight.computeFlight(1.0)
    assert flight.events == ['departure', 'route']
    assert result.terminationReason == 'completed'


def test_compute_flight_smoke_inbound_initializes_without_departure_runway(monkeypatch):
    flight = FlightFlowHarness('inbound')
    monkeypatch.setattr('Home.Guidance.GraphFile.Graph.addVertex', lambda self, point: None)
    result = flight.computeFlight(1.0)
    assert flight.events == ['arrival-prepare', 'route', 'arrival']
    assert result.flightType == 'inbound'
