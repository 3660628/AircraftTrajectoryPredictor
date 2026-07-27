"""Strict, coefficient-free contracts for corrected BADA convergence evidence."""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
from dataclasses import asdict, dataclass
from enum import Enum
from importlib.resources import files
from pathlib import Path
from typing import Any, Mapping, Sequence

REPORT_CONTRACT = "bada-convergence-v1-trust-2026-07"
GENERATOR = "Home.Experiments.bada_convergence"
_SHA = r"^[0-9a-f]{64}$"


class CellStatus(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    NOT_APPLICABLE = "not-applicable"
    INPUT_INSUFFICIENT = "input-insufficient"
    NON_ASYMPTOTIC = "non-asymptotic"


@dataclass(frozen=True, slots=True)
class ValidationCell:
    cell_id: str
    aircraft: str
    phase: str
    mass_category: str
    mass_kg: float
    pressure_altitude_ft: float
    altitude_source: str


@dataclass(frozen=True, slots=True)
class ConvergenceSeries:
    step_sizes_s: tuple[float, float, float]
    estimates: tuple[float, float, float]
    coarse_events: tuple[str, ...]
    medium_events: tuple[str, ...]
    fine_events: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ConvergenceVerdict:
    status: CellStatus
    reason_code: str
    d1: float
    d2: float
    observed_order: float | None
    contraction_ratio: float | None
    noise_floor: float


def strict_json_hash(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_validation_grid(
    *,
    aircraft: str,
    minimum_mass_kg: float,
    reference_mass_kg: float,
    maximum_mass_kg: float,
    maximum_pressure_altitude_ft: float,
    crossovers_ft: Mapping[str, float | None],
) -> tuple[ValidationCell, ...]:
    values = (minimum_mass_kg, reference_mass_kg, maximum_mass_kg, maximum_pressure_altitude_ft)
    if not all(math.isfinite(value) and value > 0 for value in values):
        raise ValueError("mass and envelope inputs must be finite and positive")
    if not minimum_mass_kg <= reference_mass_kg <= maximum_mass_kg:
        raise ValueError("mass envelope must satisfy minimum <= reference <= maximum")
    masses = {
        "LO": (minimum_mass_kg + reference_mass_kg) / 2,
        "AV": reference_mass_kg,
        "HI": (reference_mass_kg + maximum_mass_kg) / 2,
    }
    output = []
    for phase in ("climb", "cruise", "descent"):
        altitudes = [
            (level, f"FL{int(level / 100):03d}") for level in (5000.0, 15000.0, 25000.0, 35000.0)
        ]
        crossover = crossovers_ft.get(phase)
        if crossover is not None and math.isfinite(crossover):
            altitudes.extend(
                (
                    (crossover - 500.0, "crossover-minus-500ft"),
                    (crossover + 500.0, "crossover-plus-500ft"),
                )
            )
        unique = sorted(
            {
                (height, source)
                for height, source in altitudes
                if 0 < height <= maximum_pressure_altitude_ft
            }
        )
        for category, mass in masses.items():
            for height, source in unique:
                identity = {
                    "aircraft": aircraft.upper(),
                    "phase": phase,
                    "mass_category": category,
                    "mass_kg": mass,
                    "pressure_altitude_ft": height,
                    "altitude_source": source,
                }
                output.append(ValidationCell(strict_json_hash(identity)[:20], **identity))
    return tuple(output)


def classify_convergence(series: ConvergenceSeries, *, noise_floor: float) -> ConvergenceVerdict:
    if series.step_sizes_s != (1.0, 0.5, 0.25):
        raise ValueError("convergence steps must be exactly (1, .5, .25) seconds")
    if not math.isfinite(noise_floor) or noise_floor < 0:
        raise ValueError("noise_floor must be finite and non-negative")
    d1 = series.estimates[0] - series.estimates[1]
    d2 = series.estimates[1] - series.estimates[2]
    if not all(math.isfinite(value) for value in (*series.estimates, d1, d2)):
        raise ValueError("convergence estimates must be finite")
    if not (series.coarse_events == series.medium_events == series.fine_events):
        return ConvergenceVerdict(
            CellStatus.NON_ASYMPTOTIC, "EVENT_SEQUENCE_MISMATCH", d1, d2, None, None, noise_floor
        )
    if abs(d1) <= noise_floor or abs(d2) <= noise_floor:
        return ConvergenceVerdict(
            CellStatus.INPUT_INSUFFICIENT, "NOISE_LIMITED", d1, d2, None, None, noise_floor
        )
    ratio = abs(d2 / d1)
    if d1 * d2 <= 0 or ratio >= 1:
        return ConvergenceVerdict(
            CellStatus.NON_ASYMPTOTIC,
            "NON_ASYMPTOTIC_DIFFERENCES",
            d1,
            d2,
            None,
            ratio,
            noise_floor,
        )
    order = math.log(abs(d1 / d2), 2)
    passed = order >= 1.8 and abs(d2) <= 0.30 * abs(d1)
    return ConvergenceVerdict(
        CellStatus.PASS if passed else CellStatus.FAIL,
        "CONVERGENCE_GATE_PASSED" if passed else "CONVERGENCE_GATE_FAILED",
        d1,
        d2,
        order,
        ratio,
        noise_floor,
    )


def ulp_noise_floor(
    values: Sequence[float], *, event_tolerance: float = 0.0, table_quantization: float = 0.0
) -> float:
    """Compatibility helper; new evidence must use ``metric_noise_floor``."""
    if not values or not all(math.isfinite(value) for value in values):
        raise ValueError("noise values must be non-empty and finite")
    if event_tolerance < 0 or table_quantization < 0:
        raise ValueError("noise components must be non-negative")
    return (
        8.0 * max(math.ulp(max(1.0, abs(value))) for value in values)
        + event_tolerance
        + table_quantization
    )


def metric_noise_floor(
    *,
    state_scale: float,
    local_derivative_scale: float,
    event_time_tolerance_s: float,
    displayed_resolution: float | None,
) -> dict[str, Any]:
    values = (state_scale, local_derivative_scale, event_time_tolerance_s)
    if not all(math.isfinite(v) and v >= 0 for v in values):
        raise ValueError("noise-floor scales must be finite and non-negative")
    if displayed_resolution is None:
        return {
            "status": "noise-floor-unavailable",
            "reason_code": "DISPLAYED_RESOLUTION_UNAVAILABLE",
        }
    if not math.isfinite(displayed_resolution) or displayed_resolution < 0:
        raise ValueError("displayed_resolution must be finite and non-negative")
    value = (
        8.0 * math.ulp(max(1.0, state_scale))
        + event_time_tolerance_s * local_derivative_scale
        + displayed_resolution
    )
    return {"status": "available", "value": value}


_FORBIDDEN_DISTRIBUTION_KEYS = frozenset(
    {
        "value",
        "expected",
        "estimates",
        "thrust_n",
        "drag_n",
        "fuel_kgps",
        "mass_kg",
        "minimum_mass_kg",
        "maximum_mass_kg",
        "reference_mass_kg",
        "integrated_energy_residual_j",
        "integrated_mass_residual_kg",
        "temperature_k",
        "pressure_pa",
        "density_kg_m3",
        "speed_of_sound_mps",
        "tas_mps",
        "cas_mps",
        "mach",
        "pressure_rate_mps",
        "geometric_rate_mps",
        "tas_accel_mps2",
        "mass_derivative_kgps",
    }
)


def assert_distribution_safe(value: Any, path: str = "$") -> None:
    if isinstance(value, Mapping):
        metric_names_only = path.endswith(".convergence") or path.endswith(".point.metrics")
        for key, child in value.items():
            if key in _FORBIDDEN_DISTRIBUTION_KEYS and not (
                metric_names_only and isinstance(child, Mapping)
            ):
                raise ValueError(
                    f"distribution contains licensed/recoverable raw field at {path}.{key}"
                )
            assert_distribution_safe(child, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            assert_distribution_safe(child, f"{path}[{index}]")


def _module_sha(relative: str) -> str:
    return hashlib.sha256(Path(__file__).parents[1].joinpath(relative).read_bytes()).hexdigest()


def current_run_identity(config_sha256: str) -> dict[str, Any]:
    if len(config_sha256) != 64:
        raise ValueError("config digest must be SHA-256")
    try:
        root = Path(__file__).parents[3]
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
        ).stdout.strip()
        dirty = bool(
            subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
            ).stdout
        )
    except (OSError, subprocess.SubprocessError):
        commit, dirty = "0" * 40, True
    return {
        "config_sha256": config_sha256,
        "generator": GENERATOR,
        "generator_sha256": _module_sha("Experiments/bada_convergence.py"),
        "validator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "schema_sha256": _module_sha("Validation/schema/bada-convergence-v1.schema.json"),
        "git": {"commit": commit, "dirty": dirty},
    }


def _canonical_content(value: Mapping[str, Any]) -> dict[str, Any]:
    return {key: child for key, child in value.items() if key != "content_sha256"}


def seal_report(value: Mapping[str, Any]) -> dict[str, Any]:
    output = dict(value)
    output["content_sha256"] = strict_json_hash(_canonical_content(output))
    return output


def _overall(statuses: Sequence[str]) -> str:
    if any(status in {"fail", "non-asymptotic"} for status in statuses):
        return "fail"
    if statuses and all(status == "pass" for status in statuses):
        return "pass"
    return "input-insufficient"


RUN_MANIFEST_CONTRACT = "bada-convergence-run-manifest-v1"


def build_run_manifest(
    *, specification: Mapping[str, Any], data: Sequence[Mapping[str, str]],
    expected_cells: Sequence[Mapping[str, str]], authority: str,
) -> dict[str, Any]:
    if authority not in {"local-bada-reconstructed", "repo-synthetic-fixture"}:
        raise ValueError("run manifest authority is not trusted")
    manifest = {
        "contract": RUN_MANIFEST_CONTRACT,
        "authority": authority,
        "specification": dict(specification),
        "specification_sha256": strict_json_hash(specification),
        "data": [dict(item) for item in data],
        "expected_cells": [dict(item) for item in expected_cells],
    }
    manifest["manifest_sha256"] = strict_json_hash(manifest)
    return manifest


def validate_run_manifest(manifest: Mapping[str, Any]) -> None:
    try:
        import jsonschema
        schema = json.loads(files("Home.Validation").joinpath(
            "schema/bada-convergence-run-manifest-v1.schema.json").read_text())
        jsonschema.validate(manifest, schema)
    except Exception as exc:
        raise ValueError(f"trusted run manifest schema validation failed: {exc}") from exc
    required = {"contract", "authority", "specification", "specification_sha256", "data",
                "expected_cells", "manifest_sha256"}
    if set(manifest) != required or manifest["contract"] != RUN_MANIFEST_CONTRACT:
        raise ValueError("trusted run manifest shape mismatch")
    rebuilt = build_run_manifest(
        specification=manifest["specification"], data=manifest["data"],
        expected_cells=manifest["expected_cells"], authority=manifest["authority"],
    )
    if dict(manifest) != rebuilt:
        raise ValueError("trusted run manifest digest mismatch")
    pairs = [(item["id"], item["case_sha256"]) for item in manifest["expected_cells"]]
    if len(pairs) != len(set(pairs)) or len({item["id"] for item in manifest["expected_cells"]}) != len(pairs):
        raise ValueError("trusted run manifest contains duplicate cells")


def validate_report(
    value: Mapping[str, Any],
    *,
    run_manifest: Mapping[str, Any] | None = None,
    expected_manifest_digest: str | None = None,
) -> None:
    """Validate both JSON shape and trust semantics; legacy reports always fail."""
    try:
        import jsonschema

        schema = json.loads(
            files("Home.Validation")
            .joinpath("schema/bada-convergence-v1.schema.json")
            .read_text(encoding="utf-8")
        )
        jsonschema.validate(value, schema)
    except ImportError as exc:
        raise ValueError("jsonschema is required for trusted report validation") from exc
    except Exception as exc:
        raise ValueError(f"report schema validation failed: {exc}") from exc
    if run_manifest is None:
        raise ValueError("trusted run manifest is required")
    validate_run_manifest(run_manifest)
    if expected_manifest_digest is None or run_manifest["manifest_sha256"] != expected_manifest_digest:
        raise ValueError("independent trusted run manifest digest mismatch")
    if value.get("run", {}).get("config_sha256") != run_manifest["specification_sha256"]:
        raise ValueError("trusted run specification mismatch")
    if value.get("data") != run_manifest["data"]:
        raise ValueError("trusted data authority mismatch")
    expected_cells = run_manifest["expected_cells"]
    observed = [(cell["id"], cell["input"]["case_sha256"]) for cell in value.get("cells", [])]
    if observed != [(cell["id"], cell["case_sha256"]) for cell in expected_cells]:
        raise ValueError("expected cell IDs/case digests missing, extra, duplicate, or reordered")
    if value.get("contract") != REPORT_CONTRACT:
        raise ValueError("legacy-untrusted report contract")
    if value.get("content_sha256") != strict_json_hash(_canonical_content(value)):
        raise ValueError("canonical content digest mismatch")
    expected_run = current_run_identity(run_manifest["specification_sha256"])
    expected_run["manifest_schema_sha256"] = _module_sha(
        "Validation/schema/bada-convergence-run-manifest-v1.schema.json"
    )
    observed_run = dict(value.get("run", {}))
    if observed_run.pop("manifest_schema_sha256", None) != expected_run.pop("manifest_schema_sha256"):
        raise ValueError("run manifest schema identity mismatch")
    if observed_run != expected_run:
        raise ValueError("generator/code/schema/git identity mismatch; report is legacy-untrusted")
    assert_distribution_safe(value)
    cells = value["cells"]
    statuses = [cell["status"] for cell in cells]
    counts: dict[str, int] = {}
    groups: dict[str, dict[str, int]] = {}
    for cell in cells:
        if cell["input_sha256"] != strict_json_hash(cell["input"]):
            raise ValueError("cell input digest mismatch")
        metrics = cell.get("convergence", {})
        for metric in metrics.values():
            if metric["status"] == "input-insufficient" and metric["reason_code"] != "NOISE_FLOOR_UNAVAILABLE":
                raise ValueError("convergence status/reason mismatch")
        gates = [m["status"] for m in metrics.values()]
        point = cell.get("point")
        if point:
            expected_point = _overall([metric["status"] for metric in point["metrics"].values()])
            if point["status"] != expected_point:
                raise ValueError("point metric-to-gate verdict mismatch")
            gates.append(point["status"])
        integrated = cell.get("integrated_gates", {})
        for gate in integrated.values():
            if (gate["status"] == "pass") != (gate["reason_code"] == "INTEGRATED_GATE_PASSED"):
                raise ValueError("integrated gate status/reason mismatch")
        gates.extend(g["status"] for g in integrated.values())
        expected = _overall(gates) if gates else cell["status"]
        if cell["status"] != expected:
            raise ValueError("metric-to-cell verdict mismatch")
        counts[cell["status"]] = counts.get(cell["status"], 0) + 1
        key = "/".join(cell["input"][name] for name in ("aircraft", "phase", "mass_category"))
        groups.setdefault(key, {})[cell["status"]] = (
            groups.setdefault(key, {}).get(cell["status"], 0) + 1
        )
        for run in cell.get("runs", []):
            if run["dt_s"] not in (1.0, 0.5, 0.25):
                raise ValueError("runs must contain exact convergence dt values")
        if cell.get("runs") and [r["dt_s"] for r in cell["runs"]] != [1.0, 0.5, 0.25]:
            raise ValueError("runs must contain exactly three ordered dt values")
    expected_summary = {
        "total": len(cells),
        "status_counts": counts,
        "group_counts": {k: groups[k] for k in sorted(groups)},
        "overall_status": _overall(statuses),
    }
    if value["summary"] != expected_summary:
        raise ValueError("summary counts/status mismatch")


def write_report(path, value: Mapping[str, Any], *, run_manifest: Mapping[str, Any]) -> None:
    validate_report(value, run_manifest=run_manifest, expected_manifest_digest=run_manifest["manifest_sha256"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
    )


def dataclass_dict(value: Any) -> dict[str, Any]:
    return asdict(value)


@dataclass(frozen=True, slots=True)
class FixedDurationResult:
    final: Any
    steps_s: tuple[float, ...]
    events: tuple[str, ...]
    integrated_energy_residual_j: float
    integrated_mass_residual_kg: float


def integrate_fixed_duration(
    *, initial: Any, duration_s: float, step_s: float, step, sample
) -> FixedDurationResult:
    if not math.isfinite(duration_s) or not math.isfinite(step_s) or duration_s <= 0 or step_s <= 0:
        raise ValueError("duration_s and step_s must be finite and positive")
    state = initial
    elapsed = 0.0
    steps: list[float] = []
    events: list[str] = []
    energy = 0.0
    mass = 0.0
    while elapsed < duration_s:
        dt = min(step_s, duration_s - elapsed)
        before = sample(state)
        next_state, new_events = step(state, dt)
        after = sample(next_state)
        energy += 0.5 * dt * (before["energy_power_residual_w"] + after["energy_power_residual_w"])
        mass += 0.5 * dt * (before["mass_residual_kgps"] + after["mass_residual_kgps"])
        state = next_state
        elapsed += dt
        steps.append(dt)
        events.extend(new_events)
    return FixedDurationResult(state, tuple(steps), tuple(events), energy, mass)


def compare_point_values(
    production: Mapping[str, float],
    independent: Mapping[str, float],
    *,
    authority: str,
    tolerances: Mapping[str, float],
) -> dict[str, Any]:
    if not authority.startswith("independent-"):
        raise ValueError("point comparison authority must be independent")
    if set(production) != set(independent) or set(production) != set(tolerances):
        raise ValueError("production, independent, and tolerance fields must match exactly")
    residuals = {}
    for name in production:
        actual, expected, tolerance = production[name], independent[name], tolerances[name]
        if (
            not all(math.isfinite(value) for value in (actual, expected, tolerance))
            or tolerance < 0
        ):
            raise ValueError("point values and tolerances must be finite")
        residuals[name] = actual - expected
    passed = all(abs(residuals[name]) <= tolerances[name] for name in residuals)
    return {"status": "pass" if passed else "fail", "authority": authority, "residuals": residuals}
