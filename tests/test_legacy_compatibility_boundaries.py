from __future__ import annotations

import json
from dataclasses import asdict

import pytest
from Home.BadaAircraftPerformance.BadaAircraftConfigurationFile import (
    LEGACY_DISTANCE_TOLERANCE_METERS,
)
from Home.BadaAircraftPerformance.BadaAircraftStateVectorFile import (
    StateVector,
)
from Home.BadaAircraftPerformance.BadaPhysicsFile import compute_load_factor
from Home.Environment.Atmosphere import Atmosphere
from Home.Guidance.ConstraintsFile import ConstraintUnreachableError, LevelConstraint
from Home.Guidance.FlightPathFile import FlightPath
from Home.Guidance.SimulationResultFile import TrajectorySample


def test_state_metadata_keeps_legacy_ten_values_and_canonical_json_roundtrip():
    state = StateVector("A320", Atmosphere())
    state.updateAircraftStateVector(
        1.0, 90.0, 1000.0, 10.0, 20.0, 60000.0, -3.0, 1000.0,
        900.0, 588399.0, False, gravityMetersPerSquareSecond=9.80665,
        loadFactor=1.0, flightPathAngleEvaluationDegrees=-3.0,
        diagnosticEvaluationPoint="step-start",
        pressureAltitudeGeopotentialMeters=999.84)
    sample = state.aircraftStateSamples[-1]
    assert len(next(iter(sample.values()))) == 10
    assert sample.gravityMetersPerSquareSecond == pytest.approx(9.80665)
    assert sample.loadFactor == pytest.approx(1.0)
    trajectory = TrajectorySample(
        "FIX", 1.0, 44.0, 2.0, 1000.0, gravityMetersPerSquareSecond=9.80665,
        loadFactor=1.0, flightPathAngleEvaluationDegrees=-3.0,
        diagnosticEvaluationPoint="step-start")
    assert json.loads(json.dumps(asdict(trajectory)))["diagnosticEvaluationPoint"] == "step-start"


def test_legacy_xlsx_load_factor_fallback_uses_standard_gravity(monkeypatch):
    captured = []
    class Output:
        def __init__(self, *_args): pass
        def writeHeaders(self, _headers): pass
        def writeFifteenFloatValues(self, *values): captured.append(values)
        def close(self): pass
    monkeypatch.setattr(
        "Home.BadaAircraftPerformance.BadaAircraftStateVectorFile.XlsxOutput", Output)
    state = StateVector("A320", Atmosphere())
    state.updateAircraftStateVector(
        1.0, 90.0, 1000.0, 10.0, 20.0, 60000.0, 0.0, 1000.0,
        900.0, 588399.0, False)
    state.createStateVectorHistoryFile("legacy")
    assert captured[0][-1] == pytest.approx(
        compute_load_factor(588399.0, 60000.0))


def test_flight_path_constraints_use_pressure_datum_and_fail_closed():
    sample = TrajectorySample(
        "FIX", 1.0, 44.0, 2.0, 3048.0,
        pressureAltitudeGeopotentialMeters=6096.0)
    level = LevelConstraint(0, 200, "FL", "FIX")
    aircraft = type("Aircraft", (), {
        "canonicalTrajectorySamples": [sample],
        "atmosphere": Atmosphere(),
        "lastTerminationReason": None,
        "getAircraftInitialMassKilograms": lambda self: 60000.0,
        "getAircraftCurrentMassKilograms": lambda self: 59900.0,
    })()
    path = object.__new__(FlightPath)
    path.aircraft = aircraft
    path.constraintsList = [{"fixName": "FIX", "level": level, "speed": None}]
    path.getFlightType = lambda: "domestic"
    result = path._buildSimulationResult(True)
    assert result.constraintEvaluations[0].satisfied
    aircraft.canonicalTrajectorySamples = [TrajectorySample("FIX", 1.0, 44.0, 2.0, 6096.0)]
    with pytest.raises(ConstraintUnreachableError, match="missing pressure"):
        path._buildSimulationResult(True)


@pytest.mark.parametrize("distance", [0.0, -1.0, LEGACY_DISTANCE_TOLERANCE_METERS / 2.0])
def test_legacy_descent_deceleration_rejects_nonpositive_distance(distance):
    configuration = object.__new__(__import__(
        "Home.BadaAircraftPerformance.BadaAircraftConfigurationFile",
        fromlist=["AircraftConfiguration"]).AircraftConfiguration)
    configuration.computeApproachStallSpeedCasKnots = lambda *_args: 100.0
    configuration.atmosphere = type("Atmosphere", (), {
        "cas2tas": lambda self, **kwargs: kwargs["cas"]})()
    position = type("Position", (), {
        "getAltitudeMeanSeaLevelMeters": lambda self: 1000.0,
        "getDistanceMetersTo": lambda self, _point: distance})()
    configuration.approachWayPoint = object()
    with pytest.raises(ValueError, match="positive remaining distance"):
        configuration.computeDescentDecelerationMeterPerSquareSeconds(
            100.0, position, distance, distance)


def test_large_dt_ground_distance_bound_retries_atomically():
    from Home.Guidance.WayPointFile import WayPoint
    from Home.Simulation.physics import PhysicsConfig
    from test_physics_config import _synthetic_legacy_aircraft

    aircraft = _synthetic_legacy_aircraft()
    aircraft.physics_config = PhysicsConfig(event_tolerance_meters=1.0e-6)
    initial_history_length = len(aircraft.StateVector.aircraftStateHistory)
    ended, distance, _altitude = aircraft.fly(
        0.0, 100.0, 10_000.0, WayPoint("P", 0.0, 0.0, 3_000.0),
        10_000.0, maximumGroundDistanceMeters=25.0,
        boundaryEventId="test.distance-boundary")
    assert ended is False
    assert 0.0 <= distance <= 25.0 + 1.0e-6
    assert len(aircraft.StateVector.aircraftStateHistory) == initial_history_length + 1
    assert aircraft.lastFlyDeltaTimeSeconds < 100.0
    assert any(event.kind == "test.distance-boundary"
               for event in aircraft.StateVector.aircraftStateHistory[-1].events)


def test_constraint_below_stall_is_rejected_before_mutation():
    from Home.Guidance.ConstraintsFile import ConstraintUnreachableError
    from test_physics_config import _synthetic_legacy_aircraft

    aircraft = _synthetic_legacy_aircraft()
    aircraft.aircraftCurrentConfiguration = "descent"
    aircraft.computeStallSpeedCasKnots = lambda *_args: 200.0
    with pytest.raises(ConstraintUnreachableError, match="stall boundary"):
        aircraft.setConstraintTrueAirSpeed(1.0)
    assert getattr(aircraft, "constraintTargetTrueAirSpeedMetersSecond", None) is None


def test_legacy_fly_saves_lift_gravity_and_consistent_load_factor():
    from Home.Guidance.WayPointFile import WayPoint
    from test_physics_config import _synthetic_legacy_aircraft

    aircraft = _synthetic_legacy_aircraft()
    aircraft.fly(
        0.0, 1.0, 10_000.0, WayPoint("P", 0.0, 0.0, 3_000.0), 10_000.0)
    sample = aircraft.StateVector.aircraftStateHistory[-1]
    assert sample.diagnosticEvaluationPoint == "step-start"
    assert sample.gravityMetersPerSquareSecond is not None
    assert sample.loadFactor == pytest.approx(compute_load_factor(
        sample.liftNewtons, sample.aircraftMassKilograms,
        sample.gravityMetersPerSquareSecond))
    assert sample.pressureAltitudeGeopotentialMeters != pytest.approx(
        sample.altitudeMeanSeaLevelMeters)


def test_landing_step_does_not_commit_below_stall_cas():
    from Home.Guidance.WayPointFile import WayPoint
    from test_physics_config import _synthetic_legacy_aircraft

    aircraft = _synthetic_legacy_aircraft()
    aircraft.aircraftCurrentConfiguration = "landing"
    aircraft.arrivalRunWayTouchDownWayPoint = WayPoint("TD", 0.0, 1.0, 100.0)
    aircraft.computeLandingDecelerationMeterPerSquareSeconds = (
        lambda *_args, **_kwargs: -1000.0)
    aircraft.computeStallSpeedCasKnots = lambda *_args: 100.0
    history_length = len(aircraft.StateVector.aircraftStateHistory)
    with pytest.raises(ValueError, match="below the .*stall boundary"):
        aircraft.fly(
            0.0, 1.0, 10_000.0, WayPoint("P", 0.0, 0.0, 3_000.0),
            10_000.0)
    assert len(aircraft.StateVector.aircraftStateHistory) == history_length
    assert aircraft.getCurrentTrueAirSpeedMetersSecond() == pytest.approx(100.0)


def test_pressure_level_controller_fails_closed_before_generic_msl_setter():
    from Home.Guidance.ConstraintsFile import ConstraintController

    class Aircraft:
        maximumConstraintAcceleration = 2.0
        maximumConstraintVerticalSpeed = 1000.0
        currentPressureAltitudeMeters = 1000.0
        def getCurrentTrueAirSpeedMetersSecond(self): return 100.0
        def getCurrentAltitudeSeaLevelMeters(self): return 1000.0
        def setConstraintAltitude(self, _value): pytest.fail("generic MSL setter called")

    level = LevelConstraint(0, 40, "FL", "FIX")
    with pytest.raises(ConstraintUnreachableError, match="generic geometric-MSL"):
        ConstraintController().prepareLeg(
            Aircraft(), {"level": level, "speed": None}, 100_000.0)


def test_target_altitude_recomputes_pressure_and_stall_uses_final_height():
    from Home.Environment.AtmosphereModel import geometric_to_geopotential
    from Home.Guidance.WayPointFile import WayPoint
    from test_physics_config import _synthetic_legacy_aircraft

    aircraft = _synthetic_legacy_aircraft()
    aircraft.aircraftCurrentConfiguration = "descent"
    aircraft.constraintTargetAltitudeMeters = 2500.0
    aircraft.constraintTargetTrueAirSpeedMetersSecond = 90.0
    seen_altitudes = []
    original = aircraft.atmosphere.tas2cas
    def tas2cas(*args, **kwargs):
        seen_altitudes.append(kwargs["altitude"])
        return original(*args, **kwargs)
    aircraft.atmosphere.tas2cas = tas2cas
    aircraft.computeStallSpeedCasKnots = lambda *_args: 1.0
    aircraft.approachWayPoint = WayPoint("APP", 0.0, 1.0, 2000.0)
    aircraft.computeDescentDecelerationMeterPerSquareSeconds = (
        lambda *_args, **_kwargs: 0.0)
    aircraft.fly(
        0.0, 100.0, 10_000.0, WayPoint("P", 0.0, 0.0, 3000.0), 10_000.0)
    sample = aircraft.StateVector.aircraftStateHistory[-1]
    assert sample.altitudeMeanSeaLevelMeters == pytest.approx(2500.0)
    assert sample.pressureAltitudeGeopotentialMeters == pytest.approx(
        geometric_to_geopotential(2500.0))
    assert 2500.0 in seen_altitudes


@pytest.mark.parametrize(("wind_direction", "expected_ground_speed"), [
    (270.0, 120.0),
    (90.0, 80.0),
])
def test_wind_ground_distance_drives_internal_descent_geometry(
        wind_direction, expected_ground_speed):
    from Home.Environment.GroundSpeedWind import Wind
    from Home.Guidance.WayPointFile import WayPoint
    from test_physics_config import _synthetic_legacy_aircraft

    aircraft = _synthetic_legacy_aircraft()
    aircraft.aircraftCurrentConfiguration = "descent"
    aircraft.approachWayPoint = WayPoint("APP", 0.0, 1.0, 2000.0)
    aircraft.computeDescentDecelerationMeterPerSquareSeconds = (
        lambda *_args, **_kwargs: 0.0)
    aircraft.computeStallSpeedCasKnots = lambda *_args: 1.0
    start = WayPoint("P", 0.0, 0.0, 3000.0)
    _ended, distance, altitude = aircraft.fly(
        0.0, 1.0, 10_000.0, start, 10_000.0,
        wind=Wind(20.0, wind_direction), targetTrackDegrees=90.0,
        maximumGroundDistanceMeters=10_000.0)
    expected_slope = (2000.0 - 20.0 - 3000.0) / 10_000.0
    assert distance == pytest.approx(expected_ground_speed)
    assert altitude - 3000.0 == pytest.approx(expected_slope * distance)


def test_windy_bound_uses_same_ground_speed_without_wrapper_override():
    from Home.Environment.GroundSpeedWind import Wind
    from Home.Guidance.WayPointFile import WayPoint
    from test_physics_config import _synthetic_legacy_aircraft

    aircraft = _synthetic_legacy_aircraft()
    _ended, distance, _altitude = aircraft.fly(
        0.0, 100.0, 10_000.0, WayPoint("P", 0.0, 0.0, 3000.0), 10_000.0,
        wind=Wind(20.0, 270.0), targetTrackDegrees=90.0,
        maximumGroundDistanceMeters=25.0)
    assert distance <= 25.0 + aircraft.physics_config.event_tolerance_meters
    assert aircraft.lastFlyDeltaTimeSeconds == pytest.approx(25.0 / 120.0)


def test_legacy_diagnostics_use_step_start_mass_and_fpa():
    from Home.Guidance.WayPointFile import WayPoint
    from test_physics_config import _synthetic_legacy_aircraft

    aircraft = _synthetic_legacy_aircraft()
    initial = aircraft.StateVector.aircraftStateHistory[-1]
    next(iter(initial.values()))[5] = -4.0
    step_start_mass = aircraft.aircraftMass.getCurrentMassKilograms()
    aircraft.engine.computeFuelFlowKilograms = lambda *_args, **_kwargs: 10.0
    aircraft.fly(
        0.0, 1.0, 10_000.0, WayPoint("P", 0.0, 0.0, 3000.0), 10_000.0)
    sample = aircraft.StateVector.aircraftStateHistory[-1]
    assert sample.aircraftMassKilograms < step_start_mass
    assert sample.flightPathAngleEvaluationDegrees == pytest.approx(-4.0)
    assert sample.loadFactor == pytest.approx(compute_load_factor(
        sample.liftNewtons, step_start_mass, sample.gravityMetersPerSquareSecond))
