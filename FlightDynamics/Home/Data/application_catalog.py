"""Single application catalog and runtime-binding factory."""

from __future__ import annotations

from pathlib import Path
from typing import Mapping

from Home.Data.catalog import (
    DataCatalog,
    builtin_environment_descriptors,
    uas_platform_data_descriptors,
)
from Home.Data.model import DataSelection, DatasetDescriptor, DatasetKey, data_selection_from_dict
from Home.Data.runtime import RuntimeDataBundle, resolve_runtime_bundle

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _application_descriptors(project_root: str | Path) -> tuple[DatasetDescriptor, ...]:
    root = Path(project_root)
    uas_parameters, _observations, _overlay, _documentation = uas_platform_data_descriptors(root)
    return (*builtin_environment_descriptors(root), uas_parameters)


def application_catalog(project_root: str | Path = PROJECT_ROOT) -> DataCatalog:
    """Build the authoritative catalog exposed by every application boundary."""
    return DataCatalog(_application_descriptors(project_root))


def resolve_application_runtime_bundle(
    selection: DataSelection | Mapping,
    project_root: str | Path = PROJECT_ROOT,
) -> RuntimeDataBundle:
    """Resolve catalog selection to verified local packaged-data bindings."""
    if not isinstance(selection, DataSelection):
        selection = data_selection_from_dict(selection)
    root = Path(project_root)
    catalog = application_catalog(root)
    bindings: dict[DatasetKey, Path] = {}
    for domain in selection.domains:
        for key in (*domain.keys, *domain.overlays):
            descriptor = catalog.get(key)
            if descriptor.uri is None:
                raise ValueError(f"selected dataset is unavailable for runtime binding: {key}")
            bindings[key] = root / "FlightDynamics" / descriptor.uri
    return resolve_runtime_bundle(catalog, selection, bindings)
