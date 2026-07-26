"""Product adapter from the UAS reference model to stable simulation results."""

from __future__ import annotations

import math

import numpy as np

from Home.Guidance.SimulationResultFile import SimulationResult, TrajectorySample
from Home.UAS import (
    BatteryState,
    BoxGeofence,
    CoulombOcvBattery,
    CylinderObstacle,
    FixedWing3DOF,
    FlatTerrain,
    Multirotor3DOF,
    RunnerConfig,
    StaticEnvironment,
    UASRunner,
    Vector3,
    VehicleState,
    WaypointGuidance,
    WaypointMission,
)

from .models import SimulationRequest


def compute_uas(request: SimulationRequest) -> SimulationResult:
    config = request.uas
    if config is None:
        raise ValueError("UAS configuration is required")
    if config.dynamics == "six_dof_v1":
        return _compute_six_dof(request, config)
    points = tuple(_vector(item) for item in config.waypoints)
    initial_charge = (
        config.battery_capacity_c if config.initial_charge_c is None else config.initial_charge_c
    )
    battery = CoulombOcvBattery(config.battery_capacity_c, 12.0, 16.8, 0.05, 11.0)
    vehicle = FixedWing3DOF() if config.vehicle_type == "fixed-wing" else Multirotor3DOF()
    environment = StaticEnvironment(
        FlatTerrain(config.terrain_elevation_m),
        Vector3(config.wind_east_mps, config.wind_north_mps, 0.0),
    )
    geofence = None
    if config.geofence_min is not None and config.geofence_max is not None:
        geofence = BoxGeofence(_vector(config.geofence_min), _vector(config.geofence_max))
    mission = WaypointMission(points, config.acceptance_radius_m)
    runner = UASRunner(
        vehicle=vehicle,
        guidance=WaypointGuidance(mission, config.speed_mps),
        mission=mission,
        energy=battery,
        environment=environment,
        geofence=geofence,
        obstacles=tuple(
            CylinderObstacle(_vector(item.center), item.radius_m, item.min_up_m, item.max_up_m)
            for item in config.obstacles
        ),
    )
    initial = VehicleState(
        0.0,
        _vector(config.initial_position),
        Vector3(0.0, 0.0, 0.0),
        config.mass_kg,
        BatteryState(initial_charge),
    )
    outcome = runner.run(initial, RunnerConfig(request.time_step_seconds, config.max_duration_s))
    samples = tuple(
        _sample(index, state, config.anchor) for index, state in enumerate(outcome.states)
    )
    distance = sum(
        (b.position_enu_m - a.position_enu_m).norm
        for a, b in zip(outcome.states, outcome.states[1:])
    )
    energy_used = sum(
        battery.open_circuit_voltage_v(a.battery)
        * max(0.0, a.battery.charge_c - b.battery.charge_c)
        for a, b in zip(outcome.states, outcome.states[1:])
    )
    return SimulationResult(
        completed=outcome.termination_reason.value == "mission_complete",
        flightType=f"uas-{config.vehicle_type}",
        elapsedTimeSeconds=outcome.final_state.time_s,
        distanceMeters=distance,
        initialMassKilograms=config.mass_kg,
        finalMassKilograms=config.mass_kg,
        samples=samples,
        terminationReason=outcome.termination_reason.value,
        warnings=((outcome.message,) if outcome.message else ()),
        energyUsedJoules=energy_used,
        finalBatteryStateOfCharge=(
            outcome.final_state.battery.charge_c / config.battery_capacity_c
        ),
    )


def _vector(point):
    return Vector3(point.east_m, point.north_m, point.up_m)


def _sample(index: int, state: VehicleState, anchor) -> TrajectorySample:
    latitude, longitude, altitude_msl = anchor.enu_to_wgs84(
        state.position_enu_m.east, state.position_enu_m.north, state.position_enu_m.up
    )
    velocity = state.velocity_enu_mps
    speed = velocity.norm
    track = math.degrees(math.atan2(velocity.east, velocity.north)) % 360 if speed else None
    return TrajectorySample(
        name=f"UAS-{index:05d}",
        elapsedTimeSeconds=state.time_s,
        latitudeDegrees=latitude,
        longitudeDegrees=longitude,
        altitudeMeters=altitude_msl,
        trueAirSpeedMetersPerSecond=speed,
        groundSpeedMetersPerSecond=speed,
        groundTrackDegrees=track,
    )


def _compute_six_dof(request, config):
    from Home.UAS.SixDOF.collision import Cylinder, Terrain, VehicleBounds
    from Home.UAS.SixDOF.controllers import CascadedController
    from Home.UAS.SixDOF.environment import ConstantWind, Environment, FlatTerrain
    from Home.UAS.SixDOF.estimators import ComplementaryEstimator, StateEstimate, TruthEstimator
    from Home.UAS.SixDOF.events import EventDetector
    from Home.UAS.SixDOF.frames import euler_to_quaternion
    from Home.UAS.SixDOF.mission import MissionManager
    from Home.UAS.SixDOF.scheduler import MultiRateScheduler, RateConfig
    from Home.UAS.SixDOF.sensors import (
        AirspeedSensor,
        BarometerSensor,
        GNSSSensor,
        IMUSensor,
        MagnetometerSensor,
        SensorConfig,
        SensorSuite,
    )
    from Home.UAS.SixDOF.simulation import SixDOFSimulation
    from Home.UAS.SixDOF.system import BaselineControlledSystem, build_electric_quadrotor
    from Home.UAS.SixDOF.types import SixDOFState, StateLayout
    from Home.UAS.SixDOF.wind import FrozenGaussMarkovWind

    from .platforms import resolve_request_platform

    resolved = resolve_request_platform(request, instantiate=True)
    parameters = resolved.model
    rigid = parameters.rigid_body
    vehicle_type = "quadrotor" if config.vehicle_type == "multirotor" else "fixed_wing"
    environment = Environment(
        wind=ConstantWind((config.wind_east_mps, config.wind_north_mps, 0)),
        terrain=FlatTerrain(config.terrain_elevation_m),
    )
    # Environment owns mean wind; the frozen stochastic process contributes gust only.
    wind = FrozenGaussMarkovWind(seed=request.seed)
    rates = RateConfig()
    sensor_config = SensorConfig(rates.sensors_hz)
    sensors = SensorSuite(
        (
            IMUSensor("imu", sensor_config, request.seed),
            MagnetometerSensor("mag", SensorConfig(20), request.seed),
            BarometerSensor("baro", SensorConfig(20), request.seed),
            GNSSSensor("gnss", SensorConfig(10), request.seed),
            AirspeedSensor("airspeed", SensorConfig(20), request.seed),
        )
    )
    q = tuple(euler_to_quaternion(0, 0, 0))
    motors = (0.0,) * 4 if vehicle_type == "quadrotor" else ()
    initial_charge = (
        config.battery_capacity_c if config.initial_charge_c is None else config.initial_charge_c
    )
    initial = SixDOFState(
        0.0,
        (
            config.initial_position.east_m,
            config.initial_position.north_m,
            config.initial_position.up_m,
        ),
        (config.speed_mps, 0, 0) if vehicle_type == "fixed_wing" else (0, 0, 0),
        q,
        (0, 0, 0),
        motor_speeds_radps=motors,
        motor_currents_a=motors,
        battery_charge_c=initial_charge,
    )
    initial_estimate = StateEstimate(
        0, initial.position_enu_m, initial.velocity_ground_enu_mps, q, (0, 0, 0), config.speed_mps
    )
    estimator = (
        TruthEstimator() if config.truth_in_loop else ComplementaryEstimator(initial_estimate)
    )
    mission = MissionManager(
        tuple((p.east_m, p.north_m, p.up_m) for p in config.waypoints),
        config.speed_mps,
        config.acceptance_radius_m,
        home_enu_m=initial.position_enu_m,
    )
    if vehicle_type == "fixed_wing":
        bounds = VehicleBounds.fixed_wing()
    elif resolved.definition.platform_id == "crazyflie_2_1_public_v1" and resolved.parameters:
        records = {record.record_id: record.value for record in resolved.parameters.records}
        positions = np.asarray(records["geometry.rotor_positions_frd_m"], float)
        rotor_radius = float(records["propulsion.propeller.diameter_m"]) / 2.0
        arm_extent = float(np.max(np.linalg.norm(positions[:, :2], axis=1)))
        bounds = VehicleBounds.rotorcraft(rotor_radius, arm_extent)
    else:
        bounds = VehicleBounds.rotorcraft()
    obstacles = (Terrain(config.terrain_elevation_m),) + tuple(
        Cylinder(
            (o.center.east_m, o.center.north_m, o.center.up_m), o.radius_m, o.min_up_m, o.max_up_m
        )
        for o in config.obstacles
    )
    detector = EventDetector(
        obstacles,
        bounds,
        tuple((config.geofence_min.east_m, config.geofence_min.north_m, config.geofence_min.up_m))
        if config.geofence_min
        else None,
        tuple((config.geofence_max.east_m, config.geofence_max.north_m, config.geofence_max.up_m))
        if config.geofence_max
        else None,
        config.max_duration_s,
    )
    system = (
        build_electric_quadrotor(resolved, environment)
        if resolved.definition.platform_id == "crazyflie_2_1_public_v1"
        else BaselineControlledSystem(rigid, environment, vehicle_type)
    )
    simulation = SixDOFSimulation(
        system,
        StateLayout(0, len(motors)),
        environment,
        wind,
        sensors,
        estimator,
        mission,
        CascadedController(vehicle_type, rigid.mass_kg),
        detector,
        MultiRateScheduler(rates),
        config.truth_in_loop,
    )
    outcome = simulation.run(initial)
    samples = tuple(
        _six_sample(
            index,
            state,
            outcome.termination_reason if index == len(outcome.states) - 1 else None,
            config.anchor,
        )
        for index, state in enumerate(outcome.states)
    )
    distance = sum(
        float(np.linalg.norm(np.asarray(b.position_enu_m) - a.position_enu_m))
        for a, b in zip(outcome.states, outcome.states[1:])
    )
    final = outcome.states[-1]
    return SimulationResult(
        outcome.completed,
        f"uas-{config.vehicle_type}-six-dof",
        final.time_s,
        distance,
        rigid.mass_kg,
        rigid.mass_kg,
        samples=samples,
        terminationReason=outcome.termination_reason,
        finalBatteryStateOfCharge=final.battery_charge_c / config.battery_capacity_c,
        fullStateSamples=outcome.full_state_samples,
    )


def _six_sample(index, state, termination, anchor):
    import numpy as np

    velocity = np.asarray(state.velocity_ground_enu_mps)
    latitude, longitude, altitude_msl = anchor.enu_to_wgs84(*state.position_enu_m)
    speed = float(np.linalg.norm(velocity))
    return TrajectorySample(
        name=f"UAS6-{index:06d}",
        elapsedTimeSeconds=state.time_s,
        latitudeDegrees=latitude,
        longitudeDegrees=longitude,
        altitudeMeters=altitude_msl,
        trueAirSpeedMetersPerSecond=speed,
        groundSpeedMetersPerSecond=speed,
        groundTrackDegrees=(
            math.degrees(math.atan2(velocity[0], velocity[1])) % 360 if speed else None
        ),
        terminationReason=termination,
        kernelImplementation="six_dof_v1",
    )
