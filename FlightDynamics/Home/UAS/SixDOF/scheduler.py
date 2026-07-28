"""Integer-tick multi-rate scheduler with ZOH and transactional state."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

MAX_SIX_DOF_TICKS = 10_000_000


@dataclass(frozen=True, slots=True)
class RateConfig:
    base_hz: int = 200
    mission_hz: int = 2
    guidance_hz: int = 10
    position_hz: int = 20
    attitude_hz: int = 100
    sensors_hz: int = 100
    estimator_hz: int = 100
    output_hz: int = 10

    @classmethod
    def from_time_contract(cls, integration_step_seconds: float, *, output_hz: int = 10):
        reciprocal = 1.0 / integration_step_seconds
        base_hz = round(reciprocal)
        if abs(reciprocal - base_hz) > 1e-9:
            raise ValueError("integration_step_seconds must have a reciprocal integer base clock")
        return cls(base_hz=base_hz, output_hz=output_hz)

    def __post_init__(self) -> None:
        if self.base_hz <= 0:
            raise ValueError("base_hz must be positive")
        for name, frequency in self.frequencies.items():
            if frequency <= 0 or self.base_hz % frequency:
                raise ValueError(f"{name}_hz must be positive and divide base_hz")

    @property
    def frequencies(self) -> dict[str, int]:
        return {
            "mission": self.mission_hz,
            "guidance": self.guidance_hz,
            "position": self.position_hz,
            "attitude": self.attitude_hz,
            "sensors": self.sensors_hz,
            "estimator": self.estimator_hz,
            "output": self.output_hz,
        }


@dataclass(frozen=True, slots=True)
class SchedulerCheckpoint:
    tick: int
    held: tuple[tuple[str, Any], ...]


@dataclass(slots=True)
class MultiRateScheduler:
    rates: RateConfig = field(default_factory=RateConfig)
    tick: int = 0
    _held: dict[str, Any] = field(default_factory=dict)

    @property
    def time_s(self) -> float:
        return self.tick / self.rates.base_hz

    @property
    def dt_s(self) -> float:
        return 1.0 / self.rates.base_hz

    def period_ticks(self, channel: str) -> int:
        try:
            return self.rates.base_hz // self.rates.frequencies[channel]
        except KeyError as exc:
            raise ValueError(f"unknown scheduler channel: {channel}") from exc

    def due(self, channel: str, *, tick: int | None = None) -> bool:
        value = self.tick if tick is None else int(tick)
        return value % self.period_ticks(channel) == 0

    def sample(self, channel: str, update: Callable[[], Any]) -> Any:
        if self.due(channel) or channel not in self._held:
            self._held[channel] = update()
        return self._held[channel]

    def held(self, channel: str, default: Any = None) -> Any:
        return self._held.get(channel, default)

    def advance(self) -> None:
        self.tick += 1

    def checkpoint(self) -> SchedulerCheckpoint:
        return SchedulerCheckpoint(self.tick, tuple(self._held.items()))

    def rollback(self, checkpoint: SchedulerCheckpoint) -> None:
        self.tick = checkpoint.tick
        self._held = dict(checkpoint.held)

    def commit(self, checkpoint: SchedulerCheckpoint | None = None) -> None:
        del checkpoint

    def run_due(self, callbacks: Mapping[str, Callable[[], Any]]) -> dict[str, Any]:
        return {name: self.sample(name, callback) for name, callback in callbacks.items()}
