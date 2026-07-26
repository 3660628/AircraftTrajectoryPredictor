"""Baseline cascaded fixed-wing and quadrotor flight controllers."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .actuators import MultirotorAllocator, Wrench
from .frames import quaternion_to_euler


def _clip(value, lower, upper):
    return max(lower, min(upper, float(value)))


def _wrap(angle):
    return (float(angle) + math.pi) % (2 * math.pi) - math.pi


@dataclass(slots=True)
class PID:
    kp: float
    ki: float = 0.0
    kd: float = 0.0
    lower: float = -math.inf
    upper: float = math.inf
    integral: float = 0.0
    previous_error: float | None = None

    def update(self, error, dt_s, *, measurement_rate=0.0, actual=None):
        unsaturated = self.kp * error + self.ki * self.integral - self.kd * measurement_rate
        command = _clip(unsaturated, self.lower, self.upper)
        achieved = command if actual is None else float(actual)
        if self.ki and dt_s > 0:
            self.integral += (error + (achieved - unsaturated) / max(abs(self.kp), 1e-9)) * dt_s
        self.previous_error = float(error)
        return command

    def checkpoint(self):
        return self.integral, self.previous_error

    def rollback(self, checkpoint):
        self.integral, self.previous_error = checkpoint


@dataclass(frozen=True, slots=True)
class AttitudeThrustTarget:
    roll_rad: float
    pitch_rad: float
    yaw_rad: float
    thrust_n: float


@dataclass(frozen=True, slots=True)
class BodyRateTarget:
    p_radps: float
    q_radps: float
    r_radps: float
    thrust_n: float


@dataclass(frozen=True, slots=True)
class ControlCommand:
    actuator_commands: tuple[float, ...] = ()
    motor_commands: tuple[float, ...] = ()
    achieved: object = ()
    allocation: object | None = None


@dataclass(slots=True)
class CascadedController:
    vehicle_type: str
    mass_kg: float
    allocator: MultirotorAllocator | None = None
    position_gain: float = 0.5
    velocity_gain: float = 1.2
    attitude_gain: tuple[float, float, float] = (4.0, 4.0, 2.0)
    rate_pid: tuple[PID, PID, PID] = field(
        default_factory=lambda: (
            PID(0.25, 0.05, 0.02, -1, 1),
            PID(0.3, 0.05, 0.03, -1, 1),
            PID(0.2, 0.02, 0.01, -1, 1),
        )
    )
    _attitude_target: AttitudeThrustTarget = AttitudeThrustTarget(0, 0, 0, 0)
    _rate_target: BodyRateTarget = BodyRateTarget(0, 0, 0, 0)

    def checkpoint(self):
        return (
            self._attitude_target,
            self._rate_target,
            tuple(pid.checkpoint() for pid in self.rate_pid),
        )

    def rollback(self, checkpoint):
        self._attitude_target, self._rate_target, pid_states = checkpoint
        for pid, state in zip(self.rate_pid, pid_states, strict=True):
            pid.rollback(state)

    def position_velocity(self, estimate, guidance):
        position = np.asarray(estimate.position_enu_m, float)
        velocity = np.asarray(estimate.velocity_enu_mps, float)
        desired_velocity = np.asarray(guidance.velocity_enu_mps, float) + self.position_gain * (
            np.asarray(guidance.position_enu_m) - position
        )
        acceleration = self.velocity_gain * (desired_velocity - velocity)
        yaw = guidance.heading_rad
        if self.vehicle_type in {"quadrotor", "multirotor"}:
            roll = _clip(
                (acceleration[0] * math.sin(yaw) - acceleration[1] * math.cos(yaw)) / 9.80665,
                -0.6,
                0.6,
            )
            pitch = _clip(
                (acceleration[0] * math.cos(yaw) + acceleration[1] * math.sin(yaw)) / 9.80665,
                -0.6,
                0.6,
            )
            thrust = _clip(self.mass_kg * (9.80665 + acceleration[2]), 0, self.mass_kg * 20)
        else:
            _, _, current_yaw = quaternion_to_euler(estimate.quaternion_body_to_enu_wxyz)
            roll = _clip(1.5 * _wrap(yaw - current_yaw), -0.7, 0.7)
            pitch = _clip(
                0.08 * (guidance.position_enu_m[2] - position[2]) - 0.08 * velocity[2], -0.35, 0.35
            )
            speed = float(np.linalg.norm(velocity))
            thrust = _clip(
                0.8 * self.mass_kg * (guidance.airspeed_mps - speed)
                + 0.15 * self.mass_kg * 9.80665,
                0,
                self.mass_kg * 9.80665,
            )
        self._attitude_target = AttitudeThrustTarget(roll, pitch, yaw, thrust)
        return self._attitude_target

    def attitude(self, estimate, target=None):
        target = target or self._attitude_target
        roll, pitch, yaw = quaternion_to_euler(estimate.quaternion_body_to_enu_wxyz)
        gains = self.attitude_gain
        self._rate_target = BodyRateTarget(
            gains[0] * _wrap(target.roll_rad - roll),
            gains[1] * _wrap(target.pitch_rad - pitch),
            gains[2] * _wrap(target.yaw_rad - yaw),
            target.thrust_n,
        )
        return self._rate_target

    def rate(self, estimate, dt_s, target=None, actual_commands=()):
        target = target or self._rate_target
        desired = (target.p_radps, target.q_radps, target.r_radps)
        moments = tuple(
            pid.update(
                d - r,
                dt_s,
                measurement_rate=r,
                actual=(
                    getattr(actual_commands, ("roll_nm", "pitch_nm", "yaw_nm")[i])
                    if hasattr(actual_commands, "roll_nm")
                    else (actual_commands[i] if i < len(actual_commands) else None)
                ),
            )
            for i, (pid, d, r) in enumerate(
                zip(self.rate_pid, desired, estimate.body_rates_frd_radps, strict=True)
            )
        )
        if self.vehicle_type in {"quadrotor", "multirotor"}:
            if self.allocator is None:
                motor = (_clip(target.thrust_n / (4 * self.mass_kg * 9.80665), 0, 1),) * 4
                return ControlCommand(motor_commands=motor, achieved=(*moments, target.thrust_n))
            desired_wrench = Wrench(-target.thrust_n, *moments)
            allocation = self.allocator.allocate(desired_wrench)
            return ControlCommand(
                motor_commands=self.allocator.commands_for_thrusts(allocation.thrusts_n),
                achieved=allocation.achieved_wrench,
                allocation=allocation,
            )
        elevator = _clip(-moments[1], -1, 1)
        aileron = _clip(moments[0], -1, 1)
        rudder = _clip(moments[2], -1, 1)
        throttle = _clip(target.thrust_n / max(self.mass_kg * 9.80665, 1e-9), 0, 1)
        return ControlCommand(
            (elevator, aileron, rudder, throttle), achieved=(elevator, aileron, rudder, throttle)
        )

    def update(self, estimate, guidance, dt_s, actual_commands=()):
        return self.rate(
            estimate,
            dt_s,
            self.attitude(estimate, self.position_velocity(estimate, guidance)),
            actual_commands,
        )
