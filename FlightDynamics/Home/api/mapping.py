"""Pure mappings between API schemas and simulation domain contracts."""

from __future__ import annotations

import mimetypes
import os
from dataclasses import asdict, is_dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

from Home.api.schemas import (
    Artifact,
    SimulationOutput,
    SimulationRequest,
    SimulationSummary,
)
from Home.BadaAircraftPerformance.BadaAircraftDatabaseFile import BADA_DIRECTORY_ENV
from Home.Data import resolve_application_runtime_bundle
from Home.Data.model import data_selection_from_dict
from Home.Research import SimulationContext


def build_physics(request: SimulationRequest):
    from Home.Simulation import AtmosphereConfig, PhysicsConfig

    physics = request.physics
    return PhysicsConfig(
        mode=physics.mode if physics else "legacy",
        experimental_hybrid_enabled=(
            physics.experimental_hybrid_enabled if physics else False
        ),
        integrator=physics.integrator if physics else "midpoint",
        event_tolerance_seconds=physics.event_tolerance_seconds if physics else 1e-6,
        event_tolerance_meters=physics.event_tolerance_meters if physics else 1e-3,
        event_max_iterations=physics.event_max_iterations if physics else 40,
        atmosphere=AtmosphereConfig(
            delta_isa_kelvin=physics.atmosphere.delta_isa_kelvin if physics else 0.0,
            reference_sea_level_pressure_pascal=(
                physics.atmosphere.reference_sea_level_pressure_pascal
                if physics
                else 101325.0
            ),
            pressure_profile_mode=(
                physics.atmosphere.pressure_profile_mode
                if physics
                else "bada_isa_deviation"
            ),
        ),
    )


def build_commercial(
    request: SimulationRequest,
    artifact_dir: Path,
    context: SimulationContext,
    physics,
):
    from Home.Simulation import SimulationRequest as DomainRequest

    return DomainRequest(
        route=request.route,
        aircraft=request.aircraft,
        flight_level=request.flight_level,
        cruise_mach=request.cruise_mach,
        mass_kg=request.mass_kg,
        time_step_seconds=request.time_step_seconds,
        initial_altitude_m=request.initial_altitude_m,
        initial_speed_mps=request.initial_speed_mps,
        bada_dir=(
            Path(os.environ[BADA_DIRECTORY_ENV])
            if os.environ.get(BADA_DIRECTORY_ENV)
            else None
        ),
        output_root=artifact_dir.parent,
        run_id=artifact_dir.name,
        context=context,
        seed=request.seed,
        weather_path=(
            Path(request.weather_path).expanduser() if request.weather_path else None
        ),
        weather_format=request.weather_format,
        weather_boundary_policy=request.weather_boundary_policy,
        weather_missing_data_policy=request.weather_missing_data_policy,
        physics=physics,
    )


def build_uas(
    request: SimulationRequest, artifact_dir: Path, context: SimulationContext
):
    from Home.Simulation import (
        SimulationRequest as DomainRequest,
    )
    from Home.Simulation import (
        UASConfig,
        UASObstacle,
        UASPoint,
    )

    def point(item):
        return UASPoint(item.east_m, item.north_m, item.up_m)

    config = request.uas
    return DomainRequest(
        vehicle_family="uas",
        route="",
        time_step_seconds=request.time_step_seconds,
        output_root=artifact_dir.parent,
        run_id=artifact_dir.name,
        context=context,
        seed=request.seed,
        uas=UASConfig(
            vehicle_type=config.vehicle_type,
            waypoints=tuple(point(item) for item in config.waypoints),
            initial_position=point(config.initial_position),
            speed_mps=config.speed_mps,
            mass_kg=config.mass_kg,
            battery_capacity_c=config.battery_capacity_c,
            initial_charge_c=config.initial_charge_c,
            low_battery_soc=config.low_battery_soc,
            low_battery_charge_c=config.low_battery_charge_c,
            max_duration_s=config.max_duration_s,
            acceptance_radius_m=config.acceptance_radius_m,
            wind_east_mps=config.wind_east_mps,
            wind_north_mps=config.wind_north_mps,
            terrain_elevation_m=config.terrain_elevation_m,
            geofence_min=point(config.geofence_min) if config.geofence_min else None,
            geofence_max=point(config.geofence_max) if config.geofence_max else None,
            obstacles=tuple(
                UASObstacle(
                    point(item.center), item.radius_m, item.min_up_m, item.max_up_m
                )
                for item in config.obstacles
            ),
            dynamics=config.dynamics,
            model_id=config.model_id,
            platform_id=config.platform_id,
            truth_in_loop=config.truth_in_loop,
            integration_step_seconds=config.integration_step_seconds,
            output_hz=config.output_hz,
            state_retention_policy=config.state_retention_policy,
        ),
    )


def bind_data(domain_request, request: SimulationRequest):
    if request.data is None:
        return domain_request
    selection = data_selection_from_dict(
        request.data.model_dump(mode="json", exclude_none=True)
    )
    return replace(
        domain_request, data_bundle=resolve_application_runtime_bundle(selection)
    )


def exporter_policy(request: SimulationRequest) -> tuple[str, ...]:
    exporters = ("json", "csv", "geojson")
    if request.vehicle_family == "commercial":
        return (*exporters, "commercial-canonical")
    if request.uas.dynamics == "six_dof_v1":
        return (*exporters, "uas-state-jsonl", "uas-platform-artifact")
    return exporters


def build_domain_request(request: SimulationRequest, artifact_dir: Path):
    physics = build_physics(request)
    numerical_settings = {"timeStepSeconds": request.time_step_seconds}
    if request.vehicle_family == "commercial":
        numerical_settings["physics"] = physics.to_dict()
    context = SimulationContext(
        datetime.now(timezone.utc),
        seed=request.seed,
        numericalSettings=numerical_settings,
    )
    domain_request = (
        build_uas(request, artifact_dir, context)
        if request.vehicle_family == "uas"
        else build_commercial(request, artifact_dir, context, physics)
    )
    domain_request = replace(
        domain_request,
        exporters=exporter_policy(request),
        physics=None if request.vehicle_family == "uas" else domain_request.physics,
    )
    return bind_data(domain_request, request)


def artifact_metadata(path: Path, root: Path) -> Artifact:
    relative = path.resolve().relative_to(root.resolve())
    artifact_id = relative.as_posix().encode().hex()
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return Artifact(
        id=artifact_id,
        name=path.name,
        media_type=media_type,
        size_bytes=path.stat().st_size,
    )


def output_from_run(run) -> SimulationOutput:
    result = run.result
    samples = [
        asdict(item) if is_dataclass(item) else dict(item) for item in result.samples
    ]
    artifacts = [artifact_metadata(item.path, run.directory) for item in run.artifacts]
    manifest = run.directory / "manifest.json"
    if manifest.is_file():
        artifacts.append(artifact_metadata(manifest, run.directory))
    return SimulationOutput(
        summary=SimulationSummary(
            elapsed_time_seconds=result.elapsedTimeSeconds,
            distance_meters=result.distanceMeters,
            initial_mass_kg=result.initialMassKilograms,
            final_mass_kg=result.finalMassKilograms,
            energy_used_joules=getattr(result, "energyUsedJoules", None),
            final_battery_state_of_charge=getattr(
                result, "finalBatteryStateOfCharge", None
            ),
            termination_reason=result.terminationReason,
            flight_type=result.flightType,
            sample_count=len(samples),
            warnings=list(result.warnings),
        ),
        samples=samples,
        artifacts=artifacts,
    )
