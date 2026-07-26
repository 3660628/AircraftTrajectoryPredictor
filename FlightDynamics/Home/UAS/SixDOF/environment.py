"""Side-effect-free environment snapshots and shared atmosphere adapter."""

from dataclasses import dataclass
from typing import Protocol

from Home.Environment.AtmosphereModel import AtmosphereModel


@dataclass(frozen=True, slots=True)
class EnvironmentSnapshot:
    wind_enu_mps: tuple[float, float, float]
    density_kg_m3: float
    pressure_pa: float
    temperature_k: float
    terrain_elevation_m: float
    gust_state: tuple[float, float, float] = (0, 0, 0)


class Wind(Protocol):
    def value(self, position_enu_m, time_s, gust_state): ...


@dataclass(frozen=True, slots=True)
class ConstantWind:
    wind_enu_mps: tuple[float, float, float] = (0, 0, 0)

    def value(self, position_enu_m, time_s, gust_state):
        return tuple(a + b for a, b in zip(self.wind_enu_mps, gust_state, strict=True))


@dataclass(frozen=True, slots=True)
class FrozenGust:
    state: tuple[float, float, float] = (0, 0, 0)

    def advance(self, dt_s):
        return self.state


@dataclass(frozen=True, slots=True)
class FlatTerrain:
    elevation_m: float = 0

    def elevation(self, east_m, north_m):
        return self.elevation_m


@dataclass(frozen=True, slots=True)
class Environment:
    atmosphere: AtmosphereModel = AtmosphereModel()
    wind: Wind = ConstantWind()
    terrain: object = FlatTerrain()

    def snapshot(self, position_enu_m, time_s, gust_state=(0, 0, 0)):
        a = self.atmosphere.state_at(position_enu_m[2])
        return EnvironmentSnapshot(
            self.wind.value(position_enu_m, time_s, gust_state),
            a.density_kg_m3,
            a.pressure_pa,
            a.temperature_k,
            self.terrain.elevation(position_enu_m[0], position_enu_m[1]),
            tuple(gust_state),
        )
