"""Strict UAS V&V report with portable provenance and honest claims."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path

_ABSOLUTE = re.compile(r"^(?:/|[A-Za-z]:[\\/])")
_VERDICTS = {"pass", "fail", "insufficient", "not_run"}


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _strict(value, location="$"):
    if value is None or isinstance(value, (bool, str)):
        if isinstance(value, str) and _ABSOLUTE.match(value):
            raise ValueError(f"{location} contains absolute path")
    elif isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{location} contains non-finite value")
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            _strict(item, f"{location}[{i}]")
    elif isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"{location} has non-string key")
            _strict(item, f"{location}.{key}")
    else:
        raise ValueError(f"{location} contains non-JSON value")


def build_uas_report(
    *,
    model_id,
    synthetic,
    input_hashes,
    seeds,
    splits,
    metrics,
    gates,
    observational_available,
    uncertainty,
    limitations,
):
    gate_list = [dict(item) for item in gates]
    verdict = "fail" if any(not item.get("passed", False) for item in gate_list) else "pass"
    observation_verdict = "insufficient" if not observational_available else verdict
    report = {
        "schema_version": "uas-vv-report-v1",
        "classification": "research-validation/non-certification",
        "model": {
            "model_id": model_id,
            "synthetic_baseline": bool(synthetic),
            "real_aircraft_claim": False,
        },
        "provenance": {
            "input_sha256": dict(sorted(input_hashes.items())),
            "seeds": list(seeds),
            "splits": splits,
        },
        "metrics": metrics,
        "hard_gates": gate_list,
        "uncertainty": uncertainty,
        "verdicts": {
            "verification": verdict,
            "observational": observation_verdict,
            "overall": "insufficient" if observation_verdict == "insufficient" else verdict,
        },
        "limitations": list(limitations),
        "raw_data_embedded": False,
    }
    if any(value not in _VERDICTS for value in report["verdicts"].values()):
        raise ValueError("invalid verdict")
    _strict(report)
    return report


def error_budget(components, target):
    values = {str(key): float(value) for key, value in components.items()}
    if any(not math.isfinite(value) or value < 0 for value in values.values()) or target <= 0:
        raise ValueError("invalid error budget")
    rss = math.sqrt(sum(value * value for value in values.values()))
    floor = values.get("measurement", 0.0)
    return {
        "components": values,
        "rss": rss,
        "target": float(target),
        "verdict": "insufficient" if floor > target else ("pass" if rss <= target else "fail"),
    }


def write_uas_report(path, report):
    _strict(report)
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    fd, temporary = tempfile.mkstemp(dir=destination.parent, prefix=f".{destination.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
