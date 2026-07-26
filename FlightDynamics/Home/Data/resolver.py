"""Independent explicit dataset selection and deterministic record overlays."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from Home.Data.catalog import DataCatalog
from Home.Data.errors import DataSelectionError, LicenseError, OverlayError
from Home.Data.manifest import canonical_digest, freeze_json
from Home.Data.model import (
    DataSelection,
    DatasetRole,
    MergePolicy,
    PatchAction,
    PatchOperation,
    Permission,
    ResolvedDataBundle,
    ResolvedDataset,
)


def apply_record_overlay(
    base_records: Mapping[str, Mapping[str, Any]], operations: tuple[PatchOperation, ...]
) -> Mapping[str, Any]:
    records = {record_id: freeze_json(value) for record_id, value in base_records.items()}
    base_digest = canonical_digest(records)
    if any(operation.base_digest != base_digest for operation in operations):
        raise OverlayError("overlay base digest does not match")
    seen: set[str] = set()
    for operation in operations:
        if operation.record_id in seen:
            raise OverlayError("an overlay may touch each record at most once")
        seen.add(operation.record_id)
        exists = operation.record_id in records
        if operation.action is PatchAction.ADD:
            if exists:
                raise OverlayError(f"cannot add existing record: {operation.record_id}")
            records[operation.record_id] = operation.value
            continue
        if not exists:
            raise OverlayError(f"record does not exist: {operation.record_id}")
        if canonical_digest(records[operation.record_id]) != operation.old_value_digest:
            raise OverlayError(f"old value digest does not match: {operation.record_id}")
        if operation.action is PatchAction.REPLACE:
            records[operation.record_id] = operation.value
        elif operation.action is PatchAction.DEPRECATE:
            current = dict(records[operation.record_id])
            current["deprecated"] = True
            records[operation.record_id] = freeze_json(current)
        else:
            del records[operation.record_id]
    return freeze_json(dict(sorted(records.items())))


class DatasetResolver:
    def __init__(self, catalog: DataCatalog) -> None:
        self.catalog = catalog

    def resolve(self, selection: DataSelection, *, runtime: bool = True) -> ResolvedDataBundle:
        datasets: list[ResolvedDataset] = []
        for domain in selection.domains:
            keys = (*domain.keys, *domain.overlays)
            descriptors = [self.catalog.get(key) for key in keys]
            if runtime:
                for descriptor in descriptors:
                    if descriptor.license.runtime_use is not Permission.ALLOWED:
                        raise LicenseError(
                            f"dataset is not licensed for runtime use: {descriptor.key}"
                        )
            if domain.merge_policy is MergePolicy.RETAIN_CONFLICTS and any(
                descriptor.role is DatasetRole.RUNTIME_AUTHORITY for descriptor in descriptors
            ):
                raise DataSelectionError("retain-conflicts cannot produce runtime authority")
            overlay_keys = (
                domain.overlays if domain.merge_policy is MergePolicy.OVERLAY_EXPLICIT else ()
            )
            datasets.extend(
                ResolvedDataset(
                    descriptor, overlay_keys=overlay_keys if descriptor.key in domain.keys else ()
                )
                for descriptor in descriptors
            )
        return ResolvedDataBundle(selection, tuple(datasets))
