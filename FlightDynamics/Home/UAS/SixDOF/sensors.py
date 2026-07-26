"""Deterministic delayed UAS sensor suite with indexed random streams."""

from __future__ import annotations

import hashlib
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from .frames import air_relative_body_velocity, rotate_enu_to_body


@dataclass(frozen=True, slots=True)
class SensorConfig:
    frequency_hz: int
    delay_samples: int = 0
    bias: tuple[float, ...] = ()
    white_noise_std: tuple[float, ...] = ()
    random_walk_std: tuple[float, ...] = ()
    minimum: tuple[float, ...] = ()
    maximum: tuple[float, ...] = ()
    dropout_probability: float = 0.0

    def __post_init__(self):
        if (
            self.frequency_hz <= 0
            or self.delay_samples < 0
            or not 0 <= self.dropout_probability <= 1
        ):
            raise ValueError("invalid sensor configuration")


@dataclass(frozen=True, slots=True)
class SensorSample:
    sensor_id: str
    sample_index: int
    time_s: float
    value: tuple[float, ...] | None
    dropped: bool = False


def indexed_rng(run_seed: int, sensor_id: str, sample_index: int) -> np.random.Generator:
    payload = f"{int(run_seed)}:{sensor_id}:{int(sample_index)}".encode()
    seed = int.from_bytes(hashlib.sha256(payload).digest()[:16], "big")
    return np.random.default_rng(seed)


@dataclass(slots=True)
class Sensor:
    sensor_id: str
    config: SensorConfig
    run_seed: int = 0
    _queue: deque = field(default_factory=deque)

    def checkpoint(self):
        return tuple(self._queue)

    def rollback(self, checkpoint):
        self._queue = deque(checkpoint)

    def measure(self, truth, environment, sample_index: int, dt_s: float) -> SensorSample:
        rng = indexed_rng(self.run_seed, self.sensor_id, sample_index)
        if rng.random() < self.config.dropout_probability:
            generated = SensorSample(self.sensor_id, sample_index, truth.time_s, None, True)
        else:
            raw = np.asarray(self.truth_value(truth, environment), float)
            size = raw.size
            bias = np.asarray(self.config.bias or (0.0,) * size)
            white = np.asarray(self.config.white_noise_std or (0.0,) * size) * rng.normal(size=size)
            walk_std = np.asarray(self.config.random_walk_std or (0.0,) * size)
            # Indexed cumulative construction makes each sample independent of call order.
            walk = np.zeros(size)
            for index in range(sample_index + 1):
                walk += (
                    indexed_rng(self.run_seed, self.sensor_id + ":rw", index).normal(size=size)
                    * walk_std
                    * np.sqrt(dt_s)
                )
            value = raw + bias + white + walk
            if self.config.minimum:
                value = np.maximum(value, self.config.minimum)
            if self.config.maximum:
                value = np.minimum(value, self.config.maximum)
            generated = SensorSample(
                self.sensor_id, sample_index, truth.time_s, tuple(value), False
            )
        self._queue.append(generated)
        if len(self._queue) <= self.config.delay_samples:
            return SensorSample(self.sensor_id, sample_index, truth.time_s, None, True)
        return self._queue.popleft()

    def truth_value(self, truth, environment):
        raise NotImplementedError


class IMUSensor(Sensor):
    def truth_value(self, truth, environment):
        del environment
        return (*truth.body_rates_frd_radps, 0.0, 0.0, -9.80665)


class MagnetometerSensor(Sensor):
    def truth_value(self, truth, environment):
        del environment
        return rotate_enu_to_body(truth.quaternion_body_to_enu_wxyz, (0.22, 0.0, -0.43))


class BarometerSensor(Sensor):
    def truth_value(self, truth, environment):
        return (environment.pressure_pa, truth.position_enu_m[2])


class GNSSSensor(Sensor):
    def truth_value(self, truth, environment):
        del environment
        return (*truth.position_enu_m, *truth.velocity_ground_enu_mps)


class AirspeedSensor(Sensor):
    def truth_value(self, truth, environment):
        air = air_relative_body_velocity(
            truth.quaternion_body_to_enu_wxyz,
            truth.velocity_ground_enu_mps,
            environment.wind_enu_mps,
        )
        return (float(np.linalg.norm(air)),)


@dataclass(slots=True)
class SensorSuite:
    sensors: tuple[Sensor, ...]

    def checkpoint(self):
        return tuple(sensor.checkpoint() for sensor in self.sensors)

    def rollback(self, checkpoint):
        for sensor, state in zip(self.sensors, checkpoint, strict=True):
            sensor.rollback(state)

    def sample(self, truth, environment, sample_indices, base_hz):
        output = {}
        for sensor in self.sensors:
            index = sample_indices.get(sensor.sensor_id, 0)
            output[sensor.sensor_id] = sensor.measure(
                truth, environment, index, 1 / sensor.config.frequency_hz
            )
        return output
