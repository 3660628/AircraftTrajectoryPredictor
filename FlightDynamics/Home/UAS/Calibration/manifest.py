"""Strict calibration manifests and hierarchical leakage guards."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

STAGE_DEPENDENCIES = {
    "mass_properties": (),
    "motor_prop": ("mass_properties",),
    "battery": ("mass_properties",),
    "hover_tethered": ("motor_prop", "battery"),
    "open_loop": ("hover_tethered",),
    "controller": ("open_loop",),
}
STAGE_ORDER = tuple(STAGE_DEPENDENCIES)
IDENTITY_KEYS = (
    "source_dataset",
    "platform_id",
    "hardware_config",
    "battery_id",
    "propeller_id",
    "experiment_day",
    "flight_id",
    "run_id",
    "raw_parent_digest",
)


def _relative(value):
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("manifest paths must be relative and contained")
    return path.as_posix()


@dataclass(frozen=True, slots=True)
class DatasetManifest:
    dataset_id: str
    source_kind: str
    files: tuple[str, ...]
    sha256: Mapping[str, str]
    synthetic: bool
    identity: Mapping[str, str]
    split: str
    parent_dataset_id: str | None
    channels: tuple[Mapping[str, object], ...]

    @classmethod
    def from_dict(cls, value):
        required = {
            "dataset_id",
            "source_kind",
            "files",
            "sha256",
            "synthetic",
            "identity",
            "split",
            "parent_dataset_id",
            "channels",
        }
        if set(value) != required or value["source_kind"] not in {"synthetic", "observational"}:
            raise ValueError("invalid dataset manifest")
        identity = dict(value["identity"])
        if set(identity) != set(IDENTITY_KEYS):
            raise ValueError("dataset identity keys must be exact")
        files = tuple(_relative(str(x)) for x in value["files"])
        if set(files) != set(value["sha256"]):
            raise ValueError("every dataset file requires exactly one hash")
        if value["synthetic"] != (value["source_kind"] == "synthetic"):
            raise ValueError("synthetic flag and source_kind disagree")
        if value["split"] not in {"identification", "development", "release"}:
            raise ValueError("invalid split")
        return cls(
            str(value["dataset_id"]),
            str(value["source_kind"]),
            files,
            dict(value["sha256"]),
            bool(value["synthetic"]),
            identity,
            str(value["split"]),
            None if value["parent_dataset_id"] is None else str(value["parent_dataset_id"]),
            tuple(map(dict, value["channels"])),
        )

    def verify(self, root):
        root = Path(root).resolve()
        for name in self.files:
            path = (root / name).resolve()
            if (
                root not in path.parents
                or hashlib.sha256(path.read_bytes()).hexdigest() != self.sha256[name]
            ):
                raise ValueError(f"dataset hash mismatch: {name}")


@dataclass(frozen=True, slots=True)
class CalibrationStage:
    stage_id: str
    kind: str
    datasets: tuple[str, ...]
    allowed_parameter_paths: tuple[str, ...]
    depends_on: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ExperimentManifest:
    experiment_id: str
    seed: int
    split_manifest: str
    split_hash: str
    stages: tuple[CalibrationStage, ...]

    @classmethod
    def from_dict(cls, value):
        required = {"experiment_id", "seed", "split_manifest", "split_hash", "stages"}
        if set(value) != required:
            if any(
                {"aerodynamics", "controller"} <= set(stage.get("parameter_groups", ()))
                for stage in value.get("stages", ())
            ):
                raise ValueError(
                    "aerodynamics and controller gains cannot be freely fitted together"
                )
            raise ValueError("invalid experiment manifest")
        if len(value["split_hash"]) != 64:
            raise ValueError("split manifest hash must be frozen sha256")
        stages = tuple(
            CalibrationStage(
                str(x["stage_id"]),
                str(x["kind"]),
                tuple(map(str, x["datasets"])),
                tuple(map(str, x["allowed_parameter_paths"])),
                tuple(map(str, x.get("depends_on", ()))),
            )
            for x in value["stages"]
        )
        result = cls(
            str(value["experiment_id"]),
            int(value["seed"]),
            _relative(value["split_manifest"]),
            str(value["split_hash"]),
            stages,
        )
        validate_hierarchy(result)
        return result


def validate_dataset_lineage(manifests):
    by_id = {x.dataset_id: x for x in manifests}
    for item in manifests:
        if item.parent_dataset_id:
            parent = by_id.get(item.parent_dataset_id)
            if (
                parent is None
                or parent.split != item.split
                or parent.identity["raw_parent_digest"] != item.identity["raw_parent_digest"]
            ):
                raise ValueError("derived datasets must inherit split and raw parent")
    for key in ("raw_parent_digest", "battery_id", "flight_id"):
        seen = {}
        for item in manifests:
            value = item.identity[key]
            if value in seen and seen[value] != item.split:
                raise ValueError(f"{key} leaks across splits")
            seen[value] = item.split


def validate_hierarchy(manifest):
    by_id = {s.stage_id: s for s in manifest.stages}
    if len(by_id) != len(manifest.stages):
        raise ValueError("duplicate calibration stage")
    completed = set()
    seen_kinds = []
    for stage in manifest.stages:
        if stage.kind not in STAGE_DEPENDENCIES or STAGE_ORDER.index(stage.kind) < len(seen_kinds):
            raise ValueError("calibration stages must follow fixed hierarchy")
        declared = {by_id[x].kind for x in stage.depends_on if x in by_id}
        if (
            set(stage.depends_on) - set(by_id)
            or not set(stage.depends_on) <= completed
            or not set(STAGE_DEPENDENCIES[stage.kind]) <= declared
        ):
            raise ValueError(f"missing hierarchical dependencies for {stage.kind}")
        if not stage.allowed_parameter_paths or any(
            not p.endswith(".") for p in stage.allowed_parameter_paths
        ):
            raise ValueError("allowed parameter paths must be explicit prefixes")
        if stage.kind == "controller" and any(
            not p.startswith("controller.") for p in stage.allowed_parameter_paths
        ):
            raise ValueError("controller and plant cannot be freely fitted together")
        if stage.kind != "controller" and any(
            p.startswith("controller.") for p in stage.allowed_parameter_paths
        ):
            raise ValueError("plant and controller cannot be freely fitted together")
        completed.add(stage.stage_id)
        seen_kinds.append(stage.kind)


def load_json(path):
    return json.loads(
        Path(path).read_text(encoding="utf-8"),
        parse_constant=lambda token: (_ for _ in ()).throw(ValueError(f"invalid constant {token}")),
    )
