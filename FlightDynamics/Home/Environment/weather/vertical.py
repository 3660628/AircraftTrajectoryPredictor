"""Transforms trajectory altitude to weather-grid pressure."""

from __future__ import annotations

import math
from typing import Protocol, runtime_checkable


@runtime_checkable
class VerticalTransform(Protocol):
    def pressurePascalsAtAltitude(self, altitudeMeters: float) -> float: ...


class IsaPressureTransform:
    """1976 ISA pressure approximation through the lower stratosphere."""

    seaLevelPressurePascals = 101325.0
    seaLevelTemperatureKelvins = 288.15
    lapseRateKelvinsPerMeter = 0.0065
    gravityMetersPerSecondSquared = 9.80665
    gasConstantJoulesPerKilogramKelvin = 287.05287
    tropopauseMeters = 11000.0

    def pressurePascalsAtAltitude(self, altitudeMeters: float) -> float:
        altitude = float(altitudeMeters)
        if not math.isfinite(altitude):
            raise ValueError("altitude must be finite")
        base = 1.0 - self.lapseRateKelvinsPerMeter * altitude / self.seaLevelTemperatureKelvins
        if altitude <= self.tropopauseMeters:
            if base <= 0.0:
                raise ValueError("altitude is outside the ISA transform domain")
            exponent = self.gravityMetersPerSecondSquared / (
                self.gasConstantJoulesPerKilogramKelvin * self.lapseRateKelvinsPerMeter
            )
            return self.seaLevelPressurePascals * base**exponent
        tropopausePressure = self.pressurePascalsAtAltitude(self.tropopauseMeters)
        tropopauseTemperature = (
            self.seaLevelTemperatureKelvins - self.lapseRateKelvinsPerMeter * self.tropopauseMeters
        )
        return tropopausePressure * math.exp(
            -self.gravityMetersPerSecondSquared
            * (altitude - self.tropopauseMeters)
            / (self.gasConstantJoulesPerKilogramKelvin * tropopauseTemperature)
        )
