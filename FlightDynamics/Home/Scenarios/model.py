"""Versioned, JSON-serializable commercial and UAS scenarios."""

from __future__ import annotations

import math
import warnings
from dataclasses import asdict, dataclass, field
from typing import Any, Mapping

from Home.Data import DataSelection, data_selection_from_dict, data_selection_to_dict
from Home.Environment.geodesy import ScenarioAnchor
from Home.Simulation import PhysicsConfig, UASConfig, UASObstacle, UASPoint

FLIGHT_LEVEL_MIN = 10.0
FLIGHT_LEVEL_MAX = 600.0
CRUISE_MACH_MAX = 1.5
TIME_STEP_MAX = 60.0
INITIAL_ALTITUDE_MIN = -1000.0


class ScenarioValidationError(ValueError):
    """Raised when a scenario does not satisfy the v1 contract."""


@dataclass(frozen=True)
class Scenario:
    name: str
    route: str = ""
    aircraft: str = "A320"
    flight_level: float = 310.0
    cruise_mach: float = 0.78
    mass_kg: float = 62000.0
    time_step_seconds: float = 1.0
    initial_altitude_m: float | None = None
    initial_speed_mps: float | None = None
    exports: tuple[str, ...] = ("json", "csv", "geojson")
    metadata: Mapping[str, Any] = field(default_factory=dict)
    version: int = 1
    vehicle_family: str = "commercial"
    uas: UASConfig | None = None
    seed: int = 0
    physics: PhysicsConfig = field(default_factory=PhysicsConfig)
    data: DataSelection | None = None
    legacy_profile: str | None = field(default=None, compare=False)

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "Scenario":
        validate_scenario(value)
        version = value["version"]
        if version == 1:
            warnings.warn(
                "Scenario v1 is frozen; migrated to legacy-defaults-v1",
                DeprecationWarning,
                stacklevel=2,
            )
        simulation = value["simulation"]
        family = simulation.get("vehicle_family", "commercial")
        uas = _uas_from_dict(simulation["uas"]) if family == "uas" else None
        return cls(
            name=value["name"],
            route=value.get("route", ""),
            aircraft=simulation.get("aircraft", "A320"),
            flight_level=float(simulation.get("flight_level", 310.0)),
            cruise_mach=float(simulation.get("cruise_mach", 0.78)),
            mass_kg=float(simulation.get("mass_kg", uas.mass_kg if uas else 62000.0)),
            time_step_seconds=float(simulation.get("time_step_seconds", 1.0)),
            initial_altitude_m=_optional_float(simulation.get("initial_altitude_m")),
            initial_speed_mps=_optional_float(simulation.get("initial_speed_mps")),
            exports=tuple(value.get("exports", ("json", "csv", "geojson"))),
            metadata=dict(value.get("metadata", {})),
            version=value["version"],
            vehicle_family=family,
            uas=uas,
            seed=int(simulation.get("seed", 0)),
            physics=PhysicsConfig.from_mapping(simulation.get("physics")),
            data=data_selection_from_dict(value["data"]) if version == 2 else None,
            legacy_profile="legacy-defaults-v1" if version == 1 else value.get("legacy_profile"),
        )

    def to_dict(self) -> dict[str, Any]:
        simulation: dict[str, Any] = {
            "vehicle_family": self.vehicle_family,
            "time_step_seconds": self.time_step_seconds,
            "seed": self.seed,
        }
        result: dict[str, Any] = {
            "version": self.version,
            "name": self.name,
            "simulation": simulation,
            "exports": list(self.exports),
            "metadata": dict(self.metadata),
        }
        if self.version == 2:
            result["data"] = data_selection_to_dict(self.data)
            if self.legacy_profile is not None:
                result["legacy_profile"] = self.legacy_profile
        if self.vehicle_family != "uas" and self.physics != PhysicsConfig():
            simulation["physics"] = self.physics.to_dict()
            simulation["physics"].pop("implementation")
            simulation["physics"].pop("availability")
        if self.vehicle_family == "uas":
            simulation["uas"] = asdict(self.uas) if self.uas else None
        else:
            result["route"] = self.route
            simulation.update(
                {
                    "aircraft": self.aircraft,
                    "flight_level": self.flight_level,
                    "cruise_mach": self.cruise_mach,
                    "mass_kg": self.mass_kg,
                }
            )
            if self.initial_altitude_m is not None:
                simulation["initial_altitude_m"] = self.initial_altitude_m
            if self.initial_speed_mps is not None:
                simulation["initial_speed_mps"] = self.initial_speed_mps
        return result


def _optional_float(value: Any) -> float | None:
    return None if value is None else float(value)


def _point(value: Mapping[str, Any]) -> UASPoint:
    return UASPoint(float(value["east_m"]), float(value["north_m"]), float(value["up_m"]))


def _uas_from_dict(value: Mapping[str, Any]) -> UASConfig:
    kwargs = dict(value)
    if isinstance(kwargs.get("anchor"), Mapping):
        kwargs["anchor"] = ScenarioAnchor(**kwargs["anchor"])
    kwargs["waypoints"] = tuple(_point(item) for item in value["waypoints"])
    kwargs["initial_position"] = _point(
        value.get("initial_position", {"east_m": 0, "north_m": 0, "up_m": 20})
    )
    for key in ("geofence_min", "geofence_max"):
        kwargs[key] = _point(value[key]) if value.get(key) is not None else None
    kwargs["obstacles"] = tuple(
        UASObstacle(
            _point(item["center"]),
            float(item["radius_m"]),
            float(item["min_up_m"]),
            float(item["max_up_m"]),
        )
        for item in value.get("obstacles", ())
    )
    try:
        return UASConfig(**kwargs)
    except (TypeError, ValueError, KeyError) as exc:
        raise ScenarioValidationError(f"invalid UAS configuration: {exc}") from exc


def validate_scenario(value: Mapping[str, Any]) -> None:
    if not isinstance(value, Mapping):
        raise ScenarioValidationError("scenario must be a JSON object")
    version = value.get("version")
    allowed_top = {"version", "name", "route", "simulation", "exports", "metadata"}
    if version == 2:
        allowed_top |= {"data", "legacy_profile"}
    unknown = set(value) - allowed_top
    if unknown:
        raise ScenarioValidationError(f"unknown scenario properties: {sorted(unknown)}")
    if version not in {1, 2}:
        raise ScenarioValidationError("scenario version must be 1 or 2")
    if version == 2:
        if "data" not in value:
            raise ScenarioValidationError("scenario version 2 requires data")
        try:
            data_selection_from_dict(value["data"])
        except (TypeError, ValueError, KeyError) as exc:
            raise ScenarioValidationError(f"invalid data selection: {exc}") from exc
        if "legacy_profile" in value and value["legacy_profile"] != "legacy-defaults-v1":
            raise ScenarioValidationError("unsupported legacy_profile")
    if not isinstance(value.get("name"), str) or not value["name"].strip():
        raise ScenarioValidationError("name must be a non-empty string")
    simulation = value.get("simulation")
    if not isinstance(simulation, Mapping):
        raise ScenarioValidationError("simulation must be an object")
    family = simulation.get("vehicle_family", "commercial")
    if family not in {"commercial", "uas"}:
        raise ScenarioValidationError("invalid vehicle_family")
    allowed = {
        "vehicle_family",
        "aircraft",
        "flight_level",
        "cruise_mach",
        "mass_kg",
        "time_step_seconds",
        "initial_altitude_m",
        "initial_speed_mps",
        "seed",
        "uas",
        "physics",
    }
    extra = set(simulation) - allowed
    if extra:
        raise ScenarioValidationError(f"unknown simulation properties: {sorted(extra)}")
    if family == "uas" and "physics" in simulation:
        raise ScenarioValidationError("UAS scenarios do not accept simulation.physics")
    try:
        PhysicsConfig.from_mapping(simulation.get("physics"))
    except (TypeError, ValueError) as exc:
        raise ScenarioValidationError(f"invalid physics configuration: {exc}") from exc
    if family == "commercial":
        if not isinstance(value.get("route"), str) or not value["route"].strip():
            raise ScenarioValidationError("route must be a non-empty string")
        if "uas" in simulation:
            raise ScenarioValidationError("commercial scenario cannot include uas")
    else:
        if not isinstance(simulation.get("uas"), Mapping):
            raise ScenarioValidationError("UAS scenario requires simulation.uas")
        uas_config = _uas_from_dict(simulation["uas"])
        if version == 2 and uas_config.platform_id == "crazyflie_2_1_public_v1":
            domains = {item.domain: item for item in data_selection_from_dict(value["data"]).domains}
            base = domains.get("uas-platform-parameters")
            overlay = domains.get("uas-calibration-overlay")
            if base is None or not any(
                key.dataset_id == "crazyflie_2_1_public_v1" for key in base.keys
            ):
                raise ScenarioValidationError(
                    "Crazyflie requires an explicit uas-platform-parameters base selection"
                )
            if overlay is None:
                raise ScenarioValidationError(
                    "Crazyflie calibration-required parameters need an explicit "
                    "uas-calibration-overlay selection; runtime preflight will report any "
                    "remaining missing parameters"
                )
    for key in (
        "flight_level",
        "cruise_mach",
        "mass_kg",
        "time_step_seconds",
        "initial_altitude_m",
        "initial_speed_mps",
    ):
        if key in simulation and (
            isinstance(simulation[key], bool)
            or not isinstance(simulation[key], (int, float))
            or not math.isfinite(simulation[key])
        ):
            raise ScenarioValidationError(f"simulation.{key} must be finite numeric")
    bounds = {
        "flight_level": (FLIGHT_LEVEL_MIN, FLIGHT_LEVEL_MAX, True),
        "cruise_mach": (0.0, CRUISE_MACH_MAX, False),
        "mass_kg": (0.0, None, False),
        "time_step_seconds": (0.0, TIME_STEP_MAX, False),
        "initial_altitude_m": (INITIAL_ALTITUDE_MIN, None, True),
        "initial_speed_mps": (0.0, None, False),
    }
    for key, (minimum, maximum, inclusive_minimum) in bounds.items():
        if key not in simulation:
            continue
        number = simulation[key]
        if number < minimum or (number == minimum and not inclusive_minimum):
            raise ScenarioValidationError(f"simulation.{key} is below its minimum")
        if maximum is not None and (
            number > maximum or (key == "cruise_mach" and number == maximum)
        ):
            raise ScenarioValidationError(f"simulation.{key} exceeds its maximum")
    exports = value.get("exports", [])
    if not isinstance(exports, list) or any(not isinstance(item, str) for item in exports):
        raise ScenarioValidationError("exports must be an array of strings")
    if not isinstance(value.get("metadata", {}), Mapping):
        raise ScenarioValidationError("metadata must be an object")
