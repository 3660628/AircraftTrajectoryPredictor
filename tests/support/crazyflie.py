"""Synthetic Crazyflie test calibration; never writes or promotes product data."""

from __future__ import annotations

from Home.Data.manifest import canonical_digest, canonical_json
from Home.UAS.Platforms.parameters import load_parameter_package

VALUES = {
    "aerodynamics.body_area_frd_m2": [0.002, 0.002, 0.004],
    "aerodynamics.body_drag_coefficients": [1.0, 1.0, 1.1],
    "battery.capacity_c": 864.0,
    "battery.thermal_capacity_j_k": 25.0,
    "battery.thermal_resistance_k_w": 15.0,
    "battery.voltage_envelope_v": [2.8, 4.25],
    "battery.current_envelope_a": [-1.0, 20.0],
    "battery.ocv_soc": [0.0, 1.0],
    "battery.ocv_v": [3.2, 4.2],
    "battery.rc_capacitance_f": 200.0,
    "battery.rc_resistance_ohm": 0.04,
    "battery.resistance_ohm": 0.08,
    "battery.temperature_envelope_k": [273.15, 333.15],
    "controller.attitude_rate_hz": 500,
    "controller.base_rate_hz": 1000,
    "controller.position_rate_hz": 100,
    "propulsion.esc.deadband": 0.02,
    "propulsion.esc.efficiency": 0.95,
    "propulsion.esc.max_current_a": 20.0,
    "propulsion.esc.voltage_drop_v": 0.05,
    "propulsion.motor.back_emf_v_per_radps": 0.00045,
    "propulsion.motor.inductance_h": 0.00008,
    "propulsion.motor.inertia_kg_m2": 1.0e-8,
    "propulsion.motor.resistance_ohm": 0.35,
    "propulsion.motor.torque_constant_nm_a": 0.00045,
    "propulsion.propeller.advance_ratio": [-0.5, 0.5],
    "propulsion.propeller.diameter_m": 0.045,
    "propulsion.propeller.rpm": [1000.0, 30000.0],
    "propulsion.propeller.ct": [[0.10, 0.08], [0.11, 0.09]],
    "propulsion.propeller.cq": [[0.010, 0.008], [0.011, 0.009]],
    "rigid_body.center_of_mass_frd_m": [0.0, 0.0, 0.0],
    "sensors.imu.noise_density": 0.001,
    "sensors.imu.rate_hz": 1000,
}


def synthetic_crazyflie_overlay():
    """Return a complete, digest-bound calibration overlay for tests only."""
    import json

    base = load_parameter_package("crazyflie_2_1_public_v1")
    operations = []
    for record_id in base.calibration_required:
        record = json.loads(canonical_json(base.records[record_id]))
        record["value"] = VALUES[record_id]
        record["effective"] = {"enabled": True, "reason": "synthetic test calibration"}
        source_digest = canonical_digest(
            {
                "algorithm": "synthetic-crazyflie-test-v1",
                "record_id": record_id,
                "value": VALUES[record_id],
            }
        )
        record["source"] = {
            "classification": "engineering-assumption",
            "digest": source_digest,
            "path": "tests/support/crazyflie.py",
            "locator": "algorithm:synthetic-crazyflie-test-v1",
            "parent_digest": base.digest,
            "reason": "Synthetic physically consistent algorithm test value; no product or reality claim",
        }
        operations.append(
            {
                "action": "replace",
                "record_id": record_id,
                "base_digest": base.digest,
                "old_value_digest": canonical_digest(base.records[record_id]),
                "value": record,
            }
        )
    return {
        "schema_version": "calibration-overlay-v1",
        "overlay_id": "synthetic-crazyflie-test-v1",
        "platform_id": base.platform_id,
        "base_digest": base.digest,
        "allowed_paths": [
            "aerodynamics.",
            "battery.",
            "controller.",
            "propulsion.",
            "rigid_body.",
            "sensors.",
        ],
        "operations": operations,
        "provenance": {
            "classification": "engineering-assumption",
            "digest": canonical_digest(operations),
            "path": "tests/support/crazyflie.py",
            "locator": "algorithm:synthetic-crazyflie-test-v1",
            "parent_digest": base.digest,
            "reason": "Tests only; does not alter the public package or elevate evidence claims",
        },
    }
