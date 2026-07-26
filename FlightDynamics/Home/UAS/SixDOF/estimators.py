"""Truth and sensor-loop state estimators."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .frames import euler_to_quaternion, quaternion_to_euler


@dataclass(frozen=True, slots=True)
class StateEstimate:
    time_s: float
    position_enu_m: tuple[float, float, float]
    velocity_enu_mps: tuple[float, float, float]
    quaternion_body_to_enu_wxyz: tuple[float, float, float, float]
    body_rates_frd_radps: tuple[float, float, float]
    airspeed_mps: float = 0.0


class TruthEstimator:
    def update(self, samples, dt_s, *, truth=None):
        del samples, dt_s
        if truth is None:
            raise ValueError("TruthEstimator requires explicit truth-in-loop input")
        return StateEstimate(
            truth.time_s,
            truth.position_enu_m,
            truth.velocity_ground_enu_mps,
            truth.quaternion_body_to_enu_wxyz,
            truth.body_rates_frd_radps,
            float(np.linalg.norm(truth.velocity_ground_enu_mps)),
        )

    def checkpoint(self):
        return None

    def rollback(self, checkpoint):
        del checkpoint


@dataclass(slots=True)
class ComplementaryEstimator:
    estimate: StateEstimate
    attitude_accel_weight: float = 0.02
    gnss_weight: float = 0.25

    def checkpoint(self):
        return self.estimate

    def rollback(self, checkpoint):
        self.estimate = checkpoint

    def update(self, samples, dt_s, *, truth=None):
        if truth is not None:
            raise ValueError("sensor-loop estimator forbids truth bypass")
        estimate = self.estimate
        imu = samples.get("imu")
        roll, pitch, yaw = quaternion_to_euler(estimate.quaternion_body_to_enu_wxyz)
        rates = estimate.body_rates_frd_radps
        if imu is not None and imu.value is not None:
            p, q, r, ax, ay, az = imu.value
            rates = (p, q, r)
            roll += p * dt_s
            pitch += q * dt_s
            yaw += r * dt_s
            accel_roll = np.arctan2(-ay, -az)
            accel_pitch = np.arctan2(ax, np.hypot(ay, az))
            w = self.attitude_accel_weight
            roll = (1 - w) * roll + w * accel_roll
            pitch = (1 - w) * pitch + w * accel_pitch
        position = (
            np.asarray(estimate.position_enu_m) + np.asarray(estimate.velocity_enu_mps) * dt_s
        )
        velocity = np.asarray(estimate.velocity_enu_mps)
        gnss = samples.get("gnss")
        if gnss is not None and gnss.value is not None:
            observed_position = np.asarray(gnss.value[:3])
            observed_velocity = np.asarray(gnss.value[3:])
            position = (1 - self.gnss_weight) * position + self.gnss_weight * observed_position
            velocity = (1 - self.gnss_weight) * velocity + self.gnss_weight * observed_velocity
        airspeed = estimate.airspeed_mps
        air = samples.get("airspeed")
        if air is not None and air.value is not None:
            airspeed = air.value[0]
        self.estimate = StateEstimate(
            estimate.time_s + dt_s,
            tuple(position),
            tuple(velocity),
            tuple(euler_to_quaternion(roll, pitch, yaw)),
            tuple(rates),
            airspeed,
        )
        return self.estimate
