"""Immutable, traceable BADA calibration overlays."""

import hashlib
import json
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping

_ALLOWED = frozenset(("drag_scale", "thrust_scale", "fuel_scale"))


def _validated(values):
    result = {}
    for key, value in dict(values).items():
        if key not in _ALLOWED:
            raise ValueError("unsupported BADA parameter: " + str(key))
        number = float(value)
        if not 0.0 < number:
            raise ValueError(key + " must be positive")
        result[key] = number
    return result


@dataclass(frozen=True)
class BadaParameterSet:
    """Baseline and overlay remain separate; effective values are immutable."""

    baseline: Mapping[str, float] = field(default_factory=dict)
    overlay: Mapping[str, float] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "baseline", MappingProxyType(_validated(self.baseline)))
        object.__setattr__(self, "overlay", MappingProxyType(_validated(self.overlay)))

    @property
    def effective(self):
        values = {name: 1.0 for name in _ALLOWED}
        values.update(self.baseline)
        values.update(self.overlay)
        return MappingProxyType(values)

    @property
    def digest(self):
        payload = json.dumps(
            {"baseline": dict(self.baseline), "overlay": dict(self.overlay)},
            sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def __deepcopy__(self, memo):
        memo[id(self)] = self
        return self

    def scale(self, name, value):
        return float(value) * self.effective[name]

    def with_overlay(self, **values):
        overlay = dict(self.overlay)
        overlay.update(values)
        return type(self)(self.baseline, overlay)
