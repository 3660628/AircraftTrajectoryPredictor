"""Side-effect-free tests for the Environment CSV data adapters."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from Home.Environment.AirportDatabaseFile import AirportsDatabase
from Home.Environment.RunWaysDatabaseFile import RunWayDataBase
from Home.Environment.WayPointsDatabaseFile import WayPointsDatabase
from Home.exceptions import AmbiguousWaypointError, RunwayNotFoundError, UnknownWaypointError
from Home.Guidance.FlightPlanFile import FlightPlan
from Home.Guidance.WayPointFile import WayPoint


def _write_csv(path: Path, fields: list[str], rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def test_default_paths_do_not_depend_on_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    airport_db = AirportsDatabase()
    waypoint_db = WayPointsDatabase()
    runway_db = RunWayDataBase()

    assert airport_db.read()
    assert waypoint_db.read()
    assert runway_db.read()
    assert airport_db.getAirportFromICAOCode("LFPG").getICAOcode() == "LFPG"


def test_airport_database_accepts_an_injected_openflights_path(tmp_path):
    path = tmp_path / "airports.csv"
    path.write_text(
        '1,"Fixture Airport","Fixture City","Testland","TST","TEST",10.5,20.5,100,0,"N"\n',
        encoding="utf-8",
    )
    database = AirportsDatabase(path)

    assert database.read()
    airport = database.getAirportFromICAOCode("test")
    assert airport.getName() == "Fixture City-Fixture Airport"
    assert airport.getLatitudeDegrees() == pytest.approx(10.5)


def test_navaids_preserve_duplicate_candidates_and_require_context(tmp_path):
    path = tmp_path / "navaids.csv"
    fields = ["ident", "name", "type", "latitude_deg", "longitude_deg"]
    _write_csv(path, fields, [
        {"ident": "DUP", "name": "First", "type": "VOR", "latitude_deg": 1, "longitude_deg": 2},
        {"ident": "dup", "name": "Second", "type": "NDB", "latitude_deg": 3, "longitude_deg": 4},
    ])
    database = WayPointsDatabase(path, tmp_path / "missing-supplement.csv")

    assert database.read()
    assert len(database.getWayPointCandidates("dup")) == 2
    with pytest.raises(AmbiguousWaypointError, match="ambiguous waypoint 'DUP'"):
        database.getWayPoint("dup")
    waypoint = database.getWayPoint("dup", previous=WayPoint("ANCHOR", 1.0, 2.1))
    assert waypoint.getLatitudeDegrees() == pytest.approx(1.0)
    assert database.getNumberOfWayPoints() == 1


def test_route_fix_supplement_and_insert_are_memory_only(tmp_path):
    navaids = tmp_path / "navaids.csv"
    supplement = tmp_path / "fixes.csv"
    fields = ["ident", "name", "type", "latitude_deg", "longitude_deg"]
    _write_csv(navaids, fields, [])
    _write_csv(supplement, fields + ["source"], [{
        "ident": "ALIVA", "name": "ALIVA", "type": "route_fix",
        "latitude_deg": 43.933, "longitude_deg": 1.14702778, "source": "fixture",
    }])
    before = navaids.read_bytes(), supplement.read_bytes()
    database = WayPointsDatabase(navaids, supplement)

    assert database.read()
    assert database.hasWayPoint("ALIVA")
    assert database.insertWayPoint("MEM01", "43-40-51.00-N", "001-08-49.30-E")
    assert not database.insertWayPoint("MEM01", "0-00-00.00-N", "0-00-00.00-E")
    assert database.hasWayPoint("MEM01")
    assert before == (navaids.read_bytes(), supplement.read_bytes())


def test_flight_plan_rejects_unknown_waypoint_instead_of_truncating_route():
    with pytest.raises(UnknownWaypointError, match="unknown waypoint 'NOTAFIX'"):
        FlightPlan("ADEP/LFBO/32R-NOTAFIX-ADES/LFPO/02")


def test_ourairports_runways_are_queryable_and_normalized():
    database = RunWayDataBase()
    assert database.read()

    expected = {
        "LFPG": "27L", "LFML": "31R", "EGLL": "27L",
        "KJFK": "31L", "KLAX": "06L",
    }
    for airport, runway_name in expected.items():
        assert database.hasRunWays(airport)
        runway = database.getFilteredRunWays(airport, runway_name)
        assert runway is not None
        assert runway.getName() == runway_name
        assert runway.getAirportICAOcode() == airport


def test_runway_database_accepts_injected_csv(tmp_path):
    path = tmp_path / "runways.csv"
    fields = [
        "id", "airport_ref", "airport_ident", "length_ft", "width_ft", "surface",
        "lighted", "closed", "le_ident", "le_latitude_deg", "le_longitude_deg",
        "le_elevation_ft", "le_heading_degT", "le_displaced_threshold_ft",
        "he_ident", "he_latitude_deg", "he_longitude_deg", "he_elevation_ft",
        "he_heading_degT", "he_displaced_threshold_ft",
    ]
    row = {field: "" for field in fields}
    row.update({
        "id": 1, "airport_ref": 1, "airport_ident": "TEST", "length_ft": 5000,
        "closed": 0, "le_ident": "6L", "le_latitude_deg": 10,
        "le_longitude_deg": 20, "le_heading_degT": 60,
        "he_ident": "24R", "he_latitude_deg": 10.1,
        "he_longitude_deg": 20.1, "he_heading_degT": 240,
    })
    _write_csv(path, fields, [row])
    database = RunWayDataBase(path)

    assert database.read()
    assert set(database.findAirportRunWays("test")) == {"06L", "24R"}
    assert set(database.getAirportRunways("TEST", 4999)) == {"06L", "24R"}


def test_route_resolution_uses_whole_route_continuity(tmp_path):
    path = tmp_path / "navaids.csv"
    fields = ["ident", "name", "type", "latitude_deg", "longitude_deg"]
    _write_csv(path, fields, [
        {"ident": "DUP", "name": "Near", "type": "VOR", "latitude_deg": 1, "longitude_deg": 1},
        {"ident": "DUP", "name": "Far", "type": "VOR", "latitude_deg": 50, "longitude_deg": 50},
    ])
    database = WayPointsDatabase(path, tmp_path / "missing.csv")
    assert database.read()
    resolved = database.resolveWayPoints(
        ["DUP"], start=WayPoint("START", 0, 0), end=WayPoint("END", 2, 2)
    )
    assert resolved[0].getLatitudeDegrees() == pytest.approx(1.0)


def test_route_resolution_fails_when_context_is_not_unique(tmp_path):
    path = tmp_path / "navaids.csv"
    fields = ["ident", "name", "type", "latitude_deg", "longitude_deg"]
    _write_csv(path, fields, [
        {"ident": "DUP", "name": "West", "type": "VOR", "latitude_deg": 0, "longitude_deg": -1},
        {"ident": "DUP", "name": "East", "type": "VOR", "latitude_deg": 0, "longitude_deg": 1},
    ])
    database = WayPointsDatabase(path, tmp_path / "missing.csv")
    assert database.read()
    with pytest.raises(AmbiguousWaypointError):
        database.resolveWayPoints(
            ["DUP"], start=WayPoint("START", -1, 0), end=WayPoint("END", 1, 0)
        )


def test_explicit_runway_name_never_falls_back():
    database = RunWayDataBase()
    assert database.read()
    with pytest.raises(RunwayNotFoundError, match="runway '99X' not found"):
        database.getFilteredRunWays("LFPG", "99X")
    assert database.getFilteredRunWays("LFPG") is not None
