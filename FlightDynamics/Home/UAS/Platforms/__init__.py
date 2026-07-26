"""Static UAS platform contracts and trusted registry."""

from .errors import PlatformCapabilityError
from .model import (
    EvidenceStatus,
    EvidenceVerdict,
    PlatformDefinition,
    ResolvedPlatform,
    RunProvenance,
)
from .parameters import ParameterSet, load_parameter_package
from .registry import capabilities, get_data_card, get_model_card, get_platform, resolve_platform

__all__ = [
    "EvidenceStatus",
    "EvidenceVerdict",
    "PlatformCapabilityError",
    "PlatformDefinition",
    "ResolvedPlatform",
    "RunProvenance",
    "ParameterSet",
    "load_parameter_package",
    "capabilities",
    "get_data_card",
    "get_model_card",
    "get_platform",
    "resolve_platform",
]
