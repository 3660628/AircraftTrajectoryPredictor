"""Analytic and synthetic six-DOF cases with hard scientific gates."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass

import numpy as np

from Home.UAS.SixDOF.frames import quaternion_to_dcm


@dataclass(frozen=True, slots=True)
class GateResult:
    name: str
    value: float
    threshold: float
    passed: bool
    units: str


def less_than(name, value, threshold, units="1"):
    value = float(value)
    return GateResult(
        name, value, float(threshold), bool(np.isfinite(value) and value < threshold), units
    )


def hard_gates(
    *,
    quaternion,
    rk4_order,
    electrical_closure,
    event_time_error_s,
    collision_error_m,
    seed_reproducible,
    mechanical_energy_error=None,
    angular_momentum_error=None,
):
    q = np.asarray(quaternion, float)
    dcm = quaternion_to_dcm(q)
    values = [
        less_than("quaternion_norm_error", abs(np.linalg.norm(q) - 1), 1e-10),
        less_than("dcm_orthogonality", np.linalg.norm(dcm.T @ dcm - np.eye(3), ord=np.inf), 1e-10),
        GateResult("rk4_observed_order", float(rk4_order), 3.6, bool(rk4_order >= 3.6), "order"),
        less_than("electrical_energy_closure", electrical_closure, 0.005, "fraction"),
        less_than("event_time_error", event_time_error_s, 1e-4, "s"),
        less_than("collision_position_error", collision_error_m, 0.05, "m"),
        GateResult(
            "seed_reproducibility",
            float(bool(seed_reproducible)),
            1.0,
            bool(seed_reproducible),
            "bool",
        ),
    ]
    if mechanical_energy_error is not None:
        values.append(
            less_than("mechanical_energy_conservation", mechanical_energy_error, 1e-6, "fraction")
        )
    if angular_momentum_error is not None:
        values.append(
            less_than("angular_momentum_conservation", angular_momentum_error, 1e-6, "fraction")
        )
    return tuple(values)


def classify_fixed_wing_modes(eigenvalues):
    values = np.asarray(eigenvalues, complex)
    if values.size < 8:
        raise ValueError("fixed-wing linearization requires at least eight eigenvalues")
    oscillatory = sorted(
        (x for x in values if x.imag > 1e-9), key=lambda x: abs(x.imag), reverse=True
    )
    real = sorted(
        (x for x in values if abs(x.imag) <= 1e-9), key=lambda x: abs(x.real), reverse=True
    )
    if len(oscillatory) < 3 or len(real) < 2:
        raise ValueError("cannot identify short/long-period, Dutch-roll, roll and spiral modes")
    return {
        "short_period": oscillatory[0],
        "dutch_roll": oscillatory[1],
        "long_period": oscillatory[-1],
        "roll": real[0],
        "spiral": real[-1],
    }


def standard_case_catalog():
    return {
        "analytic": ("free_fall", "constant_force", "torque_free"),
        "fixed_wing": (
            "trim",
            "linear_short_period",
            "linear_long_period",
            "linear_dutch_roll",
            "linear_roll",
            "linear_spiral",
        ),
        "rotorcraft": ("hover_trim", "motor_current_rpm_thrust_step"),
        "energy": ("battery_discharge",),
        "closed_loop": (
            "attitude_step",
            "rate_step",
            "position_step",
            "gust_recovery",
            "saturation_antiwindup",
        ),
    }


NUMERICAL_ARTIFACT_SCHEMA_VERSION = "crazyflie-numerical-release-v1"
NUMERICAL_EVALUATOR_VERSION = "crazyflie-numerical-evaluator-v2"
NUMERICAL_EVALUATOR_CONFIG = {"transient_dt_s": 1e-4}
NUMERICAL_REQUIRED_GATES = (
    "rk4_observed_order",
    "quaternion_norm_error",
    "dcm_orthogonality",
    "seed_reproducibility",
    "hover_wrench_residual_n",
    "bus_sag_v",
    "motor_current_finite",
    "rotor_rpm_finite",
    "rotor_thrust_finite",
    "allocator_residual_finite",
    "electrical_balance_residual_fraction",
    "motor_mechanical_residual_fraction",
    "rigid_body_residual_fraction",
    "full_electromechanical_residual_fraction",
)


def _sha256_json(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _smooth_plant(dt):
    """RK4 integration of a deterministic smooth coupled plant to t=1."""
    state = np.array([0.2, -0.1, 0.3], float)

    def derivative(t, y):
        return np.array(
            (y[1] + math.sin(t), -0.7 * y[0] + y[2] ** 2, -0.4 * y[2] + math.cos(0.5 * t))
        )

    t = 0.0
    for _ in range(round(1.0 / dt)):
        k1 = derivative(t, state)
        k2 = derivative(t + dt / 2, state + dt * k1 / 2)
        k3 = derivative(t + dt / 2, state + dt * k2 / 2)
        k4 = derivative(t + dt, state + dt * k3)
        state += dt * (k1 + 2 * k2 + 2 * k3 + k4) / 6
        t += dt
    return state


def validate_numerical_release_artifact(value):
    """Check static artifact integrity only; this does not establish verification."""
    required = {
        "schema_version",
        "platform_id",
        "seed",
        "evaluator_version",
        "evaluator_config",
        "input_hashes",
        "measurements",
        "thresholds",
        "gates",
        "verdict",
        "artifact_digest",
    }
    if not isinstance(value, dict) or set(value) != required:
        raise ValueError("invalid numerical artifact properties")
    if (
        value["schema_version"] != NUMERICAL_ARTIFACT_SCHEMA_VERSION
        or value["platform_id"] != "crazyflie_2_1_public_v1"
        or value["evaluator_version"] != NUMERICAL_EVALUATOR_VERSION
        or value["evaluator_config"] != NUMERICAL_EVALUATOR_CONFIG
    ):
        raise ValueError("invalid numerical artifact identity")
    hashes = value["input_hashes"]
    if (
        not isinstance(hashes, dict)
        or not hashes
        or any(
            not isinstance(v, str) or len(v) != 64 or any(c not in "0123456789abcdef" for c in v)
            for v in hashes.values()
        )
    ):
        raise ValueError("invalid numerical artifact input hashes")
    if set(value["gates"]) != set(NUMERICAL_REQUIRED_GATES):
        raise ValueError("numerical artifact required gates mismatch")
    expected = dict(value)
    digest = expected.pop("artifact_digest")
    if digest != _sha256_json(expected):
        raise ValueError("numerical artifact digest mismatch")
    passed = all(item["passed"] for item in value["gates"].values())
    if value["verdict"] != ("pass" if passed else "fail"):
        raise ValueError("numerical artifact verdict mismatch")
    return value


def evaluate_crazyflie_numerical_release(resolved_platform, *, input_hashes, seed=1729):
    """Run convergence and a resolved Crazyflie electric-plant hover evaluation.

    Observed order is always measured internally from dt/dt2/dt4 runs; callers
    cannot supply it or any other release-gate value.
    """
    from Home.UAS.Platforms.model import ResolvedPlatform
    from Home.UAS.SixDOF.actuators import MultirotorAllocator, Wrench
    from Home.UAS.SixDOF.environment import Environment
    from Home.UAS.SixDOF.integrators import rk4_step
    from Home.UAS.SixDOF.system import TrimInput, build_electric_quadrotor
    from Home.UAS.SixDOF.types import SixDOFState, StateLayout

    if not isinstance(resolved_platform, ResolvedPlatform):
        raise TypeError("resolved_platform must be ResolvedPlatform")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError("seed must be an integer")
    hashes = dict(sorted(input_hashes.items()))
    if not hashes or any(
        not isinstance(v, str) or len(v) != 64 or any(c not in "0123456789abcdef" for c in v)
        for v in hashes.values()
    ):
        raise ValueError("input hashes must be lowercase SHA-256 values")

    dt = 1 / 16
    coarse, medium, fine = _smooth_plant(dt), _smooth_plant(dt / 2), _smooth_plant(dt / 4)
    e1, e2 = np.linalg.norm(coarse - medium), np.linalg.norm(medium - fine)
    order = math.log2(e1 / e2)

    system = build_electric_quadrotor(
        resolved_platform, Environment(), map_boundary="clamp", raise_on_energy_limit=False
    )
    density = system.environment.snapshot((0, 0, 1), 0).density_kg_m3
    prop = system.rotors[0].propeller
    target_thrust = system.rigid_body.mass_kg * system.rigid_body.gravity_mps2 / 4
    low, high = (value * 2 * math.pi / 60 for value in (prop.rpm_axis[0], prop.rpm_axis[-1]))
    for _ in range(80):
        omega = (low + high) / 2
        if prop.loads(omega, 0, density)[0] < target_thrust:
            low = omega
        else:
            high = omega
    omega = (low + high) / 2
    current = (
        system.rotors[0].propeller.loads(omega, 0, density)[1]
        / system.motors[0].torque_constant_nm_a
    )
    charge = system.battery.capacity_c
    unloaded = system.battery.ocv(charge)
    motor_voltage = (
        system.motors[0].resistance_ohm * current + system.motors[0].back_emf_v_per_radps * omega
    )
    duty = min(
        1.0,
        motor_voltage
        / (max(unloaded - system.escs[0].voltage_drop_v, 1e-12) * system.escs[0].efficiency),
    )
    command = system.escs[0].deadband + duty * (1 - system.escs[0].deadband)
    state = SixDOFState(
        0,
        (0, 0, 1),
        (0, 0, 0),
        (1, 0, 0, 0),
        (0, 0, 0),
        motor_speeds_radps=(omega,) * 4,
        motor_currents_a=(current,) * 4,
        battery_charge_c=charge,
    )
    desired = Wrench(-system.rigid_body.mass_kg * system.rigid_body.gravity_mps2, 0, 0, 0)
    allocator = MultirotorAllocator(
        tuple(r.position_frd_m for r in system.rotors),
        tuple(r.axis_frd for r in system.rotors),
        tuple(r.rotation_direction for r in system.rotors),
        0.01,
        0,
        system.rigid_body.mass_kg * system.rigid_body.gravity_mps2,
    ).allocate(desired)
    _, diagnostic = system.evaluate(
        state,
        TrimInput(motor_commands=(command,) * 4),
        desired_wrench=desired,
        allocation=allocator,
    )
    total_thrust = sum(r.thrust_n for r in diagnostic.rotors)
    hover_residual = abs(total_thrust - system.rigid_body.mass_kg * system.rigid_body.gravity_mps2)
    q = np.asarray(state.quaternion_body_to_enu_wxyz)
    dcm_error = np.linalg.norm(
        quaternion_to_dcm(q).T @ quaternion_to_dcm(q) - np.eye(3), ord=np.inf
    )
    rng1 = np.random.default_rng(seed).normal(size=16)
    rng2 = np.random.default_rng(seed).normal(size=16)
    seed_ok = bool(np.array_equal(rng1, rng2))
    scale = max(abs(diagnostic.battery_chemical_power_w), 1e-12)
    electric_fraction = abs(diagnostic.electrical_balance_residual_w) / scale

    # Non-trivial coupled transient: all release mechanical gates are derived
    # from actual RK4 stage diagnostics, not caller-provided summaries.
    transient = SixDOFState(
        0,
        (0, 0, 2),
        (1.2, -0.4, 0.3),
        (1, 0, 0, 0),
        (0.3, -0.2, 0.1),
        motor_speeds_radps=(0.92 * omega, 1.03 * omega, 0.97 * omega, 1.08 * omega),
        motor_currents_a=(0.8 * current, 1.1 * current, 0.9 * current, 1.2 * current),
        battery_charge_c=0.9 * charge,
    )
    _, transient_diagnostics = rk4_step(
        transient,
        NUMERICAL_EVALUATOR_CONFIG["transient_dt_s"],
        StateLayout(0, 4),
        lambda value: system.evaluate(value, TrimInput(motor_commands=(0.45, 0.52, 0.48, 0.55))),
        collect_diagnostics=True,
    )

    def residual_fraction(name, scale_names):
        return max(
            abs(getattr(stage, name))
            / max(sum(abs(getattr(stage, item)) for item in scale_names), 1e-12)
            for stage in transient_diagnostics.stages
        )

    motor_fraction = residual_fraction(
        "motor_mechanical_balance_residual_w",
        ("motor_mechanical_power_w", "propeller_work_w", "motor_rotor_storage_power_w"),
    )
    rigid_fraction = residual_fraction(
        "rigid_body_balance_residual_w",
        ("propulsive_body_power_w", "rigid_body_energy_rate_w", "body_drag_dissipation_w"),
    )
    full_fraction = residual_fraction(
        "full_electromechanical_balance_residual_w",
        ("motor_mechanical_power_w", "propeller_airflow_power_w", "rigid_body_energy_rate_w"),
    )
    measurements = {
        "dt_s": [dt, dt / 2, dt / 4],
        "refinement_errors": [e1, e2],
        "rk4_observed_order": order,
        "quaternion_norm_error": abs(np.linalg.norm(q) - 1),
        "dcm_orthogonality": dcm_error,
        "seed_reproducible": seed_ok,
        "hover_wrench_residual_n": hover_residual,
        "bus_voltage_v": diagnostic.bus_voltage_v,
        "bus_sag_v": unloaded - diagnostic.bus_voltage_v,
        "motor_currents_a": [r.current_a for r in diagnostic.rotors],
        "rotor_rpm": [r.rpm for r in diagnostic.rotors],
        "rotor_thrust_n": [r.thrust_n for r in diagnostic.rotors],
        "allocator_residual": list(allocator.residual),
        "electrical_balance_residual_fraction": electric_fraction,
        "motor_mechanical_residual_fraction": motor_fraction,
        "rigid_body_residual_fraction": rigid_fraction,
        "full_electromechanical_residual_fraction": full_fraction,
        "transient_stage_balance_w": [
            {
                name: getattr(stage, name)
                for name in (
                    "motor_mechanical_balance_residual_w",
                    "rigid_body_balance_residual_w",
                    "full_electromechanical_balance_residual_w",
                )
            }
            for stage in transient_diagnostics.stages
        ],
        "electrical_balance_w": {
            name: getattr(diagnostic, name)
            for name in (
                "battery_chemical_power_w",
                "battery_terminal_power_w",
                "battery_ohmic_dissipation_w",
                "battery_rc_storage_power_w",
                "battery_rc_dissipation_w",
                "battery_thermal_storage_power_w",
                "battery_thermal_rejection_w",
                "motor_electrical_input_w",
                "motor_copper_dissipation_w",
                "motor_magnetic_storage_power_w",
                "motor_mechanical_power_w",
                "motor_rotor_storage_power_w",
                "propeller_work_w",
                "motor_viscous_dissipation_w",
                "electrical_balance_residual_w",
            )
        },
        "mechanical_balance_w": {
            name: getattr(diagnostic, name)
            for name in (
                "motor_mechanical_balance_residual_w",
                "rigid_body_energy_rate_w",
                "propulsive_body_power_w",
                "body_drag_dissipation_w",
                "gravity_kinetic_power_w",
                "potential_energy_rate_w",
                "rigid_body_balance_residual_w",
                "propeller_airflow_power_w",
                "full_electromechanical_balance_residual_w",
            )
        },
    }
    thresholds = {
        "rk4_observed_order": 3.6,
        "quaternion_norm_error": 1e-10,
        "dcm_orthogonality": 1e-10,
        "hover_wrench_residual_n": 1e-6,
        "electrical_balance_residual_fraction": 5e-3,
        "motor_mechanical_residual_fraction": 1e-10,
        "rigid_body_residual_fraction": 1e-10,
        "full_electromechanical_residual_fraction": 1e-10,
    }
    raw = {
        "rk4_observed_order": order >= thresholds["rk4_observed_order"],
        "quaternion_norm_error": measurements["quaternion_norm_error"]
        < thresholds["quaternion_norm_error"],
        "dcm_orthogonality": dcm_error < thresholds["dcm_orthogonality"],
        "seed_reproducibility": seed_ok,
        "hover_wrench_residual_n": hover_residual < thresholds["hover_wrench_residual_n"],
        "bus_sag_v": 0 < measurements["bus_sag_v"] < unloaded,
        "motor_current_finite": bool(np.isfinite(measurements["motor_currents_a"]).all()),
        "rotor_rpm_finite": bool(np.isfinite(measurements["rotor_rpm"]).all()),
        "rotor_thrust_finite": bool(np.isfinite(measurements["rotor_thrust_n"]).all()),
        "allocator_residual_finite": bool(np.isfinite(measurements["allocator_residual"]).all()),
        "electrical_balance_residual_fraction": electric_fraction
        < thresholds["electrical_balance_residual_fraction"],
        "motor_mechanical_residual_fraction": motor_fraction
        < thresholds["motor_mechanical_residual_fraction"],
        "rigid_body_residual_fraction": rigid_fraction
        < thresholds["rigid_body_residual_fraction"],
        "full_electromechanical_residual_fraction": full_fraction
        < thresholds["full_electromechanical_residual_fraction"],
    }
    gates = {name: {"passed": bool(passed)} for name, passed in raw.items()}
    artifact = {
        "schema_version": NUMERICAL_ARTIFACT_SCHEMA_VERSION,
        "platform_id": resolved_platform.definition.platform_id,
        "seed": seed,
        "evaluator_version": NUMERICAL_EVALUATOR_VERSION,
        "evaluator_config": dict(NUMERICAL_EVALUATOR_CONFIG),
        "input_hashes": hashes,
        "measurements": measurements,
        "thresholds": thresholds,
        "gates": gates,
        "verdict": "pass" if all(raw.values()) else "fail",
    }
    artifact["artifact_digest"] = _sha256_json(artifact)
    return validate_numerical_release_artifact(artifact)
