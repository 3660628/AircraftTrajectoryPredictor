"""Service boundary between HTTP transport and simulation implementations."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from Home.api.schemas import (
    CatalogItem,
    RouteSuggestionRequest,
    RouteSuggestionResponse,
    RouteValidationResponse,
    SimulationOutput,
    SimulationRequest,
)
from Home.Environment.AirportDatabaseFile import AirportsDatabase
from Home.Environment.RouteFinderFile import OfflineTeachingRouteProvider
from Home.exceptions import RouteResolutionError, SimulationIncompleteError
from Home.Guidance.FlightPlanFile import FlightPlan
from Home.security import user_state_directory
from Home.Simulation.cancellation import CancellationToken


class SimulationService(Protocol):
    """Stable adapter seam for Home.Simulation or test fakes."""

    def catalog(self, kind: str) -> list[CatalogItem]: ...
    def validate_route(self, route: str) -> RouteValidationResponse: ...
    def suggest_route(self, request: RouteSuggestionRequest) -> RouteSuggestionResponse: ...
    def simulate(
        self,
        request: SimulationRequest,
        artifact_dir: Path,
        cancellation_token: CancellationToken | None = None,
    ) -> SimulationOutput: ...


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

    def simulate(
        self,
        request: SimulationRequest,
        artifact_dir: Path,
        cancellation_token: CancellationToken | None = None,
    ) -> SimulationOutput:
        # Keep the optional web adapter independent from core simulation imports.
        from Home.api.mapping import build_domain_request, output_from_run
        from Home.Simulation import SimulationRunner

        domain_request = build_domain_request(request, artifact_dir)
        run = SimulationRunner().run(
            domain_request, cancellation_token=cancellation_token
        )
        result = run.result
        if result is None:
            raise SimulationIncompleteError("simulation incomplete")
        if not run.completed and request.vehicle_family != "uas":
            raise SimulationIncompleteError(
                getattr(result, "terminationReason", None) or "simulation incomplete"
            )
        return output_from_run(run)



def default_artifact_root() -> Path:
    return user_state_directory() / "web" / "artifacts"
