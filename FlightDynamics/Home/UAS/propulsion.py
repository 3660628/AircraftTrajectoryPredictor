"""Simple, explicit propulsion reference models."""

from dataclasses import dataclass

from .core import finite


@dataclass(frozen=True, slots=True)
class ElectricPropulsion:
    efficiency: float = 0.75
    hotel_power_w: float = 5.0

    def __post_init__(self) -> None:
        finite("efficiency", self.efficiency)
        finite("hotel_power_w", self.hotel_power_w)
        if not 0 < self.efficiency <= 1 or self.hotel_power_w < 0:
            raise ValueError("invalid propulsion parameters")

    def power_w(self, thrust_n: float, airspeed_mps: float) -> float:
        if thrust_n < 0 or airspeed_mps < 0:
            raise ValueError("thrust and airspeed must be non-negative")
        return self.hotel_power_w + thrust_n * airspeed_mps / self.efficiency
