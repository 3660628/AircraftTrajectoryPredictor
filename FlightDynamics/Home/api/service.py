"""Service boundary between HTTP transport and simulation implementations."""

from __future__ import annotations

import mimetypes
import os
from dataclasses import asdict, is_dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from Home.api.schemas import (
    Artifact,
    CatalogItem,
    RouteSuggestionRequest,
    RouteSuggestionResponse,
    RouteValidationResponse,
    SimulationOutput,
    SimulationRequest,
    SimulationSummary,
)
from Home.BadaAircraftPerformance.BadaAircraftDatabaseFile import BADA_DIRECTORY_ENV
from Home.Data import DataCatalog, resolve_runtime_bundle
from Home.Data.catalog import builtin_environment_descriptors
from Home.Data.model import data_selection_from_dict
from Home.Environment.AirportDatabaseFile import AirportsDatabase
from Home.Environment.RouteFinderFile import OfflineTeachingRouteProvider
from Home.exceptions import RouteResolutionError, SimulationIncompleteError
from Home.Guidance.FlightPlanFile import FlightPlan
from Home.Research import SimulationContext
from Home.security import user_state_directory


class SimulationService(Protocol):
    """Stable adapter seam for Home.Simulation or test fakes."""

    def catalog(self, kind: str) -> list[CatalogItem]: ...
    def validate_route(self, route: str) -> RouteValidationResponse: ...
    def suggest_route(self, request: RouteSuggestionRequest) -> RouteSuggestionResponse: ...
    def simulate(self, request: SimulationRequest, artifact_dir: Path) -> SimulationOutput: ...


class LegacySimulationService:
    """Adapter around the current FlightPath implementation.

    A future Home.Simulation implementation only needs to satisfy SimulationService and be
    passed to create_app(service=...). The HTTP contract and queue remain unchanged.
    """

    def catalog(self, kind: str) -> list[CatalogItem]:
        if kind == "airports":
            database = AirportsDatabase()
            if not database.read():
                return []
            return [
                CatalogItem(code=a.getICAOcode(), name=a.getName()) for a in database.getAirports()
            ]
        if kind == "aircraft":
            return []  # BADA is licensed external data; do not infer or expose its local path.
        if kind == "uas":
            return [
                CatalogItem(
                    code="fixed-wing",
                    name="Fixed-wing UAS",
                    metadata={"frame": "ENU", "units": "SI"},
                ),
                CatalogItem(
                    code="multirotor",
                    name="Multirotor UAS",
                    metadata={"frame": "ENU", "units": "SI"},
                ),
            ]
        raise ValueError("unsupported catalog kind")

    def validate_route(self, route: str) -> RouteValidationResponse:
        normalized = route.strip().upper()
        try:
            FlightPlan(normalized)
        except (AssertionError, ValueError, RouteResolutionError) as exc:
            return RouteValidationResponse(
                valid=False, normalized_route=normalized, messages=[str(exc)]
            )
        return RouteValidationResponse(valid=True, normalized_route=normalized)

    def suggest_route(self, request: RouteSuggestionRequest) -> RouteSuggestionResponse:
        planned = OfflineTeachingRouteProvider().findRoute(
            request.departure.upper(), request.destination.upper(), f"FL{request.flight_level:03d}"
        )
        fixes = "-".join(point.name for point in planned.points)
        middle = f"-{fixes}" if fixes else ""
        route = f"ADEP/{planned.departure}{middle}-ADES/{planned.destination}"
        return RouteSuggestionResponse(route=route, source=planned.source)

    def simulate(self, request: SimulationRequest, artifact_dir: Path) -> SimulationOutput:
        # Import lazily so this API can coexist with an independently evolving Home.Simulation.
        from Home.Simulation import (
            AtmosphereConfig as DomainAtmosphereConfig,
        )
        from Home.Simulation import (
            PhysicsConfig as DomainPhysicsConfig,
        )
        from Home.Simulation import (
            SimulationRequest as DomainRequest,
        )
        from Home.Simulation import SimulationRunner

        physics = request.physics
        domain_physics = DomainPhysicsConfig(
            mode=physics.mode if physics else "legacy",
            integrator=physics.integrator if physics else "midpoint",
            event_tolerance_seconds=physics.event_tolerance_seconds if physics else 1e-6,
            event_tolerance_meters=physics.event_tolerance_meters if physics else 1e-3,
            event_max_iterations=physics.event_max_iterations if physics else 40,
            atmosphere=DomainAtmosphereConfig(
                delta_isa_kelvin=physics.atmosphere.delta_isa_kelvin if physics else 0.0,
                reference_sea_level_pressure_pascal=(
                    physics.atmosphere.reference_sea_level_pressure_pascal if physics else 101325.0
                ),
                pressure_profile_mode=(
                    physics.atmosphere.pressure_profile_mode if physics else "bada_isa_deviation"
                ),
            ),
        )
        numerical_settings = {"timeStepSeconds": request.time_step_seconds}
        if request.vehicle_family == "commercial":
            numerical_settings["physics"] = domain_physics.to_dict()
        context = SimulationContext(
            datetime.now(timezone.utc),
            seed=request.seed,
            numericalSettings=numerical_settings,
        )
        if request.vehicle_family == "uas":
            from Home.Simulation import UASConfig, UASObstacle, UASPoint

            def point(item):
                return UASPoint(item.east_m, item.north_m, item.up_m)

            config = request.uas
            domain_request = DomainRequest(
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
                    max_duration_s=config.max_duration_s,
                    acceptance_radius_m=config.acceptance_radius_m,
                    wind_east_mps=config.wind_east_mps,
                    wind_north_mps=config.wind_north_mps,
                    terrain_elevation_m=config.terrain_elevation_m,
                    geofence_min=point(config.geofence_min) if config.geofence_min else None,
                    geofence_max=point(config.geofence_max) if config.geofence_max else None,
                    obstacles=tuple(
                        UASObstacle(point(item.center), item.radius_m, item.min_up_m, item.max_up_m)
                        for item in config.obstacles
                    ),
                    dynamics=config.dynamics,
                    model_id=config.model_id,
                    platform_id=config.platform_id,
                    truth_in_loop=config.truth_in_loop,
                ),
            )
        else:
            domain_request = DomainRequest(
                route=request.route,
                aircraft=request.aircraft,
                flight_level=request.flight_level,
                cruise_mach=request.cruise_mach,
                mass_kg=request.mass_kg,
                time_step_seconds=request.time_step_seconds,
                initial_altitude_m=request.initial_altitude_m,
                initial_speed_mps=request.initial_speed_mps,
                bada_dir=Path(os.environ[BADA_DIRECTORY_ENV])
                if os.environ.get(BADA_DIRECTORY_ENV)
                else None,
                output_root=artifact_dir.parent,
                run_id=artifact_dir.name,
                context=context,
                seed=request.seed,
                weather_path=Path(request.weather_path).expanduser()
                if request.weather_path
                else None,
                weather_format=request.weather_format,
                weather_boundary_policy=request.weather_boundary_policy,
                weather_missing_data_policy=request.weather_missing_data_policy,
                physics=domain_physics,
            )
        exporters = ("json", "csv", "geojson", "commercial-canonical") if request.vehicle_family == "commercial" else ("json", "csv", "geojson")
        if request.vehicle_family == "uas" and request.uas.dynamics == "six_dof_v1":
            exporters += ("uas-state-jsonl", "uas-platform-artifact")
        domain_request = replace(domain_request, exporters=exporters)
        if request.data is not None:
            selection = data_selection_from_dict(request.data.model_dump(mode="json", exclude_none=True))
            descriptors = builtin_environment_descriptors(Path(__file__).resolve().parents[3])
            data_catalog = DataCatalog(descriptors)
            by_key = {item.key: item for item in descriptors}
            bindings = {}
            for domain in selection.domains:
                for key in (*domain.keys, *domain.overlays):
                    descriptor = by_key.get(key)
                    if descriptor is None or not descriptor.uri:
                        raise ValueError("selected dataset is unavailable for runtime binding")
                    bindings[key] = Path(__file__).resolve().parents[2] / descriptor.uri.removeprefix("Home/")
            domain_request = replace(
                domain_request, data_bundle=resolve_runtime_bundle(data_catalog, selection, bindings)
            )
        run = SimulationRunner().run(domain_request)
        result = run.result
        if result is None or not run.completed:
            raise SimulationIncompleteError(
                getattr(result, "terminationReason", None) or "simulation incomplete"
            )
        samples = [asdict(item) if is_dataclass(item) else dict(item) for item in result.samples]
        artifacts = [_artifact_metadata(item.path, run.directory) for item in run.artifacts]
        manifest = run.directory / "manifest.json"
        if manifest.is_file():
            artifacts.append(_artifact_metadata(manifest, run.directory))
        return SimulationOutput(
            summary=SimulationSummary(
                elapsed_time_seconds=result.elapsedTimeSeconds,
                distance_meters=result.distanceMeters,
                initial_mass_kg=result.initialMassKilograms,
                final_mass_kg=result.finalMassKilograms,
                energy_used_joules=getattr(result, "energyUsedJoules", None),
                final_battery_state_of_charge=getattr(result, "finalBatteryStateOfCharge", None),
                termination_reason=result.terminationReason,
                flight_type=result.flightType,
                sample_count=len(samples),
                warnings=list(result.warnings),
            ),
            samples=samples,
            artifacts=artifacts,
        )


def _artifact_metadata(path: Path, root: Path) -> Artifact:
    relative = path.resolve().relative_to(root.resolve())
    artifact_id = relative.as_posix().encode().hex()
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return Artifact(
        id=artifact_id, name=path.name, media_type=media_type, size_bytes=path.stat().st_size
    )


def default_artifact_root() -> Path:
    return user_state_directory() / "web" / "artifacts"
