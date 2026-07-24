"""Product adapter from the UAS reference model to stable simulation results."""

from __future__ import annotations

import math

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
    points = tuple(_vector(item) for item in config.waypoints)
    initial_charge = config.battery_capacity_c if config.initial_charge_c is None else config.initial_charge_c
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
        0.0, _vector(config.initial_position), Vector3(0.0, 0.0, 0.0), config.mass_kg,
        BatteryState(initial_charge),
    )
    outcome = runner.run(initial, RunnerConfig(request.time_step_seconds, config.max_duration_s))
    samples = tuple(_sample(index, state) for index, state in enumerate(outcome.states))
    distance = sum(
        (b.position_enu_m - a.position_enu_m).norm
        for a, b in zip(outcome.states, outcome.states[1:])
    )
    energy_used = sum(
        battery.open_circuit_voltage_v(a.battery) * max(0.0, a.battery.charge_c - b.battery.charge_c)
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
        finalBatteryStateOfCharge=(outcome.final_state.battery.charge_c / config.battery_capacity_c),
    )


def _vector(point):
    return Vector3(point.east_m, point.north_m, point.up_m)


def _sample(index: int, state: VehicleState) -> TrajectorySample:
    # Local teaching frame anchored at (0°, 0°); ENU offsets map deterministically to WGS84 display.
    latitude = state.position_enu_m.north / 111_320.0
    longitude = state.position_enu_m.east / 111_320.0
    velocity = state.velocity_enu_mps
    speed = velocity.norm
    track = math.degrees(math.atan2(velocity.east, velocity.north)) % 360 if speed else None
    return TrajectorySample(
        name=f"UAS-{index:05d}", elapsedTimeSeconds=state.time_s,
        latitudeDegrees=latitude, longitudeDegrees=longitude,
        altitudeMeters=state.position_enu_m.up,
        trueAirSpeedMetersPerSecond=speed, groundSpeedMetersPerSecond=speed,
        groundTrackDegrees=track,
    )
