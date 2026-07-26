from pathlib import Path

import pytest
from Home.BadaAircraftPerformance.BadaAircraftFile import BadaAircraft
from Home.Environment.Atmosphere import Atmosphere
from Home.Environment.Earth import Earth
from Home.Environment.GroundSpeedWind import Wind
from Home.Guidance.WayPointFile import WayPoint
from Home.Simulation.physics import PhysicsConfig

pytestmark = [pytest.mark.local_bada, pytest.mark.licensed_data]


PHASES = [
    "departure-ground-run", "take-off", "initial-climb", "climb", "cruise",
    "descent", "approach", "landing", "arrival-ground-run",
]


def _mission(dt=2.0):
    root = Path(__file__).parents[2] / "FlightDynamics/Home/Bada381DataFiles"
    aircraft = BadaAircraft(
        "A320", "A320 corrected mission", str(root / "A320__.OPF"),
        Atmosphere(), Earth(), physics_config=PhysicsConfig(mode="corrected"))
    aircraft.setAircraftMassKilograms(62_000.0)
    aircraft.setTargetCruiseFlightLevel(50.0, 0.0)
    aircraft.setTargetCruiseMach(0.70)
    aircraft.departureAirportAltitudeMSLmeters = 0.0
    aircraft.approachWayPoint = WayPoint("APP", 0.0, 1.0, 1_000.0)
    aircraft.arrivalRunWayTouchDownWayPoint = WayPoint("TD", 0.0, 2.0, 0.0)
    aircraft.initStateVector(0.0, 0.1, 0.0)
    position = WayPoint("P", 45.0, 0.0, 0.0)
    elapsed = 0.0
    seen = []
    for _ in range(20_000):
        if not seen or seen[-1] != aircraft.aircraftCurrentConfiguration:
            seen.append(aircraft.aircraftCurrentConfiguration)
        remaining = max(1.0, 300_000.0 - aircraft.StateVector.getCurrentDistanceFlownMeters())
        ended, distance, altitude = aircraft.fly(
            elapsed, dt, remaining, position, remaining,
            wind=Wind(), targetTrackDegrees=90.0)
        elapsed += aircraft.lastFlyDeltaTimeSeconds
        position = position.getWayPointAtDistanceBearing("", distance, 90.0)
        position.setAltitudeMeanSeaLevelMeters(altitude)
        if ended:
            break
    else:
        pytest.fail("corrected synthetic A320 mission did not terminate")
    return aircraft, seen, elapsed


def test_real_opf_apf_corrected_mission_covers_all_standard_phases_without_legacy(monkeypatch):
    monkeypatch.setattr(
        BadaAircraft, "_fly_legacy",
        lambda *_args, **_kwargs: pytest.fail("corrected mission called legacy fly"))
    aircraft, seen, _ = _mission()
    assert seen == PHASES
    samples = aircraft.StateVector.aircraftStateHistory
    assert all(sample.kernelImplementation == "corrected" for sample in samples)
    assert all(sample.aircraftMassKilograms > aircraft.getMinimumMassKilograms()
               for sample in samples)
    assert all(sample.trueAirSpeedMetersPerSecond > 0.0 for sample in samples)
    assert all(b.totalDistanceFlownMeters >= a.totalDistanceFlownMeters
               for a, b in zip(samples, samples[1:]))
    assert aircraft.getAircraftCurrentMassKilograms() < 62_000.0
    event_ids = {event.kind for sample in samples for event in sample.events}
    assert {"liftoff", "initial-climb", "clean-climb", "top-of-climb",
            "top-of-descent", "approach-configuration", "landing-configuration",
            "touchdown", "taxi-stop"} <= event_ids


def test_corrected_full_mission_has_stable_dt_refinement():
    coarse, coarse_phases, coarse_time = _mission(4.0)
    fine, fine_phases, fine_time = _mission(2.0)
    assert coarse_phases == fine_phases == PHASES
    assert abs(coarse_time - fine_time) < 20.0
    assert abs(coarse.getAircraftCurrentMassKilograms() -
               fine.getAircraftCurrentMassKilograms()) < 20.0
