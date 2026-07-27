"""Build or verify privacy-preserving BADA cross-reference reports."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from Home.BadaAircraftPerformance.BadaAirlineProcedureFile import (
    MassCategory,
    build_speed_schedule,
    parse_airline_procedure_file,
)
from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import CorrectedMode
from Home.BadaAircraftPerformance.BadaCorrectedPhaseStepFile import (
    evaluate_phase_derivative,
)
from Home.BadaAircraftPerformance.BadaIntegratorFile import NumericState
from Home.BadaAircraftPerformance.BadaKernelParametersFile import BadaKernelParameters
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
    AerodynamicConfiguration,
    FlightPhase,
    SpeedLaw,
)
from Home.Environment.AtmosphereModel import (
    AtmosphereModel,
    AtmosphereProfileMode,
    cas_to_tas,
    geopotential_to_geometric,
)
from Home.Experiments.bada_convergence import _context
from Home.Guidance.SpeedScheduleFile import (
    KNOTS_TO_METERS_PER_SECOND,
    SpeedSchedule,
    SpeedTarget,
)
from Home.Validation.bada_cross_reference import (
    build_point_manifest,
    build_report,
    evaluate_table_field,
    point_hash,
    record_aligned_evidence_gap,
    strict_digest,
    validate_report,
    write_report,
)
from Home.Validation.bada_tables import TablePoint, parse_ptd, parse_ptf

APPROVED_TABLES = {"A321": ("PTD", "PTF"), "A320": ("PTD",)}
SYNTHETIC_MANIFEST = Path(__file__).parents[3] / "tests/fixtures/bada/cross-reference-point-manifest-v1.json"
_WORKER = r"""
import hashlib, json, math, subprocess, sys
from pathlib import Path
q=json.load(sys.stdin); repo=Path(q["repo"]); sys.dont_write_bytecode=True
sys.path.insert(0, str(repo / "src"))
from pyBADA.bada3 import Bada3Aircraft, PTF
raw=[]
project={(item["aircraft"], item["phase"], item["field"], item["index"]): item["value"] for item in q["project"]}
for name in q["aircraft"]:
    ac=Bada3Aircraft(badaVersion="bada_316", acName=name)
    ptf=getattr(ac, "PTF", None) or PTF(ac)
    mass=getattr(ac, "mass")["reference"]
    for phase, fields in {"cruise":("tas", "fuel_low", "fuel", "fuel_high"), "climb":("tas", "rocd_low", "rocd", "rocd_high", "fuel"), "descent":("tas", "rocd", "fuel")}.items():
        values=getattr(ptf, "PTF_"+phase)([mass, mass, mass], q["altitudes"], 0.0)
        for field, series in zip(fields, values):
            if field not in {"tas", "rocd", "fuel"} or not isinstance(series, (list, tuple)): continue
            for index, value in enumerate(series):
                key=(name, phase, field, index)
                if key in project and value is not None and math.isfinite(float(value)):
                    oracle=float(value)
                    if phase == "descent" and field == "rocd" and oracle > 0: oracle=-oracle
                    raw.append({"metric": name+":"+phase+":"+field, "project": project[key], "oracle": oracle})
def tree(root):
    h=hashlib.sha256()
    if not root.exists(): return h.hexdigest()
    for path in sorted(root.rglob("*")):
        if path.is_file(): h.update(path.relative_to(root).as_posix().encode()); h.update(hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()
def commit():
    try: return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception: return "0"*40
print(json.dumps({"raw":raw, "version":"3.16", "commit":commit(), "code_tree":tree(repo / "src"), "data_tree":tree(repo / "src" / "aircraft")}, separators=(",",":"), allow_nan=False))
"""


def _tree_digest(root: Path, suffixes: set[str] | None = None) -> str:
    digest = hashlib.sha256()
    if not root.exists():
        return digest.hexdigest()
    for path in sorted(root.rglob("*")):
        if path.is_file() and (suffixes is None or path.suffix.upper() in suffixes):
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _safe_env() -> dict[str, str]:
    allowed = ("PATH", "LANG", "LC_ALL", "SYSTEMROOT", "WINDIR")
    env = {key: os.environ[key] for key in allowed if key in os.environ}
    env.update(PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    return env


def _subprocess_failure_diagnostic(stderr: str) -> str:
    for line in reversed(stderr.splitlines()):
        match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception)):\s*(.*)", line.strip())
        if not match:
            continue
        exception_type = match.group(1).rsplit(".", 1)[-1]
        message = re.sub(
            r"(?i)\b(?:token|secret|password|credential|license|permission|key)\s*=\s*[^\s;,]+",
            "<redacted>",
            match.group(2),
        )
        message = re.sub(r"(?:[A-Za-z]:[\\/]|/)[^\s;,:]+", "<redacted-path>", message)
        message = " ".join(message.split())[:160]
        return f"pyBADA oracle subprocess failed ({exception_type}: {message})" if message else f"pyBADA oracle subprocess failed ({exception_type})"
    return "pyBADA oracle subprocess failed (diagnostic unavailable)"


def _query_pybada(
    repo: Path, request: dict[str, object], timeout: float = 120, *,
    expected_commit: str | None = None, expected_code_tree: str | None = None,
) -> dict[str, object]:
    if not (repo / "src").is_dir():
        raise ValueError("pyBADA checkout requires src directory")
    wire = {"repo": str(repo.resolve()), **request}
    request_digest = strict_digest({k: v for k, v in wire.items() if k != "repo"})
    with tempfile.TemporaryDirectory(prefix="bada-cross-reference-") as cwd:
        completed = subprocess.run([sys.executable, "-I", "-c", _WORKER], input=json.dumps(wire), capture_output=True, text=True, cwd=cwd, env=_safe_env(), timeout=timeout, check=False)
    if completed.returncode:
        raise ValueError(_subprocess_failure_diagnostic(completed.stderr))
    envelope = json.loads(completed.stdout)
    if expected_commit is None and expected_code_tree is None:
        raise ValueError("pyBADA trusted checkout requires explicit expected commit or code tree")
    if expected_commit is not None and envelope["commit"] != expected_commit:
        raise ValueError("pyBADA checkout commit is not explicitly trusted")
    if expected_code_tree is not None and envelope["code_tree"] != expected_code_tree:
        raise ValueError("pyBADA checkout code tree is not explicitly trusted")
    return {"raw": envelope.pop("raw"), "version": envelope["version"], "commit": envelope["commit"], "code_tree": envelope["code_tree"], "data_tree": envelope["data_tree"], "request_digest": request_digest}


def _mass_category(level: str) -> MassCategory:
    return {"LOW": MassCategory.LO, "NOMINAL": MassCategory.AV, "HIGH": MassCategory.HI}[level]


def _field_inputs(point: TablePoint) -> tuple[dict[str, float], dict[str, float]]:
    mass = point.values.get("mass")
    if mass is None:
        raise ValueError("ACTUAL_MASS_UNAVAILABLE")
    return (
        {"pressure_altitude_fl": point.flight_level.value, "mass_kg": mass.value, "delta_isa_k": 0.0},
        {"pressure_altitude_fl": point.flight_level.resolution, "mass_kg": mass.resolution},
    )


def _ptd_pressure_rocd(pressure_rocd_ft_per_minute: float, phase: str, power_correction: float | None) -> float:
    """Adapt the standard BADA pressure ROCD to PTD printable-table semantics."""
    if phase == "climb":
        if power_correction is None:
            raise ValueError("PTD_CLIMB_POWER_CORRECTION_UNAVAILABLE")
        return pressure_rocd_ft_per_minute * power_correction
    return pressure_rocd_ft_per_minute


def _evaluate_ptd_point(
    aircraft: str, point: TablePoint, parameters: BadaKernelParameters, procedure,
) -> tuple[dict[str, str], dict[str, float], dict[str, float], object, dict[str, object]]:
    if point.flight_level.value < 100.0:
        raise ValueError("LOW_ALTITUDE_GPF_UNAVAILABLE")
    inputs, resolutions = _field_inputs(point)
    if point.phase == "climb":
        power_correction = point.values.get("pwc")
        if power_correction is None:
            raise ValueError("PTD_CLIMB_POWER_CORRECTION_UNAVAILABLE")
        inputs["power_correction"] = power_correction.value
        resolutions["power_correction"] = power_correction.resolution
    category = _mass_category(point.mass_level)
    schedule = build_speed_schedule(
        procedure, current_mass=inputs["mass_kg"] / 1000.0, mass_category=category,
        engine_type=parameters.engine_type,
    ).schedule
    phase_name = point.phase
    phase = {"climb": FlightPhase.CLIMB, "descent": FlightPhase.DESCENT}[phase_name]

    def evaluate(values: dict[str, float]) -> dict[str, float]:
        pressure_m = values["pressure_altitude_fl"] * 100.0 * 0.3048
        atmosphere = AtmosphereModel(
            delta_isa_k=values["delta_isa_k"],
            pressure_profile_mode=AtmosphereProfileMode.BADA_ISA_DEVIATION,
        )
        geometric = geopotential_to_geometric(pressure_m)
        at = atmosphere.state_for_dynamics(geometric, pressure_m)
        scheduled_target = schedule.target_before_step(phase_name, pressure_m)
        law = SpeedLaw.MACH if scheduled_target.mode == "MACH" else SpeedLaw.CAS
        target_value = values["speed_target_mach" if law is SpeedLaw.MACH
                              else "speed_target_cas_knots"]
        tas = target_value * at.speed_of_sound_mps if law is SpeedLaw.MACH else cas_to_tas(
            target_value * KNOTS_TO_METERS_PER_SECOND, at
        )
        fixed_target = SpeedTarget(scheduled_target.mode, target_value, "cross-reference-active-law")
        evaluation_schedule = SpeedSchedule(phase_targets={phase_name: fixed_target})
        state = NumericState.from_dynamics(
            geometric_altitude_m=geometric,
            pressure_altitude_geopotential_m=pressure_m,
            tas_mps=tas,
            distance_m=0.0,
            mass_kg=values["mass_kg"],
        )
        evaluated = evaluate_phase_derivative(
            state, CorrectedMode(phase, AerodynamicConfiguration.CLEAN, law),
            _context(parameters, evaluation_schedule, atmosphere, state, 1.0),
        )
        return {
            "temperature": at.temperature_k,
            "pressure": at.pressure_pa,
            "density": at.density_kg_m3,
            "speed_of_sound": at.speed_of_sound_mps,
            "tas": state.tas_mps / KNOTS_TO_METERS_PER_SECOND,
            "cas": evaluated.cas_mps / KNOTS_TO_METERS_PER_SECOND,
            "mach": evaluated.mach,
            "mass": state.mass,
            "thrust": evaluated.forces.thrust_newtons,
            "drag": evaluated.forces.drag_newtons,
            "fuel": evaluated.fuel_flow_kgps * 60.0,
            "esf": (evaluated.derivative.pressure_altitude_geopotential_rate_mps * state.mass * 9.80665 /
                    evaluated.forces.excess_power_watts if evaluated.forces.excess_power_watts else 1.0),
            "rocd": _ptd_pressure_rocd(
                evaluated.derivative.pressure_altitude_geopotential_rate_mps * 60.0 / 0.3048,
                phase_name, values.get("power_correction"),
            ),
        }

    target = schedule.target_before_step(phase_name, inputs["pressure_altitude_fl"] * 100.0 * 0.3048)
    profile = procedure.profile(category)[0 if phase_name == "climb" else 2]
    target_resolution = (profile.mach_resolution if target.mode == "MACH"
                         else profile.v2_cas_resolution_knots)
    if target_resolution is None:
        raise ValueError("APF_TARGET_RESOLUTION_UNPROVEN")
    target_input = "speed_target_mach" if target.mode == "MACH" else "speed_target_cas_knots"
    inputs[target_input] = target.value
    resolutions[target_input] = target_resolution
    identity = {
        "aircraft": aircraft, "table": "PTD", "phase": phase_name,
        "mass": f"{point.mass_level}:actual", "pressure_altitude": "displayed-FL",
        "delta_isa": "ISA", "configuration": "CLEAN", "speed_law": target.mode,
    }
    hidden = {"flight_level": point.flight_level.value, "actual_mass": inputs["mass_kg"],
              "phase": phase_name,
              "speed_target_identity": {"law": target.mode, "target": target.value}}
    return identity, inputs, resolutions, evaluate, hidden


def _gap_record(coverage_key: str, source_digest: str, identity: dict[str, str], point_id: str, reason: str, field: str) -> dict[str, object]:
    result = record_aligned_evidence_gap(identity, point_hash_value=point_id, reason=reason, source_digest=source_digest)
    result["coverage_key"] = coverage_key
    result["field_hash"] = strict_digest(field)
    result["result_hash"] = strict_digest({key: value for key, value in result.items() if key != "result_hash"})
    return result


def _same_version(bada_dir: Path, *, report_salt: str) -> tuple[list[dict[str, object]], dict[str, object]]:
    results: list[dict[str, object]] = []
    ordered_hashes: list[str] = []
    required_fields: dict[str, list[str]] = {}
    for aircraft, kinds in APPROVED_TABLES.items():
        opf, apf = bada_dir / f"{aircraft}__.OPF", bada_dir / f"{aircraft}__.APF"
        parameters = BadaKernelParameters.from_opf_path(opf, aircraft_id=aircraft)
        procedure = parse_airline_procedure_file(apf, expected_opf_stem=opf.stem)
        for kind in kinds:
            path = bada_dir / f"{aircraft}__.{kind}"
            if not path.is_file():
                continue
            table = parse_ptd(path) if kind == "PTD" else parse_ptf(path)
            coverage_key = f"{aircraft}/{kind}"
            for point in table.points:
                try:
                    if kind == "PTF":
                        hidden = {"flight_level": point.flight_level.value,
                                  "actual_mass": point.mass_level, "phase": point.phase,
                                  "speed_target_identity": {"law": "UNPROVEN", "target": "UNPROVEN"}}
                        identity = {"aircraft": aircraft, "table": kind, "phase": point.phase,
                                    "mass": point.mass_level, "pressure_altitude": "displayed-FL",
                                    "delta_isa": "ISA", "configuration": "CLEAN",
                                    "speed_law": "UNPROVEN"}
                        point_id = point_hash(hidden, report_salt=report_salt)
                        evaluator = None
                    else:
                        identity, inputs, resolutions, evaluator, hidden = _evaluate_ptd_point(
                            aircraft, point, parameters, procedure)
                        point_id = point_hash(hidden, report_salt=report_salt)
                except (ArithmeticError, KeyError, TypeError, ValueError) as exc:
                    # Even gaps require canonical table inputs and APF target identity; if those cannot
                    # be rebuilt there is no trustworthy report point to publish.
                    reason = str(exc) if str(exc).isupper() else "ROW_ALIGNMENT_OR_EVALUATION_UNAVAILABLE"
                    hidden = {"flight_level": point.flight_level.value,
                              "actual_mass": point.values.get("mass").value if point.values.get("mass") else point.mass_level,
                              "phase": point.phase,
                              "speed_target_identity": {"law": "UNPROVEN", "target": "UNPROVEN"}}
                    point_id = point_hash(hidden, report_salt=report_salt)
                    identity = {"aircraft": aircraft, "table": kind, "phase": point.phase,
                                "mass": point.mass_level, "pressure_altitude": "displayed-FL",
                                "delta_isa": "ISA", "configuration": "CLEAN",
                                "speed_law": "UNPROVEN"}
                    evaluator = None
                if point_id in required_fields:
                    raise ValueError("DUPLICATE_CANONICAL_POINT")
                ordered_hashes.append(point_id)
                field_hashes = [strict_digest(field) for field in point.values]
                required_fields[point_id] = field_hashes
                for field, reference in point.values.items():
                    if kind == "PTF":
                        results.append(_gap_record(coverage_key, table.evidence.sha256, identity,
                                                   point_id, "PTF_PRINTABLE_CELL_SEMANTICS_NOT_UNIQUE", field))
                    elif evaluator is None:
                        results.append(_gap_record(coverage_key, table.evidence.sha256, identity,
                                                   point_id, reason, field))
                    else:
                        calculated = evaluator(inputs)
                        if field not in calculated:
                            results.append(_gap_record(coverage_key, table.evidence.sha256, identity,
                                                       point_id, "FIELD_SEMANTICS_NOT_ALIGNED", field))
                        else:
                            results.append(evaluate_table_field(
                                identity, point_hash_value=point_id, field=field,
                                reference=reference.value, display_resolution=reference.resolution,
                                inputs=inputs, input_resolutions=resolutions,
                                evaluator=lambda values, field=field: evaluator(values)[field],
                                source_digest=table.evidence.sha256, coverage_key=coverage_key))
    manifest = build_point_manifest(ordered_hashes, expected_point_count=len(ordered_hashes),
                                    report_salt=report_salt, required_field_hashes=required_fields)
    return results, manifest


def _project_oracle_points(bada_dir: Path, altitudes: list[int]) -> list[dict[str, object]]:
    """Evaluate the corrected 3.8.1 model at high-altitude, clean, ISA points."""
    records: list[dict[str, object]] = []
    phases = {"climb": FlightPhase.CLIMB, "cruise": FlightPhase.CRUISE, "descent": FlightPhase.DESCENT}
    for aircraft in ("A319", "A320", "A321"):
        opf, apf = bada_dir / f"{aircraft}__.OPF", bada_dir / f"{aircraft}__.APF"
        parameters = BadaKernelParameters.from_opf_path(opf, aircraft_id=aircraft)
        procedure = parse_airline_procedure_file(apf, expected_opf_stem=opf.stem)
        schedule = build_speed_schedule(
            procedure,
            current_mass=parameters.mass.reference_kg / 1000.0,
            mass_category=MassCategory.AV,
            engine_type=parameters.engine_type,
        ).schedule
        atmosphere = AtmosphereModel(
            delta_isa_k=0.0,
            pressure_profile_mode=AtmosphereProfileMode.BADA_ISA_DEVIATION,
        )
        for phase_name, phase in phases.items():
            for index, altitude_ft in enumerate(altitudes):
                pressure_m = altitude_ft * 0.3048
                at = atmosphere.state_for_dynamics(geopotential_to_geometric(pressure_m), pressure_m)
                target = schedule.target_before_step(phase_name, pressure_m)
                if target.mode == "MACH":
                    tas = target.value * at.speed_of_sound_mps
                    law = SpeedLaw.MACH
                else:
                    tas = cas_to_tas(target.value * KNOTS_TO_METERS_PER_SECOND, at)
                    law = SpeedLaw.CAS
                state = NumericState.from_dynamics(
                    geometric_altitude_m=geopotential_to_geometric(pressure_m),
                    pressure_altitude_geopotential_m=pressure_m,
                    tas_mps=tas,
                    distance_m=0.0,
                    mass_kg=parameters.mass.reference_kg,
                )
                context = _context(parameters, schedule, atmosphere, state, 1.0)
                evaluated = evaluate_phase_derivative(
                    state,
                    CorrectedMode(phase, AerodynamicConfiguration.CLEAN, law),
                    context,
                )
                values = {
                    "tas": evaluated.cas_mps * 0.0 + state.tas_mps / KNOTS_TO_METERS_PER_SECOND,
                    "rocd": evaluated.derivative.pressure_altitude_geopotential_rate_mps * 60.0 / 0.3048,
                    "fuel": evaluated.fuel_flow_kgps * 60.0,
                }
                fields = ("tas", "fuel") if phase_name == "cruise" else ("tas", "rocd", "fuel")
                for field in fields:
                    records.append({"aircraft": aircraft, "phase": phase_name, "field": field, "index": index, "value": values[field]})
    return records


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bada-dir", type=Path)
    parser.add_argument("--pybada-repo", type=Path)
    parser.add_argument("--adsbiq-summary", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--validate", type=Path)
    parser.add_argument("--point-manifest", type=Path)
    parser.add_argument("--expected-manifest-digest")
    parser.add_argument("--expected-pybada-commit")
    parser.add_argument("--expected-pybada-code-tree")
    args = parser.parse_args(argv)
    try:
        if args.validate:
            if args.point_manifest is None:
                raise ValueError("--point-manifest is required for trusted validation")
            manifest = json.loads(args.point_manifest.read_text())
            if args.bada_dir:
                _, rebuilt = _same_version(args.bada_dir, report_salt=manifest["report_salt"])
                expected_digest = rebuilt["manifest_digest"]
                if rebuilt != manifest:
                    raise ValueError("point manifest does not match BADA parser reconstruction")
            elif args.expected_manifest_digest:
                expected_digest = args.expected_manifest_digest
            else:
                raise ValueError("--bada-dir or --expected-manifest-digest is required")
            root = Path(__file__).parents[3]
            identities = {
                "code_tree": _tree_digest(root / "FlightDynamics", {".PY", ".JSON"}),
                "data_tree": _tree_digest(args.bada_dir, {".PTD", ".PTF", ".OPF", ".APF"}) if args.bada_dir else "0" * 64,
            }
            value = json.loads(args.validate.read_text(), parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
            expected_cross = None
            if args.pybada_repo:
                if not args.bada_dir:
                    raise ValueError("--pybada-repo validation also requires --bada-dir")
                altitudes = [15000, 25000, 35000]
                rebuilt_oracle = _query_pybada(
                    args.pybada_repo,
                    {"aircraft": ["A319", "A320", "A321"], "altitudes": altitudes,
                     "project": _project_oracle_points(args.bada_dir, altitudes)},
                    expected_commit=args.expected_pybada_commit,
                    expected_code_tree=args.expected_pybada_code_tree,
                )
                expected_cross = {key: rebuilt_oracle[key] for key in
                                  ("version", "commit", "code_tree", "data_tree", "request_digest")}
                expected_cross.update(execution_trust="trusted-local-code",
                                      isolation="environment-hygiene-only")
            validate_report(
                value, point_manifest=manifest, expected_manifest_digest=expected_digest,
                expected_identities=identities, expected_cross_identity=expected_cross,
            )
            return 0
        if args.output is None:
            parser.error("--output is required")
        report_salt = os.urandom(32).hex()
        same, manifest = (
            _same_version(args.bada_dir, report_salt=report_salt)
            if args.bada_dir
            else ([], json.loads(SYNTHETIC_MANIFEST.read_text(encoding="utf-8")))
        )
        altitudes = [15000, 25000, 35000]
        project_points = _project_oracle_points(args.bada_dir, altitudes) if args.bada_dir else []
        oracle = _query_pybada(
            args.pybada_repo,
            {"aircraft": ["A319", "A320", "A321"], "altitudes": altitudes, "project": project_points},
            expected_commit=args.expected_pybada_commit,
            expected_code_tree=args.expected_pybada_code_tree,
        ) if args.pybada_repo and project_points else None
        adsbiq = json.loads(args.adsbiq_summary.read_text()) if args.adsbiq_summary else None
        root = Path(__file__).parents[3]
        identities = {
            "code_tree": _tree_digest(root / "FlightDynamics", {".PY", ".JSON"}),
            "data_tree": _tree_digest(args.bada_dir, {".PTD", ".PTF", ".OPF", ".APF"})
            if args.bada_dir else "0" * 64,
        }
        report = build_report(same_version_records=same, point_manifest=manifest,
                              pybada_raw=None if oracle is None else oracle,
                              adsbiq_summary=adsbiq, identities=identities)
        expected_cross = None
        if oracle is not None:
            expected_cross = {key: oracle[key] for key in
                              ("version", "commit", "code_tree", "data_tree", "request_digest")}
            expected_cross.update(execution_trust="trusted-local-code",
                                  isolation="environment-hygiene-only")
        manifest_path = args.point_manifest or args.output.with_suffix(args.output.suffix + ".manifest.json")
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        write_report(
            args.output, report, point_manifest=manifest, expected_identities=identities,
            expected_cross_identity=expected_cross,
        )
        return 0
    except (OSError, ValueError, json.JSONDecodeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
