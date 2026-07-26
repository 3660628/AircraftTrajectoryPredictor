"""Side-effect-free Thevenin battery solution with explicit delivery limits."""

from __future__ import annotations

import math
from dataclasses import dataclass


class ContinuousEnergyLimitError(RuntimeError):
    def __init__(self, result):
        self.result = result
        super().__init__(f"continuous energy limit: requested={result.requested_power_w} W, actual={result.actual_power_w} W")


@dataclass(frozen=True, slots=True)
class BatteryLimits:
    min_voltage_v: float
    max_voltage_v: float
    max_discharge_current_a: float
    max_charge_current_a: float
    min_temperature_k: float = 250
    max_temperature_k: float = 350


@dataclass(frozen=True, slots=True)
class BatteryDelivery:
    requested_power_w: float
    actual_power_w: float
    requested_current_a: float
    actual_current_a: float
    terminal_voltage_v: float
    limited: bool
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class TheveninBattery:
    capacity_c: float
    ocv_empty_v: float
    ocv_full_v: float
    resistance_empty_ohm: float
    resistance_full_ohm: float
    rc_resistance_ohm: float
    rc_capacitance_f: float
    thermal_capacity_j_k: float
    thermal_resistance_k_w: float
    limits: BatteryLimits

    def soc(self, charge_c):
        return max(0, min(1, charge_c / self.capacity_c))

    def ocv(self, charge_c):
        return self.ocv_empty_v + (self.ocv_full_v-self.ocv_empty_v)*self.soc(charge_c)

    def resistance(self, charge_c):
        return self.resistance_empty_ohm + (self.resistance_full_ohm-self.resistance_empty_ohm)*self.soc(charge_c)

    def delivery_for_current(self, requested_current_a, charge_c, rc_voltage_v):
        requested = float(requested_current_a)
        voc = self.ocv(charge_c)-rc_voltage_v
        resistance = self.resistance(charge_c)
        lo, hi = -self.limits.max_charge_current_a, self.limits.max_discharge_current_a
        current = max(lo, min(hi, requested))
        reason = None
        voltage = voc-current*resistance
        if voltage < self.limits.min_voltage_v and resistance > 0:
            current = min(current, max(0.0, (voc-self.limits.min_voltage_v)/resistance))
            reason = "minimum_voltage"
        elif voltage > self.limits.max_voltage_v and resistance > 0:
            current = max(current, (voc-self.limits.max_voltage_v)/resistance)
            reason = "maximum_voltage"
        voltage = voc-current*resistance
        limited = not math.isclose(current, requested, rel_tol=0, abs_tol=1e-12)
        if limited and reason is None:
            reason = "current_envelope"
        return BatteryDelivery(requested*max(voc-requested*resistance, 0.0), current*voltage, requested, current, voltage, limited, reason)

    def current_for_power_result(self, power_w, charge_c, rc_voltage_v):
        requested_power = float(power_w)
        voc = self.ocv(charge_c)-rc_voltage_v
        resistance = self.resistance(charge_c)
        disc = voc*voc-4*resistance*requested_power
        if disc >= 0:
            requested_current = (voc-math.sqrt(disc))/(2*resistance) if resistance > 0 else requested_power/voc
        else:
            requested_current = voc/(2*resistance) if resistance > 0 else math.inf
        result = self.delivery_for_current(requested_current, charge_c, rc_voltage_v)
        return BatteryDelivery(requested_power, result.actual_power_w, requested_current, result.actual_current_a, result.terminal_voltage_v, result.limited or disc < 0, result.reason or ("maximum_power" if disc < 0 else None))

    def current_for_power(self, power_w, charge_c, rc_voltage_v):
        result = self.current_for_power_result(power_w, charge_c, rc_voltage_v)
        if result.limited:
            raise ContinuousEnergyLimitError(result)
        return result.actual_current_a

    def derivatives(self, charge_c, rc_voltage_v, temperature_k, current_a, ambient_temperature_k):
        delivery = self.delivery_for_current(current_a, charge_c, rc_voltage_v)
        if delivery.limited:
            raise ContinuousEnergyLimitError(delivery)
        if not self.limits.min_temperature_k <= temperature_k <= self.limits.max_temperature_k:
            raise ContinuousEnergyLimitError(delivery)
        rc_dot = (current_a-rc_voltage_v/self.rc_resistance_ohm)/self.rc_capacitance_f
        heat = current_a**2*self.resistance(charge_c)+rc_voltage_v**2/self.rc_resistance_ohm
        return delivery.terminal_voltage_v, -current_a, rc_dot, (heat-(temperature_k-ambient_temperature_k)/self.thermal_resistance_k_w)/self.thermal_capacity_j_k
