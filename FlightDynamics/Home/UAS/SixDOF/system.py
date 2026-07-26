"""Open-loop six-DOF derivative composition
controllers/sensors are intentionally out of scope."""

from dataclasses import dataclass, field

import numpy as np

from .aerodynamics import MultirotorBodyDrag
from .energy import ContinuousEnergyLimitError
from .frames import air_relative_body_velocity
from .rigid_body import BodyLoads, rigid_body_derivative
from .types import StateDerivative


@dataclass(frozen=True, slots=True)
class TrimInput:
    actuator_commands: tuple[float, ...] = ()
    motor_commands: tuple[float, ...] = ()
    gust_enu_mps: tuple[float, float, float] = (0, 0, 0)


@dataclass(frozen=True, slots=True)
class OpenLoopSystem:
    rigid_body: object
    environment: object
    aerodynamic_model: object | None = None

    def derivative(self, state, trim=TrimInput(), additional_loads=BodyLoads()):
        snapshot = self.environment.snapshot(state.position_enu_m, state.time_s)
        loads = additional_loads
        if self.aerodynamic_model is not None:
            air = air_relative_body_velocity(
                state.quaternion_body_to_enu_wxyz,
                state.velocity_ground_enu_mps,
                snapshot.wind_enu_mps,
            )
            controls = tuple(trim.actuator_commands) + (0, 0, 0)
            loads += self.aerodynamic_model.loads(
                air, state.body_rates_frd_radps, controls[:3], snapshot.density_kg_m3
            )
        pos, vel, qdot, omega = rigid_body_derivative(state, loads, self.rigid_body)
        return StateDerivative(
            pos,
            vel,
            qdot,
            omega,
            tuple(state.actuator_rates),
            tuple(0 for _ in state.actuator_rates),
            tuple(0 for _ in state.motor_speeds_radps),
            tuple(0 for _ in state.motor_currents_a),
        )


@dataclass(frozen=True, slots=True)
class BaselineControlledSystem:
    """Research baseline plant that maps actual commands into body loads."""

    rigid_body: object
    environment: object
    vehicle_type: str

    def derivative(self, state, trim=TrimInput()):
        if self.vehicle_type in {"quadrotor", "multirotor"}:
            motors = tuple(trim.motor_commands) or (0, 0, 0, 0)
            total = sum(max(0.0, min(1.0, value)) for value in motors)
            thrust = total * self.rigid_body.mass_kg * 9.80665
            roll = (motors[1] + motors[2] - motors[0] - motors[3]) * 0.15
            pitch = (motors[2] + motors[3] - motors[0] - motors[1]) * 0.15
            yaw = (motors[0] + motors[2] - motors[1] - motors[3]) * 0.05
            loads = BodyLoads((0, 0, -thrust), (roll, pitch, yaw))
            power = 40.0 * total
        else:
            controls = tuple(trim.actuator_commands) + (0, 0, 0, 0)
            elevator, aileron, rudder, throttle = controls[:4]
            thrust = max(0.0, min(1.0, throttle)) * self.rigid_body.mass_kg * 9.80665
            loads = BodyLoads(
                (thrust, 0, -self.rigid_body.mass_kg * 9.80665), (aileron, -elevator, rudder)
            )
            power = 60.0 * max(0.0, min(1.0, throttle))
        pos, vel, qdot, omega = rigid_body_derivative(state, loads, self.rigid_body)
        return StateDerivative(
            pos,
            vel,
            qdot,
            omega,
            tuple(state.actuator_rates),
            tuple(0 for _ in state.actuator_rates),
            tuple(0 for _ in state.motor_speeds_radps),
            tuple(0 for _ in state.motor_currents_a),
            -power / 14.0,
            0.0,
            0.0,
        )


@dataclass(frozen=True, slots=True)
class GroundEffectModel:
    """Optional experimental correction
    disabled unless explicitly configured."""

    rotor_radius_m: float
    minimum_h_over_r: float = 1.0
    maximum_h_over_r: float = 8.0
    strength: float = 0.125
    enabled: bool = False
    experimental: bool = True

    def multiplier(self, height_agl_m):
        if not self.enabled:
            return 1.0
        ratio = float(height_agl_m) / self.rotor_radius_m
        if ratio >= self.maximum_h_over_r:
            return 1.0
        if ratio < self.minimum_h_over_r:
            raise ValueError("ground-effect query outside experimental envelope")
        return 1.0 + self.strength * (1.0 - ratio / self.maximum_h_over_r) ** 2


@dataclass(frozen=True, slots=True)
class RotorDiagnostic:
    rpm: float
    current_a: float
    thrust_n: float
    torque_nm: float
    axial_inflow_mps: float
    map_query: object | None


@dataclass(frozen=True, slots=True)
class ElectricPlantDiagnostics:
    bus_voltage_v: float
    bus_current_a: float
    requested_bus_current_a: float
    requested_power_w: float
    actual_power_w: float
    energy_limited: bool
    rotors: tuple[RotorDiagnostic, ...]
    desired_wrench: object | None = None
    achieved_wrench: object | None = None
    residual_wrench: object | None = None
    energy_closure_w: float = 0.0
    battery_chemical_power_w: float = 0.0
    battery_terminal_power_w: float = 0.0
    battery_ohmic_dissipation_w: float = 0.0
    battery_rc_storage_power_w: float = 0.0
    battery_rc_dissipation_w: float = 0.0
    battery_thermal_storage_power_w: float = 0.0
    battery_thermal_rejection_w: float = 0.0
    motor_electrical_input_w: float = 0.0
    motor_copper_dissipation_w: float = 0.0
    motor_magnetic_storage_power_w: float = 0.0
    motor_mechanical_power_w: float = 0.0
    motor_rotor_storage_power_w: float = 0.0
    propeller_work_w: float = 0.0
    motor_viscous_dissipation_w: float = 0.0
    electrical_balance_residual_w: float = 0.0
    motor_mechanical_balance_residual_w: float = 0.0
    rigid_body_energy_rate_w: float = 0.0
    propulsive_body_power_w: float = 0.0
    body_drag_dissipation_w: float = 0.0
    gravity_kinetic_power_w: float = 0.0
    potential_energy_rate_w: float = 0.0
    rigid_body_balance_residual_w: float = 0.0
    propeller_airflow_power_w: float = 0.0
    full_electromechanical_balance_residual_w: float = 0.0

    # Compatibility aliases. These retain their old names, but now map to the
    # explicitly named, non-overlapping boundaries above.
    @property
    def rigid_mechanical_energy_rate_w(self):
        return self.rigid_body_energy_rate_w

    @property
    def external_mechanical_work_w(self):
        return self.propulsive_body_power_w

    @property
    def body_dissipative_work_w(self):
        return self.body_drag_dissipation_w

    @property
    def propeller_dissipative_work_w(self):
        return self.propeller_airflow_power_w

    @property
    def mechanical_balance_residual_w(self):
        return self.rigid_body_balance_residual_w


@dataclass(frozen=True, slots=True)
class ElectricQuadrotorSystem:
    rigid_body: object
    environment: object
    battery: object
    motors: tuple[object, ...]
    escs: tuple[object, ...]
    rotors: tuple[object, ...]
    body_drag: MultirotorBodyDrag
    ground_effect: GroundEffectModel = GroundEffectModel(0.02)
    gust_enu_mps: tuple[float, float, float] = (0, 0, 0)
    raise_on_energy_limit: bool = True
    last_diagnostics: ElectricPlantDiagnostics | None = field(default=None, compare=False)

    def __post_init__(self):
        count = len(self.rotors)
        if count == 0 or len(self.motors) != count or len(self.escs) != count:
            raise ValueError("motor/ESC/rotor counts must match")

    def evaluate(self, state, trim=TrimInput(), *, desired_wrench=None, allocation=None):
        if len(state.motor_speeds_radps) != len(self.rotors) or len(state.motor_currents_a) != len(
            self.rotors
        ):
            raise ValueError("state motor count does not match electric plant")
        commands = tuple(trim.motor_commands)
        if len(commands) != len(self.rotors):
            raise ValueError("electric quadrotor requires one command per rotor")
        snapshot = self.environment.snapshot(state.position_enu_m, state.time_s, trim.gust_enu_mps)
        cg_air = np.asarray(
            air_relative_body_velocity(
                state.quaternion_body_to_enu_wxyz,
                state.velocity_ground_enu_mps,
                snapshot.wind_enu_mps,
            )
        )
        omega = np.asarray(state.body_rates_frd_radps, float)
        requested_bus_current = sum(max(0.0, i) for i in state.motor_currents_a)
        requested_delivery = self.battery.delivery_for_current(
            requested_bus_current, state.battery_charge_c, state.battery_rc_voltage_v
        )
        bus_voltage = requested_delivery.terminal_voltage_v
        loads = self.body_drag.loads(cg_air, snapshot.density_kg_m3)
        speed_dots = []
        current_dots = []
        rotor_diagnostics = []
        actual_bus_current = 0.0
        motor_input_power = 0.0
        motor_copper = 0.0
        motor_magnetic = 0.0
        motor_mechanical = 0.0
        motor_rotor_storage = 0.0
        propeller_work = 0.0
        motor_viscous = 0.0
        rotor_loads = BodyLoads()
        height_agl = state.position_enu_m[2] - snapshot.terrain_elevation_m
        ge = self.ground_effect.multiplier(height_agl)
        for command, speed, current, motor, esc, rotor in zip(
            commands,
            state.motor_speeds_radps,
            state.motor_currents_a,
            self.motors,
            self.escs,
            self.rotors,
            strict=True,
        ):
            local_air = cg_air + np.cross(omega, np.asarray(rotor.position_frd_m, float))
            axis = np.asarray(rotor.axis_frd, float)
            axis /= np.linalg.norm(axis)
            axial = -float(np.dot(local_air, axis))
            rotor_load, query, thrust, torque = rotor.loads(
                speed, axial, snapshot.density_kg_m3, ge
            )
            esc_output = esc.output(command, bus_voltage, current)
            di, dw = motor.derivatives(esc_output.motor_voltage_v, current, speed, torque)
            current_dots.append(di)
            speed_dots.append(dw)
            loads += rotor_load
            rotor_loads += rotor_load
            actual_bus_current += esc_output.actual_current_a
            motor_input_power += esc_output.motor_voltage_v * current
            motor_copper += motor.resistance_ohm * current**2
            motor_magnetic += motor.inductance_h * current * di
            motor_mechanical += motor.torque_constant_nm_a * current * speed
            motor_rotor_storage += motor.inertia_kg_m2 * speed * dw
            propeller_work += torque * speed
            motor_viscous += motor.viscous_nm_per_radps * speed**2
            rotor_diagnostics.append(
                RotorDiagnostic(speed * 60 / (2 * np.pi), current, thrust, torque, axial, query)
            )
        delivery = self.battery.delivery_for_current(
            actual_bus_current, state.battery_charge_c, state.battery_rc_voltage_v
        )
        voltage, dq, drc, dtemp = self.battery.derivatives(
            state.battery_charge_c,
            state.battery_rc_voltage_v,
            state.battery_temperature_k,
            delivery.actual_current_a,
            snapshot.temperature_k,
        )
        pos, vel, qdot, body_rates = rigid_body_derivative(state, loads, self.rigid_body)
        limited = requested_delivery.limited or delivery.limited
        current = delivery.actual_current_a
        resistance = self.battery.resistance(state.battery_charge_c)
        chemical = self.battery.ocv(state.battery_charge_c) * current
        ohmic = current**2 * resistance
        rc_storage = self.battery.rc_capacitance_f * state.battery_rc_voltage_v * drc
        rc_dissipation = state.battery_rc_voltage_v**2 / self.battery.rc_resistance_ohm
        thermal_storage = self.battery.thermal_capacity_j_k * dtemp
        thermal_rejection = (
            state.battery_temperature_k - snapshot.temperature_k
        ) / self.battery.thermal_resistance_k_w
        electrical_residual = (
            chemical - delivery.actual_power_w - ohmic - rc_storage - rc_dissipation
        )
        velocity_enu = np.asarray(state.velocity_ground_enu_mps, float)
        body_velocity = np.asarray(
            air_relative_body_velocity(
                state.quaternion_body_to_enu_wxyz, state.velocity_ground_enu_mps, (0, 0, 0)
            ),
            float,
        )
        angular = np.asarray(state.body_rates_frd_radps, float)
        translational_rate = self.rigid_body.mass_kg * float(np.dot(velocity_enu, vel))
        rotational_rate = float(
            angular @ np.asarray(self.rigid_body.inertia_body_kg_m2) @ np.asarray(body_rates)
        )
        potential_rate = (
            self.rigid_body.mass_kg
            * self.rigid_body.gravity_mps2
            * state.velocity_ground_enu_mps[2]
        )
        gravity_kinetic_power = -potential_rate
        rigid_rate = translational_rate + rotational_rate + potential_rate
        propulsive_body_power = float(
            np.dot(rotor_loads.force_frd_n, body_velocity)
            + np.dot(rotor_loads.moment_frd_nm, angular)
        )
        drag_loads = self.body_drag.loads(cg_air, snapshot.density_kg_m3)
        body_dissipation = max(
            0.0,
            -float(
                np.dot(drag_loads.force_frd_n, body_velocity)
                + np.dot(drag_loads.moment_frd_nm, angular)
            ),
        )
        # Gravity already converts kinetic and potential energy internally:
        # gravity_kinetic_power + potential_rate == 0. It is therefore not
        # counted again as an external input to the total rigid-body balance.
        rigid_residual = propulsive_body_power - rigid_rate - body_dissipation
        motor_residual = (
            motor_mechanical - motor_rotor_storage - propeller_work - motor_viscous
        )
        airflow_power = propeller_work - propulsive_body_power
        full_residual = (
            motor_mechanical
            - motor_rotor_storage
            - motor_viscous
            - airflow_power
            - rigid_rate
            - body_dissipation
        )
        diagnostics = ElectricPlantDiagnostics(
            voltage,
            current,
            requested_bus_current,
            requested_delivery.requested_power_w,
            delivery.actual_power_w,
            limited,
            tuple(rotor_diagnostics),
            desired_wrench,
            getattr(allocation, "achieved_wrench", None),
            getattr(allocation, "residual", None),
            electrical_residual,
            chemical,
            delivery.actual_power_w,
            ohmic,
            rc_storage,
            rc_dissipation,
            thermal_storage,
            thermal_rejection,
            motor_input_power,
            motor_copper,
            motor_magnetic,
            motor_mechanical,
            motor_rotor_storage,
            propeller_work,
            motor_viscous,
            motor_input_power - motor_copper - motor_magnetic - motor_mechanical,
            motor_residual,
            rigid_rate,
            propulsive_body_power,
            body_dissipation,
            gravity_kinetic_power,
            potential_rate,
            rigid_residual,
            airflow_power,
            full_residual,
        )
        derivative = StateDerivative(
            pos,
            vel,
            qdot,
            body_rates,
            tuple(state.actuator_rates),
            tuple(0 for _ in state.actuator_rates),
            tuple(speed_dots),
            tuple(current_dots),
            dq,
            drc,
            dtemp,
        )
        object.__setattr__(self, "last_diagnostics", diagnostics)
        if limited and self.raise_on_energy_limit:
            raise ContinuousEnergyLimitError(requested_delivery)
        return derivative, diagnostics

    def derivative(self, state, trim=TrimInput()):
        return self.evaluate(state, trim)[0]


_ELECTRIC_REQUIRED = (
    "rigid_body.mass_kg",
    "rigid_body.inertia_body_kg_m2",
    "geometry.rotor_positions_frd_m",
    "geometry.rotor_axes_frd",
    "geometry.rotor_rotation_directions",
    "propulsion.motor_count",
    "propulsion.motor.resistance_ohm",
    "propulsion.motor.inductance_h",
    "propulsion.motor.torque_constant_nm_a",
    "propulsion.motor.back_emf_v_per_radps",
    "propulsion.motor.inertia_kg_m2",
    "propulsion.esc.max_current_a",
    "propulsion.esc.efficiency",
    "propulsion.esc.deadband",
    "propulsion.esc.voltage_drop_v",
    "propulsion.propeller.diameter_m",
    "propulsion.propeller.rpm",
    "propulsion.propeller.advance_ratio",
    "propulsion.propeller.ct",
    "propulsion.propeller.cq",
    "battery.capacity_c",
    "battery.ocv_soc",
    "battery.ocv_v",
    "battery.resistance_ohm",
    "battery.rc_resistance_ohm",
    "battery.rc_capacitance_f",
    "battery.current_envelope_a",
    "battery.voltage_envelope_v",
    "battery.temperature_envelope_k",
    "battery.thermal_capacity_j_k",
    "battery.thermal_resistance_k_w",
    "aerodynamics.body_area_frd_m2",
    "aerodynamics.body_drag_coefficients",
)


def build_electric_quadrotor(
    resolved_platform,
    environment,
    *,
    ground_effect=None,
    map_boundary="error",
    raise_on_energy_limit=True,
):
    """Build only a fully effective Crazyflie plant
    never substitutes synthetic values."""
    from Home.UAS.Platforms.errors import PlatformCapabilityError
    from Home.UAS.Platforms.model import ResolvedPlatform

    from .energy import BatteryLimits, TheveninBattery
    from .propulsion import ESC, DCMotor, MapBoundaryMode, PropellerMap2D, RotorAssembly
    from .rigid_body import RigidBodyParameters

    if (
        not isinstance(resolved_platform, ResolvedPlatform)
        or resolved_platform.definition.platform_id != "crazyflie_2_1_public_v1"
    ):
        platform_id = getattr(
            getattr(resolved_platform, "definition", None), "platform_id", "unknown"
        )
        raise PlatformCapabilityError(
            platform_id, "electric_quadrotor", ("compatible ResolvedPlatform",)
        )
    parameters = resolved_platform.parameters
    records = {} if parameters is None else parameters.records
    missing = tuple(
        key
        for key in _ELECTRIC_REQUIRED
        if key not in records
        or not records[key]["effective"]["enabled"]
        or records[key]["value"] is None
    )
    if missing:
        raise PlatformCapabilityError(
            resolved_platform.definition.platform_id, "electric_quadrotor", missing
        )
    value = parameters.value
    count = int(value("propulsion.motor_count"))
    rigid = RigidBodyParameters(value("rigid_body.mass_kg"), value("rigid_body.inertia_body_kg_m2"))
    motor = DCMotor(
        value("propulsion.motor.resistance_ohm"),
        value("propulsion.motor.inductance_h"),
        value("propulsion.motor.torque_constant_nm_a"),
        value("propulsion.motor.back_emf_v_per_radps"),
        value("propulsion.motor.inertia_kg_m2"),
    )
    esc = ESC(
        value("propulsion.esc.max_current_a"),
        value("propulsion.esc.efficiency"),
        value("propulsion.esc.deadband"),
        value("propulsion.esc.voltage_drop_v"),
    )
    propeller = PropellerMap2D(
        value("propulsion.propeller.diameter_m"),
        tuple(value("propulsion.propeller.rpm")),
        tuple(value("propulsion.propeller.advance_ratio")),
        tuple(tuple(row) for row in value("propulsion.propeller.ct")),
        tuple(tuple(row) for row in value("propulsion.propeller.cq")),
        MapBoundaryMode(map_boundary),
    )
    rotors = tuple(
        RotorAssembly(tuple(axis), tuple(position), int(direction), propeller)
        for position, axis, direction in zip(
            value("geometry.rotor_positions_frd_m"),
            value("geometry.rotor_axes_frd"),
            value("geometry.rotor_rotation_directions"),
            strict=True,
        )
    )
    if len(rotors) != count:
        raise PlatformCapabilityError(
            resolved_platform.definition.platform_id,
            "electric_quadrotor",
            ("consistent rotor geometry",),
        )
    soc, ocv = value("battery.ocv_soc"), value("battery.ocv_v")
    if tuple(soc) != (0, 1):
        raise PlatformCapabilityError(
            resolved_platform.definition.platform_id,
            "electric_quadrotor",
            ("two-point battery.ocv_soc",),
        )
    currents = value("battery.current_envelope_a")
    volts = value("battery.voltage_envelope_v")
    temperatures = value("battery.temperature_envelope_k")
    battery = TheveninBattery(
        value("battery.capacity_c"),
        ocv[0],
        ocv[-1],
        value("battery.resistance_ohm"),
        value("battery.resistance_ohm"),
        value("battery.rc_resistance_ohm"),
        value("battery.rc_capacitance_f"),
        value("battery.thermal_capacity_j_k"),
        value("battery.thermal_resistance_k_w"),
        BatteryLimits(
            volts[0], volts[1], currents[1], -currents[0], temperatures[0], temperatures[1]
        ),
    )
    drag = MultirotorBodyDrag(
        tuple(value("aerodynamics.body_area_frd_m2")),
        tuple(value("aerodynamics.body_drag_coefficients")),
    )
    return ElectricQuadrotorSystem(
        rigid,
        environment,
        battery,
        (motor,) * count,
        (esc,) * count,
        rotors,
        drag,
        ground_effect or GroundEffectModel(propeller.diameter_m / 2),
        raise_on_energy_limit=raise_on_energy_limit,
    )
