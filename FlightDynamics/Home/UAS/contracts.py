"""Platform-neutral component contracts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from .core import ControlCommand, EnvironmentSample, Vector3, VehicleState


@dataclass(frozen=True, slots=True)
class VehicleStep:
    state: VehicleState
    power_w: float


@runtime_checkable
class VehicleModel(Protocol):
    def step(
        self,
        state: VehicleState,
        command: ControlCommand,
        environment: EnvironmentSample,
        dt_s: float,
    ) -> VehicleStep: ...


@runtime_checkable
class Mission(Protocol):
    def complete(self, state: VehicleState) -> bool: ...


@runtime_checkable
class Guidance(Protocol):
    def command(self, state: VehicleState, environment: EnvironmentSample) -> ControlCommand: ...


@runtime_checkable
class Energy(Protocol):
    def draw(self, state: VehicleState, power_w: float, dt_s: float) -> VehicleState: ...


@runtime_checkable
class Propulsion(Protocol):
    def power_w(self, thrust_n: float, airspeed_mps: float) -> float: ...


@runtime_checkable
class Environment(Protocol):
    def sample(self, position_enu_m: Vector3, time_s: float) -> EnvironmentSample: ...
