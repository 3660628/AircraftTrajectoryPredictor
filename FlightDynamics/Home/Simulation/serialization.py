"""Serialization helpers tolerant of legacy SimulationResult-like objects."""

from __future__ import annotations

import math
from dataclasses import asdict, is_dataclass
from typing import Any

_SAMPLE_FIELDS = (
    "name",
    "elapsedTimeSeconds",
    "latitudeDegrees",
    "longitudeDegrees",
    "altitudeMeters",
    "trueAirSpeedMetersPerSecond",
    "groundSpeedMetersPerSecond",
    "groundTrackDegrees",
    "commandedGroundTrackDegrees",
    "resultingGroundTrackDegrees",
    "airHeadingDegrees",
    "eventIds",
)
_RESULT_FIELDS = (
    "completed",
    "flightType",
    "elapsedTimeSeconds",
    "distanceMeters",
    "initialMassKilograms",
    "finalMassKilograms",
    "terminationReason",
    "energyUsedJoules",
    "finalBatteryStateOfCharge",
)


def sample_to_dict(sample: Any) -> dict[str, Any]:
    if is_dataclass(sample):
        return asdict(sample)
    return {name: getattr(sample, name, None) for name in _SAMPLE_FIELDS}


def result_to_dict(result: Any) -> dict[str, Any]:
    value = {name: _json_value(getattr(result, name, None)) for name in _RESULT_FIELDS}
    value["samples"] = [
        _json_value(sample_to_dict(item)) for item in getattr(result, "samples", ())
    ]
    value["constraintEvaluations"] = _json_value(getattr(result, "constraintEvaluations", ()))
    value["warnings"] = list(getattr(result, "warnings", ()))
    value["artifacts"] = list(getattr(result, "artifacts", ()))
    return value


def _json_value(value: Any) -> Any:
    if is_dataclass(value):
        return {key: _json_value(item) for key, item in asdict(value).items()}
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_value(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("simulation output cannot contain NaN or infinity")
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)
