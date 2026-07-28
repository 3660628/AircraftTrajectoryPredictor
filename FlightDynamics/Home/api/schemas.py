"""Pydantic v2 wire models for the local web API."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class JobState(StrEnum):
    queued = "queued"
    running = "running"
    cancelling = "cancelling"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"
    interrupted = "interrupted"


class ErrorBody(ApiModel):
    code: str
    message: str


class ErrorResponse(ApiModel):
    error: ErrorBody


class HealthResponse(ApiModel):
    status: str = "ok"
    version: str


class ConfigResponse(ApiModel):
    host: str = "127.0.0.1"
    execution_mode: str = "serial"
    bada_configured: bool
    output_root_configured: bool


class CatalogItem(ApiModel):
    code: str
    name: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class CatalogResponse(ApiModel):
    kind: str
    items: list[CatalogItem]


class RouteRequest(ApiModel):
    route: str = Field(min_length=3, max_length=4096)

    @field_validator("route")
    @classmethod
    def normalize_route(cls, value: str) -> str:
        return value.strip().upper()


class RouteValidationResponse(ApiModel):
    valid: bool
    normalized_route: str
    messages: list[str] = Field(default_factory=list)


class RouteSuggestionRequest(ApiModel):
    departure: str = Field(pattern=r"^[A-Za-z]{4}$")
    destination: str = Field(pattern=r"^[A-Za-z]{4}$")
    flight_level: int = Field(default=310, ge=10, le=600)


class RouteSuggestionResponse(ApiModel):
    route: str
    source: str


class Point3D(ApiModel):
    east_m: float
    north_m: float
    up_m: float


class UASObstacle(ApiModel):
    center: Point3D
    radius_m: float = Field(gt=0)
    min_up_m: float
    max_up_m: float

    @model_validator(mode="after")
    def validate_heights(self):
        if self.max_up_m < self.min_up_m:
            raise ValueError("max_up_m must be at least min_up_m")
        return self


class ScenarioAnchorModel(ApiModel):
    latitude_degrees: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude_degrees: float = Field(ge=-180, le=180, allow_inf_nan=False)
    orthometric_height_m: float = Field(allow_inf_nan=False)
    geoid_offset_m: float = Field(allow_inf_nan=False)
    horizontal_datum: Literal["WGS84"] = "WGS84"
    vertical_datum: str = Field(min_length=1)


class UASMissionConfig(ApiModel):
    vehicle_type: Literal["fixed-wing", "multirotor"]
    frame_mode: Literal["wgs84", "local-only"] = "local-only"
    anchor: ScenarioAnchorModel | None = None
    waypoints: list[Point3D] = Field(min_length=1, max_length=1000)
    initial_position: Point3D = Point3D(east_m=0, north_m=0, up_m=20)
    speed_mps: float = Field(default=12, gt=0, le=100)
    mass_kg: float = Field(default=2, gt=0, le=10000)
    battery_capacity_c: float = Field(default=10000, gt=0)
    initial_charge_c: float | None = Field(default=None, ge=0)
    low_battery_soc: float | None = Field(default=0.1, ge=0, le=1)
    low_battery_charge_c: float | None = Field(default=None, ge=0)
    max_duration_s: float = Field(default=300, gt=0, le=86400)
    acceptance_radius_m: float = Field(default=2, gt=0)
    wind_east_mps: float = Field(default=0, ge=-100, le=100)
    wind_north_mps: float = Field(default=0, ge=-100, le=100)
    terrain_elevation_m: float = Field(default=0, ge=-1000, le=10000)
    geofence_min: Point3D | None = None
    geofence_max: Point3D | None = None
    obstacles: list[UASObstacle] = Field(default_factory=list, max_length=1000)
    dynamics: Literal["point_mass_v1", "six_dof_v1"] = "point_mass_v1"
    model_id: str | None = None
    platform_id: str | None = None
    truth_in_loop: bool = False
    integration_step_seconds: float | None = Field(default=None, gt=0.0, le=1.0)
    output_hz: int = Field(default=10, gt=0)
    state_retention_policy: Literal["output", "full"] = "output"

    @model_validator(mode="after")
    def validate_configuration(self):
        if self.frame_mode == "wgs84" and self.anchor is None:
            raise ValueError("wgs84 frame_mode requires anchor")
        if self.frame_mode == "local-only" and self.anchor is not None:
            raise ValueError("local-only frame_mode must not include anchor")
        if self.dynamics == "point_mass_v1" and (
            self.model_id is not None or self.platform_id is not None or self.truth_in_loop
        ):
            raise ValueError("model_id, platform_id and truth_in_loop require six_dof_v1")
        if self.dynamics != "six_dof_v1" and self.integration_step_seconds is not None:
            raise ValueError("integration_step_seconds requires six_dof_v1")
        if self.initial_charge_c is not None and self.initial_charge_c > self.battery_capacity_c:
            raise ValueError("initial_charge_c exceeds capacity")
        if (
            self.low_battery_charge_c is not None
            and self.low_battery_charge_c > self.battery_capacity_c
        ):
            raise ValueError("low_battery_charge_c exceeds capacity")
        if self.low_battery_soc is not None and self.low_battery_charge_c is not None:
            raise ValueError("low battery SOC and charge thresholds are mutually exclusive")
        if (self.geofence_min is None) != (self.geofence_max is None):
            raise ValueError("both geofence bounds are required")
        return self


class AtmosphereConfig(ApiModel):
    @model_validator(mode="before")
    @classmethod
    def reject_pressure_alias_collision(cls, value):
        if (
            isinstance(value, dict)
            and {
                "reference_sea_level_pressure_pascal",
                "sea_level_pressure_pascal",
            }
            <= value.keys()
        ):
            raise ValueError(
                "atmosphere cannot specify both reference and legacy sea-level pressure"
            )
        return value

    delta_isa_kelvin: float = Field(default=0.0, ge=-100.0, le=100.0)
    reference_sea_level_pressure_pascal: float = Field(
        default=101325.0,
        ge=10000.0,
        le=120000.0,
        validation_alias=AliasChoices(
            "reference_sea_level_pressure_pascal", "sea_level_pressure_pascal"
        ),
    )
    pressure_profile_mode: Literal[
        "standard_isa", "bada_isa_deviation", "hydrostatic_delta_isa"
    ] = "bada_isa_deviation"

    @model_validator(mode="after")
    def validate_standard_profile(self):
        if self.pressure_profile_mode == "standard_isa":
            if self.delta_isa_kelvin != 0.0:
                raise ValueError("standard_isa requires delta_isa_kelvin == 0")
            if abs(self.reference_sea_level_pressure_pascal - 101_325.0) > 1e-6:
                raise ValueError(
                    "standard_isa requires reference_sea_level_pressure_pascal == 101325"
                )
        return self


class PhysicsConfig(ApiModel):
    mode: Literal["corrected", "legacy", "hybrid"] = "legacy"
    experimental_hybrid_enabled: bool = False
    integrator: Literal["midpoint"] = "midpoint"
    event_tolerance_seconds: float = Field(default=1e-6, ge=1e-12, le=1.0)
    event_tolerance_meters: float = Field(default=1e-3, ge=1e-9, le=1000.0)
    event_max_iterations: int = Field(default=40, ge=1, le=10000)
    atmosphere: AtmosphereConfig = Field(default_factory=AtmosphereConfig)

    @model_validator(mode="after")
    def validate_fixed_isa_mode(self):
        if self.experimental_hybrid_enabled and self.mode != "hybrid":
            raise ValueError("experimental_hybrid_enabled requires mode hybrid")
        if self.mode in {"legacy", "hybrid"} and (
            self.atmosphere.delta_isa_kelvin != 0.0
            or abs(
                self.atmosphere.reference_sea_level_pressure_pascal - 101_325.0
            ) > 1e-6
            or self.atmosphere.pressure_profile_mode
            not in {"standard_isa", "bada_isa_deviation"}
        ):
            raise ValueError(
                f"{self.mode} physics uses the fixed standard ISA atmosphere and "
                "requires delta_isa_kelvin == 0, "
                "reference_sea_level_pressure_pascal == 101325, and "
                "pressure_profile_mode standard_isa or bada_isa_deviation"
            )
        return self


class DatasetKeyModel(ApiModel):
    domain: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    dataset_id: str = Field(min_length=1)
    version: str = Field(min_length=1)


class DomainSelectionModel(ApiModel):
    domain: str = Field(min_length=1)
    keys: list[DatasetKeyModel] = Field(min_length=1)
    merge_policy: Literal["exclusive", "retain-conflicts", "overlay-explicit"] = "exclusive"
    overlays: list[DatasetKeyModel] = Field(default_factory=list)


class DataSelectionModel(ApiModel):
    domains: list[DomainSelectionModel]


class SimulationRequest(ApiModel):
    """Stable v1 request with an explicit vehicle_family discriminator."""

    vehicle_family: Literal["commercial", "uas"] = "commercial"
    route: str | None = Field(default=None, min_length=3, max_length=4096)
    aircraft: str = Field(default="A320", pattern=r"^[A-Za-z0-9]{2,8}$")
    flight_level: float = Field(default=310.0, ge=10.0, le=600.0)
    cruise_mach: float = Field(default=0.78, gt=0.0, lt=1.5)
    mass_kg: float = Field(default=62000.0, gt=0.0)
    time_step_seconds: float = Field(default=1.0, gt=0.0, le=60.0)
    initial_altitude_m: float | None = Field(default=None, ge=-1000.0)
    initial_speed_mps: float | None = Field(default=None, gt=0.0)
    seed: int = 0
    weather_path: str | None = Field(default=None, min_length=1, max_length=4096)
    weather_format: str | None = Field(default=None, pattern=r"^(netcdf|nc|grib|grib2|grb|grb2)$")
    weather_boundary_policy: str = Field(default="error", pattern=r"^(error|clamp)$")
    weather_missing_data_policy: str = Field(default="error", pattern=r"^(error|nearest)$")
    uas: UASMissionConfig | None = None
    physics: PhysicsConfig | None = None
    data: DataSelectionModel | None = None

    @field_validator("route", "aircraft")
    @classmethod
    def normalize_codes(cls, value: str | None) -> str | None:
        return value.strip().upper() if value is not None else None

    @model_validator(mode="after")
    def validate_discriminator(self):
        if self.vehicle_family == "commercial":
            if not self.route:
                raise ValueError("commercial simulation requires route")
            if self.uas is not None:
                raise ValueError("commercial simulation cannot include uas")
        else:
            if self.uas is None:
                raise ValueError("UAS simulation requires uas")
            if self.route is not None:
                raise ValueError("UAS simulation does not accept route")
            if self.physics is not None:
                raise ValueError("UAS simulations do not accept physics")
            if self.uas.dynamics == "six_dof_v1":
                from Home.UAS.SixDOF.scheduler import MAX_SIX_DOF_TICKS, RateConfig

                step = self.uas.integration_step_seconds
                effective_step = min(self.time_step_seconds, 0.01) if step is None else step
                rates = RateConfig.from_time_contract(effective_step, output_hz=self.uas.output_hz)
                if self.uas.max_duration_s * rates.base_hz > MAX_SIX_DOF_TICKS:
                    raise ValueError(f"six-DOF maximum tick count exceeds {MAX_SIX_DOF_TICKS}")
        return self


UASSimulationRequest = SimulationRequest


class Artifact(ApiModel):
    id: str
    name: str
    media_type: str = "application/octet-stream"
    size_bytes: int = Field(ge=0)


class SimulationSummary(ApiModel):
    elapsed_time_seconds: float
    distance_meters: float
    initial_mass_kg: float
    final_mass_kg: float
    energy_used_joules: float | None = None
    final_battery_state_of_charge: float | None = Field(default=None, ge=0, le=1)
    termination_reason: str | None = None
    flight_type: str
    sample_count: int = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)


class SimulationOutput(ApiModel):
    summary: SimulationSummary
    samples: list[dict[str, Any]] = Field(default_factory=list)
    artifacts: list[Artifact] = Field(default_factory=list)


class ImplementationStatus(ApiModel):
    implementation: str
    experimental: bool
    ground_truth: bool
    runnable: str = "not_run"
    bada_consistency: str = "not_run"
    external_consistency: str = "not_run"
    reality_accuracy: str = "not_run"


class JobResponse(ApiModel):
    id: str
    state: JobState
    created_at: datetime
    updated_at: datetime
    request: SimulationRequest
    error: ErrorBody | None = None
    implementation_status: ImplementationStatus | None = None


class JobListResponse(ApiModel):
    jobs: list[JobResponse]
    next_cursor: str | None = None


class BatchRequest(ApiModel):
    simulations: list[SimulationRequest] = Field(min_length=1, max_length=100)


class BatchResponse(ApiModel):
    jobs: list[JobResponse]


class ComparisonRequest(ApiModel):
    simulation_ids: list[str] = Field(min_length=2, max_length=10)


class ComparisonEntry(ApiModel):
    simulation_id: str
    summary: SimulationSummary


class ComparisonResponse(ApiModel):
    entries: list[ComparisonEntry]
