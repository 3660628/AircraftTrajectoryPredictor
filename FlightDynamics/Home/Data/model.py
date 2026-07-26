"""Immutable unified data contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping

from Home.Data.manifest import canonical_digest, freeze_json

_HEX = frozenset("0123456789abcdef")


def _required(value: str, name: str) -> None:
    if not value or value != value.strip():
        raise ValueError(f"{name} must be a non-empty trimmed string")


def _digest(value: str, name: str) -> None:
    if len(value) != 64 or any(character not in _HEX for character in value):
        raise ValueError(f"{name} must be a lowercase SHA-256 digest")


class DatasetRole(str, Enum):
    RUNTIME_AUTHORITY = "runtime-authority"
    REFERENCE_ONLY = "reference-only"
    EXTERNAL_ORACLE = "external-oracle"
    SUPPLEMENT = "supplement"


class Permission(str, Enum):
    ALLOWED = "allowed"
    PROHIBITED = "prohibited"
    UNKNOWN = "unknown"


class MergePolicy(str, Enum):
    EXCLUSIVE = "exclusive"
    RETAIN_CONFLICTS = "retain-conflicts"
    OVERLAY_EXPLICIT = "overlay-explicit"


class PatchAction(str, Enum):
    ADD = "add"
    REPLACE = "replace"
    DEPRECATE = "deprecate"
    DELETE = "delete"


@dataclass(frozen=True, order=True)
class DatasetKey:
    domain: str
    source_id: str
    dataset_id: str
    version: str

    def __post_init__(self) -> None:
        for name in ("domain", "source_id", "dataset_id", "version"):
            _required(getattr(self, name), name)


@dataclass(frozen=True)
class LicenseGrant:
    identifier: str = "unknown"
    access: Permission = Permission.UNKNOWN
    runtime_use: Permission = Permission.UNKNOWN
    redistribution: Permission = Permission.UNKNOWN
    derivatives: Permission = Permission.UNKNOWN
    attribution: str | None = None

    def __post_init__(self) -> None:
        _required(self.identifier, "license identifier")
        for name in ("access", "runtime_use", "redistribution", "derivatives"):
            if not isinstance(getattr(self, name), Permission):
                raise TypeError(f"{name} must be a Permission")


@dataclass(frozen=True)
class Lineage:
    parents: tuple[DatasetKey, ...] = ()
    transformation: str | None = None
    evidence_digest: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "parents", tuple(sorted(self.parents)))
        if self.evidence_digest is not None:
            _digest(self.evidence_digest, "lineage evidence_digest")


@dataclass(frozen=True)
class DatasetDescriptor:
    key: DatasetKey
    role: DatasetRole
    format: str
    schema: str
    source_revision: str
    content_digest: str
    file_count: int
    size_bytes: int
    license: LicenseGrant = field(default_factory=LicenseGrant)
    coverage: Mapping[str, Any] = field(default_factory=dict)
    quality: Mapping[str, Any] = field(default_factory=dict)
    lineage: Lineage = field(default_factory=Lineage)
    mutable: bool = False
    uri: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.role, DatasetRole):
            raise TypeError("role must be a DatasetRole")
        if not isinstance(self.license, LicenseGrant):
            raise TypeError("license must be a LicenseGrant")
        for name in ("format", "schema", "source_revision"):
            _required(getattr(self, name), name)
        _digest(self.content_digest, "content_digest")
        if self.file_count < 0 or self.size_bytes < 0:
            raise ValueError("file_count and size_bytes must be non-negative")
        object.__setattr__(self, "coverage", freeze_json(self.coverage))
        object.__setattr__(self, "quality", freeze_json(self.quality))
        if self.uri is not None and (self.uri.startswith("/") or self.uri.startswith("file:")):
            raise ValueError("descriptor URI must not expose an absolute filesystem path")

    @property
    def digest(self) -> str:
        return canonical_digest(self)


@dataclass(frozen=True)
class DomainSelection:
    domain: str
    keys: tuple[DatasetKey, ...]
    merge_policy: MergePolicy = MergePolicy.EXCLUSIVE
    overlays: tuple[DatasetKey, ...] = ()

    def __post_init__(self) -> None:
        _required(self.domain, "domain")
        if not isinstance(self.merge_policy, MergePolicy):
            raise TypeError("merge_policy must be an explicit MergePolicy")
        keys = tuple(self.keys)
        overlays = tuple(self.overlays)
        if not keys or any(key.domain != self.domain for key in (*keys, *overlays)):
            raise ValueError("selection keys must be non-empty and match the domain")
        if len(set(keys)) != len(keys) or len(set(overlays)) != len(overlays):
            raise ValueError("selection keys must be unique")
        if self.merge_policy is MergePolicy.EXCLUSIVE and len(keys) != 1:
            raise ValueError("exclusive selection requires exactly one key")
        if self.merge_policy is MergePolicy.OVERLAY_EXPLICIT and not overlays:
            raise ValueError("overlay-explicit selection requires explicit overlay keys")
        if self.merge_policy is not MergePolicy.OVERLAY_EXPLICIT and overlays:
            raise ValueError("overlays require overlay-explicit merge policy")
        object.__setattr__(self, "keys", keys)
        object.__setattr__(self, "overlays", overlays)


@dataclass(frozen=True)
class DataSelection:
    domains: tuple[DomainSelection, ...]

    def __post_init__(self) -> None:
        ordered = tuple(sorted(self.domains, key=lambda item: item.domain))
        if len({item.domain for item in ordered}) != len(ordered):
            raise ValueError("each domain may appear only once")
        object.__setattr__(self, "domains", ordered)

    @property
    def digest(self) -> str:
        return canonical_digest(self)


@dataclass(frozen=True)
class PatchOperation:
    action: PatchAction
    record_id: str
    base_digest: str
    old_value_digest: str | None = None
    value: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        _required(self.record_id, "record_id")
        _digest(self.base_digest, "base_digest")
        if self.old_value_digest is not None:
            _digest(self.old_value_digest, "old_value_digest")
        if self.action is PatchAction.ADD:
            if self.value is None or self.old_value_digest is not None:
                raise ValueError("add requires value and forbids old_value_digest")
        elif self.old_value_digest is None:
            raise ValueError("replace/deprecate/delete require old_value_digest")
        if self.action is PatchAction.REPLACE and self.value is None:
            raise ValueError("replace requires value")
        if self.action in (PatchAction.DEPRECATE, PatchAction.DELETE) and self.value is not None:
            raise ValueError("deprecate/delete forbid value")
        if self.value is not None:
            object.__setattr__(self, "value", freeze_json(self.value))


@dataclass(frozen=True)
class ResolvedDataset:
    descriptor: DatasetDescriptor
    records_digest: str | None = None
    overlay_keys: tuple[DatasetKey, ...] = ()

    def __post_init__(self) -> None:
        if self.records_digest is not None:
            _digest(self.records_digest, "records_digest")


@dataclass(frozen=True)
class ResolvedDataBundle:
    selection: DataSelection
    datasets: tuple[ResolvedDataset, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "datasets", tuple(sorted(self.datasets, key=lambda item: item.descriptor.key))
        )

    @property
    def digest(self) -> str:
        return canonical_digest(self)


def dataset_key_from_dict(value: Mapping[str, Any]) -> DatasetKey:
    allowed = {"domain", "source_id", "dataset_id", "version"}
    if not isinstance(value, Mapping) or set(value) != allowed:
        raise ValueError("dataset key requires exactly domain, source_id, dataset_id and version")
    return DatasetKey(**{name: value[name] for name in allowed})


def data_selection_from_dict(value: Mapping[str, Any]) -> DataSelection:
    if not isinstance(value, Mapping) or set(value) != {"domains"}:
        raise ValueError("data selection requires exactly domains")
    domains = value["domains"]
    if not isinstance(domains, list):
        raise ValueError("data.domains must be an array")
    result = []
    for item in domains:
        if not isinstance(item, Mapping):
            raise ValueError("data domain selection must be an object")
        unknown = set(item) - {"domain", "keys", "merge_policy", "overlays"}
        if unknown or not {"domain", "keys"} <= set(item):
            raise ValueError(f"invalid data domain selection properties: {sorted(unknown)}")
        if not isinstance(item["keys"], list) or not isinstance(item.get("overlays", []), list):
            raise ValueError("selection keys and overlays must be arrays")
        result.append(
            DomainSelection(
                domain=item["domain"],
                keys=tuple(dataset_key_from_dict(key) for key in item["keys"]),
                merge_policy=MergePolicy(item.get("merge_policy", "exclusive")),
                overlays=tuple(dataset_key_from_dict(key) for key in item.get("overlays", [])),
            )
        )
    return DataSelection(tuple(result))


def data_selection_to_dict(selection: DataSelection) -> dict[str, Any]:
    def key(value: DatasetKey) -> dict[str, str]:
        return {
            "domain": value.domain,
            "source_id": value.source_id,
            "dataset_id": value.dataset_id,
            "version": value.version,
        }

    return {
        "domains": [
            {
                "domain": item.domain,
                "keys": [key(value) for value in item.keys],
                "merge_policy": item.merge_policy.value,
                **({"overlays": [key(value) for value in item.overlays]} if item.overlays else {}),
            }
            for item in selection.domains
        ]
    }
