"""Immutable platform, evidence, and run provenance contracts."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import PurePath
from types import MappingProxyType
from typing import Any, Mapping


class EvidenceVerdict(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    NOT_RUN = "not_run"
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True, slots=True)
class EvidenceStatus:
    runnable: EvidenceVerdict = EvidenceVerdict.NOT_RUN
    formula: EvidenceVerdict = EvidenceVerdict.NOT_RUN
    model_consistency: EvidenceVerdict = EvidenceVerdict.NOT_RUN
    external_consistency: EvidenceVerdict = EvidenceVerdict.NOT_RUN
    observational: EvidenceVerdict = EvidenceVerdict.INSUFFICIENT
    reality_accuracy: EvidenceVerdict = EvidenceVerdict.INSUFFICIENT

    def __post_init__(self) -> None:
        for name in self.__dataclass_fields__:
            object.__setattr__(self, name, EvidenceVerdict(getattr(self, name)))
        if (
            self.reality_accuracy is EvidenceVerdict.PASS
            and self.observational is not EvidenceVerdict.PASS
        ):
            raise ValueError("reality accuracy requires passing observational evidence")

    def to_dict(self) -> dict[str, str]:
        return {name: getattr(self, name).value for name in self.__dataclass_fields__}


@dataclass(frozen=True, slots=True)
class PlatformDefinition:
    platform_id: str
    name: str
    vehicle_family: str
    vehicle_type: str
    dynamics: str
    model_id: str | None
    capabilities: tuple[str, ...]
    experimental: bool
    implementation: str
    evidence: EvidenceStatus
    model_card: str
    data_card: str
    platform_artifact: str


@dataclass(frozen=True, slots=True)
class ResolvedPlatform:
    definition: PlatformDefinition
    model: object | None
    model_digest: str
    model_card_digest: str
    data_card_digest: str
    platform_digest: str
    parameters: object | None = None
    parameter_digest: str | None = None
    overlay_digests: tuple[str, ...] = ()


def canonical_json(value: Any) -> str:
    return json.dumps(
        _plain(value), ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    )


def canonical_digest(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(v) for v in value]
    if isinstance(value, PurePath):
        if value.is_absolute():
            raise ValueError("provenance paths must be relative")
        return value.as_posix()
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("provenance cannot contain NaN or infinity")
    if isinstance(value, StrEnum):
        return value.value
    return value


@dataclass(frozen=True, slots=True)
class RunProvenance:
    platform_id: str
    dynamics: str
    model_id: str | None
    model_digest: str
    model_card_digest: str
    data_card_digest: str
    platform_digest: str
    implementation: str
    experimental: bool
    parameter_digest: str | None = None
    overlay_digests: tuple[str, ...] = ()
    data_bundle_digest: str | None = None
    controller_rates_hz: Mapping[str, Any] = field(default_factory=dict)
    artifacts: tuple[PurePath, ...] = ()
    numerical_settings: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        settings = _plain(self.numerical_settings)
        rates = _plain(self.controller_rates_hz)
        object.__setattr__(self, "overlay_digests", tuple(self.overlay_digests))
        for path in self.artifacts:
            _plain(path)
        object.__setattr__(self, "numerical_settings", MappingProxyType(settings))
        object.__setattr__(self, "controller_rates_hz", MappingProxyType(rates))

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform_id": self.platform_id,
            "dynamics": self.dynamics,
            "model_id": self.model_id,
            "model_digest": self.model_digest,
            "model_card_digest": self.model_card_digest,
            "data_card_digest": self.data_card_digest,
            "platform_digest": self.platform_digest,
            "implementation": self.implementation,
            "experimental": self.experimental,
            "parameter_digest": self.parameter_digest,
            "overlay_digests": list(self.overlay_digests),
            "data_bundle_digest": self.data_bundle_digest,
            "controller_rates_hz": _plain(self.controller_rates_hz),
            "artifacts": [_plain(path) for path in self.artifacts],
            "numerical_settings": _plain(self.numerical_settings),
        }
