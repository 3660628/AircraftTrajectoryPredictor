"""Runtime bindings and explicit provider construction for resolved datasets."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from Home.Data.catalog import DataCatalog, descriptor_from_path
from Home.Data.errors import DataSelectionError
from Home.Data.manifest import tree_digest
from Home.Data.model import (
    DataSelection,
    DatasetKey,
    DatasetRole,
    DomainSelection,
    LicenseGrant,
    Permission,
    ResolvedDataBundle,
)
from Home.Data.resolver import DatasetResolver
from Home.Data.spatial import SpatialReference


@dataclass(frozen=True)
class DatasetBinding:
    key: DatasetKey
    path: Path
    parser: str
    parser_version: str = "1"
    spatial_reference: SpatialReference | None = None


@dataclass(frozen=True)
class RuntimeDataBundle:
    resolved: ResolvedDataBundle
    bindings: tuple[DatasetBinding, ...]

    @property
    def digest(self) -> str:
        return self.resolved.digest

    def binding(self, domain: str) -> DatasetBinding | None:
        matches = [item for item in self.bindings if item.key.domain == domain]
        if len(matches) > 1:
            raise DataSelectionError(f"domain {domain!r} has multiple runtime bindings")
        return matches[0] if matches else None

    def validate(self) -> None:
        descriptors = {item.descriptor.key: item.descriptor for item in self.resolved.datasets}
        selected = {
            key
            for domain in self.resolved.selection.domains
            for key in (*domain.keys, *domain.overlays)
        }
        if set(descriptors) != selected or {item.key for item in self.bindings} != selected:
            raise DataSelectionError(
                "resolved bundle descriptors and bindings do not match selection"
            )
        for domain in self.resolved.selection.domains:
            if set(domain.keys) & set(domain.overlays):
                raise DataSelectionError("overlay datasets must not also be selected as base datasets")
            domain_descriptors = [descriptors[key] for key in (*domain.keys, *domain.overlays)]
            if any(descriptors[key].role is not DatasetRole.SUPPLEMENT for key in domain.overlays):
                raise DataSelectionError("explicit overlays must have the supplement role")
            runtime_authorities = [
                item for item in domain_descriptors if item.role is DatasetRole.RUNTIME_AUTHORITY
            ]
            if domain.domain == "uas-platform-parameters":
                if len(runtime_authorities) != 1 or any(
                    item.role is not DatasetRole.SUPPLEMENT
                    for item in domain_descriptors
                    if item not in runtime_authorities
                ):
                    raise DataSelectionError(
                        "UAS platform runtime requires exactly one authority plus explicit supplements"
                    )
            if domain.domain == "uas-observations" and runtime_authorities:
                raise DataSelectionError(
                    "UAS observations are lineage only and cannot be runtime authority"
                )
        for binding in self.bindings:
            descriptor = descriptors[binding.key]
            if binding.key.domain in {"terrain", "obstacles", "airspace"}:
                if binding.spatial_reference is None:
                    raise DataSelectionError(
                        f"{binding.key.domain} runtime binding requires spatial reference"
                    )
                try:
                    binding.spatial_reference.require_runtime_authority(binding.key.domain)
                except ValueError as exc:
                    raise DataSelectionError(str(exc)) from exc
            if (
                descriptor.role is not DatasetRole.RUNTIME_AUTHORITY
                and descriptor.role is not DatasetRole.SUPPLEMENT
            ):
                raise DataSelectionError(f"dataset is not a runtime dataset: {binding.key}")
            if descriptor.license.runtime_use is not Permission.ALLOWED:
                raise DataSelectionError(
                    f"dataset runtime permission is not allowed: {binding.key}"
                )
            digest, count, size = tree_digest(binding.path)
            if (digest, count, size) != (
                descriptor.content_digest,
                descriptor.file_count,
                descriptor.size_bytes,
            ):
                raise DataSelectionError(f"dataset digest drift: {binding.key}")


def resolve_runtime_bundle(
    catalog: DataCatalog, selection: DataSelection, bindings: Mapping[DatasetKey, str | Path]
) -> RuntimeDataBundle:
    resolved = DatasetResolver(catalog).resolve(selection)
    runtime = RuntimeDataBundle(
        resolved,
        tuple(
            DatasetBinding(
                key,
                Path(path),
                catalog.get(key).format,
                catalog.get(key).schema,
                SpatialReference(**dict(catalog.get(key).coverage["spatial_reference"]))
                if "spatial_reference" in catalog.get(key).coverage
                else None,
            )
            for key, path in sorted(bindings.items())
        ),
    )
    runtime.validate()
    return runtime


def unregistered_local_bundle(
    *,
    bada_dir: Path | None = None,
    weather_path: Path | None = None,
    weather_format: str | None = None,
    provenance: LicenseGrant | None = None,
) -> RuntimeDataBundle | None:
    specs = []
    if bada_dir is not None:
        specs.append(
            ("aircraft-performance", Path(bada_dir), "EUROCONTROL-BADA", "bada-file-set-v1")
        )
    if weather_path is not None:
        specs.append(("weather", Path(weather_path), weather_format or "auto", "weather-source-v1"))
    if not specs:
        return None
    if provenance is None:
        raise DataSelectionError(
            "unregistered local data requires explicit license provenance"
        )
    descriptors = []
    bindings = {}
    selections = []
    grant = provenance
    for domain, path, fmt, schema in specs:
        digest, _, _ = tree_digest(path)
        key = DatasetKey(domain, "unregistered-local", path.name, digest[:12])
        descriptor = descriptor_from_path(
            key=key,
            path=path,
            role=DatasetRole.RUNTIME_AUTHORITY,
            format=fmt,
            schema=schema,
            source_revision=digest,
            license=grant,
            uri=path.name,
        )
        descriptors.append(descriptor)
        bindings[key] = path
        selections.append(DomainSelection(domain, (key,)))
    return resolve_runtime_bundle(
        DataCatalog(descriptors), DataSelection(tuple(selections)), bindings
    )
