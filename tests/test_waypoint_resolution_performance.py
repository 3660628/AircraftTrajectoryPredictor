from __future__ import annotations

import itertools
import tracemalloc
from types import SimpleNamespace

import pytest
from Home.Environment.WayPointsDatabaseFile import WayPointsDatabase
from Home.Guidance.FlightPlanFile import FlightPlan
from Home.Guidance.WayPointFile import WayPoint


def _database(candidate_sets):
    database = WayPointsDatabase("unused.csv", "unused-supplement.csv")
    database.WayPointCandidates = candidate_sets
    database.WayPointsDict = {name: points[0] for name, points in candidate_sets.items()}
    return database


def _cost(path, start, end):
    points = [start, *path, end]
    return sum(first.getDistanceMetersTo(second) for first, second in zip(points, points[1:]))


def test_layered_resolution_matches_exhaustive_global_shortest_with_anchor_costs():
    candidates = {
        "A": [WayPoint("A", 0, 0), WayPoint("A", 20, 20)],
        "B": [WayPoint("B", 0, 4), WayPoint("B", 20, 16)],
        "C": [WayPoint("C", 0, 8), WayPoint("C", 20, 12)],
    }
    database = _database(candidates)
    start, end = WayPoint("START", 0, -2), WayPoint("END", 0, 10)
    expected = min(
        itertools.product(*(candidates[name] for name in ("A", "B", "C"))),
        key=lambda path: _cost(path, start, end),
    )
    assert database.resolveWayPoints(["A", "B", "C"], start, end) == list(expected)


def test_resolution_tie_break_is_deterministic_and_ambiguity_text_is_compatible():
    west, east = WayPoint("DUP", 0, -1), WayPoint("DUP", 0, 1)
    database = _database({"DUP": [west, east]})
    start, end = WayPoint("START", -1, 0), WayPoint("END", 1, 0)
    with pytest.raises(Exception, match=r"ambiguous waypoint 'DUP': route context"):
        database.resolveWayPoints(["DUP"], start, end)
    database.DISAMBIGUATION_MARGIN_METERS = 0.0
    assert database.resolveWayPoints(["DUP"], start, end) == [west]


@pytest.mark.parametrize("width", [2, 5, 10, 20])
@pytest.mark.parametrize("length", [4, 8, 16])
def test_resolution_work_and_memory_scale_by_layers(width, length):
    names = [f"P{layer}" for layer in range(length)]
    candidates = {
        name: [WayPoint(name, layer * 2.0, candidate * 0.2) for candidate in range(width)]
        for layer, name in enumerate(names)
    }
    database = _database(candidates)
    database.DISAMBIGUATION_MARGIN_METERS = 0.0
    tracemalloc.start()
    resolved = database.resolveWayPoints(names)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert len(resolved) == length
    assert database.lastResolutionWorkUnits <= 2 * (length - 1) * width * width
    assert peak < 32_000_000


def test_flight_plan_preserves_repeated_ident_by_position():
    first, second = WayPoint("DUP", 0, 0), WayPoint("DUP", 0, 10)
    waypoints = _database({
        "A": [WayPoint("A", 0, -2)],
        "DUP": [first, second],
        "MID": [WayPoint("MID", 0, 5)],
        "Z": [WayPoint("Z", 0, 12)],
    })
    null_airports = SimpleNamespace(getAirportFromICAOCode=lambda ICAOcode: None)
    null_runways = SimpleNamespace(getFilteredRunWays=lambda *args: None)
    plan = FlightPlan(
        "A-DUP-MID-DUP-Z",
        provider_bundle=SimpleNamespace(
            waypoints=waypoints, airports=null_airports, runways=null_runways
        ),
    )
    assert plan.fixList == ["A", "DUP", "MID", "DUP", "Z"]
    assert plan.resolvedWayPoints[1] is first
    assert plan.resolvedWayPoints[3] is second
    assert plan.wayPointsDict["DUP"] is second


def test_real_sbgl_lfpg_route_resolves_end_to_end():
    route = (
        "ADEP/SBGL-ALDEIA-NIKDO-MACAE-GIKPO-MABSI-VITORIA-GIDOD-ISILA-POSGA-"
        "SEGURO-BIDEV-NAXOV-IRUMI-ESLIB-MEDIT-RUBEN-KIBEG-AMBET-VUKSU-NORONHA-"
        "UTRAM-MEDAL-NAMBI-RAKUD-IRAVU-MOGNI-ONOBI-CABRAL-IPERA-ISOKA-LIMAL-"
        "UDATI-ODEGI-LOMAS-CANARIA-VASTO-SULAM-DIMSA-ATLUX-SUNID-AKUDA-OBOLO-"
        "PESAS-EKRIS-LUSEM-LULUT-BORDEAUX-COGNAC-ADABI-BOKNO-DEVRO-VANAD-KOVAK-"
        "ADES/LFPG"
    )
    from Home.Simulation.providers import legacy_provider_bundle

    bundle = legacy_provider_bundle()
    names = route.split("-")[1:-1]
    # Lock the production route itself without depending on optional licensed fixes.
    route_database = _database({
        name: [WayPoint(name, -22.0 + index * 0.75, -43.0 + index * 0.75)]
        for index, name in enumerate(names)
    })
    plan = FlightPlan(
        route,
        provider_bundle=SimpleNamespace(
            waypoints=route_database, airports=bundle.airports, runways=bundle.runways
        ),
    )
    assert plan.departureAirportIcaoCode == "SBGL"
    assert plan.arrivalAirportIcaoCode == "LFPG"
    assert len(plan.resolvedWayPoints) == len(plan.fixList) > 40
    assert plan.computeLengthMeters() > 8_000_000
