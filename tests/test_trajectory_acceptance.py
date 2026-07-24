from __future__ import annotations

import math
from pathlib import Path

import pytest

from Home.BadaAircraftPerformance.BadaAircraftStateVectorFile import StateVector
from Home.Environment.Atmosphere import Atmosphere
from Home.exceptions import UnknownWaypointError
from Home.Environment.GroundSpeedWind import GroundSpeed, Wind
from Home.Guidance.ConstraintsFile import analyseConstraint
from Home.Guidance.FlightPlanFile import FlightPlan
from Home.Guidance.WayPointFile import WayPoint


def _state_rows(state: StateVector):
    for sample in state.aircraftStateHistory:
        [(elapsed, values)] = sample.items()
        yield elapsed, values


def test_synthetic_state_history_obeys_numeric_invariants():
    state = StateVector("SYN", Atmosphere())
    samples = [
        (0.0, 0.0, 150.0, 0.0, 62_000.0, 0.0),
        (10.0, 80.0, 250.0, 500.0, 61_995.0, 0.8),
        (20.0, 120.0, 500.0, 1_500.0, 61_985.0, 1.1),
    ]
    for elapsed, tas, altitude, distance, mass, load_factor in samples:
        state.updateAircraftStateVector(
            elapsed, tas, altitude, distance, 5_000.0 - distance, mass, 3.0,
            50_000.0, 20_000.0, mass * 9.80665 * load_factor, False,
        )

    rows = list(_state_rows(state))
    times = [row[0] for row in rows]
    distances = [row[1][2] for row in rows]
    masses = [row[1][4] for row in rows]
    loads = [row[1][8] / (row[1][4] * 9.80665) for row in rows]

    assert all(math.isfinite(value) for _, values in rows for value in values)
    assert times == sorted(times) and len(times) == len(set(times))
    assert distances == sorted(distances)
    assert masses == sorted(masses, reverse=True)
    assert all(0.0 <= load <= 2.5 for load in loads)


def test_synthetic_graph_preserves_leg_boundaries(synthetic_trajectory):
    assert synthetic_trajectory.getNumberOfVertices() == 3
    assert synthetic_trajectory.getNumberOfEdges() == 2
    assert [edge.getTail().getName() for edge in synthetic_trajectory.getEdges()] == [
        "DEPARTURE", "TOP-OF-CLIMB"
    ]
    assert [edge.getHead().getName() for edge in synthetic_trajectory.getEdges()] == [
        "TOP-OF-CLIMB", "ARRIVAL"
    ]
    assert synthetic_trajectory.getLengthMeters() == pytest.approx(
        sum(edge.getDistanceTailHeadMeters() for edge in synthetic_trajectory.getEdges())
    )


def test_headwind_and_tailwind_change_ground_speed():
    tas = 100.0
    still_air = GroundSpeed(Wind(0.0, 0.0)).computeGroundSpeedMetersPerSecond(tas, 0.0)
    headwind = GroundSpeed(Wind(20.0, 0.0)).computeGroundSpeedMetersPerSecond(tas, 0.0)
    tailwind = GroundSpeed(Wind(20.0, 180.0)).computeGroundSpeedMetersPerSecond(tas, 0.0)
    assert headwind < still_air < tailwind


def test_supported_speed_and_level_constraints_are_parsed():
    found, level, speed = analyseConstraint(2, "N0450F080")
    assert found
    assert speed.targetSpeedKnots == 450.0
    assert level.targetLevelMeters == pytest.approx(8_000.0 * 0.3048)


def test_malformed_constraints_and_coordinates_are_rejected_or_ignored():
    assert analyseConstraint(1, "N04X0") == (False, None, None)
    with pytest.raises(AssertionError):
        WayPoint("INVALID", 91.0, 0.0)


def test_unknown_route_fix_is_a_hard_error():
    with pytest.raises(UnknownWaypointError, match="unknown waypoint"):
        FlightPlan("ADEP/LFBO/32R-ZZNOTFIX-ADES/LFPO/02")


def test_synthetic_end_to_end_outputs_are_created(synthetic_trajectory, tmp_path, monkeypatch):
    monkeypatch.setenv("AIRCRAFT_TRAJECTORY_OUTPUT_DIR", str(tmp_path))
    synthetic_trajectory.createKmlOutputFile()
    synthetic_trajectory.createXlsxOutputFile()

    files = list(tmp_path.iterdir())
    assert len([path for path in files if path.suffix == ".kml"]) == 1
    assert len([path for path in files if path.suffix == ".xlsx"]) == 1
    assert all(path.stat().st_size > 0 for path in files)
