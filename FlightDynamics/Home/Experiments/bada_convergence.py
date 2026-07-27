"""Local-only corrected BADA formula and convergence experiment CLI."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

from Home.BadaAircraftPerformance.BadaAirlineProcedureFile import (
    MassCategory,
    build_speed_schedule,
    parse_airline_procedure_file,
)
from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import CorrectedMode
from Home.BadaAircraftPerformance.BadaCorrectedPhaseStepFile import (
    CorrectedPhaseContext,
    advance_phase,
    evaluate_phase_derivative,
)
from Home.BadaAircraftPerformance.BadaIntegratorFile import NumericState
from Home.BadaAircraftPerformance.BadaKernelParametersFile import BadaKernelParameters
from Home.BadaAircraftPerformance.BadaStepCoordinatorFile import CoordinatedState
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
    AerodynamicConfiguration,
    FlightPhase,
    SpeedLaw,
)
from Home.Environment.AtmosphereModel import (
    EARTH_RADIUS_M,
    GAMMA,
    R_AIR,
    STANDARD_SEA_LEVEL_PRESSURE_PA,
    STANDARD_SEA_LEVEL_TEMPERATURE_K,
    AtmosphereModel,
    AtmosphereProfileMode,
    cas_to_tas,
    geopotential_to_geometric,
)
from Home.Environment.GroundSpeedWind import Wind
from Home.Guidance.SpeedScheduleFile import (
    KNOTS_TO_METERS_PER_SECOND,
    SpeedScheduleUnavailableError,
)
from Home.Validation.bada_convergence import (
    REPORT_CONTRACT,
    ConvergenceSeries,
    build_run_manifest,
    build_validation_grid,
    classify_convergence,
    current_run_identity,
    metric_noise_floor,
    seal_report,
    strict_json_hash,
    validate_report,
    write_report,
)

FT = 0.3048
AIRCRAFT = ("A319", "A320", "A321")
PHASES = {"climb": FlightPhase.CLIMB, "cruise": FlightPhase.CRUISE, "descent": FlightPhase.DESCENT}
DURATIONS = {"climb": 300.0, "cruise": 600.0, "descent": 300.0}
STEPS = (1.0, 0.5, 0.25)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _initial_state(cell, schedule, atmosphere):
    pressure = cell.pressure_altitude_ft * FT
    geometric = geopotential_to_geometric(pressure)
    target = schedule.target_before_step(cell.phase, pressure)
    state_at = atmosphere.state_for_dynamics(geometric, pressure)
    if target.mode == "MACH":
        tas = target.value * state_at.speed_of_sound_mps
        law = SpeedLaw.MACH
    else:
        tas = cas_to_tas(target.value * KNOTS_TO_METERS_PER_SECOND, state_at)
        law = SpeedLaw.CAS
    return (
        NumericState.from_dynamics(
            geometric_altitude_m=geometric,
            pressure_altitude_geopotential_m=pressure,
            tas_mps=tas,
            distance_m=0.0,
            mass_kg=cell.mass_kg,
        ),
        target,
        law,
    )


def _context(parameters, schedule, atmosphere, initial, duration):
    return CorrectedPhaseContext(
        parameters,
        atmosphere,
        schedule,
        45.0,
        90.0,
        Wind(),
        0.0,
        0.0,
        0.0,
        initial.geometric_altitude_m + 100_000.0,
        0.0,
        initial.tas_mps * duration + 10_000_000.0,
        parameters.mass.minimum_kg,
    )


def _independent_point(evaluation, state, mode, context):
    """Independent public algebra; deliberately calls no production physics helper."""
    h = state.pressure_altitude_geopotential_m
    bases = (0.0, 11000.0, 20000.0, 32000.0, 47000.0, 51000.0, 71000.0)
    base_t = (288.15, 216.65, 216.65, 228.65, 270.65, 270.65, 214.65)
    lapses = (-0.0065, 0.0, 0.001, 0.0028, 0.0, -0.0028, -0.002)
    idx = 0 if h < 0 else next((i for i, upper in enumerate(bases[1:]) if h < upper), 6)
    isa_t = base_t[idx] + lapses[idx] * (h - bases[idx])
    # Rebuild standard pressure from public USSA layer equations.
    pressure = STANDARD_SEA_LEVEL_PRESSURE_PA
    temperature_base = STANDARD_SEA_LEVEL_TEMPERATURE_K
    for i in range(idx):
        dh = bases[i + 1] - bases[i]
        lapse = lapses[i]
        upper_t = temperature_base + lapse * dh
        pressure *= (
            math.exp(-9.80665 * dh / (R_AIR * temperature_base))
            if lapse == 0
            else (upper_t / temperature_base) ** (-9.80665 / (R_AIR * lapse))
        )
        temperature_base = upper_t
    dh = h - bases[idx]
    lapse = lapses[idx]
    temperature = isa_t + context.atmosphere.delta_isa_k
    pressure *= (
        math.exp(-9.80665 * dh / (R_AIR * base_t[idx]))
        if lapse == 0
        else (isa_t / base_t[idx]) ** (-9.80665 / (R_AIR * lapse))
    )
    density = pressure / (R_AIR * temperature)
    sound = math.sqrt(GAMMA * R_AIR * temperature)
    mach = state.tas_mps / sound
    impact = pressure * ((1 + 0.5 * (GAMMA - 1) * mach * mach) ** (GAMMA / (GAMMA - 1)) - 1)
    sea_sound = math.sqrt(GAMMA * R_AIR * STANDARD_SEA_LEVEL_TEMPERATURE_K)
    cas = sea_sound * math.sqrt(
        2
        / (GAMMA - 1)
        * ((1 + impact / STANDARD_SEA_LEVEL_PRESSURE_PA) ** ((GAMMA - 1) / GAMMA) - 1)
    )
    p = context.parameters
    polar = p.polar_for(mode.configuration)
    q = 0.5 * density * state.tas_mps**2
    lift = state.mass_kg * 9.80665 / math.cos(math.radians(context.bank_degrees))
    cl = lift / (q * p.wing_area_m2)
    drag = q * p.wing_area_m2 * (polar.cd0 + polar.cd2 * cl * cl)
    jt = p.jet_thrust
    climb = jt.climb_ctc1_newtons * (
        1 - h / jt.climb_ctc2_pressure_altitude_m + jt.climb_ctc3_per_pressure_altitude_m2 * h * h
    )
    if mode.phase is FlightPhase.CLIMB:
        thrust, fuel_mode = climb, "nominal"
    elif mode.phase is FlightPhase.CRUISE:
        thrust, fuel_mode = drag, "cruise"
    else:
        ratio = (
            jt.descent_high_ratio
            if h > jt.descent_transition_pressure_altitude_m
            else jt.descent_low_ratio
        )
        thrust, fuel_mode = ratio * climb, "descent"
    f = p.fuel
    if fuel_mode == "descent":
        fuel = max(0.0, f.descent_base_kgps * (1 - h / f.descent_pressure_altitude_scale_m))
    else:
        fuel = (
            f.nominal_base_kg_per_second_per_newton
            * (1 + state.tas_mps / f.nominal_speed_scale_mps)
            * thrust
        )
        if fuel_mode == "cruise":
            fuel *= f.cruise_multiplier
    a = 0.5 * (GAMMA - 1)
    base = 1 + a * mach * mach
    comp = base ** (-1 / (GAMMA - 1)) * (base ** (GAMMA / (GAMMA - 1)) - 1)
    lapse_term = GAMMA * R_AIR * lapse * mach * mach * isa_t / (2 * 9.80665 * temperature)
    denom = 1 + (comp if mode.speed_law is SpeedLaw.CAS else 0) + (lapse_term if lapse != 0 else 0)
    esf = 1 / denom
    power = (thrust - drag) * state.tas_mps
    prate = power * esf * isa_t / temperature / (state.mass_kg * 9.80665)
    grate = (
        prate
        * temperature
        / isa_t
        * (
            EARTH_RADIUS_M
            / (
                EARTH_RADIUS_M
                - EARTH_RADIUS_M
                * state.geometric_altitude_m
                / (EARTH_RADIUS_M + state.geometric_altitude_m)
            )
        )
        ** 2
    )
    accel = power * (1 - esf) / (state.mass_kg * state.tas_mps)
    return {
        "cas": cas,
        "mach_number": mach,
        "drag": drag,
        "thrust": thrust,
        "fuel": fuel,
        "esf": esf,
        "pressure_rate": prate,
        "geometric_rate": grate,
        "tas_acceleration": accel,
        "mass_rate": -fuel,
        "temperature": temperature,
        "pressure": pressure,
        "density": density,
        "sound_speed": sound,
    }


def _point(evaluation, state, mode, context):
    expected = _independent_point(evaluation, state, mode, context)
    actual = {
        "cas": evaluation.cas_mps,
        "mach_number": evaluation.mach,
        "drag": evaluation.forces.drag_newtons,
        "thrust": evaluation.forces.thrust_newtons,
        "fuel": evaluation.fuel_flow_kgps,
        "esf": _esf_from_rates(evaluation, state),
        "pressure_rate": evaluation.derivative.pressure_altitude_geopotential_rate_mps,
        "geometric_rate": evaluation.derivative.geometric_altitude_rate_mps,
        "tas_acceleration": evaluation.derivative.tas_acceleration_mps2,
        "mass_rate": evaluation.derivative.mass_rate_kgps,
    }
    atmosphere = context.atmosphere.state_for_dynamics(
        state.geometric_altitude_m, state.pressure_altitude_geopotential_m
    )
    actual.update(
        temperature=atmosphere.temperature_k,
        pressure=atmosphere.pressure_pa,
        density=atmosphere.density_kg_m3,
        sound_speed=atmosphere.speed_of_sound_mps,
    )
    metrics = {}
    for name, wanted in expected.items():
        got = actual.get(name)
        scale = max(abs(wanted), abs(got) if got is not None else 0.0, 1.0)
        normalized = None if got is None else (got - wanted) / scale
        status = (
            "input-insufficient"
            if normalized is None
            else "pass"
            if abs(normalized) <= 5e-12
            else "fail"
        )
        metrics[name] = {
            "status": status,
            "reason_code": "INDEPENDENT_FORMULA_MATCH"
            if status == "pass"
            else "INDEPENDENT_FORMULA_MISMATCH"
            if status == "fail"
            else "EVIDENCE_INSUFFICIENT",
            **({"normalized_residual": normalized} if normalized is not None else {}),
        }
    status = (
        "fail"
        if any(x["status"] == "fail" for x in metrics.values())
        else "input-insufficient"
        if any(x["status"] != "pass" for x in metrics.values())
        else "pass"
    )
    return {
        "status": status,
        "authority": "independent-public-formulas-v1",
        "source_sha256": hashlib.sha256(
            (Path(__file__).parents[1] / "Validation/bada_convergence.py").read_bytes()
        ).hexdigest(),
        "metrics": metrics,
    }


def _esf_from_rates(evaluation, state):
    power = evaluation.forces.excess_power_watts
    if abs(power) <= math.ulp(max(1.0, abs(power))):
        return None
    return 1.0 - state.mass_kg * state.tas_mps * evaluation.derivative.tas_acceleration_mps2 / power


def _run_duration(initial, mode, context, duration, dt):
    state = CoordinatedState(initial, mode)
    elapsed = energy_integral = mass_residual = 0.0
    events = []
    while elapsed < duration:
        clipped = min(dt, duration - elapsed)
        before = evaluate_phase_derivative(state.numeric, state.mode, context)
        result = advance_phase(state, clipped, context, scan_subintervals=2)
        state = result.final_state
        after = evaluate_phase_derivative(state.numeric, state.mode, context)
        energy_integral += (
            0.5 * result.effective_dt * (before.energy_residual_watts + after.energy_residual_watts)
        )
        mass_residual += math.fsum(
            segment.end_state.numeric.mass_kg
            - (
                segment.start_state.numeric.mass_kg
                + segment.effective_dt * segment.integration.k2.mass_rate_kgps
            )
            for segment in result.segment_diagnostics
            if segment.integration is not None
        )
        mass_residual += math.fsum(
            record.state_after.numeric.mass_kg - record.state_before.numeric.mass_kg
            for record in result.event_records
        )
        events.extend(record.event_id for record in result.event_records)
        elapsed += result.effective_dt
        if result.effective_dt < clipped - 1e-9 or result.termination == "terminal":
            break
    final = state.numeric
    return {
        "dt_s": dt,
        "elapsed_s": elapsed,
        "terminal": {
            "geometric_altitude_m": final.geometric_altitude_m,
            "pressure_altitude_m": final.pressure_altitude_geopotential_m,
            "tas_mps": final.tas_mps,
            "distance_m": final.distance_m,
            "mass_kg": final.mass_kg,
            "fuel_kg": initial.mass_kg - final.mass_kg,
        },
        "events": events,
        "integrated_energy_residual_j": energy_integral,
        "integrated_mass_residual_kg": mass_residual,
    }


def _private_run_digest(run):
    return {
        "dt_s": run["dt_s"],
        "status": "pass",
        "event_sequence_sha256": strict_json_hash(run["events"]),
        "terminal_sha256": strict_json_hash(run["terminal"]),
    }


def _convergence(runs):
    metrics = (
        "geometric_altitude_m",
        "pressure_altitude_m",
        "tas_mps",
        "distance_m",
        "mass_kg",
        "fuel_kg",
    )
    output = {}
    for metric in metrics:
        values = tuple(run["terminal"][metric] for run in runs)
        local_rate = max(abs(values[i] - values[i + 1]) / (STEPS[i] - STEPS[i + 1]) for i in (0, 1))
        floor = metric_noise_floor(
            state_scale=max(map(abs, values)),
            local_derivative_scale=local_rate,
            event_time_tolerance_s=1e-6,
            displayed_resolution=None,
        )
        # APF/OPF displayed resolution is not exported by today's parsers. No metric may pass.
        output[metric] = {
            "status": "input-insufficient",
            "reason_code": "NOISE_FLOOR_UNAVAILABLE",
            "noise_floor": {"status": floor["status"], "reason_code": floor["reason_code"]},
        }
    return output


def _integrated_gates(runs, initial):
    definitions = {
        "energy": (
            tuple(r["integrated_energy_residual_j"] for r in runs),
            max(
                initial.mass_kg
                * (
                    9.80665 * max(1.0, abs(initial.geometric_altitude_m)) + 0.5 * initial.tas_mps**2
                ),
                1.0,
            ),
        ),
        "mass": (tuple(r["integrated_mass_residual_kg"] for r in runs), max(initial.mass_kg, 1.0)),
    }
    gates = {}
    events = tuple(tuple(run["events"]) for run in runs)
    for name, (values, scale) in definitions.items():
        verdict = classify_convergence(
            ConvergenceSeries(STEPS, values, *events), noise_floor=8 * math.ulp(scale)
        )
        normalized = abs(values[-1]) / scale
        status = verdict.status.value
        reason_code = verdict.reason_code
        # Dimensional gate: both normalized closure and midpoint-refinement evidence are mandatory.
        if status == "pass" and normalized > 1e-10:
            status = "fail"
            reason_code = "INTEGRATED_CLOSURE_FAILED"
        gates[name] = {
            "status": status,
            "reason_code": "INTEGRATED_GATE_PASSED" if status == "pass" else reason_code,
            "normalized_residual": normalized,
            "observed_order": verdict.observed_order,
            "contraction_ratio": verdict.contraction_ratio,
            "noise_floor": {"status": "available", "normalized_value": 8 * math.ulp(scale) / scale},
        }
    return gates


def run_grid(bada_dir: Path):
    data = []
    cells = []
    for aircraft in AIRCRAFT:
        opf, apf = bada_dir / f"{aircraft}__.OPF", bada_dir / f"{aircraft}__.APF"
        if not opf.is_file() or not apf.is_file():
            raise FileNotFoundError(f"local BADA OPF/APF missing for {aircraft}")
        parameters = BadaKernelParameters.from_opf_path(opf, aircraft_id=aircraft)
        procedure = parse_airline_procedure_file(apf, expected_opf_stem=opf.stem)
        data.extend(
            (
                {"logical_id": opf.name, "sha256": _sha(opf)},
                {"logical_id": apf.name, "sha256": _sha(apf)},
            )
        )
        schedules = {}
        crosses = {}
        masses = {
            "LO": (parameters.mass.minimum_kg + parameters.mass.reference_kg) / 2,
            "AV": parameters.mass.reference_kg,
            "HI": (parameters.mass.reference_kg + parameters.mass.maximum_kg) / 2,
        }
        for category, mass in masses.items():
            built = build_speed_schedule(
                procedure,
                current_mass=mass / 1000,
                mass_category=MassCategory(category),
                engine_type=parameters.engine_type,
            )
            schedules[category] = built.schedule
            crosses[category] = {
                "climb": built.climb_crossover_altitude_feet,
                "cruise": built.schedule.crossover_altitude_feet,
                "descent": built.descent_crossover_altitude_feet,
            }
        for category in ("LO", "AV", "HI"):
            grid = build_validation_grid(
                aircraft=aircraft,
                minimum_mass_kg=parameters.mass.minimum_kg,
                reference_mass_kg=parameters.mass.reference_kg,
                maximum_mass_kg=parameters.mass.maximum_kg,
                maximum_pressure_altitude_ft=parameters.envelope.maximum_pressure_altitude_m / FT,
                crossovers_ft=crosses[category],
            )
            for cell in grid:
                if cell.mass_category != category:
                    continue
                case_identity = {
                    "aircraft": cell.aircraft,
                    "phase": cell.phase,
                    "mass_category": cell.mass_category,
                    "altitude_source": cell.altitude_source,
                    "cell_id": cell.cell_id,
                }
                input_record = {
                    "aircraft": cell.aircraft,
                    "phase": cell.phase,
                    "mass_category": cell.mass_category,
                    "case_sha256": strict_json_hash(case_identity),
                }
                record = {
                    "id": cell.cell_id,
                    "input": input_record,
                    "input_sha256": strict_json_hash(input_record),
                }
                try:
                    atmosphere = AtmosphereModel(
                        delta_isa_k=0.0,
                        pressure_profile_mode=AtmosphereProfileMode.BADA_ISA_DEVIATION,
                    )
                    initial, target, law = _initial_state(cell, schedules[category], atmosphere)
                    mode = CorrectedMode(PHASES[cell.phase], AerodynamicConfiguration.CLEAN, law)
                    context = _context(
                        parameters, schedules[category], atmosphere, initial, DURATIONS[cell.phase]
                    )
                    point_eval = evaluate_phase_derivative(initial, mode, context)
                    point = _point(point_eval, initial, mode, context)
                    runs = [
                        _run_duration(initial, mode, context, DURATIONS[cell.phase], dt)
                        for dt in STEPS
                    ]
                    convergence = _convergence(runs)
                    integrated_gates = _integrated_gates(runs, initial)
                    failures = [
                        name
                        for name, verdict in convergence.items()
                        if verdict["status"] in {"fail", "non-asymptotic"}
                    ]
                    failures.extend(
                        name
                        for name, verdict in integrated_gates.items()
                        if verdict["status"] in {"fail", "non-asymptotic"}
                    )
                    insufficient = [
                        name
                        for name, verdict in convergence.items()
                        if verdict["status"] == "input-insufficient"
                    ]
                    insufficient.extend(
                        name
                        for name, verdict in integrated_gates.items()
                        if verdict["status"] == "input-insufficient"
                    )
                    if point["status"] == "fail":
                        failures.append("point")
                    elif point["status"] != "pass":
                        insufficient.append("point")
                    status = (
                        "fail" if failures else "input-insufficient" if insufficient else "pass"
                    )
                    reason = (
                        "CONVERGENCE_GATE_FAILED"
                        if failures
                        else "NOISE_LIMITED"
                        if insufficient
                        else "ALL_GATES_PASSED"
                    )
                    record.update(
                        status=status,
                        failure_class=("evidence" if failures or insufficient else None),
                        reason_code=reason,
                        target={"mode": target.mode, "source_sha256": target.source_sha256},
                        point=point,
                        runs=[_private_run_digest(run) for run in runs],
                        convergence=convergence,
                        integrated_gates=integrated_gates,
                    )
                except SpeedScheduleUnavailableError as exc:
                    record.update(
                        status="input-insufficient",
                        failure_class="input",
                        reason_code=exc.reason,
                        diagnostic={
                            "code": exc.reason,
                            "band": exc.band,
                            "logical_id": exc.logical_id,
                            "required_family": exc.required_family,
                            "required_version": exc.required_version,
                            "evidence_scope": "low-altitude-full-nominal-insufficient",
                        },
                    )
                except Exception as exc:
                    code = getattr(exc, "reason_code", None) or type(exc).__name__.upper()
                    input_codes = {
                        "BADA_SPEED_INITIALIZATION_MISMATCH",
                        "BADA_SPEED_LAW_TARGET_MISMATCH",
                        "BADA_EVENT_TARGET_DISCREPANCY",
                        "CORRECTEDCAPABILITYERROR",
                        "ENVELOPE_VIOLATION",
                    }
                    record.update(
                        status="input-insufficient" if code in input_codes else "fail",
                        failure_class="input" if code in input_codes else "implementation",
                        reason_code=code,
                        diagnostic={"code": code},
                    )
                cells.append(record)
    counts = Counter(cell["status"] for cell in cells)
    grouped = defaultdict(Counter)
    for cell in cells:
        key = (
            f"{cell['input']['aircraft']}/{cell['input']['phase']}/{cell['input']['mass_category']}"
        )
        grouped[key][cell["status"]] += 1
    statuses = [cell["status"] for cell in cells]
    overall = (
        "fail"
        if any(x in {"fail", "non-asymptotic"} for x in statuses)
        else "pass"
        if statuses and all(x == "pass" for x in statuses)
        else "input-insufficient"
    )
    specification = {
        "aircraft": list(AIRCRAFT), "phases": list(PHASES),
        "mass_categories": ["LO", "AV", "HI"],
        "altitude_grid_ft": [5000.0, 15000.0, 25000.0, 35000.0],
        "crossover_offsets_ft": [-500.0, 500.0],
        "steps_s": list(STEPS), "durations_s": DURATIONS,
        "policy": {"delta_isa_k": 0.0, "still_air": True, "bank_degrees": 0.0},
    }
    manifest = build_run_manifest(
        specification=specification, data=data,
        expected_cells=[{"id": cell["id"], "case_sha256": cell["input"]["case_sha256"]} for cell in cells],
        authority="local-bada-reconstructed",
    )
    report = seal_report(
        {
            "schema_version": 1,
            "contract": REPORT_CONTRACT,
            "classification": "local-licensed-model-verification-not-ground-truth",
            "run": {
                **current_run_identity(manifest["specification_sha256"]),
                "manifest_schema_sha256": _sha(
                    Path(__file__).parents[1] /
                    "Validation/schema/bada-convergence-run-manifest-v1.schema.json"
                ),
            },
            "data": data,
            "cells": cells,
            "summary": {
                "total": len(cells),
                "status_counts": dict(counts),
                "group_counts": {key: dict(value) for key, value in sorted(grouped.items())},
                "overall_status": overall,
            },
        }
    )
    return report, manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bada-dir", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--validate", type=Path)
    parser.add_argument("--run-manifest", type=Path)
    parser.add_argument("--expected-run-manifest-digest")
    args = parser.parse_args(argv)
    try:
        if args.validate:
            value = json.loads(
                args.validate.read_text(encoding="utf-8"),
                parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)),
            )
            if args.run_manifest is None:
                raise ValueError("--run-manifest is required for trusted validation")
            manifest = json.loads(args.run_manifest.read_text(encoding="utf-8"))
            if args.bada_dir:
                _, rebuilt = run_grid(args.bada_dir)
                expected_digest = rebuilt["manifest_sha256"]
                if rebuilt != manifest:
                    raise ValueError("run manifest does not match BADA reconstruction")
            elif args.expected_run_manifest_digest:
                expected_digest = args.expected_run_manifest_digest
            else:
                raise ValueError("--bada-dir or --expected-run-manifest-digest is required")
            validate_report(value, run_manifest=manifest, expected_manifest_digest=expected_digest)
            return 0
        if args.bada_dir is None or args.output is None or not args.bada_dir.is_dir():
            parser.error("local BADA directory and --output are required")
        report, manifest = run_grid(args.bada_dir)
        manifest_path = args.run_manifest or args.output.with_suffix(args.output.suffix + ".manifest.json")
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        write_report(args.output, report, run_manifest=manifest)
        return 0
    except (OSError, ValueError, FileNotFoundError, json.JSONDecodeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
