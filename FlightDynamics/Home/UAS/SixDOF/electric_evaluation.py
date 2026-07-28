"""Pure evaluation seams for the electric multirotor plant."""

from dataclasses import dataclass

import numpy as np

from .frames import air_relative_body_velocity
from .rigid_body import BodyLoads


@dataclass(frozen=True, slots=True)
class RotorElectricalResult:
    loads: BodyLoads
    rotor_loads: BodyLoads
    speed_dots: tuple[float, ...]
    current_dots: tuple[float, ...]
    actual_bus_current_a: float
    motor_input_power_w: float
    motor_copper_dissipation_w: float
    motor_magnetic_storage_power_w: float
    motor_mechanical_power_w: float
    motor_rotor_storage_power_w: float
    propeller_work_w: float
    motor_viscous_dissipation_w: float
    rotor_diagnostics: tuple[tuple[float, float, float, float, float, object | None], ...]


@dataclass(frozen=True, slots=True)
class BatteryAccounting:
    delivery: object
    voltage_v: float
    charge_dot_cps: float
    rc_voltage_dot_vps: float
    temperature_dot_kps: float
    limited: bool
    chemical_power_w: float
    ohmic_dissipation_w: float
    rc_storage_power_w: float
    rc_dissipation_w: float
    thermal_storage_power_w: float
    thermal_rejection_w: float
    electrical_balance_residual_w: float


@dataclass(frozen=True, slots=True)
class EnergyDiagnostics:
    motor_mechanical_balance_residual_w: float
    rigid_body_energy_rate_w: float
    propulsive_body_power_w: float
    body_drag_dissipation_w: float
    gravity_kinetic_power_w: float
    potential_energy_rate_w: float
    rigid_body_balance_residual_w: float
    propeller_airflow_power_w: float
    full_electromechanical_balance_residual_w: float


def requested_battery_delivery(battery, state):
    requested_current = sum(max(0.0, current) for current in state.motor_currents_a)
    delivery = battery.delivery_for_current(
        requested_current, state.battery_charge_c, state.battery_rc_voltage_v
    )
    return requested_current, delivery


def evaluate_rotor_electrical(
    *,
    commands,
    state,
    motors,
    escs,
    rotors,
    bus_voltage_v,
    cg_air,
    density_kg_m3,
    ground_effect_multiplier,
    body_drag,
):
    loads = body_drag.loads(cg_air, density_kg_m3)
    rotor_loads = BodyLoads()
    speed_dots = []
    current_dots = []
    diagnostics = []
    actual_bus_current = 0.0
    motor_input_power = 0.0
    motor_copper = 0.0
    motor_magnetic = 0.0
    motor_mechanical = 0.0
    motor_rotor_storage = 0.0
    propeller_work = 0.0
    motor_viscous = 0.0
    omega = np.asarray(state.body_rates_frd_radps, float)

    for command, speed, current, motor, esc, rotor in zip(
        commands,
        state.motor_speeds_radps,
        state.motor_currents_a,
        motors,
        escs,
        rotors,
        strict=True,
    ):
        local_air = cg_air + np.cross(omega, np.asarray(rotor.position_frd_m, float))
        axis = np.asarray(rotor.axis_frd, float)
        axis /= np.linalg.norm(axis)
        axial = -float(np.dot(local_air, axis))
        rotor_load, query, thrust, torque = rotor.loads(
            speed, axial, density_kg_m3, ground_effect_multiplier
        )
        esc_output = esc.output(command, bus_voltage_v, current)
        current_dot, speed_dot = motor.derivatives(
            esc_output.motor_voltage_v, current, speed, torque
        )
        current_dots.append(current_dot)
        speed_dots.append(speed_dot)
        loads += rotor_load
        rotor_loads += rotor_load
        actual_bus_current += esc_output.actual_current_a
        motor_input_power += esc_output.motor_voltage_v * current
        motor_copper += motor.resistance_ohm * current**2
        motor_magnetic += motor.inductance_h * current * current_dot
        motor_mechanical += motor.torque_constant_nm_a * current * speed
        motor_rotor_storage += motor.inertia_kg_m2 * speed * speed_dot
        propeller_work += torque * speed
        motor_viscous += motor.viscous_nm_per_radps * speed**2
        diagnostics.append((speed * 60 / (2 * np.pi), current, thrust, torque, axial, query))

    return RotorElectricalResult(
        loads,
        rotor_loads,
        tuple(speed_dots),
        tuple(current_dots),
        actual_bus_current,
        motor_input_power,
        motor_copper,
        motor_magnetic,
        motor_mechanical,
        motor_rotor_storage,
        propeller_work,
        motor_viscous,
        tuple(diagnostics),
    )


def account_battery(battery, state, snapshot, requested_delivery, actual_bus_current_a):
    delivery = battery.delivery_for_current(
        actual_bus_current_a, state.battery_charge_c, state.battery_rc_voltage_v
    )
    voltage, charge_dot, rc_voltage_dot, temperature_dot = battery.derivatives(
        state.battery_charge_c,
        state.battery_rc_voltage_v,
        state.battery_temperature_k,
        delivery.actual_current_a,
        snapshot.temperature_k,
    )
    current = delivery.actual_current_a
    chemical = battery.ocv(state.battery_charge_c) * current
    ohmic = current**2 * battery.resistance(state.battery_charge_c)
    rc_storage = battery.rc_capacitance_f * state.battery_rc_voltage_v * rc_voltage_dot
    rc_dissipation = state.battery_rc_voltage_v**2 / battery.rc_resistance_ohm
    thermal_storage = battery.thermal_capacity_j_k * temperature_dot
    thermal_rejection = (
        state.battery_temperature_k - snapshot.temperature_k
    ) / battery.thermal_resistance_k_w
    electrical_residual = (
        chemical - delivery.actual_power_w - ohmic - rc_storage - rc_dissipation
    )
    return BatteryAccounting(
        delivery,
        voltage,
        charge_dot,
        rc_voltage_dot,
        temperature_dot,
        requested_delivery.limited or delivery.limited,
        chemical,
        ohmic,
        rc_storage,
        rc_dissipation,
        thermal_storage,
        thermal_rejection,
        electrical_residual,
    )


def compute_energy_diagnostics(
    *,
    rigid_body,
    body_drag,
    state,
    cg_air,
    density_kg_m3,
    velocity_dot_enu,
    body_rates_dot_frd,
    rotor_result,
):
    velocity_enu = np.asarray(state.velocity_ground_enu_mps, float)
    body_velocity = np.asarray(
        air_relative_body_velocity(
            state.quaternion_body_to_enu_wxyz, state.velocity_ground_enu_mps, (0, 0, 0)
        ),
        float,
    )
    angular = np.asarray(state.body_rates_frd_radps, float)
    translational_rate = rigid_body.mass_kg * float(np.dot(velocity_enu, velocity_dot_enu))
    rotational_rate = float(
        angular @ np.asarray(rigid_body.inertia_body_kg_m2) @ np.asarray(body_rates_dot_frd)
    )
    potential_rate = (
        rigid_body.mass_kg * rigid_body.gravity_mps2 * state.velocity_ground_enu_mps[2]
    )
    rigid_rate = translational_rate + rotational_rate + potential_rate
    propulsive_body_power = float(
        np.dot(rotor_result.rotor_loads.force_frd_n, body_velocity)
        + np.dot(rotor_result.rotor_loads.moment_frd_nm, angular)
    )
    drag_loads = body_drag.loads(cg_air, density_kg_m3)
    body_dissipation = max(
        0.0,
        -float(
            np.dot(drag_loads.force_frd_n, body_velocity)
            + np.dot(drag_loads.moment_frd_nm, angular)
        ),
    )
    rigid_residual = propulsive_body_power - rigid_rate - body_dissipation
    motor_residual = (
        rotor_result.motor_mechanical_power_w
        - rotor_result.motor_rotor_storage_power_w
        - rotor_result.propeller_work_w
        - rotor_result.motor_viscous_dissipation_w
    )
    airflow_power = rotor_result.propeller_work_w - propulsive_body_power
    full_residual = (
        rotor_result.motor_mechanical_power_w
        - rotor_result.motor_rotor_storage_power_w
        - rotor_result.motor_viscous_dissipation_w
        - airflow_power
        - rigid_rate
        - body_dissipation
    )
    return EnergyDiagnostics(
        motor_residual,
        rigid_rate,
        propulsive_body_power,
        body_dissipation,
        -potential_rate,
        potential_rate,
        rigid_residual,
        airflow_power,
        full_residual,
    )
