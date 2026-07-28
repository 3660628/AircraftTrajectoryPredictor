import pytest
from Home.UAS.SixDOF.collision import AABB, Sphere, VehicleBounds, swept_collision
from Home.UAS.SixDOF.estimators import ComplementaryEstimator, StateEstimate
from Home.UAS.SixDOF.events import SafetyEvent, select_event
from Home.UAS.SixDOF.mission import MissionManager, MissionPhase
from Home.UAS.SixDOF.scheduler import MultiRateScheduler, RateConfig
from Home.UAS.SixDOF.sensors import GNSSSensor, SensorConfig
from Home.UAS.SixDOF.types import SixDOFState
from Home.UAS.SixDOF.wind import FrozenGaussMarkovWind


def truth():
    return SixDOFState(0, (0, 0, 20), (0, 0, 0), (1, 0, 0, 0), (0, 0, 0), battery_charge_c=100)


def test_scheduler_integer_rates_zoh_and_rollback():
    scheduler = MultiRateScheduler(
        RateConfig(
            base_hz=100,
            mission_hz=2,
            guidance_hz=10,
            position_hz=20,
            attitude_hz=100,
            sensors_hz=50,
            estimator_hz=50,
            output_hz=10,
        )
    )
    value = scheduler.sample("mission", lambda: 1)
    checkpoint = scheduler.checkpoint()
    scheduler.advance()
    assert scheduler.sample("mission", lambda: 2) == value
    scheduler.rollback(checkpoint)
    assert scheduler.tick == 0
    with pytest.raises(ValueError):
        RateConfig(base_hz=100, mission_hz=3)


def test_sensor_randomness_is_call_order_independent():
    config = SensorConfig(10, white_noise_std=(1,) * 6, random_walk_std=(0.1,) * 6)
    a = GNSSSensor("gnss", config, 42)
    b = GNSSSensor("gnss", config, 42)
    env = object()
    second = a.measure(truth(), env, 2, 0.1)
    b.measure(truth(), env, 0, 0.1)
    b.measure(truth(), env, 1, 0.1)
    assert second == b.measure(truth(), env, 2, 0.1)


def test_sensor_estimator_forbids_truth_bypass():
    estimate = StateEstimate(0, (0, 0, 0), (0, 0, 0), (1, 0, 0, 0), (0, 0, 0))
    with pytest.raises(ValueError):
        ComplementaryEstimator(estimate).update({}, 0.1, truth=truth())


def test_mission_waypoint_crossing_and_return_states():
    mission = MissionManager(
        ((10, 0, 20),), acceptance_radius_m=1, takeoff_altitude_m=10, home_enu_m=(0, 0, 0)
    )
    mission.update((0, 0, 20))
    assert mission.phase is MissionPhase.CRUISE
    mission.update((9.5, 0, 20))
    assert mission.phase is MissionPhase.RETURN
    mission.update((0, 0, 10))
    assert mission.phase is MissionPhase.LANDING


def test_swept_collision_does_not_tunnel():
    hit = swept_collision((-10, 0, 2), (10, 0, 2), VehicleBounds(0.5), Sphere((0, 0, 2), 1))
    assert hit and 0 < hit.fraction < 1
    assert swept_collision(
        (-10, 0, 2), (10, 0, 2), VehicleBounds(0.5), AABB((-1, -1, 1), (1, 1, 3))
    )


def test_event_priority_at_same_terminal_time():
    chosen = select_event(
        (SafetyEvent("max_time", 1, 1), SafetyEvent("collision", 1, 1), SafetyEvent("low_battery", 1, 1))
    )
    assert chosen.kind == "collision"


def test_wind_only_advances_on_commit():
    wind = FrozenGaussMarkovWind(sigma_mps=(1, 1, 1), seed=3)
    checkpoint = wind.checkpoint()
    assert wind.sample() == wind.sample()
    wind.rollback(checkpoint)
    assert wind.accepted_index == 0
    wind.commit(0.1)
    assert wind.accepted_index == 1


def test_energy_event_is_continuous_and_collision_wins_simultaneous_tie():
    from Home.UAS.SixDOF.events import EventDetector
    from Home.UAS.SixDOF.types import SixDOFState

    start = SixDOFState(0, (0, 0, 2), (0, 0, 0), (1, 0, 0, 0), (0, 0, 0), battery_charge_c=2)
    end = SixDOFState(1, (0, 0, 2), (0, 0, 0), (1, 0, 0, 0), (0, 0, 0), battery_charge_c=0)
    energy = EventDetector(energy_min_charge_c=1).candidates(start, end)[0]
    assert energy.kind == "low_battery" and energy.time_s == pytest.approx(0.5)
    collision = SafetyEvent("collision", 0.5, 0.5)
    assert select_event((energy, collision)).kind == "collision"


def test_initial_empty_energy_event_is_zero_step():
    from Home.UAS.SixDOF.events import EventDetector
    from Home.UAS.SixDOF.types import SixDOFState

    state = SixDOFState(0, (0, 0, 2), (0, 0, 0), (1, 0, 0, 0), (0, 0, 0), battery_charge_c=0)
    event = EventDetector(energy_min_charge_c=0).candidates(state, state)[0]
    assert event.kind == "energy_depleted" and event.fraction == 0
