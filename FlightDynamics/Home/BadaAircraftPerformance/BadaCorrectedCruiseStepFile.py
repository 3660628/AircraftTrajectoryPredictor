"""Pure corrected high-altitude cruise runtime step model."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Sequence

from Home.Guidance.SpeedScheduleFile import FEET_TO_METERS

from .BadaCorrectedDynamicsFile import (
    CorrectedCapabilityError,
    CorrectedDynamicsContext,
    CorrectedMode,
    DerivativeEvaluation,
    evaluate_corrected_derivative,
    make_derivative,
)
from .BadaEventsFile import PhysicsEvent
from .BadaIntegratorFile import NumericState, StateDerivative
from .BadaStepCoordinatorFile import (
    BadaStepCoordinator,
    CoordinatedState,
    CoordinatedStepResult,
    EventRecord,
)
from .CorrectedBadaPhysicsKernelFile import (
    AerodynamicConfiguration,
    FlightPhase,
    SpeedLaw,
)

GROUND_DISTANCE_EVENT_ID = "maximum-ground-distance"


class CorrectedCruiseStepError(ValueError):
    """Base error for an invalid corrected cruise preview."""


@dataclass(frozen=True, slots=True)
class CruiseSegmentStageDiagnostics:
    """Rich evaluations reconstructed at the RK2 input and midpoint states."""

    start_time: float
    effective_dt: float
    end_state: CoordinatedState[CorrectedMode]
    k1: DerivativeEvaluation
    k2: DerivativeEvaluation


@dataclass(frozen=True, slots=True)
class CruiseStepProvenance:
    opf_logical_id: str
    opf_sha256: str
    apf_source: str
    apf_logical_id: str | None
    apf_sha256: str | None
    apf_generator_version: str | None
    apf_band: str | None
    apf_reason: str | None


@dataclass(frozen=True, slots=True)
class CorrectedCruiseStepResult:
    final_state: CoordinatedState[CorrectedMode]
    requested_dt: float
    effective_dt: float
    delta_ground_distance: float
    fuel_burn_kg: float
    boundary_reached: bool
    simulation_ended: bool
    termination_reason: str
    event_records: tuple[EventRecord[CorrectedMode], ...]
    segment_diagnostics: tuple[CruiseSegmentStageDiagnostics, ...]
    final_evaluation: DerivativeEvaluation
    provenance: CruiseStepProvenance
    distance_residual_m: float


@dataclass(frozen=True, slots=True)
class CruiseStepBoundaryReached(CorrectedCruiseStepResult):
    """A frozen zero-progress result when the caller's distance cap is zero."""


class CruiseSegmentModel:
    """Continuous corrected cruise segment consumed by ``BadaStepCoordinator``."""

    def __init__(
        self,
        context: CorrectedDynamicsContext,
        *,
        step_initial_distance: float,
        maximum_ground_distance: float | None,
    ) -> None:
        self._context = context
        self._step_initial_distance = step_initial_distance
        self._maximum_ground_distance = maximum_ground_distance

    @property
    def context(self) -> CorrectedDynamicsContext:
        return self._context

    def derivative(self, state: NumericState, mode: CorrectedMode) -> StateDerivative:
        return make_derivative(mode, self._context)(state)

    def state_validator(self, _stage: str, state: CoordinatedState[CorrectedMode]) -> None:
        evaluate_corrected_derivative(state.numeric, state.mode, self._context)

    def events(
        self, state: NumericState, mode: CorrectedMode
    ) -> Sequence[PhysicsEvent[CoordinatedState[CorrectedMode]]]:
        events: list[PhysicsEvent[CoordinatedState[CorrectedMode]]] = []
        if self._maximum_ground_distance is not None:
            boundary_distance = self._step_initial_distance + self._maximum_ground_distance
            events.append(
                PhysicsEvent(
                    "maximumGroundDistance",
                    lambda snapshot, bound=boundary_distance: snapshot.numeric.distance - bound,
                    direction=1,
                    priority=-100,
                    terminal=True,
                    event_id=GROUND_DISTANCE_EVENT_ID,
                )
            )

        schedule = self._context.speed_schedule
        crossover_feet = schedule.crossover_altitudes_feet.get(
            mode.phase.value, schedule.crossover_altitude_feet
        )
        if mode.speed_law is SpeedLaw.CAS and crossover_feet is not None:
            crossover_m = crossover_feet * FEET_TO_METERS
            events.append(
                PhysicsEvent(
                    "speed-law-crossover",
                    lambda snapshot, altitude=crossover_m: (
                        snapshot.numeric.pressure_altitude_geopotential_m
                        - altitude
                    ),
                    direction=1,
                    priority=0,
                    apply=lambda snapshot: CoordinatedState(
                        snapshot.numeric, replace(snapshot.mode, speed_law=SpeedLaw.MACH)
                    ),
                    event_id="speed-law-crossover",
                )
            )
        return tuple(events)


class CorrectedCruiseStepEngine:
    """Build immutable corrected cruise proposals without touching legacy state."""

    def __init__(
        self,
        *,
        time_tolerance: float = 1.0e-7,
        value_tolerance: float = 1.0e-9,
        scan_subintervals: int = 64,
        ground_distance_tolerance: float = 1.0e-4,
    ) -> None:
        self._time_tolerance = time_tolerance
        self._value_tolerance = value_tolerance
        self._scan_subintervals = scan_subintervals
        if (
            isinstance(ground_distance_tolerance, bool)
            or not isinstance(ground_distance_tolerance, (int, float))
            or not math.isfinite(ground_distance_tolerance)
            or ground_distance_tolerance < 0.0
        ):
            raise CorrectedCruiseStepError(
                "ground_distance_tolerance must be finite and non-negative"
            )
        self._ground_distance_tolerance = float(ground_distance_tolerance)

    def preview(
        self,
        initial: CoordinatedState[CorrectedMode],
        dt: float,
        context: CorrectedDynamicsContext,
        max_ground_distance: float | None = None,
    ) -> CorrectedCruiseStepResult:
        if not isinstance(initial, CoordinatedState) or not isinstance(
            initial.numeric, NumericState
        ):
            raise TypeError("initial must be CoordinatedState[CorrectedMode]")
        if not isinstance(initial.mode, CorrectedMode):
            raise TypeError("initial mode must be CorrectedMode")
        if not isinstance(context, CorrectedDynamicsContext):
            raise TypeError("context must be CorrectedDynamicsContext")
        if (
            isinstance(dt, bool)
            or not isinstance(dt, (int, float))
            or not math.isfinite(dt)
            or dt <= 0.0
        ):
            raise CorrectedCruiseStepError("dt must be finite and greater than zero")
        if max_ground_distance is not None:
            if (
                isinstance(max_ground_distance, bool)
                or not isinstance(max_ground_distance, (int, float))
                or not math.isfinite(max_ground_distance)
                or max_ground_distance < 0.0
            ):
                raise CorrectedCruiseStepError(
                    "max_ground_distance must be finite and non-negative or None"
                )

        self._validate_first_scope(initial, context)
        initial_evaluation = evaluate_corrected_derivative(initial.numeric, initial.mode, context)
        provenance = self._provenance(context, initial_evaluation)

        if max_ground_distance == 0.0:
            return CruiseStepBoundaryReached(
                final_state=initial,
                requested_dt=float(dt),
                effective_dt=0.0,
                delta_ground_distance=0.0,
                fuel_burn_kg=0.0,
                boundary_reached=True,
                simulation_ended=False,
                termination_reason="ground-distance-bound",
                event_records=(),
                segment_diagnostics=(),
                final_evaluation=initial_evaluation,
                provenance=provenance,
                distance_residual_m=0.0,
            )

        model = CruiseSegmentModel(
            context,
            step_initial_distance=initial.numeric.distance,
            maximum_ground_distance=max_ground_distance,
        )
        locator_time_tolerance = self._time_tolerance
        if max_ground_distance is not None and self._ground_distance_tolerance > 0.0:
            initial_ground_speed = abs(initial_evaluation.derivative.distance)
            if initial_ground_speed > 0.0:
                locator_time_tolerance = min(
                    locator_time_tolerance,
                    self._ground_distance_tolerance / (2.0 * initial_ground_speed),
                )

        for refinement in range(9):
            coordinated = BadaStepCoordinator(
                model,
                time_tolerance=locator_time_tolerance,
                value_tolerance=(
                    self._ground_distance_tolerance
                    if max_ground_distance is not None
                    else self._value_tolerance
                ),
                scan_subintervals=self._scan_subintervals,
                state_validator=model.state_validator,
            ).advance(initial, float(dt))
            boundary_reached = any(
                record.event_id == GROUND_DISTANCE_EVENT_ID
                for record in coordinated.event_records
            )
            final_state = coordinated.final_state
            distance_residual = 0.0
            if boundary_reached and max_ground_distance is not None:
                distance_residual = (
                    final_state.numeric.distance
                    - initial.numeric.distance
                    - float(max_ground_distance)
                )
                if abs(distance_residual) <= self._ground_distance_tolerance:
                    break
                if refinement == 8:
                    raise CorrectedCruiseStepError(
                        "ground-distance event residual did not converge within 8 refinements"
                    )
                locator_time_tolerance /= 10.0
            else:
                break
        rich_segments = self._segment_evaluations(coordinated, context)
        final_evaluation = evaluate_corrected_derivative(
            final_state.numeric, final_state.mode, context
        )
        return CorrectedCruiseStepResult(
            final_state=final_state,
            requested_dt=float(dt),
            effective_dt=coordinated.effective_dt,
            delta_ground_distance=final_state.numeric.distance - initial.numeric.distance,
            fuel_burn_kg=initial.numeric.mass - final_state.numeric.mass,
            boundary_reached=boundary_reached,
            simulation_ended=False,
            termination_reason="ground-distance-bound" if boundary_reached else "completed",
            event_records=coordinated.event_records,
            segment_diagnostics=rich_segments,
            final_evaluation=final_evaluation,
            provenance=provenance,
            distance_residual_m=distance_residual,
        )

    @staticmethod
    def _validate_first_scope(
        initial: CoordinatedState[CorrectedMode], context: CorrectedDynamicsContext
    ) -> None:
        mode = initial.mode
        if mode.phase is not FlightPhase.CRUISE:
            raise CorrectedCapabilityError("corrected cruise step supports CRUISE only")
        if mode.configuration is not AerodynamicConfiguration.CLEAN:
            raise CorrectedCapabilityError("corrected cruise step supports CLEAN only")
        if mode.speed_law is not SpeedLaw.MACH:
            raise CorrectedCapabilityError("corrected cruise step first scope supports MACH only")
        crossover_feet = context.speed_schedule.crossover_altitudes_feet.get(
            mode.phase.value, context.speed_schedule.crossover_altitude_feet
        )
        if (
            crossover_feet is not None
            and initial.numeric.pressure_altitude_geopotential_m < crossover_feet * FEET_TO_METERS
        ):
            raise CorrectedCapabilityError(
                "corrected cruise step requires altitude at or above crossover"
            )

    @staticmethod
    def _provenance(
        context: CorrectedDynamicsContext, evaluation: DerivativeEvaluation
    ) -> CruiseStepProvenance:
        parameters = context.parameters
        return CruiseStepProvenance(
            opf_logical_id=parameters.source_logical_id,
            opf_sha256=parameters.file_sha256,
            apf_source=evaluation.target.source,
            apf_logical_id=evaluation.target.source_logical_id,
            apf_sha256=evaluation.target.source_sha256,
            apf_generator_version=evaluation.target.source_generator_version,
            apf_band=evaluation.target.band,
            apf_reason=evaluation.target.reason,
        )

    @staticmethod
    def _segment_evaluations(
        coordinated: CoordinatedStepResult[CorrectedMode],
        context: CorrectedDynamicsContext,
    ) -> tuple[CruiseSegmentStageDiagnostics, ...]:
        result: list[CruiseSegmentStageDiagnostics] = []
        for segment in coordinated.segment_diagnostics:
            integration = segment.integration
            if integration is None:
                continue
            start = segment.start_state.numeric
            half_dt = 0.5 * segment.effective_dt
            midpoint = NumericState.from_dynamics(
                geometric_altitude_m=start.geometric_altitude_m + half_dt * integration.k1.geometric_altitude_rate_mps,
                pressure_altitude_geopotential_m=start.pressure_altitude_geopotential_m + half_dt * integration.k1.pressure_altitude_geopotential_rate_mps,
                tas_mps=start.tas_mps + half_dt * integration.k1.tas_acceleration_mps2,
                distance_m=start.distance_m + half_dt * integration.k1.distance_rate_mps,
                mass_kg=start.mass_kg + half_dt * integration.k1.mass_rate_kgps,
            )
            result.append(
                CruiseSegmentStageDiagnostics(
                    start_time=segment.start_time,
                    effective_dt=segment.effective_dt,
                    end_state=segment.end_state,
                    k1=evaluate_corrected_derivative(start, segment.start_state.mode, context),
                    k2=evaluate_corrected_derivative(midpoint, segment.start_state.mode, context),
                )
            )
        return tuple(result)


__all__ = [
    "CorrectedCruiseStepEngine",
    "CorrectedCruiseStepError",
    "CorrectedCruiseStepResult",
    "CruiseSegmentModel",
    "CruiseSegmentStageDiagnostics",
    "CruiseStepBoundaryReached",
    "CruiseStepProvenance",
    "GROUND_DISTANCE_EVENT_ID",
]
