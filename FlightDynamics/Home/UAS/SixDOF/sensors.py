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
    _random_walk: np.ndarray | None = None
    _next_sample_index: int = 0
    _held: SensorSample | None = None
    _random_walk_steps: int = 0

    def checkpoint(self):
        return (
            tuple(self._queue),
            None if self._random_walk is None else tuple(self._random_walk),
            self._next_sample_index,
            self._held,
            self._random_walk_steps,
        )

    def rollback(self, checkpoint):
        queue, random_walk, self._next_sample_index, self._held, self._random_walk_steps = checkpoint
        self._queue = deque(queue)
        self._random_walk = None if random_walk is None else np.asarray(random_walk, float)

    @property
    def sample_index(self) -> int:
        return self._next_sample_index

    @property
    def held(self) -> SensorSample | None:
        return self._held

    def sample(self, truth, environment) -> SensorSample:
        sample_index = self._next_sample_index
        rng = indexed_rng(self.run_seed, self.sensor_id, sample_index)
        raw = np.asarray(self.truth_value(truth, environment), float)
        size = raw.size
        if self._random_walk is None:
            self._random_walk = np.zeros(size)
        walk_std = np.asarray(self.config.random_walk_std or (0.0,) * size)
        self._random_walk = self._random_walk + (
            indexed_rng(self.run_seed, self.sensor_id + ":rw", sample_index).normal(size=size)
            * walk_std
            * np.sqrt(1.0 / self.config.frequency_hz)
        )
        self._random_walk_steps += 1
        if rng.random() < self.config.dropout_probability:
            generated = SensorSample(self.sensor_id, sample_index, truth.time_s, None, True)
        else:
            bias = np.asarray(self.config.bias or (0.0,) * size)
            white = np.asarray(self.config.white_noise_std or (0.0,) * size) * rng.normal(size=size)
            value = raw + bias + white + self._random_walk
            if self.config.minimum:
                value = np.maximum(value, self.config.minimum)
            if self.config.maximum:
                value = np.minimum(value, self.config.maximum)
            generated = SensorSample(
                self.sensor_id, sample_index, truth.time_s, tuple(value), False
            )
        self._next_sample_index += 1
        self._queue.append(generated)
        if len(self._queue) <= self.config.delay_samples:
            self._held = SensorSample(self.sensor_id, sample_index, truth.time_s, None, True)
        else:
            self._held = self._queue.popleft()
        return self._held

    def measure(self, truth, environment, sample_index: int, dt_s: float) -> SensorSample:
        if sample_index < self._next_sample_index:
            raise ValueError("sample_index cannot precede the next nominal sensor sample")
        if not np.isclose(dt_s, 1.0 / self.config.frequency_hz):
            raise ValueError("dt_s must equal the sensor sample period")
        result = None
        while self._next_sample_index <= sample_index:
            result = self.sample(truth, environment)
        return result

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

    def validate_base_hz(self, base_hz: int) -> None:
        if base_hz <= 0:
            raise ValueError("base_hz must be positive")
        for sensor in self.sensors:
            if base_hz % sensor.config.frequency_hz:
                raise ValueError(
                    f"{sensor.sensor_id} frequency_hz must divide base_hz"
                )

    def sample(self, truth, environment, tick: int, base_hz: int):
        self.validate_base_hz(base_hz)
        output = {}
        for sensor in self.sensors:
            period_ticks = base_hz // sensor.config.frequency_hz
            if tick % period_ticks == 0 or sensor.held is None:
                output[sensor.sensor_id] = sensor.sample(truth, environment)
            else:
                output[sensor.sensor_id] = sensor.held
        return output
