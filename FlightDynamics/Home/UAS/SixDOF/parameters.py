"""Controlled, versioned JSON/CSV parameter loading with provenance checks."""

import csv
import hashlib
import json
from dataclasses import dataclass
from importlib.resources import files

ALLOWED_MODEL_IDS = frozenset(
    {"research_fixed_wing_v1", "research_quadrotor_v1", "crazyflie_2_1_public_v1"}
)


@dataclass(frozen=True, slots=True)
class ParameterSet:
    model_id: str
    vehicle_type: str
    parameters: dict
    valid_ranges: dict
    provenance: dict
    schema_version: str


def load_builtin(model_id):
    if model_id not in ALLOWED_MODEL_IDS:
        raise ValueError("unregistered model_id")
    data = json.loads(files(__package__).joinpath(f"data/{model_id}.json").read_text())
    required = {
        "schema_version",
        "model_id",
        "vehicle_type",
        "provenance",
        "units",
        "frames",
        "parameters",
    }
    if (
        set(data) < required
        or data["schema_version"] != "uas-sixdof-parameters-v1"
        or data["model_id"] != model_id
        or data["units"] != "SI"
        or data["frames"] != "ENU/FRD"
        or data["provenance"].get("source")
        not in {
            "synthetic-research-baseline/not-real-aircraft",
            "public-manufacturer-specification/research-baseline",
        }
    ):
        raise ValueError("invalid parameter document")
    digest = hashlib.sha256(
        json.dumps(data["parameters"], sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if digest != data["provenance"].get("sha256"):
        raise ValueError("parameter hash mismatch")
    return ParameterSet(
        model_id,
        data["vehicle_type"],
        data["parameters"],
        data.get("valid_ranges", {}),
        data["provenance"],
        data["schema_version"],
    )


def load_csv_rows(name):
    if name not in {"research_fixed_wing_v1_coefficients.csv", "research_quadrotor_v1_rotors.csv"}:
        raise ValueError("unregistered CSV")
    return tuple(
        csv.DictReader(files(__package__).joinpath(f"data/{name}").read_text().splitlines())
    )
