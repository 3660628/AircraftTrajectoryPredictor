"""Strict, provenance-rich verification and validation report contracts."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

_LEVELS = ("formula", "bada_tables", "convergence", "cross_model", "observational")
_VERDICTS = {"pass", "fail", "insufficient", "not_run"}
_ABSOLUTE = re.compile(r"^(?:/|[A-Za-z]:[\\/])")


@dataclass(frozen=True)
class DefaultPolicy:
    legacy_v1: str
    scenario_v2_commercial: str
    research_profile: str
    corrected_label: str
    switched: bool
    reason: str


def decide_default_policy(layers: Mapping[str, str]) -> DefaultPolicy:
    """Switch only the research profile when BADA and convergence gates pass."""
    table_ok = layers.get("bada_tables") == "pass"
    convergence_ok = layers.get("convergence") == "pass"
    observation_ok = layers.get("observational") == "pass"
    research = "corrected" if table_ok and convergence_ok else "legacy"
    return DefaultPolicy(
        "legacy",
        "legacy",
        research,
        "experimental" if not observation_ok else "validated-against-observations",
        research == "corrected",
        "research-only switch; public Scenario v1/v2 defaults remain legacy until observational evidence passes"
        if research == "corrected"
        else "BADA consistency and convergence gates have not both passed",
    )


def build_report(
    *,
    code: Mapping[str, Any],
    data: list[Mapping[str, Any]],
    model: Mapping[str, Any],
    layers: Mapping[str, Mapping[str, Any]],
    limitations: list[str],
) -> dict[str, Any]:
    missing = set(_LEVELS) - set(layers)
    if missing:
        raise ValueError(f"missing validation layers: {sorted(missing)}")
    verdicts = {name: str(layers[name].get("verdict")) for name in _LEVELS}
    if any(value not in _VERDICTS for value in verdicts.values()):
        raise ValueError("invalid layer verdict")
    policy = decide_default_policy(verdicts)
    report = {
        "schema_version": 1,
        "classification": "verification-and-validation / non-certification",
        "code": dict(code),
        "data": [dict(item) for item in data],
        "model": dict(model),
        "layers": {name: dict(layers[name]) for name in _LEVELS},
        "default_policy": policy.__dict__,
        "limitations": list(limitations),
        "claims": {
            "bada_model_consistency": verdicts["bada_tables"] == "pass",
            "numerical_convergence": verdicts["convergence"] == "pass",
            "reality_accuracy": verdicts["observational"] == "pass",
        },
        "restricted_raw_data_embedded": False,
    }
    _strict(report, "$")
    return report


def _strict(value: Any, location: str) -> None:
    if value is None or isinstance(value, (str, bool)):
        if isinstance(value, str) and _ABSOLUTE.match(value):
            raise ValueError(f"{location} contains an absolute path")
        return
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{location} contains non-finite value")
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _strict(item, f"{location}[{index}]")
        return
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"{location} has non-string key")
            _strict(item, f"{location}.{key}")
        return
    raise ValueError(f"{location} contains non-JSON type")


def write_report(path: str | Path, report: Mapping[str, Any]) -> None:
    _strict(report, "$")
    Path(path).write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
    )
