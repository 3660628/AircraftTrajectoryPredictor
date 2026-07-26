"""Servo dynamics and geometry-derived multirotor control allocation."""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True, slots=True)
class Servo:
    min_position: float
    max_position: float
    max_rate: float
    time_constant_s: float
    second_order_frequency_radps: float | None = None
    damping_ratio: float = 0.7

    def derivatives(self, position, rate, command):
        target = max(self.min_position, min(self.max_position, command))
        if self.second_order_frequency_radps is None:
            return max(
                -self.max_rate, min(self.max_rate, (target - position) / self.time_constant_s)
            ), 0.0
        return max(
            -self.max_rate, min(self.max_rate, rate)
        ), self.second_order_frequency_radps**2 * (
            target - position
        ) - 2 * self.damping_ratio * self.second_order_frequency_radps * rate


@dataclass(frozen=True, slots=True)
class Wrench:
    force_down_n: float
    roll_nm: float
    pitch_nm: float
    yaw_nm: float

    def as_tuple(self):
        return (self.force_down_n, self.roll_nm, self.pitch_nm, self.yaw_nm)

    def __iter__(self):
        return iter(self.as_tuple())

    def __len__(self):
        return 4

    def __getitem__(self, index):
        return self.as_tuple()[index]

    def __array__(self, dtype=None):
        return np.asarray(self.as_tuple(), dtype=dtype)


@dataclass(frozen=True, slots=True)
class AllocationResult:
    thrusts_n: tuple[float, ...]
    desired_wrench: Wrench
    achieved_wrench: Wrench
    residual: Wrench
    saturation: tuple[bool, ...]


@dataclass(frozen=True, slots=True)
class MultirotorAllocator:
    positions_frd_m: tuple[tuple[float, float, float], ...]
    axes_frd: tuple[tuple[float, float, float], ...]
    rotation_directions: tuple[int, ...]
    torque_per_thrust_m: float
    min_thrust_n: float
    max_thrust_n: float
    weights: tuple[float, float, float, float] = (1, 1, 1, 1)
    max_rotor_speed_radps: float | None = None

    @property
    def matrix(self):
        cols = []
        for p, a, d in zip(self.positions_frd_m, self.axes_frd, self.rotation_directions, strict=True):
            axis = np.asarray(a, float)
            axis /= np.linalg.norm(axis)
            moment = np.cross(p, axis) - d*self.torque_per_thrust_m*axis
            cols.append([axis[2], *moment])
        return np.asarray(cols).T

    def commands_for_thrusts(self, thrusts_n):
        """Invert the calibrated quadratic static thrust relation to speed/duty."""
        if self.max_rotor_speed_radps is None:
            return tuple(float(np.sqrt(np.clip(t, 0, self.max_thrust_n) / max(self.max_thrust_n, 1e-12))) for t in thrusts_n)
        speeds = tuple(self.max_rotor_speed_radps*np.sqrt(np.clip(t, 0, self.max_thrust_n)/max(self.max_thrust_n, 1e-12)) for t in thrusts_n)
        return tuple(speed/self.max_rotor_speed_radps for speed in speeds)

    def allocate(self, wrench):
        desired = wrench if isinstance(wrench, Wrench) else Wrench(*map(float, wrench))
        target = np.asarray(desired.as_tuple())
        matrix = self.matrix
        weights = np.diag(np.asarray(self.weights, float))
        thrust = np.zeros(matrix.shape[1])
        free = np.ones(matrix.shape[1], dtype=bool)
        # Deterministic active-set bounded weighted least squares.
        for _ in range(matrix.shape[1] + 1):
            rhs = target - matrix[:, ~free] @ thrust[~free]
            if np.any(free):
                thrust[free] = np.linalg.lstsq(weights @ matrix[:, free], weights @ rhs, rcond=None)[0]
            violation = np.where(free & ((thrust < self.min_thrust_n) | (thrust > self.max_thrust_n)))[0]
            if not len(violation):
                break
            index = int(violation[0])
            thrust[index] = np.clip(thrust[index], self.min_thrust_n, self.max_thrust_n)
            free[index] = False
        thrust = np.clip(thrust, self.min_thrust_n, self.max_thrust_n)
        achieved_values = matrix @ thrust
        achieved = Wrench(*map(float, achieved_values))
        residual = Wrench(*map(float, target-achieved_values))
        saturated = tuple(bool(np.isclose(x, self.min_thrust_n) or np.isclose(x, self.max_thrust_n)) for x in thrust)
        return AllocationResult(tuple(thrust), desired, achieved, residual, saturated)
