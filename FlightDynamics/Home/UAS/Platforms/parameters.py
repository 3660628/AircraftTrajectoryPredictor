"""Strict immutable platform-parameter packages and explicit calibration overlays."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib.resources import files
from typing import Any

import numpy as np

from Home.Data.errors import OverlayError
from Home.Data.manifest import canonical_digest, freeze_json
from Home.Data.model import PatchAction, PatchOperation
from Home.Data.resolver import apply_record_overlay

_COMPONENTS = (
    "platform",
    "rigid_body",
    "geometry",
    "aerodynamics",
    "propulsion",
    "battery",
    "controller",
    "sensors",
)
_FORBIDDEN_PREFIXES = ("platform.", "provenance.", "frames.", "identity.")
_ALLOWED_CLASSES = frozenset(
    {
        "manufacturer-public",
        "upstream-open-source",
        "observational-fit",
        "engineering-assumption",
        "calibration-required",
    }
)


@dataclass(frozen=True, slots=True)
class ParameterSet:
    platform_id: str
    records: Mapping[str, Mapping[str, Any]]
    digest: str
    overlays: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "records", freeze_json(self.records))
        object.__setattr__(self, "overlays", tuple(self.overlays))

    def value(self, record_id: str, *, require_effective: bool = True) -> Any:
        record = self.records[record_id]
        if require_effective and not record["effective"]["enabled"]:
            raise ValueError(f"parameter requires calibration: {record_id}")
        return record["value"]

    @property
    def calibration_required(self) -> tuple[str, ...]:
        return tuple(
            sorted(
                key
                for key, record in self.records.items()
                if record["source"]["classification"] == "calibration-required"
                or not record["effective"]["enabled"]
            )
        )

    @property
    def coverage(self) -> Mapping[str, Any]:
        counts = {name: 0 for name in sorted(_ALLOWED_CLASSES)}
        for record in self.records.values():
            counts[record["source"]["classification"]] += 1
        return freeze_json(
            {
                "total": len(self.records),
                "classifications": counts,
                "calibration_required": list(self.calibration_required),
            }
        )


def _read_json(resource) -> dict[str, Any]:
    def hook(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    value = json.loads(
        resource.read_text(encoding="utf-8"),
        object_pairs_hook=hook,
        parse_constant=lambda value: (_ for _ in ()).throw(
            ValueError(f"non-finite JSON number: {value}")
        ),
    )
    if not isinstance(value, dict):
        raise ValueError("parameter resource must contain an object")
    return value


def _strict_keys(value: Mapping[str, Any], required: set[str], optional: set[str] = set()) -> None:
    if set(value) - required - optional or not required <= set(value):
        raise ValueError(f"invalid properties: {sorted(set(value) - required - optional)}")


def _validate_record(record: Mapping[str, Any], component: str) -> None:
    _strict_keys(
        record, {"record_id", "value", "unit", "bounds", "uncertainty", "source", "effective"}
    )
    record_id = record["record_id"]
    if not isinstance(record_id, str) or not record_id.startswith(component + "."):
        raise ValueError("record id must be stable and component-qualified")
    source = record["source"]
    _strict_keys(
        source, {"classification", "digest", "path", "locator", "parent_digest"}, {"reason"}
    )
    if source["classification"] not in _ALLOWED_CLASSES:
        raise ValueError("invalid source classification")
    for key, lengths in (("digest", (64,)), ("parent_digest", (40, 64))):
        value = source[key]
        if (
            not isinstance(value, str)
            or len(value) not in lengths
            or any(c not in "0123456789abcdef" for c in value)
        ):
            raise ValueError(f"invalid source {key}")
    path = source["path"]
    if (
        not isinstance(path, str)
        or not path
        or path.startswith("/")
        or ".." in path.split("/")
        or (len(path) > 1 and path[1] == ":")
    ):
        raise ValueError("source path must be relative")
    effective = record["effective"]
    _strict_keys(effective, {"enabled", "reason"})
    if source["classification"] == "calibration-required" and (
        record["value"] is not None or effective["enabled"]
    ):
        raise ValueError("calibration-required parameters must be missing and disabled")
    if source["classification"] in {
        "engineering-assumption",
        "calibration-required",
    } and not source.get("reason"):
        raise ValueError("assumptions and missing parameters require a reason")
    canonical_digest(record)


def _vector(value: Any, name: str, size: int = 3) -> np.ndarray:
    array = np.asarray(value, dtype=float)
    if array.shape != (size,) or not np.isfinite(array).all():
        raise ValueError(f"{name} must be a finite {size}-vector")
    return array


def _validate_physics(records: Mapping[str, Mapping[str, Any]]) -> None:
    def enabled(key):
        return key in records and records[key]["effective"]["enabled"]

    def value(key):
        return records[key]["value"]

    if (
        value("platform.units") != "SI"
        or value("platform.world_frame") != "ENU"
        or value("platform.body_frame") != "FRD"
    ):
        raise ValueError("platform package requires SI/ENU/FRD")
    if enabled("rigid_body.mass_kg") and (
        not isinstance(value("rigid_body.mass_kg"), (int, float))
        or value("rigid_body.mass_kg") <= 0
    ):
        raise ValueError("mass must be positive")
    if enabled("rigid_body.inertia_body_kg_m2"):
        inertia = np.asarray(value("rigid_body.inertia_body_kg_m2"), dtype=float)
        if (
            inertia.shape != (3, 3)
            or not np.isfinite(inertia).all()
            or not np.allclose(inertia, inertia.T)
            or np.min(np.linalg.eigvalsh(inertia)) <= 0
        ):
            raise ValueError("inertia must be finite symmetric positive definite")
        diagonal = np.diag(inertia)
        if any(diagonal[i] >= diagonal[(i + 1) % 3] + diagonal[(i + 2) % 3] for i in range(3)):
            raise ValueError("inertia violates principal-moment triangle inequalities")
    if enabled("geometry.rotor_axes_frd"):
        axes = value("geometry.rotor_axes_frd")
        directions = value("geometry.rotor_rotation_directions")
        positions = value("geometry.rotor_positions_frd_m")
        if not (len(axes) == len(directions) == len(positions) == value("propulsion.motor_count")):
            raise ValueError("rotor arrays must match motor count")
        if any(
            not math.isclose(
                float(np.linalg.norm(_vector(axis, "rotor axis"))), 1.0, rel_tol=0, abs_tol=1e-9
            )
            for axis in axes
        ):
            raise ValueError("rotor axes must be unit vectors")
        if any(direction not in (-1, 1) for direction in directions) or set(directions) != {-1, 1}:
            raise ValueError("rotor rotation directions must contain alternating signs")
        for position in positions:
            _vector(position, "rotor position")
    map_keys = (
        "propulsion.propeller.advance_ratio",
        "propulsion.propeller.ct",
        "propulsion.propeller.cq",
    )
    if any(enabled(key) for key in map_keys):
        if not all(enabled(key) for key in map_keys):
            raise ValueError("CT/CQ maps must be complete")
        axes = value(map_keys[0])
        ct = value(map_keys[1])
        cq = value(map_keys[2])
        if (
            len(axes) < 2
            or len(axes) != len(ct)
            or len(axes) != len(cq)
            or any(b <= a for a, b in zip(axes, axes[1:]))
        ):
            raise ValueError("CT/CQ axes must be strictly monotonic and aligned")
        if not np.isfinite(np.asarray(axes, dtype=float)).all() or not np.isfinite(
            np.asarray(ct, dtype=float)
        ).all() or not np.isfinite(np.asarray(cq, dtype=float)).all():
            raise ValueError("CT/CQ maps must be finite")
    motor = (
        "propulsion.motor.resistance_ohm",
        "propulsion.motor.inductance_h",
        "propulsion.motor.torque_constant_nm_a",
        "propulsion.motor.back_emf_v_per_radps",
        "propulsion.motor.inertia_kg_m2",
    )
    if any(enabled(key) for key in motor):
        if not all(
            enabled(key) and isinstance(value(key), (int, float)) and value(key) > 0
            for key in motor
        ):
            raise ValueError("motor constants must be complete and positive")
    battery = (
        "battery.capacity_c",
        "battery.ocv_soc",
        "battery.ocv_v",
        "battery.resistance_ohm",
        "battery.rc_resistance_ohm",
        "battery.rc_capacitance_f",
        "battery.current_envelope_a",
        "battery.temperature_envelope_k",
    )
    if any(enabled(key) for key in battery):
        if not all(enabled(key) for key in battery):
            raise ValueError("battery OCV/ECM and envelopes must be complete")
        soc, ocv = value("battery.ocv_soc"), value("battery.ocv_v")
        if (
            len(soc) < 2
            or len(soc) != len(ocv)
            or soc[0] != 0
            or soc[-1] != 1
            or any(b <= a for a, b in zip(soc, soc[1:]))
            or any(b < a for a, b in zip(ocv, ocv[1:]))
        ):
            raise ValueError("battery OCV axes must be monotonic")
        if any(
            value(key) <= 0
            for key in (
                "battery.capacity_c",
                "battery.resistance_ohm",
                "battery.rc_resistance_ohm",
                "battery.rc_capacitance_f",
            )
        ):
            raise ValueError("battery ECM constants must be positive")
        current, temp = value("battery.current_envelope_a"), value("battery.temperature_envelope_k")
        if (
            len(current) != 2
            or current[0] >= 0
            or current[1] <= 0
            or len(temp) != 2
            or temp[0] <= 0
            or temp[0] >= temp[1]
        ):
            raise ValueError("battery current/temperature envelopes invalid")
    rates = [key for key in records if key.startswith("controller.") and key.endswith("_rate_hz")]
    effective_rates = [key for key in rates if enabled(key)]
    if effective_rates:
        base = value("controller.base_rate_hz")
        if (
            not isinstance(base, int)
            or base <= 0
            or any(
                not isinstance(value(key), int) or value(key) <= 0 or base % value(key)
                for key in effective_rates
            )
        ):
            raise ValueError("controller rates must be positive integer divisors of base rate")


def load_parameter_package(
    platform_id: str, overlays: Sequence[Mapping[str, Any]] = ()
) -> ParameterSet:
    root = files(__package__).joinpath(f"data/{platform_id}")
    package = _read_json(root.joinpath("package.json"))
    _strict_keys(
        package,
        {
            "schema_version",
            "platform_id",
            "units",
            "world_frame",
            "body_frame",
            "components",
            "provenance",
        },
    )
    if (
        package["schema_version"] != "platform-parameter-package-v1"
        or package["platform_id"] != platform_id
        or package["units"] != "SI"
        or package["world_frame"] != "ENU"
        or package["body_frame"] != "FRD"
        or tuple(component.removesuffix(".json") for component in package["components"])
        != _COMPONENTS
    ):
        raise ValueError("invalid platform parameter package manifest")
    records = {}
    for name in _COMPONENTS:
        document = _read_json(root.joinpath(f"{name}.json"))
        _strict_keys(document, {"schema_version", "platform_id", "component", "records"})
        if (
            document["schema_version"] != "platform-parameters-v1"
            or document["platform_id"] != platform_id
            or document["component"] != name
            or not isinstance(document["records"], list)
        ):
            raise ValueError("invalid component document")
        for record in document["records"]:
            _validate_record(record, name)
            if record["record_id"] in records:
                raise ValueError("duplicate parameter record id")
            records[record["record_id"]] = record
    base_digest = canonical_digest(records)
    overlay_ids = []
    touched = set()
    all_operations = []
    for document in overlays:
        _strict_keys(
            document,
            {
                "schema_version",
                "overlay_id",
                "platform_id",
                "base_digest",
                "allowed_paths",
                "operations",
                "provenance",
            },
        )
        if (
            document["schema_version"] != "calibration-overlay-v1"
            or document["platform_id"] != platform_id
            or document["base_digest"] != base_digest
        ):
            raise OverlayError("overlay identity/base digest mismatch")
        allowed = tuple(document["allowed_paths"])
        for item in document["operations"]:
            _strict_keys(item, {"action", "record_id", "base_digest", "old_value_digest", "value"})
            record_id = item["record_id"]
            if item["base_digest"] != base_digest:
                raise OverlayError("operation base digest mismatch")
            if record_id.startswith(_FORBIDDEN_PREFIXES) or not any(
                record_id.startswith(prefix) for prefix in allowed
            ):
                raise OverlayError(f"overlay path not allowed: {record_id}")
            if record_id in touched:
                raise OverlayError(f"multiple overlays conflict: {record_id}")
            touched.add(record_id)
            value_record = item["value"]
            if value_record is not None:
                component = record_id.split(".", 1)[0]
                _validate_record(value_record, component)
                if value_record["record_id"] != record_id:
                    raise OverlayError("overlay value record id mismatch")
            all_operations.append(
                PatchOperation(
                    PatchAction(item["action"]),
                    record_id,
                    item["base_digest"],
                    item["old_value_digest"],
                    value_record,
                )
            )
        overlay_ids.append(document["overlay_id"])
    if all_operations:
        records = dict(apply_record_overlay(records, tuple(all_operations)))
    _validate_physics(records)
    return ParameterSet(platform_id, records, canonical_digest(records), tuple(overlay_ids))
