"""Causal, exact-horizon open-loop predictors for civil ADS-B windows."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Literal

from Home.Simulation.cancellation import CancellationToken, SimulationCancelled
from Home.Validation.civil_windows import CivilWindowStart

EARTH_RADIUS_M = 6_371_008.8
KT_TO_MPS = 0.5144444444444445
FT_TO_M = 0.3048


class CivilModel(str, Enum):
    CV_GS = "cv-gs"
    CVVR = "cvvr"
    CTRV_VR = "ctrv-vr"
    BADA_CORRECTED = "bada-corrected"
    BADA_LEGACY = "bada-legacy"


class RejectReason(str, Enum):
    MISSING_INITIAL_STATE = "missing-initial-state"
    NONFINITE_INITIAL_STATE = "nonfinite-initial-state"
    BADA_DATA_UNAVAILABLE = "bada-data-unavailable"
    BADA_TYPE_UNRESOLVED = "bada-type-unresolved"
    BADA_APF_UNAVAILABLE = "bada-apf-unavailable"
    BADA_UNSUPPORTED_PHASE = "bada-unsupported-phase"
    BADA_ENVELOPE = "bada-envelope"
    LEGACY_ROUTE_LEAK_UNSAFE = "legacy-route-leak-unsafe"
    HYBRID_FORBIDDEN = "hybrid-forbidden"
    EXECUTION_ERROR = "execution-error"
    MISSING_GEOMETRIC_ALTITUDE = "missing-geometric-altitude"
    INVALID_PRESSURE_ALTITUDE = "invalid-pressure-altitude"
    INVALID_GEOMETRIC_ALTITUDE = "invalid-geometric-altitude"
    PHASE_DIRECTION_REVERSAL = "phase-direction-reversal"
    NONFINITE_PHYSICAL_STATE = "nonfinite-physical-state"
    MISSING_AIRSPEED_AND_WIND = "missing-airspeed-and-wind"
    AMBIGUOUS_IAS_SEMANTICS = "ambiguous-ias-semantics"
    PHASE_HISTORY_INSUFFICIENT = "phase-history-insufficient"
    PHASE_HISTORY_AMBIGUOUS = "phase-history-ambiguous"
    BADA_SPEED_INITIALIZATION_MISMATCH = "bada-speed-initialization-mismatch"
    BADA_SCHEDULE_UNAVAILABLE = "bada-schedule-unavailable"
    BADA_GPF_RULES_UNAVAILABLE = "bada-gpf-rules-unavailable"
    BADA_SCHEDULE_TARGET_MISSING = "bada-schedule-target-missing"
    LOW_ALTITUDE_CONFIGURATION_UNSUPPORTED = "low-altitude-configuration-unsupported"


class CivilInitializationError(ValueError):
    def __init__(self, reason: RejectReason, message: str):
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class ModelPolicy:
    model: CivilModel
    step_seconds: float = 5.0
    mass_sensitivity: tuple[Literal["LO", "AV", "HI"], ...] = ("AV",)
    bada_dir: Path | None = None

    def __post_init__(self) -> None:
        if not math.isfinite(self.step_seconds) or self.step_seconds <= 0:
            raise ValueError("step_seconds must be finite and positive")
        if not self.mass_sensitivity:
            raise ValueError("at least one mass category is required")
        if len(set(self.mass_sensitivity)) != len(self.mass_sensitivity):
            raise ValueError("mass sensitivity categories must be unique")


@dataclass(frozen=True, slots=True)
class CivilPrediction:
    window_id: str
    model: CivilModel
    latitude_deg: float
    longitude_deg: float
    baro_altitude_ft: float
    geom_altitude_ft: float | None
    ground_speed_kt: float
    average_ground_speed_kt: float
    track_deg: float
    elapsed_seconds: float
    phase: str
    implementation: str
    support: str
    assumptions: tuple[str, ...]
    provenance: dict[str, str]
    mass_category: str | None = None
    final_mass_kg: float | None = None
    events: tuple[dict[str, object], ...] = ()


@dataclass(frozen=True, slots=True)
class CivilModelResult:
    prediction: CivilPrediction | None
    reason: RejectReason | None
    message: str | None = None

    def __post_init__(self) -> None:
        if (self.prediction is None) == (self.reason is None):
            raise ValueError("result must contain exactly one of prediction or reason")


def _direct(
    lat_deg: float, lon_deg: float, track_deg: float, distance_m: float
) -> tuple[float, float]:
    if distance_m < 0 or not all(
        math.isfinite(v) for v in (lat_deg, lon_deg, track_deg, distance_m)
    ):
        raise ValueError("direct geodesic inputs must be finite and distance non-negative")
    lat1, lon1, bearing = map(math.radians, (lat_deg, lon_deg, track_deg % 360.0))
    angular = distance_m / EARTH_RADIUS_M
    lat2 = math.asin(
        max(
            -1.0,
            min(
                1.0,
                math.sin(lat1) * math.cos(angular)
                + math.cos(lat1) * math.sin(angular) * math.cos(bearing),
            ),
        )
    )
    lon2 = lon1 + math.atan2(
        math.sin(bearing) * math.sin(angular) * math.cos(lat1),
        math.cos(angular) - math.sin(lat1) * math.sin(lat2),
    )
    return math.degrees(lat2), (math.degrees(lon2) + 540.0) % 360.0 - 180.0


def _causal_track_rate(start: CivilWindowStart) -> tuple[float, str]:
    if start.t0.track_rate_deg_s is not None:
        return start.t0.track_rate_deg_s, "observed-t0-track-rate"
    history = start.pre_t0_history
    if history:
        previous = history[-1]
        dt = (start.t0.timestamp - previous.timestamp).total_seconds()
        if dt > 0:
            delta = (start.t0.track_deg - previous.track_deg + 180.0) % 360.0 - 180.0
            return delta / dt, "pre-t0-derived-track-rate"
    return 0.0, "zero-track-rate-fallback"


def classify_causal_phase(start: CivilWindowStart) -> str:
    """Classify from immutable pre-t0 history with hysteresis and dwell."""
    history = tuple(start.pre_t0_history)
    if len(history) < 2:
        raise CivilInitializationError(
            RejectReason.PHASE_HISTORY_INSUFFICIENT,
            "at least two pre-t0 observations are required for phase dwell",
        )
    ordered = tuple(sorted(history + (start.t0,), key=lambda sample: sample.timestamp))
    recent = [ordered[-1]]
    for sample in reversed(ordered[:-1]):
        gap = (recent[-1].timestamp - sample.timestamp).total_seconds()
        if gap > 15.0:
            break
        recent.append(sample)
    samples = tuple(reversed(recent))
    dwell = (samples[-1].timestamp - samples[0].timestamp).total_seconds()
    if dwell < 15.0:
        raise CivilInitializationError(
            RejectReason.PHASE_HISTORY_INSUFFICIENT,
            "pre-t0 phase history must span at least 15 seconds",
        )
    rates = tuple(sample.baro_rate_fpm for sample in samples)
    if all(rate >= 600.0 for rate in rates):
        return "climb"
    if all(rate <= -600.0 for rate in rates):
        return "descent"
    if all(abs(rate) <= 400.0 for rate in rates):
        return "cruise"
    raise CivilInitializationError(
        RejectReason.PHASE_HISTORY_AMBIGUOUS,
        "pre-t0 vertical rates remain inside the 400/600 fpm hysteresis band or reverse",
    )


def _phase_from_t0(start: CivilWindowStart) -> str:
    rate = start.t0.baro_rate_fpm
    if rate >= 500.0:
        return "climb"
    if rate <= -500.0:
        return "descent"
    return "cruise"


def _kinematic(
    start: CivilWindowStart,
    policy: ModelPolicy,
    cancellation_token: CancellationToken | None = None,
) -> CivilPrediction:
    if cancellation_token is not None:
        cancellation_token.raise_if_cancelled()
    t0, horizon = start.t0, float(start.nominal_horizon_seconds)
    speed = t0.ground_speed_kt * KT_TO_MPS
    vertical = 0.0 if policy.model is CivilModel.CV_GS else t0.baro_rate_fpm / 60.0
    assumptions = ["still-air-not-applicable-ground-speed-model"]
    if policy.model is CivilModel.CTRV_VR:
        rate, rate_source = _causal_track_rate(start)
        assumptions.append(rate_source)
        if abs(rate) < 1e-12:
            lat, lon = _direct(t0.latitude_deg, t0.longitude_deg, t0.track_deg, speed * horizon)
            final_track = t0.track_deg
        else:
            omega = math.radians(rate)
            east = (
                speed
                / omega
                * (
                    math.cos(math.radians(t0.track_deg))
                    - math.cos(math.radians(t0.track_deg) + omega * horizon)
                )
            )
            north = (
                speed
                / omega
                * (
                    math.sin(math.radians(t0.track_deg) + omega * horizon)
                    - math.sin(math.radians(t0.track_deg))
                )
            )
            distance = math.hypot(east, north)
            bearing = math.degrees(math.atan2(east, north)) % 360.0
            lat, lon = _direct(t0.latitude_deg, t0.longitude_deg, bearing, distance)
            final_track = (t0.track_deg + rate * horizon) % 360.0
    else:
        lat, lon = _direct(t0.latitude_deg, t0.longitude_deg, t0.track_deg, speed * horizon)
        final_track = t0.track_deg
    return CivilPrediction(
        start.window_id,
        policy.model,
        lat,
        lon,
        t0.baro_altitude_ft + vertical * horizon,
        None
        if t0.geom_altitude_ft is None
        else t0.geom_altitude_ft
        + (
            (t0.geom_rate_fpm if t0.geom_rate_fpm is not None else vertical * 60.0) / 60.0 * horizon
        ),
        t0.ground_speed_kt,
        t0.ground_speed_kt,
        final_track,
        horizon,
        _phase_from_t0(start),
        "causal-kinematic-v1",
        "supported",
        tuple(assumptions),
        {},
        None,
        None,
        (),
    )


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@lru_cache(maxsize=4)
def _bada_database(root: str):
    from Home.BadaAircraftPerformance.BadaAircraftDatabaseFile import BadaAircraftDatabase

    database = BadaAircraftDatabase(Path(root))
    database.read()
    return database


def _bada(
    start: CivilWindowStart,
    policy: ModelPolicy,
    cancellation_token: CancellationToken | None = None,
) -> CivilPrediction:
    if policy.model is CivilModel.BADA_LEGACY:
        raise CivilInitializationError(
            RejectReason.LEGACY_ROUTE_LEAK_UNSAFE,
            "legacy BadaAircraft has known physical issues and cannot safely run open-loop without route/destination state",
        )
    if policy.bada_dir is None:
        raise CivilInitializationError(
            RejectReason.BADA_DATA_UNAVAILABLE, "licensed BADA directory not configured"
        )
    from Home.BadaAircraftPerformance.BadaAirlineProcedureFile import (
        load_airline_procedure_schedule,
        parse_airline_procedure_file,
    )
    from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import (
        CorrectedCapabilityError,
        CorrectedEnvelopeError,
        CorrectedMode,
        CorrectedScheduleError,
    )
    from Home.BadaAircraftPerformance.BadaCorrectedPhaseStepFile import (
        CorrectedPhaseContext,
        advance_phase,
    )
    from Home.BadaAircraftPerformance.BadaIntegratorFile import NumericState
    from Home.BadaAircraftPerformance.BadaKernelParametersFile import BadaKernelParameters
    from Home.BadaAircraftPerformance.BadaStepCoordinatorFile import CoordinatedState
    from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
        AerodynamicConfiguration,
        FlightPhase,
        SpeedLaw,
    )
    from Home.Environment.AtmosphereModel import (
        AtmosphereModel,
        geopotential_to_geometric,
    )
    from Home.Environment.GroundSpeedWind import GroundSpeed, Wind
    from Home.Guidance.SpeedScheduleFile import SpeedScheduleUnavailableError

    t0 = start.t0
    if t0.geom_altitude_ft is None:
        raise CivilInitializationError(
            RejectReason.MISSING_GEOMETRIC_ALTITUDE,
            "corrected kernel requires geometric altitude for atmosphere and dynamics",
        )
    if t0.true_airspeed_kt is not None:
        tas = t0.true_airspeed_kt * KT_TO_MPS
    elif t0.indicated_airspeed_kt is not None:
        raise CivilInitializationError(
            RejectReason.AMBIGUOUS_IAS_SEMANTICS,
            "IAS source semantics are not proven to be calibrated airspeed",
        )
    else:
        raise CivilInitializationError(
            RejectReason.MISSING_AIRSPEED_AND_WIND,
            "ground speed cannot initialize TAS without an observed external wind",
        )
    phase_name = classify_causal_phase(start)
    database = _bada_database(str(policy.bada_dir.resolve()))
    opf = Path(database.getAircraftPerformanceFile(start.aircraft_typecode))
    apf = Path(database.getAircraftAirlineProcedureFile(start.aircraft_typecode))
    if not opf.is_file():
        raise CivilInitializationError(
            RejectReason.BADA_TYPE_UNRESOLVED, "SYNONYM did not resolve an OPF"
        )
    if not apf.is_file():
        raise CivilInitializationError(
            RejectReason.BADA_APF_UNAVAILABLE, "paired APF is unavailable"
        )
    parameters = BadaKernelParameters.from_opf_path(opf, aircraft_id=start.aircraft_typecode)
    procedure = parse_airline_procedure_file(apf, expected_opf_stem=opf.stem)
    if len(policy.mass_sensitivity) != 1:
        raise CivilInitializationError(
            RejectReason.EXECUTION_ERROR,
            "one BADA mass category must be executed per model result",
        )
    mass_category = policy.mass_sensitivity[0]
    initial_mass = {
        "LO": 0.5 * (parameters.mass.minimum_kg + parameters.mass.reference_kg),
        "AV": parameters.mass.reference_kg,
        "HI": 0.5 * (parameters.mass.reference_kg + parameters.mass.maximum_kg),
    }[mass_category]
    schedule_result = load_airline_procedure_schedule(
        apf,
        expected_opf_stem=opf.stem,
        current_mass=initial_mass / 1000.0,
        mass_category=mass_category,
        engine_type=parameters.engine_type,
    )
    atmosphere = AtmosphereModel()
    initial_geom_altitude_m = t0.geom_altitude_ft * FT_TO_M
    initial_pressure_altitude_m = t0.baro_altitude_ft * FT_TO_M
    atmosphere.state_for_dynamics(
        initial_geom_altitude_m, initial_pressure_altitude_m
    )
    assumptions = [
        "still-air",
        "constant-initial-track-guidance",
        "independent-geometric-and-pressure-altitude-state",
        f"opf-mass-{mass_category.lower()}",
    ]
    assumptions.append("tas-observed")
    phase = {
        "climb": FlightPhase.CLIMB,
        "cruise": FlightPhase.CRUISE,
        "descent": FlightPhase.DESCENT,
    }[phase_name]
    try:
        initial_target = schedule_result.schedule.target_before_step(
            phase_name, initial_pressure_altitude_m
        )
    except SpeedScheduleUnavailableError as exc:
        raise CivilInitializationError(
            RejectReason.BADA_GPF_RULES_UNAVAILABLE
            if exc.reason == "BADA_GPF_RULES_UNAVAILABLE"
            else RejectReason.BADA_SCHEDULE_UNAVAILABLE,
            str(exc),
        ) from exc
    if initial_target is None:
        raise CivilInitializationError(
            RejectReason.BADA_SCHEDULE_TARGET_MISSING,
            f"{phase_name} schedule has no active target",
        )
    mode = CorrectedMode(
        phase,
        AerodynamicConfiguration.CLEAN,
        SpeedLaw.MACH if initial_target.mode == "MACH" else SpeedLaw.CAS,
    )
    context = CorrectedPhaseContext(
        parameters,
        atmosphere,
        schedule_result.schedule,
        t0.latitude_deg,
        t0.track_deg,
        Wind(0.0, 0.0),
        0.0,
        0.0,
        0.0,
        initial_geom_altitude_m
        if phase is FlightPhase.CRUISE
        else geopotential_to_geometric(parameters.envelope.maximum_pressure_altitude_m),
        0.0,
        1.0e12,
        parameters.mass.minimum_kg,
    )
    state = CoordinatedState(
        NumericState.from_dynamics(
            geometric_altitude_m=initial_geom_altitude_m,
            pressure_altitude_geopotential_m=initial_pressure_altitude_m,
            tas_mps=tas, distance_m=0.0, mass_kg=initial_mass,
        ), mode
    )
    elapsed = 0.0
    event_audit: list[dict[str, object]] = []
    try:
        while elapsed < start.nominal_horizon_seconds:
            if cancellation_token is not None:
                cancellation_token.raise_if_cancelled()
            dt = min(policy.step_seconds, start.nominal_horizon_seconds - elapsed)
            result = advance_phase(state, dt, context)
            state = result.final_state
            event_audit.extend(
                {
                    "eventId": record.event_id,
                    "name": record.name,
                    "timeSeconds": elapsed + record.time,
                    "phaseBefore": record.state_before.mode.phase.value,
                    "phaseAfter": record.state_after.mode.phase.value,
                    "terminal": record.terminal,
                }
                for record in result.event_records
            )
            elapsed += result.effective_dt
            if abs(result.effective_dt - dt) > 1e-6:
                raise CorrectedCapabilityError("corrected step terminated before nominal horizon")
    except CorrectedEnvelopeError as exc:
        raise CivilInitializationError(RejectReason.BADA_ENVELOPE, str(exc)) from exc
    except CorrectedScheduleError as exc:
        reason = (
            RejectReason.BADA_SCHEDULE_TARGET_MISSING
            if exc.reason_code == "BADA_SCHEDULE_TARGET_MISSING"
            else RejectReason.BADA_SPEED_INITIALIZATION_MISMATCH
        )
        raise CivilInitializationError(reason, str(exc)) from exc
    except SpeedScheduleUnavailableError as exc:
        raise CivilInitializationError(
            RejectReason.BADA_GPF_RULES_UNAVAILABLE
            if exc.reason == "BADA_GPF_RULES_UNAVAILABLE"
            else RejectReason.BADA_SCHEDULE_UNAVAILABLE,
            str(exc),
        ) from exc
    except CorrectedCapabilityError as exc:
        raise CivilInitializationError(RejectReason.BADA_UNSUPPORTED_PHASE, str(exc)) from exc
    altitude_delta = state.numeric.altitude - initial_geom_altitude_m
    if phase is FlightPhase.CLIMB and altitude_delta < -1e-6 and not event_audit:
        raise CivilInitializationError(RejectReason.PHASE_DIRECTION_REVERSAL, "climb reversed without a phase event")
    if phase is FlightPhase.DESCENT and altitude_delta > 1e-6 and not event_audit:
        raise CivilInitializationError(RejectReason.PHASE_DIRECTION_REVERSAL, "descent reversed without a phase event")
    lat, lon = _direct(t0.latitude_deg, t0.longitude_deg, t0.track_deg, state.numeric.distance)
    average_gs = state.numeric.distance / elapsed / KT_TO_MPS if elapsed else t0.ground_speed_kt
    final_wind = GroundSpeed(Wind(0.0, 0.0)).solveForTrack(state.numeric.tas, t0.track_deg)
    endpoint_gs = final_wind.groundSpeedMetersPerSecond / KT_TO_MPS
    predicted_pressure_altitude_ft = (
        state.numeric.pressure_altitude_geopotential_m / FT_TO_M
    )
    return CivilPrediction(
        start.window_id,
        policy.model,
        lat,
        lon,
        predicted_pressure_altitude_ft,
        state.numeric.altitude / FT_TO_M,
        endpoint_gs,
        average_gs,
        t0.track_deg,
        elapsed,
        state.mode.phase.value,
        "corrected-full-phase-v2",
        "experimental-supported",
        tuple(assumptions),
        {
            "synonym": _hash(Path(database.getSynonymFilePath())),
            "opf": parameters.file_sha256,
            "apf": _hash(apf),
            "apf_parser": procedure.provenance.generator_version or "unknown",
            "mass_mapping": "LO=(min+ref)/2;AV=ref;HI=(ref+max)/2",
        },
        mass_category,
        state.numeric.mass,
        tuple(event_audit),
    )


def predict_civil_window(
    start: CivilWindowStart,
    policy: ModelPolicy,
    cancellation_token: CancellationToken | None = None,
) -> CivilModelResult:
    """Predict exactly the nominal horizon; future truth is structurally unavailable."""
    try:
        prediction = (
            _bada(start, policy, cancellation_token)
            if policy.model in {CivilModel.BADA_CORRECTED, CivilModel.BADA_LEGACY}
            else _kinematic(start, policy, cancellation_token)
        )
        values = (
            prediction.latitude_deg,
            prediction.longitude_deg,
            prediction.baro_altitude_ft,
            prediction.ground_speed_kt,
            prediction.average_ground_speed_kt,
            prediction.track_deg,
            prediction.elapsed_seconds,
        )
        if not all(math.isfinite(value) for value in values):
            return CivilModelResult(None, RejectReason.NONFINITE_PHYSICAL_STATE, "non-finite prediction")
        if prediction.geom_altitude_ft is not None and not math.isfinite(prediction.geom_altitude_ft):
            return CivilModelResult(None, RejectReason.NONFINITE_PHYSICAL_STATE, "non-finite geometric altitude")
        return CivilModelResult(prediction, None)
    except SimulationCancelled:
        raise
    except CivilInitializationError as exc:
        return CivilModelResult(None, exc.reason, str(exc))
    except (OSError, ValueError, RuntimeError) as exc:
        return CivilModelResult(None, RejectReason.EXECUTION_ERROR, str(exc))


__all__ = [
    "CivilInitializationError",
    "CivilModel",
    "CivilModelResult",
    "CivilPrediction",
    "ModelPolicy",
    "RejectReason",
    "classify_causal_phase",
    "predict_civil_window",
]
