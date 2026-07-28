"""Immutable, SI-normalized BADA OPF parameters for the corrected kernel."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from Home.BadaAircraftPerformance.BadaAircraftPerformanceFile import (
    AircraftPerformance,
    OpfSnapshot,
)
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import AerodynamicConfiguration

KNOT_TO_MPS = 0.514444444
FOOT_TO_METER = 0.3048


class UnsupportedKernelAircraftError(ValueError):
    """Raised when an OPF cannot be represented by the jet-only kernel."""


@dataclass(frozen=True, slots=True)
class MassParameters:
    minimum_kg: float
    reference_kg: float
    maximum_kg: float


@dataclass(frozen=True, slots=True)
class Envelope:
    vmo_mps: float
    mmo: float
    maximum_pressure_altitude_m: float


@dataclass(frozen=True, slots=True)
class DragPolar:
    cd0: float
    cd2: float
    gear_delta_cd0: float | None = None


@dataclass(frozen=True, slots=True)
class JetThrustParameters:
    climb_ctc1_newtons: float
    climb_ctc2_pressure_altitude_m: float
    climb_ctc3_per_pressure_altitude_m2: float
    climb_ctc4_kelvin: float
    climb_ctc5_per_kelvin: float
    descent_low_ratio: float
    descent_high_ratio: float
    descent_transition_pressure_altitude_m: float
    descent_approach_ratio: float
    descent_landing_ratio: float


@dataclass(frozen=True, slots=True)
class FuelParameters:
    nominal_base_kg_per_second_per_newton: float
    nominal_speed_scale_mps: float
    descent_base_kgps: float
    descent_pressure_altitude_scale_m: float
    cruise_multiplier: float
    unused_opf_coefficient: float


@dataclass(frozen=True, slots=True)
class GroundMovement:
    takeoff_length_m: float
    landing_length_m: float


@dataclass(frozen=True, slots=True)
class BadaKernelParameters:
    aircraft_id: str
    engine_type: str
    wing_area_m2: float
    mass: MassParameters
    envelope: Envelope
    drag_polars: Mapping[AerodynamicConfiguration, DragPolar]
    jet_thrust: JetThrustParameters
    fuel: FuelParameters
    ground_movement: GroundMovement
    source_logical_id: str
    file_sha256: str
    stall_cas_mps: Mapping[AerodynamicConfiguration, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "drag_polars", MappingProxyType(dict(self.drag_polars)))
        object.__setattr__(self, "stall_cas_mps", MappingProxyType(dict(self.stall_cas_mps)))

    def polar_for(self, configuration: AerodynamicConfiguration) -> DragPolar:
        try:
            return self.drag_polars[configuration]
        except KeyError as exc:
            raise ValueError(f"unsupported aerodynamic configuration: {configuration!r}") from exc

    @classmethod
    def from_opf_path(
        cls, opf_path: str | Path, *, aircraft_id: str | None = None
    ) -> BadaKernelParameters:
        path = Path(opf_path)
        source_bytes = path.read_bytes()
        snapshot = OpfSnapshot.from_bytes(source_bytes, path.name)
        performance = AircraftPerformance.from_snapshot(snapshot)
        return cls._from_aircraft_performance_snapshot(
            performance,
            snapshot=snapshot,
            source_logical_id=path.name,
            aircraft_id=aircraft_id,
        )

    @classmethod
    def from_aircraft_performance(
        cls,
        performance: AircraftPerformance,
        *,
        source_bytes: bytes | None = None,
        aircraft_id: str | None = None,
    ) -> BadaKernelParameters:
        if not isinstance(performance, AircraftPerformance):
            raise TypeError("performance must be an AircraftPerformance")
        source_logical_id = Path(performance.filePath).name
        if source_bytes is None:
            snapshot = performance.snapshot
            snapshot_performance = performance
        else:
            snapshot = OpfSnapshot.from_bytes(source_bytes, source_logical_id)
            snapshot_performance = AircraftPerformance.from_snapshot(snapshot)
        return cls._from_aircraft_performance_snapshot(
            snapshot_performance,
            snapshot=snapshot,
            source_logical_id=source_logical_id,
            aircraft_id=aircraft_id,
        )

    @classmethod
    def _from_aircraft_performance_snapshot(
        cls,
        performance: AircraftPerformance,
        *,
        snapshot: OpfSnapshot,
        source_logical_id: str,
        aircraft_id: str | None,
    ) -> BadaKernelParameters:
        engine_type = performance.getStrEngineType()
        if engine_type.casefold() != "jet":
            raise UnsupportedKernelAircraftError(
                f"corrected BADA kernel supports Jet OPF only, got {engine_type!r}"
            )

        phase_names = [
            str(performance.dataLines[index]).split()[2]
            for index in range(
                performance.ConfigurationCharacteristicsLine,
                performance.ConfigurationCharacteristicsLine + 5,
            )
        ]
        expected = {"CR", "IC", "TO", "AP", "LD"}
        if len(set(phase_names)) != len(phase_names) or set(phase_names) != expected:
            raise ValueError("OPF must define each aerodynamic configuration exactly once")

        drag = performance.getDragCoeff()
        gear_delta = _finite("gear_delta_cd0", performance.getLandingGearDragCoeff(), minimum=0.0)
        configuration_keys = {
            "CR": AerodynamicConfiguration.CLEAN,
            "IC": AerodynamicConfiguration.INITIAL_CLIMB,
            "TO": AerodynamicConfiguration.TAKEOFF,
            "AP": AerodynamicConfiguration.APPROACH,
            "LD": AerodynamicConfiguration.LANDING,
        }
        polars = {
            configuration: DragPolar(
                _finite(f"{phase}.cd0", drag["CD0"][phase], minimum=0.0),
                _finite(f"{phase}.cd2", drag["CD2"][phase], minimum=0.0),
                gear_delta if configuration is AerodynamicConfiguration.LANDING else None,
            )
            for phase, configuration in configuration_keys.items()
        }

        ctc = [_finite(f"CTc{index + 1}", performance.getMaxClimbThrustCoeff(index)) for index in range(5)]
        ctd = [_finite(f"CTdes{index + 1}", performance.getDescentThrustCoeff(index)) for index in range(5)]
        cf = [_finite(f"Cf{index + 1}", performance.getFuelConsumptionCoeff()[index]) for index in range(6)]
        identifier = aircraft_id if aircraft_id is not None else Path(source_logical_id).stem.rstrip("_")
        if not identifier or not isinstance(identifier, str):
            raise ValueError("aircraft_id must be a non-empty string")

        result = cls(
            aircraft_id=identifier,
            engine_type="Jet",
            wing_area_m2=_finite("wing_area_m2", performance.getWingAreaSurfaceSquareMeters(), positive=True),
            mass=MassParameters(
                _finite("minimum_mass_kg", performance.getMinimumMassTons() * 1000.0, positive=True),
                _finite("reference_mass_kg", performance.getReferenceMassTons() * 1000.0, positive=True),
                _finite("maximum_mass_kg", performance.getMaximumMassTons() * 1000.0, positive=True),
            ),
            envelope=Envelope(
                _finite("VMO", performance.getVmoCasKnots() * KNOT_TO_MPS, positive=True),
                _finite("MMO", performance.getMaxOpMachNumber(), positive=True, maximum=1.0),
                _finite("maximum pressure altitude", performance.getMaxOpAltitudeFeet() * FOOT_TO_METER, positive=True),
            ),
            drag_polars=polars,
            jet_thrust=JetThrustParameters(
                _finite("CTc1", ctc[0], positive=True),
                _finite("CTc2", ctc[1] * FOOT_TO_METER, positive=True),
                ctc[2] / (FOOT_TO_METER * FOOT_TO_METER),
                _finite("CTc4_kelvin", ctc[3]),
                _finite("CTc5_per_kelvin", ctc[4], minimum=0.0),
                _finite("CTdes_low", ctd[0], minimum=0.0),
                _finite("CTdes_high", ctd[1], minimum=0.0),
                _finite("CTdes_transition", ctd[2] * FOOT_TO_METER, minimum=0.0),
                _finite("CTdes_approach", ctd[3], minimum=0.0),
                _finite("CTdes_landing", ctd[4], minimum=0.0),
            ),
            fuel=FuelParameters(
                _finite("Cf1", cf[0] / 60_000.0, minimum=0.0),
                _finite("Cf2", cf[1] * KNOT_TO_MPS, positive=True),
                _finite("Cf3", cf[2] / 60.0, minimum=0.0),
                _finite("Cf4", cf[3] * FOOT_TO_METER, positive=True),
                _finite("Cf5", cf[4], minimum=0.0),
                cf[5],
            ),
            ground_movement=GroundMovement(
                _finite("takeoff_length_m", performance.getTakeOffLengthMeters(), minimum=0.0),
                _finite("landing_length_m", performance.getLandingLengthMeters(), minimum=0.0),
            ),
            source_logical_id=source_logical_id,
            file_sha256=snapshot.sha256,
            stall_cas_mps={
                configuration_keys[phase]: _finite(
                    f"{phase}.stall_cas",
                    performance.getVstallKcasKnots()[phase] * KNOT_TO_MPS,
                    positive=True,
                )
                for phase in configuration_keys
            },
        )
        if not result.mass.minimum_kg <= result.mass.reference_kg <= result.mass.maximum_kg:
            raise ValueError("mass parameters must satisfy minimum <= reference <= maximum")
        return result


def _finite(
    name: str,
    value: float,
    *,
    positive: bool = False,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    result = float(value)
    if positive and result <= 0.0:
        raise ValueError(f"{name} must be positive")
    if minimum is not None and result < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    if maximum is not None and result > maximum:
        raise ValueError(f"{name} must be <= {maximum}")
    return result


__all__ = [
    "BadaKernelParameters",
    "DragPolar",
    "Envelope",
    "FuelParameters",
    "GroundMovement",
    "JetThrustParameters",
    "MassParameters",
    "UnsupportedKernelAircraftError",
]
