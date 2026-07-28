"""Stable contracts for simulation execution and exports."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Mapping

from Home.Data import RuntimeDataBundle
from Home.Environment.geodesy import ScenarioAnchor
from Home.Guidance.SimulationResultFile import SimulationResult
from Home.Research import SimulationContext
from Home.security import user_state_directory
from Home.UAS.Platforms.model import RunProvenance

from .cancellation import CancellationToken
from .physics import PhysicsConfig


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _finite_positive(name: str, value: float, *, allow_zero: bool = False) -> None:
    if not math.isfinite(value) or (value < 0 if allow_zero else value <= 0):
        qualifier = "non-negative" if allow_zero else "positive"
        raise ValueError(f"{name} must be finite and {qualifier}")


@dataclass(frozen=True)
class UASPoint:
    east_m: float
    north_m: float
    up_m: float

    def __post_init__(self) -> None:
        if not all(math.isfinite(v) for v in (self.east_m, self.north_m, self.up_m)):
            raise ValueError("UAS coordinates must be finite SI values")


@dataclass(frozen=True)
class UASObstacle:
    center: UASPoint
    radius_m: float
    min_up_m: float
    max_up_m: float

    def __post_init__(self) -> None:
        _finite_positive("radius_m", self.radius_m)
        if not all(math.isfinite(v) for v in (self.min_up_m, self.max_up_m)):
            raise ValueError("obstacle heights must be finite")
        if self.max_up_m < self.min_up_m:
            raise ValueError("max_up_m must be at least min_up_m")


@dataclass(frozen=True)
class UASConfig:
    vehicle_type: Literal["fixed-wing", "multirotor"]
    waypoints: tuple[UASPoint, ...]
    initial_position: UASPoint = UASPoint(0.0, 0.0, 20.0)
    speed_mps: float = 12.0
    mass_kg: float = 2.0
    battery_capacity_c: float = 10_000.0
    initial_charge_c: float | None = None
    low_battery_soc: float | None = 0.1
    low_battery_charge_c: float | None = None
    max_duration_s: float = 300.0
    acceptance_radius_m: float = 2.0
    wind_east_mps: float = 0.0
    wind_north_mps: float = 0.0
    terrain_elevation_m: float = 0.0
    geofence_min: UASPoint | None = None
    geofence_max: UASPoint | None = None
    obstacles: tuple[UASObstacle, ...] = ()
    dynamics: Literal["point_mass_v1", "six_dof_v1"] = "point_mass_v1"
    model_id: str | None = None
    platform_id: str | None = None
    truth_in_loop: bool = False
    integration_step_seconds: float | None = None
    output_hz: int = 10
    state_retention_policy: Literal["output", "full"] = "output"
    anchor: ScenarioAnchor = ScenarioAnchor(0.0, 0.0)

    def __post_init__(self) -> None:
        from Home.UAS.Platforms.registry import resolve_platform

        resolved = resolve_platform(
            vehicle_type=self.vehicle_type,
            dynamics=self.dynamics,
            platform_id=self.platform_id,
            model_id=self.model_id,
        )
        object.__setattr__(self, "platform_id", resolved.definition.platform_id)
        object.__setattr__(self, "model_id", resolved.definition.model_id)
        if self.truth_in_loop and self.dynamics != "six_dof_v1":
            raise ValueError("truth_in_loop requires six_dof_v1")
        if self.dynamics != "six_dof_v1" and self.integration_step_seconds is not None:
            raise ValueError("integration_step_seconds requires six_dof_v1")
        if not isinstance(self.output_hz, int) or isinstance(self.output_hz, bool):
            raise ValueError("output_hz must be an integer")
        if self.dynamics == "six_dof_v1" and self.integration_step_seconds is not None:
            from Home.UAS.SixDOF.scheduler import RateConfig

            _finite_positive("integration_step_seconds", self.integration_step_seconds)
            rates = RateConfig.from_time_contract(
                self.integration_step_seconds, output_hz=self.output_hz
            )
            if self.max_duration_s * rates.base_hz > 10_000_000:
                raise ValueError("six-DOF maximum tick count exceeds 10000000")
        if not self.waypoints:
            raise ValueError("UAS mission requires at least one waypoint")
        for name in (
            "speed_mps",
            "mass_kg",
            "battery_capacity_c",
            "max_duration_s",
            "acceptance_radius_m",
        ):
            _finite_positive(name, getattr(self, name))
        charge = self.battery_capacity_c if self.initial_charge_c is None else self.initial_charge_c
        _finite_positive("initial_charge_c", charge, allow_zero=True)
        if charge > self.battery_capacity_c:
            raise ValueError("initial_charge_c cannot exceed battery_capacity_c")
        if self.low_battery_soc is not None and not 0 <= self.low_battery_soc <= 1:
            raise ValueError("low_battery_soc must be in [0, 1]")
        if self.low_battery_charge_c is not None:
            _finite_positive("low_battery_charge_c", self.low_battery_charge_c, allow_zero=True)
            if self.low_battery_charge_c > self.battery_capacity_c:
                raise ValueError("low_battery_charge_c cannot exceed battery_capacity_c")
        if self.low_battery_soc is not None and self.low_battery_charge_c is not None:
            raise ValueError("low battery SOC and charge thresholds are mutually exclusive")
        if not all(
            math.isfinite(v)
            for v in (self.wind_east_mps, self.wind_north_mps, self.terrain_elevation_m)
        ):
            raise ValueError("UAS environment values must be finite")
        if (self.geofence_min is None) != (self.geofence_max is None):
            raise ValueError("both geofence bounds are required")


@dataclass(frozen=True)
class SimulationRequest:
    route: str = ""
    aircraft: str = "A320"
    flight_level: float = 310.0
    cruise_mach: float = 0.78
    mass_kg: float = 62000.0
    time_step_seconds: float = 1.0
    initial_altitude_m: float | None = None
    initial_speed_mps: float | None = None
    bada_dir: Path | None = None
    output_root: Path = field(default_factory=lambda: user_state_directory() / "runs")
    exporters: tuple[str, ...] = ("json", "csv", "geojson")
    run_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
    context: SimulationContext | None = None
    weather_path: Path | None = None
    weather_format: str | None = None
    weather_boundary_policy: str = "error"
    weather_missing_data_policy: str = "error"
    vehicle_family: Literal["commercial", "uas"] = "commercial"
    uas: UASConfig | None = None
    seed: int = 0
    physics: PhysicsConfig | None = None
    data_bundle: RuntimeDataBundle | None = None

    @property
    def uas_integration_step_seconds(self) -> float | None:
        if self.uas is None or self.uas.dynamics != "six_dof_v1":
            return None
        if self.uas.integration_step_seconds is not None:
            return self.uas.integration_step_seconds
        # Legacy UAS requests used the shared field. Cap its coarse default so
        # six-DOF control loops remain schedulable while preserving finer values.
        return min(self.time_step_seconds, 0.01)

    @property
    def uas_output_hz(self) -> int | None:
        return self.uas.output_hz if self.uas and self.uas.dynamics == "six_dof_v1" else None

    def __post_init__(self) -> None:
        if self.vehicle_family == "commercial":
            if not self.route.strip():
                raise ValueError("commercial simulation requires route")
            if self.uas is not None:
                raise ValueError("commercial simulation cannot include uas config")
        elif self.uas is None:
            raise ValueError("UAS simulation requires uas config")
        if self.vehicle_family == "uas" and self.physics is not None:
            raise ValueError("UAS simulations do not accept physics")
        if self.physics is not None and not isinstance(self.physics, PhysicsConfig):
            raise TypeError("physics must be a PhysicsConfig")
        if self.physics is None:
            object.__setattr__(self, "physics", PhysicsConfig())
        if self.data_bundle is not None and not isinstance(self.data_bundle, RuntimeDataBundle):
            raise TypeError("data_bundle must be a RuntimeDataBundle")
        _finite_positive("time_step_seconds", self.time_step_seconds)
        if self.uas is not None and self.uas.dynamics == "six_dof_v1":
            from Home.UAS.SixDOF.scheduler import MAX_SIX_DOF_TICKS, RateConfig

            rates = RateConfig.from_time_contract(
                self.uas_integration_step_seconds, output_hz=self.uas.output_hz
            )
            if self.uas.max_duration_s * rates.base_hz > MAX_SIX_DOF_TICKS:
                raise ValueError(f"six-DOF maximum tick count exceeds {MAX_SIX_DOF_TICKS}")


@dataclass(frozen=True)
class ExportContext:
    run_id: str
    run_directory: Path
    request: SimulationRequest
    result: SimulationResult
    provenance: RunProvenance | None = None
    cancellation_token: CancellationToken | None = None


@dataclass(frozen=True)
class ExportArtifact:
    exporter: str
    media_type: str
    path: Path
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class SimulationRun:
    run_id: str
    request: SimulationRequest
    directory: Path
    status: str
    started_at: datetime
    finished_at: datetime
    result: SimulationResult | None = None
    artifacts: tuple[ExportArtifact, ...] = ()
    warnings: tuple[str, ...] = ()
    error: str | None = None
    provenance: RunProvenance | None = None

    @property
    def completed(self) -> bool:
        return self.status == "completed"
