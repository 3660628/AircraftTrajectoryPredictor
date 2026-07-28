"""Fail-closed descriptor catalog and tracked declarations."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from Home.Data.errors import CatalogConflictError, DataSelectionError, LicenseError
from Home.Data.manifest import tree_digest
from Home.Data.model import DatasetDescriptor, DatasetKey, DatasetRole, LicenseGrant, Permission


class DataCatalog:
    def __init__(self, descriptors: Iterable[DatasetDescriptor] = ()) -> None:
        self._descriptors: dict[DatasetKey, DatasetDescriptor] = {}
        for descriptor in descriptors:
            self.register(descriptor)

    def register(self, descriptor: DatasetDescriptor) -> None:
        previous = self._descriptors.get(descriptor.key)
        if previous is not None:
            detail = (
                "digest drift"
                if previous.content_digest != descriptor.content_digest
                else "duplicate key"
            )
            raise CatalogConflictError(f"{detail}: {descriptor.key}")
        if (
            descriptor.role is DatasetRole.RUNTIME_AUTHORITY
            and descriptor.license.runtime_use is not Permission.ALLOWED
        ):
            raise LicenseError(
                f"runtime authority is not licensed for runtime use: {descriptor.key}"
            )
        self._descriptors[descriptor.key] = descriptor

    def get(self, key: DatasetKey) -> DatasetDescriptor:
        try:
            return self._descriptors[key]
        except KeyError as exc:
            raise DataSelectionError(f"dataset is not registered: {key}") from exc

    def list(self, domain: str | None = None) -> tuple[DatasetDescriptor, ...]:
        return tuple(
            self._descriptors[key]
            for key in sorted(self._descriptors)
            if domain is None or key.domain == domain
        )

    def list_prefix(self, domain_prefix: str) -> tuple[DatasetDescriptor, ...]:
        """List domains by explicit prefix; ``list`` remains exact-match only."""
        return tuple(
            self._descriptors[key]
            for key in sorted(self._descriptors)
            if key.domain.startswith(domain_prefix)
        )

    def require_unambiguous(self, domain: str) -> DatasetDescriptor:
        candidates = self.list(domain)
        if len(candidates) != 1:
            raise DataSelectionError(
                f"domain {domain!r} has {len(candidates)} candidates; explicit selection required"
            )
        return candidates[0]


def descriptor_from_path(
    *,
    key: DatasetKey,
    path: str | Path,
    role: DatasetRole,
    format: str,
    schema: str,
    source_revision: str,
    license: LicenseGrant,
    coverage=None,
    quality=None,
    mutable: bool = False,
    uri: str | None = None,
) -> DatasetDescriptor:
    digest, count, size = tree_digest(path)
    return DatasetDescriptor(
        key,
        role,
        format,
        schema,
        source_revision,
        digest,
        count,
        size,
        license,
        coverage or {},
        quality or {},
        mutable=mutable,
        uri=uri,
    )


def bada_registry_descriptors(registry) -> tuple[DatasetDescriptor, ...]:
    """Map BadaDataRegistry inventory to generic descriptors without changing its API."""
    from Home.Data.manifest import canonical_digest
    from Home.Data.model import Lineage

    result = []
    grants = LicenseGrant(
        "EUROCONTROL-BADA-restricted",
        Permission.ALLOWED,
        Permission.ALLOWED,
        Permission.PROHIBITED,
        Permission.PROHIBITED,
        "EUROCONTROL BADA terms apply",
    )
    for source in registry.listSources():
        records = registry.filesFor(source.sourceId, source.family, source.version)
        inventory = [(record.relativePath, record.sha256, record.sizeBytes) for record in records]
        digest = canonical_digest({"files": inventory})
        coverage = {
            item.aircraft: {
                "available": item.availableKinds,
                "missing": item.missingKinds,
                "completeness": item.completeness,
            }
            for item in registry.aircraftCoverage(source.sourceId, source.family, source.version)
        }
        result.append(
            DatasetDescriptor(
                DatasetKey(
                    "aircraft-performance", source.sourceId, source.family.lower(), source.version
                ),
                DatasetRole(source.role),
                "EUROCONTROL-BADA",
                "bada-file-set-v1",
                source.version,
                digest,
                len(records),
                sum(record.sizeBytes for record in records),
                grants,
                coverage,
                {"dummy_only": source.dummyOnly},
                Lineage(transformation="BadaDataRegistry metadata mapping"),
                False,
            )
        )
    return tuple(sorted(result, key=lambda item: item.key))


def descriptors_from_external_declarations(
    catalog_path: str | Path, lock_path: str | Path | None = None
) -> tuple[DatasetDescriptor, ...]:
    """Map declarations/lock metadata without opening restricted dataset payloads."""
    import json

    from Home.Data.manifest import canonical_digest

    catalog_data = json.loads(Path(catalog_path).read_text(encoding="utf-8"))
    lock_by_id = {}
    if lock_path is not None and Path(lock_path).exists():
        lock = json.loads(Path(lock_path).read_text(encoding="utf-8"))
        lock_by_id = {source["id"]: source for source in lock.get("sources", ())}
    result = []
    for source in catalog_data.get("sources", ()):
        source_id = source["id"]
        locked = lock_by_id.get(source_id, {})
        revision = locked.get("commit", source.get("commit", "unknown"))
        count = int(locked.get("fileCount", 0))
        size = int(
            locked.get("sizeBytes", sum(item.get("size", 0) for item in locked.get("files", ())))
        )
        digest = locked.get("treeSha256") or canonical_digest(
            {
                "source": source_id,
                "revision": revision,
                "files": [
                    (item.get("path"), item.get("sha256"), item.get("size"))
                    for item in locked.get("files", ())
                ],
            }
        )
        result.append(
            DatasetDescriptor(
                DatasetKey("external-reference", source_id, "declared-tree", str(revision)),
                DatasetRole.REFERENCE_ONLY,
                "declared-tree",
                "external-data-lock-v2",
                str(revision),
                digest,
                count,
                size,
                LicenseGrant(
                    "unknown",
                    Permission.ALLOWED,
                    Permission.UNKNOWN,
                    Permission.PROHIBITED,
                    Permission.UNKNOWN,
                ),
                {},
                {"declaration_role": source.get("role", "")},
                mutable=False,
            )
        )
    return tuple(sorted(result, key=lambda item: item.key))


def builtin_environment_descriptors(project_root: str | Path) -> tuple[DatasetDescriptor, ...]:
    """Describe tracked navigation datasets with their actual upstream licenses."""
    root = Path(project_root) / "FlightDynamics/Home/Environment"
    specifications = (
        (
            "airports",
            "openflights",
            "Airports.csv",
            "OpenFlights-ODbL-1.0",
            Permission.ALLOWED,
            Permission.ALLOWED,
        ),
        (
            "runways",
            "ourairports",
            "RunWays.csv",
            "Public-Domain",
            Permission.ALLOWED,
            Permission.ALLOWED,
        ),
        (
            "waypoints",
            "ourairports",
            "WayPoints.csv",
            "Public-Domain",
            Permission.ALLOWED,
            Permission.ALLOWED,
        ),
    )
    descriptors = []
    for dataset_id, source_id, filename, license_id, redistribution, derivatives in specifications:
        descriptors.append(
            descriptor_from_path(
                key=DatasetKey(dataset_id, source_id, dataset_id, "tracked"),
                path=root / filename,
                role=DatasetRole.RUNTIME_AUTHORITY,
                format="csv",
                schema=f"legacy-{dataset_id}-csv-v1",
                source_revision="repository-tracked",
                license=LicenseGrant(
                    license_id, Permission.ALLOWED, Permission.ALLOWED, redistribution, derivatives
                ),
                quality={"certified_navigation": False},
                uri=f"Home/Environment/{filename}",
            )
        )
    return tuple(descriptors)


def project_route_fixes_descriptor(
    path: str | Path, *, version: str = "tracked"
) -> DatasetDescriptor:
    return descriptor_from_path(
        key=DatasetKey("waypoints", "aircraft-trajectory-predictor", "route-fixes", version),
        path=path,
        role=DatasetRole.SUPPLEMENT,
        format="csv",
        schema="route-fixes-csv-v1",
        source_revision=version,
        license=LicenseGrant(
            "GPL-3.0-or-later",
            Permission.ALLOWED,
            Permission.ALLOWED,
            Permission.ALLOWED,
            Permission.ALLOWED,
        ),
        quality={"certified_navigation": False},
        uri="Home/Environment/route_fixes.csv",
    )


def uas_platform_data_descriptors(project_root: str | Path) -> tuple[DatasetDescriptor, ...]:
    """Describe packaged parameters, reference observations, overlays, and documentation."""
    from Home.Data.manifest import canonical_digest
    from Home.Data.model import Lineage

    project = Path(project_root)
    package = project / "FlightDynamics/Home/UAS/Platforms/data/crazyflie_2_1_public_v1"
    catalog = project / "docs/uas-public-data-sources.json"
    common = LicenseGrant(
        "GPL-3.0-or-later",
        Permission.ALLOWED,
        Permission.ALLOWED,
        Permission.ALLOWED,
        Permission.ALLOWED,
    )
    parameters = descriptor_from_path(
        key=DatasetKey(
            "uas-platform-parameters",
            "aircraft-trajectory-predictor",
            "crazyflie_2_1_public_v1",
            "v1",
        ),
        path=package,
        role=DatasetRole.RUNTIME_AUTHORITY,
        format="json-component-package",
        schema="platform-parameters-v1",
        source_revision="repository-tracked",
        license=common,
        coverage={"platform_id": "crazyflie_2_1_public_v1"},
        quality={"calibration_required_is_explicit": True},
        uri="Home/UAS/Platforms/data/crazyflie_2_1_public_v1",
    )
    documentation = descriptor_from_path(
        key=DatasetKey(
            "uas-reference-documentation", "bitcraze-and-public", "crazyflie-public-evidence", "v1"
        ),
        path=catalog,
        role=DatasetRole.REFERENCE_ONLY,
        format="json",
        schema="uas-public-data-catalog-v1",
        source_revision="pinned-revisions",
        license=LicenseGrant(
            "mixed-see-descriptor",
            Permission.ALLOWED,
            Permission.ALLOWED,
            Permission.PROHIBITED,
            Permission.UNKNOWN,
        ),
        uri="docs/uas-public-data-sources.json",
    )
    observations = DatasetDescriptor(
        DatasetKey("uas-observations", "declared-public", "crazyflie-observation-lineage", "v1"),
        DatasetRole.REFERENCE_ONLY,
        "lineage-only",
        "uas-observation-lineage-v1",
        "pinned-revisions",
        documentation.content_digest,
        0,
        0,
        LicenseGrant(
            "mixed-see-descriptor",
            Permission.ALLOWED,
            Permission.UNKNOWN,
            Permission.PROHIBITED,
            Permission.UNKNOWN,
        ),
        {},
        {"runtime_values": False},
        Lineage(
            (documentation.key,),
            "Observation sources are lineage only; payloads are not runtime authority",
            documentation.content_digest,
        ),
        False,
        "docs/uas-public-data-sources.json",
    )
    overlay = DatasetDescriptor(
        DatasetKey("uas-calibration-overlay", "explicit-local", "crazyflie_2_1_public_v1", "v1"),
        DatasetRole.SUPPLEMENT,
        "json",
        "calibration-overlay-v1",
        "explicit-only",
        canonical_digest({"schema": "calibration-overlay-v1", "base": parameters.content_digest}),
        0,
        0,
        LicenseGrant(
            "user-supplied",
            Permission.ALLOWED,
            Permission.ALLOWED,
            Permission.PROHIBITED,
            Permission.UNKNOWN,
        ),
        {},
        {"implicit_defaults": False},
        Lineage(
            (parameters.key,),
            "Explicit digest-locked calibration patches",
            parameters.content_digest,
        ),
        False,
        "overlays/crazyflie_2_1_public_v1",
    )
    return parameters, observations, overlay, documentation
