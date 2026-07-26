"""Stable end-to-end platform calibration artifact entry point."""

from __future__ import annotations

import hashlib
from pathlib import Path

from Home.Data.manifest import canonical_digest
from Home.UAS.Calibration.report import write_uas_report
from Home.UAS.Platforms.parameters import load_parameter_package


def _file_digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def calibrate_platform(
    *,
    platform_id,
    overlay_id,
    parameter_values,
    allowed_parameter_paths,
    experiment_id,
    split_hash,
    dataset_hashes,
    output_directory,
    existing_overlays=(),
    report_metrics=None,
    error_budget=None,
):
    base = load_parameter_package(platform_id, existing_overlays)
    before_digest = base.digest
    touched = set()
    for overlay in existing_overlays:
        touched.update(op["record_id"] for op in overlay["operations"])
    conflicts = touched & set(parameter_values)
    if conflicts:
        raise ValueError(f"multiple overlays conflict: {sorted(conflicts)}")
    operations = []
    for record_id, value in sorted(parameter_values.items()):
        if not any(record_id.startswith(prefix) for prefix in allowed_parameter_paths):
            raise ValueError(f"overlay path not allowed: {record_id}")
        old = base.records.get(record_id)
        record = dict(old) if old else None
        if record is None:
            raise ValueError(f"unknown parameter record: {record_id}")
        record["value"] = value
        record["source"] = {
            "classification": "observational-fit",
            "digest": canonical_digest(value),
            "path": "SUPPLEMENT.json",
            "locator": experiment_id,
            "parent_digest": before_digest,
        }
        record["effective"] = {
            "enabled": True,
            "reason": "calibrated from frozen identification split",
        }
        operations.append(
            {
                "action": "replace",
                "record_id": record_id,
                "base_digest": before_digest,
                "old_value_digest": canonical_digest(old),
                "value": record,
            }
        )
    lineage = {
        "experiment_id": experiment_id,
        "split_hash": split_hash,
        "dataset_hashes": dict(sorted(dataset_hashes.items())),
        "base_hash_before": before_digest,
        "base_hash_after": before_digest,
        "raw_immutable": True,
    }
    overlay = {
        "schema_version": "calibration-overlay-v1",
        "overlay_id": overlay_id,
        "platform_id": platform_id,
        "base_digest": before_digest,
        "allowed_paths": list(allowed_parameter_paths),
        "operations": operations,
        "provenance": {
            "classification": "observational-fit",
            "digest": canonical_digest(lineage),
            "path": "SUPPLEMENT.json",
            "locator": experiment_id,
            "parent_digest": before_digest,
        },
    }
    load_parameter_package(platform_id, (*existing_overlays, overlay))
    supplement = {
        "schema_version": "calibration-supplement-v1",
        "descriptor": "SUPPLEMENT",
        "platform_id": platform_id,
        "overlay_id": overlay_id,
        "lineage": lineage,
    }
    report = {
        "schema_version": "uas-calibration-report-v1",
        "platform_id": platform_id,
        "overlay_id": overlay_id,
        "lineage": lineage,
        "metrics": report_metrics or {},
        "error_budget": error_budget or {},
        "artifacts": {"overlay": "calibration-overlay.json", "supplement": "SUPPLEMENT.json"},
    }
    root = Path(output_directory)
    root.mkdir(parents=True, exist_ok=True)
    write_uas_report(root / "calibration-overlay.json", overlay)
    write_uas_report(root / "SUPPLEMENT.json", supplement)
    write_uas_report(root / "calibration-report.json", report)
    if load_parameter_package(platform_id).digest != before_digest:
        raise RuntimeError("base parameters changed")
    return {
        "overlay": overlay,
        "report": report,
        "supplement": supplement,
        "paths": tuple(
            str(root / name)
            for name in ("calibration-overlay.json", "calibration-report.json", "SUPPLEMENT.json")
        ),
    }
