"""Strict JSON scientific baselines and deterministic built-in generators."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

CLASSIFICATION = "project-regression-not-ground-truth"
_REQUIRED = {
    "schema_version",
    "classification",
    "scenario",
    "model",
    "data",
    "numerics",
    "events",
    "metrics",
    "provenance",
}
_WINDOWS_ABSOLUTE = re.compile(r"^[A-Za-z]:[\\/]")


class BaselineValidationError(ValueError):
    """Raised when a regression baseline violates its data-only contract."""


@dataclass(frozen=True)
class ScientificBaseline:
    scenario: Mapping[str, Any]
    model: Mapping[str, Any]
    data: Mapping[str, Any]
    numerics: Mapping[str, Any]
    events: tuple[Mapping[str, Any], ...]
    metrics: Mapping[str, Any]
    provenance: Mapping[str, Any]
    schema_version: int = 1
    classification: str = CLASSIFICATION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "classification": self.classification,
            "scenario": dict(self.scenario),
            "model": dict(self.model),
            "data": dict(self.data),
            "numerics": dict(self.numerics),
            "events": [dict(item) for item in self.events],
            "metrics": dict(self.metrics),
            "provenance": dict(self.provenance),
        }


def validate_baseline(value: Mapping[str, Any]) -> None:
    if not isinstance(value, Mapping):
        raise BaselineValidationError("baseline must be a JSON object")
    if set(value) != _REQUIRED:
        raise BaselineValidationError(f"baseline fields must be exactly {sorted(_REQUIRED)}")
    if value["schema_version"] != 1:
        raise BaselineValidationError("schema_version must be 1")
    if value["classification"] != CLASSIFICATION:
        raise BaselineValidationError(f"classification must be {CLASSIFICATION}")
    for field in ("scenario", "model", "data", "numerics", "metrics", "provenance"):
        if not isinstance(value[field], Mapping):
            raise BaselineValidationError(f"{field} must be an object")
    if not isinstance(value["events"], list):
        raise BaselineValidationError("events must be an array")
    _validate_json_value(value, "$")


def _validate_json_value(value: Any, location: str) -> None:
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise BaselineValidationError(f"{location} contains a non-finite number")
        return
    if isinstance(value, str):
        if value.startswith("/") or _WINDOWS_ABSOLUTE.match(value):
            raise BaselineValidationError(f"{location} contains an absolute path")
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _validate_json_value(item, f"{location}[{index}]")
        return
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise BaselineValidationError(f"{location} has a non-string key")
            _validate_json_value(item, f"{location}.{key}")
        return
    raise BaselineValidationError(f"{location} contains non-JSON type {type(value).__name__}")


def load_baseline(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except (OSError, json.JSONDecodeError) as exc:
        raise BaselineValidationError(f"cannot read strict baseline JSON: {exc}") from exc
    validate_baseline(value)
    return value


def _reject_constant(value: str) -> None:
    raise BaselineValidationError(f"non-standard JSON number {value} is forbidden")


def write_baseline(path: Path, value: Mapping[str, Any]) -> None:
    validate_baseline(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n"
    path.write_text(text, encoding="utf-8")


def generate_builtin_baseline(name: str) -> dict[str, Any]:
    generators = {
        "synthetic-corrected-high-altitude-cruise": _synthetic_corrected_cruise,
        "uas-point-mass-v1": _uas_point_mass_v1,
    }
    try:
        value = generators[name]()
    except KeyError as exc:
        raise BaselineValidationError(f"unknown built-in baseline: {name}") from exc
    validate_baseline(value)
    return value


def _synthetic_corrected_cruise() -> dict[str, Any]:
    from Home.BadaAircraftPerformance.BadaCorrectedCruiseStepFile import CorrectedCruiseStepEngine
    from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import (
        CorrectedDynamicsContext,
        CorrectedMode,
    )
    from Home.BadaAircraftPerformance.BadaIntegratorFile import NumericState
    from Home.BadaAircraftPerformance.BadaKernelParametersFile import (
        BadaKernelParameters,
        DragPolar,
        Envelope,
        FuelParameters,
        GroundMovement,
        JetThrustParameters,
        MassParameters,
    )
    from Home.BadaAircraftPerformance.BadaStepCoordinatorFile import CoordinatedState
    from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
        AerodynamicConfiguration,
        FlightPhase,
        SpeedLaw,
    )
    from Home.Environment.AtmosphereModel import AtmosphereModel, mach_to_tas
    from Home.Guidance.SpeedScheduleFile import SpeedSchedule, SpeedTarget

    polars = MappingProxyType({item: DragPolar(0.02, 0.04) for item in AerodynamicConfiguration})
    stalls = MappingProxyType({item: 51.4444444 for item in AerodynamicConfiguration})
    parameters = BadaKernelParameters(
        "SYN",
        "Jet",
        100.0,
        MassParameters(40_000, 60_000, 80_000),
        Envelope(180.0, 0.86, 14_000.0),
        polars,
        JetThrustParameters(200_000, 20_000, 0.0, 0.0, 0.0, 0.08, 0.12, 2_400, 0.20, 0.30),
        FuelParameters(1e-5, 250.0, 0.2, 9_000.0, 1.1, 0.0),
        GroundMovement(2200, 1400),
        "SYNTH_.OPF",
        "a" * 64,
        stalls,
    )
    atmosphere = AtmosphereModel()
    altitude = 10_000.0
    tas = mach_to_tas(0.75, atmosphere.state_at(altitude))
    schedule = SpeedSchedule(
        {
            "cruise": SpeedTarget(
                "MACH",
                0.75,
                "synthetic",
                source_logical_id="SYNTH_.APF",
                source_sha256="b" * 64,
                source_generator_version="baseline-v1",
            )
        },
        30_000.0,
    )
    context = CorrectedDynamicsContext(parameters, atmosphere, schedule, 45.0, track_degrees=90.0)
    initial = CoordinatedState(
        NumericState(altitude, tas, 1_000.0, 60_000.0),
        CorrectedMode(FlightPhase.CRUISE, AerodynamicConfiguration.CLEAN, SpeedLaw.MACH),
    )
    result = CorrectedCruiseStepEngine().preview(initial, 20.0, context)
    final = result.final_state.numeric
    return ScientificBaseline(
        scenario={
            "id": "synthetic-corrected-high-altitude-cruise",
            "phase": "cruise",
            "altitude_m": altitude,
            "mach": 0.75,
            "mass_kg": 60_000.0,
        },
        model={
            "family": "commercial",
            "aircraft": "SYN",
            "dynamics": "corrected-bada3-point-mass",
            "scope": "high-altitude-cruise",
        },
        data={
            "kind": "synthetic",
            "licensed_data": False,
            "opf_logical_id": "SYNTH_.OPF",
            "apf_logical_id": "SYNTH_.APF",
        },
        numerics={"integrator": "midpoint", "requested_step_s": 20.0},
        events=tuple({"id": item.event_id, "time_s": item.time} for item in result.event_records),
        metrics={
            "elapsed_s": result.effective_dt,
            "altitude_m": final.altitude,
            "tas_mps": final.tas,
            "distance_m": final.distance,
            "mass_kg": final.mass,
            "fuel_burn_kg": result.fuel_burn_kg,
        },
        provenance={
            "generator": "Home.Validation.baseline",
            "generator_version": 1,
            "deterministic": True,
        },
    ).to_dict()


def _uas_point_mass_v1() -> dict[str, Any]:
    from Home.Simulation.models import SimulationRequest, UASConfig, UASPoint
    from Home.Simulation.uas import compute_uas

    config = UASConfig(
        vehicle_type="multirotor",
        waypoints=(UASPoint(40.0, 0.0, 20.0),),
        speed_mps=8.0,
        max_duration_s=10.0,
        acceptance_radius_m=2.0,
    )
    result = compute_uas(
        SimulationRequest(
            vehicle_family="uas",
            uas=config,
            time_step_seconds=1.0,
            exporters=(),
            seed=0,
        )
    )
    final = result.samples[-1]
    return ScientificBaseline(
        scenario={
            "id": "uas-point-mass-v1",
            "vehicle_type": "multirotor",
            "waypoints_enu_m": [[40.0, 0.0, 20.0]],
            "seed": 0,
        },
        model={"family": "uas", "dynamics": "point_mass_v1", "degrees_of_freedom": 3},
        data={"kind": "synthetic", "licensed_data": False, "frame": "local-ENU"},
        numerics={"time_step_s": 1.0, "maximum_duration_s": 10.0},
        events=({"id": result.terminationReason, "time_s": result.elapsedTimeSeconds},),
        metrics={
            "completed": result.completed,
            "elapsed_s": result.elapsedTimeSeconds,
            "distance_m": result.distanceMeters,
            "energy_j": result.energyUsedJoules,
            "final_soc": result.finalBatteryStateOfCharge,
            "final_altitude_m": final.altitudeMeters,
            "sample_count": len(result.samples),
        },
        provenance={
            "generator": "Home.Validation.baseline",
            "generator_version": 1,
            "deterministic": True,
        },
    ).to_dict()
