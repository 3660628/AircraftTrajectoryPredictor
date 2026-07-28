from dataclasses import FrozenInstanceError

import pytest
from Home.UAS import (
    BatteryState,
    BoxGeofence,
    ControlCommand,
    Corridor,
    CoulombOcvBattery,
    CylinderObstacle,
    DirectToGuidance,
    FixedWing3DOF,
    FlatTerrain,
    GaussMarkovGust,
    GridTerrain,
    Mission,
    Multirotor3DOF,
    RunnerConfig,
    StaticEnvironment,
    TerminationReason,
    UASRunner,
    Vector3,
    VehicleModel,
    VehicleState,
    WaypointMission,
)


def initial(charge=10000, up=20):
    return VehicleState(0, Vector3(0, 0, up), Vector3(0, 0, 0), 2, BatteryState(charge))


def system(vehicle=None, target=Vector3(100, 0, 20), **kwargs):
    battery = CoulombOcvBattery(10000, 12, 16.8, 0.05, 11)
    return UASRunner(
        vehicle or Multirotor3DOF(),
        DirectToGuidance(target, 10),
        WaypointMission((target,), 1),
        battery,
        StaticEnvironment(FlatTerrain()),
        **kwargs,
    )


def test_immutable_si_validation_and_contracts():
    with pytest.raises(FrozenInstanceError):
        initial().mass_kg = 3
    with pytest.raises(ValueError):
        Vector3(float("nan"), 0, 0)
    with pytest.raises(ValueError):
        ControlCommand(0, -1)
    assert isinstance(Multirotor3DOF(), VehicleModel)
    assert isinstance(WaypointMission((Vector3(0, 0, 0),)), Mission)


def test_battery_coulomb_ocv_ir():
    b = CoulombOcvBattery(3600, 12, 16, 0.1, 11)
    s = initial(1800)
    assert b.open_circuit_voltage_v(s.battery) == 14
    current = b.current_a(s.battery, 100)
    out = b.draw(s, 100, 2)
    assert out.battery.charge_c == pytest.approx(1800 - 2 * current)
    assert b.loaded_voltage_v(s.battery, 100) < 14
    with pytest.raises(ValueError):
        b.current_a(s.battery, 10000)


def test_grid_bilinear_and_bounds():
    g = GridTerrain((0, 10), (0, 10), ((0, 10), (10, 20)))
    assert g.elevation(5, 5) == pytest.approx(10)
    with pytest.raises(ValueError):
        g.elevation(-1, 5)


def test_seeded_gauss_markov_is_repeatable():
    a = GaussMarkovGust(2, 5, 42)
    b = GaussMarkovGust(2, 5, 42)
    assert [a.step(0.1) for _ in range(5)] == [b.step(0.1) for _ in range(5)]


def test_fixed_wing_and_multirotor_reference_steps():
    env = StaticEnvironment(FlatTerrain(), Vector3(1, 0, 0)).sample(Vector3(0, 0, 20), 0)
    fw = FixedWing3DOF().step(initial(), ControlCommand(0, 12, 1, 0.5), env, 1)
    mr = Multirotor3DOF().step(initial(), ControlCommand(0, 5, 0, 0.5), env, 1)
    assert fw.state.position_enu_m.east > 12 and fw.state.position_enu_m.up == 21
    assert mr.state.position_enu_m == Vector3(6, 0, 20)
    assert fw.power_w > 0 and mr.power_w > 0


def test_corridor_geofence_and_swept_collision():
    corridor = Corridor((Vector3(0, 0, 20), Vector3(100, 0, 20)), 5)
    assert corridor.contains(Vector3(50, 4, 20))
    assert not corridor.contains(Vector3(50, 6, 20))
    fence = BoxGeofence(Vector3(0, -10, 0), Vector3(100, 10, 50))
    assert fence.contains(Vector3(1, 0, 20))
    assert not fence.contains(Vector3(-1, 0, 20))
    obstacle = CylinderObstacle(Vector3(5, 0, 0), 1, 0, 30)
    assert obstacle.intersects_segment(Vector3(0, 0, 20), Vector3(10, 0, 20))
    slanted = CylinderObstacle(Vector3(5, 0, 0), 1, 4, 6)
    assert slanted.intersects_segment(Vector3(0, 0, 0), Vector3(10, 0, 10))
    assert not slanted.intersects_segment(Vector3(0, 0, 10), Vector3(10, 0, 20))


def test_runner_is_deterministic_and_exact_at_deadline():
    a = system().run(initial(), RunnerConfig(0.3, 1))
    b = system().run(initial(), RunnerConfig(0.3, 1))
    assert a == b and a.termination_reason is TerminationReason.MAX_DURATION
    assert a.final_state.time_s == pytest.approx(1)


def test_runner_reports_mission_obstacle_geofence_terrain_energy():
    assert (
        system(target=Vector3(0, 0, 20)).run(initial(), RunnerConfig(1, 2)).termination_reason
        is TerminationReason.MISSION_COMPLETE
    )
    obstacle = CylinderObstacle(Vector3(5, 0, 0), 1, 0, 30)
    assert (
        system(obstacles=(obstacle,)).run(initial(), RunnerConfig(1, 2)).termination_reason
        is TerminationReason.OBSTACLE_COLLISION
    )
    fence = BoxGeofence(Vector3(-1, -1, 0), Vector3(2, 1, 40))
    assert (
        system(geofence=fence).run(initial(), RunnerConfig(1, 2)).termination_reason
        is TerminationReason.GEOFENCE_VIOLATION
    )
    assert (
        system(target=Vector3(10, 0, -1))
        .run(initial(up=0.1), RunnerConfig(1, 2))
        .termination_reason
        is TerminationReason.TERRAIN_COLLISION
    )
    assert (
        system().run(initial(charge=0), RunnerConfig(1, 2)).termination_reason
        is TerminationReason.ENERGY_DEPLETED
    )


def test_runner_rejects_candidate_atomically_on_collision():
    obstacle = CylinderObstacle(Vector3(5, 0, 0), 1, 0, 30)
    result = system(obstacles=(obstacle,)).run(initial(), RunnerConfig(1, 2))
    assert len(result.states) == 1 and result.final_state.time_s == 0


def test_runner_visits_all_waypoints_in_order():
    mission = WaypointMission((Vector3(10, 0, 20), Vector3(10, 10, 20), Vector3(20, 10, 20)), 1)
    runner = UASRunner(Multirotor3DOF(), __import__("Home.UAS", fromlist=["WaypointGuidance"]).WaypointGuidance(mission, 5), mission, CoulombOcvBattery(10000, 12, 16.8, .05, 11), StaticEnvironment(FlatTerrain()))
    result = runner.run(initial(), RunnerConfig(.2, 20))
    assert result.termination_reason is TerminationReason.MISSION_COMPLETE
    assert mission.reached_waypoint_count == 3
    positions = [state.position_enu_m for state in result.states]
    assert any((position - Vector3(10, 0, 20)).norm <= 1 for position in positions)
    assert any((position - Vector3(10, 10, 20)).norm <= 1 for position in positions)


def test_runner_locates_low_battery_crossing_continuously():
    result = system().run(
        initial(charge=1001),
        RunnerConfig(1, 2, low_battery_charge_c=1000, low_battery_soc=None),
    )
    assert result.termination_reason is TerminationReason.LOW_BATTERY
    assert result.final_state.battery.charge_c == pytest.approx(1000)
    assert 0 < result.final_state.time_s < 1


def test_runner_initial_threshold_is_zero_step_and_soc_boundary_is_inclusive():
    result = system().run(initial(charge=1000), RunnerConfig(1, 2))
    assert result.termination_reason is TerminationReason.LOW_BATTERY
    assert result.final_state.time_s == 0
    with pytest.raises(ValueError, match="mutually exclusive"):
        RunnerConfig(1, 2, low_battery_soc=0.1, low_battery_charge_c=100)
