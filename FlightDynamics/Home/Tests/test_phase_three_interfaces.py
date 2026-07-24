from __future__ import annotations

import pytest

from Home.Environment.GroundSpeedWind import (
    ConstantWindField,
    GroundSpeed,
    LayeredWindField,
    StillAirWindField,
    Wind,
)
from Home.Environment.RouteFinderFile import (
    PlannedRoute,
    RouteFinder,
    RoutePoint,
    RouteProvider,
)
from Home.Guidance.ConstraintsFile import (
    ConstraintUnreachableError,
    analyseConstraint,
    enforceConstraints,
)
from Home.Guidance.FlightPlanFile import FlightPlan
from Home.Guidance.SimulationResultFile import SimulationResult


def test_wind_fields_are_deterministic_and_layered():
    calm = StillAirWindField().windAt(1200.0)
    assert calm.windSpeedMetersPerSecond == 0.0
    constant = ConstantWindField(Wind(10.0, 270.0))
    assert constant.windAt(0.0) == constant.windAt(9000.0)
    layered = LayeredWindField([(0.0, Wind()), (3000.0, Wind(20.0, 90.0))])
    assert layered.windAt(2999.0).windSpeedMetersPerSecond == 0.0
    assert layered.windAt(3000.0).windSpeedMetersPerSecond == 20.0


def test_wind_triangle_uses_atan2_in_all_quadrants():
    result = GroundSpeed(Wind(10.0, 270.0)).solve(100.0, 0.0)
    assert result.groundSpeedMetersPerSecond == pytest.approx(100.498756, rel=1e-6)
    assert result.groundTrackDegrees == pytest.approx(5.710593, rel=1e-6)
    south = GroundSpeed(Wind()).solve(100.0, 180.0)
    assert south.groundTrackDegrees == pytest.approx(180.0)


@pytest.mark.parametrize('token,speed,level', [
    ('N0450', 450.0, None), ('M078', 0.78, None),
    ('F080', None, 8000.0), ('A100', None, 10000.0),
    ('N0250F080', 250.0, 8000.0), ('M082A100', 0.82, 10000.0),
])
def test_constraint_parser_supports_n_m_f_a(token, speed, level):
    found, levelConstraint, speedConstraint = analyseConstraint(2, token)
    assert found
    if speed is not None:
        actual = (speedConstraint.targetSpeedMach if token.startswith('M')
                  else speedConstraint.targetSpeedKnots)
        assert actual == pytest.approx(speed)
    if level is not None:
        assert levelConstraint.targetLevelMeters / 0.3048 == pytest.approx(level)


def test_constraints_bind_to_preceding_waypoint():
    plan = FlightPlan('ADEP/LFBO/32R-TOU-N0250F080-LMG-ADES/LFPO/02')
    constraint = plan.constraintsList[0]
    assert constraint['fixName'] == 'TOU'
    assert constraint['fixIndex'] == plan.fixList.index('TOU')


def test_constraint_execution_fails_explicitly():
    _, level, speed = analyseConstraint(0, 'N0250F080')
    speed.bind(0, 'TOU')
    level.bind(0, 'TOU')
    constraints = [{'fixName': 'TOU', 'speed': speed, 'level': level}]
    with pytest.raises(ConstraintUnreachableError, match='constraint unreachable'):
        enforceConstraints(constraints, {'TOU': {'speedKnots': 240.0, 'altitudeMeters': 2438.4}})


def test_flight_type_semantics_distinguish_domestic_and_international():
    domestic = FlightPlan('ADEP/LFBO/32R-TOU-LMG-ADES/LFPO/02')
    international = FlightPlan('ADEP/LFBO/32R-TOU-LMG-ADES/EGLL/27L')
    outbound = FlightPlan('ADEP/LFBO/32R-TOU-LMG')
    inbound = FlightPlan('TOU-LMG-ADES/LFPO/02')
    assert domestic.getFlightType() == 'domestic'
    assert international.getFlightType() == 'international'
    assert outbound.getFlightType() == 'outbound'
    assert inbound.getFlightType() == 'inbound'


class StubProvider(RouteProvider):
    def findRoute(self, departure, destination, requestedFlightLevel):
        return PlannedRoute(departure, destination, requestedFlightLevel,
                            (RoutePoint('FIX', 1.0, 2.0),), 'stub')


def test_route_finder_delegates_to_pluggable_provider():
    finder = RouteFinder(StubProvider())
    assert finder.findRoute('AAAA', 'BBBB', 'FL300')
    assert finder.getRouteAsList() == [{'Name': 'FIX', 'latitude': 1.0, 'longitude': 2.0}]


def test_simulation_result_is_structured_and_immutable():
    result = SimulationResult(True, 'domestic', 1.0, 2.0, 3.0, 2.5)
    assert result.completed and result.samples == ()
    with pytest.raises(Exception):
        result.completed = False
