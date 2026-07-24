"""Deterministic Coulomb-counting battery with an OCV/internal-resistance model."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from .core import BatteryState, VehicleState, finite


@dataclass(frozen=True, slots=True)
class CoulombOcvBattery:
    capacity_c: float
    empty_voltage_v: float
    full_voltage_v: float
    internal_resistance_ohm: float
    cutoff_voltage_v: float

    def __post_init__(self) -> None:
        for n in (
            "capacity_c",
            "empty_voltage_v",
            "full_voltage_v",
            "internal_resistance_ohm",
            "cutoff_voltage_v",
        ):
            finite(n, getattr(self, n))
        if (
            self.capacity_c <= 0
            or self.empty_voltage_v <= 0
            or self.full_voltage_v <= self.empty_voltage_v
        ):
            raise ValueError("invalid battery capacity or voltage range")
        if self.internal_resistance_ohm < 0 or not 0 < self.cutoff_voltage_v <= self.full_voltage_v:
            raise ValueError("invalid resistance or cutoff voltage")

    def state_of_charge(self, battery: BatteryState) -> float:
        return min(1.0, max(0.0, battery.charge_c / self.capacity_c))

    def open_circuit_voltage_v(self, battery: BatteryState) -> float:
        return self.empty_voltage_v + (
            self.full_voltage_v - self.empty_voltage_v
        ) * self.state_of_charge(battery)

    def current_a(self, battery: BatteryState, power_w: float) -> float:
        finite("power_w", power_w)
        if power_w < 0:
            raise ValueError("power_w must be non-negative")
        ocv = self.open_circuit_voltage_v(battery)
        r = self.internal_resistance_ohm
        if power_w == 0:
            return 0.0
        if r == 0:
            return power_w / ocv
        disc = ocv * ocv - 4 * r * power_w
        if disc < 0:
            raise ValueError("requested power exceeds battery maximum")
        return (ocv - math.sqrt(disc)) / (2 * r)

    def loaded_voltage_v(self, battery: BatteryState, power_w: float) -> float:
        return (
            self.open_circuit_voltage_v(battery)
            - self.current_a(battery, power_w) * self.internal_resistance_ohm
        )

    def draw(self, state: VehicleState, power_w: float, dt_s: float) -> VehicleState:
        finite("dt_s", dt_s)
        if dt_s <= 0:
            raise ValueError("dt_s must be positive")
        current = self.current_a(state.battery, power_w)
        if self.loaded_voltage_v(state.battery, power_w) < self.cutoff_voltage_v:
            raise ValueError("battery cutoff voltage reached")
        charge = max(0.0, state.battery.charge_c - current * dt_s)
        return replace(state, battery=replace(state.battery, charge_c=charge))
