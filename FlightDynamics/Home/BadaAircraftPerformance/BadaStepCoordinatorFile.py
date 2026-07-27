"""Pure external-step coordination for corrected flight-dynamics kernels."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Collection, Generic, Literal, Protocol, Sequence, TypeVar

from .BadaEventsFile import (
    EventConfigurationError,
    EventIterationLimitError,
    EventOccurrence,
    PhysicsEvent,
    locate_earliest_events,
)
from .BadaIntegratorFile import (
    IntegrationDiagnostics,
    NumericState,
    StateDerivative,
    midpoint_step,
)

ModeT = TypeVar("ModeT")


class CoordinatorError(RuntimeError):
    """Base class for external-step coordination failures."""


class CoordinatorConfigurationError(CoordinatorError, ValueError):
    """The coordinator or model supplied invalid configuration."""


class CoordinatorSegmentLimitError(CoordinatorError):
    """An external step exceeded its internal-segment safety limit."""


class CoordinatorZeroProgressError(CoordinatorError):
    """Repeated zero-time events prevented time advancement."""


class CoordinatorEventApplicationError(CoordinatorError):
    """An event reducer failed; no coordinated result was produced.

    The original exception remains available through ``__cause__`` and its typed
    reason is mirrored for callers that classify failures without traceback access.
    """

    def __init__(self, message: str, *, cause: Exception | None = None) -> None:
        self.reason_code = getattr(cause, "reason_code", None)
        self.diagnostic = dict(getattr(cause, "diagnostic", {}) or {})
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class CoordinatedState(Generic[ModeT]):
    """Immutable numeric state paired with an opaque discrete mode token."""

    numeric: NumericState
    mode: ModeT


CoordinatorState = CoordinatedState


class ContinuousSegmentModel(Protocol[ModeT]):
    """Pure dynamics and event definitions for one discrete mode."""

    def derivative(self, state: NumericState, mode: ModeT) -> StateDerivative: ...

    def events(
        self, state: NumericState, mode: ModeT
    ) -> Sequence[PhysicsEvent[CoordinatedState[ModeT]]]: ...


class CoordinatedStateValidator(Protocol[ModeT]):
    def __call__(self, stage: str, state: CoordinatedState[ModeT]) -> None: ...


@dataclass(frozen=True, slots=True)
class EventRecord(Generic[ModeT]):
    """One applied event, including its intermediate reducer states."""

    event_id: str
    name: str
    priority: int
    time: float
    state_before: CoordinatedState[ModeT]
    state_after: CoordinatedState[ModeT]
    terminal: bool


@dataclass(frozen=True, slots=True)
class SegmentDiagnostics(Generic[ModeT]):
    """Diagnostics for one continuous segment ending at a step or event."""

    start_time: float
    effective_dt: float
    start_state: CoordinatedState[ModeT]
    end_state: CoordinatedState[ModeT]
    integration: IntegrationDiagnostics | None
    event_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CoordinatedStepResult(Generic[ModeT]):
    """Immutable proposal returned to a caller that owns the eventual commit."""

    final_state: CoordinatedState[ModeT]
    effective_dt: float
    event_records: tuple[EventRecord[ModeT], ...]
    segment_diagnostics: tuple[SegmentDiagnostics[ModeT], ...]
    termination: Literal["completed", "terminal"]


def apply_events(
    state: CoordinatedState[ModeT],
    occurrences: Collection[EventOccurrence[CoordinatedState[ModeT]]],
) -> tuple[CoordinatedState[ModeT], tuple[EventRecord[ModeT], ...]]:
    """Apply an ordered event batch to a local candidate only.

    The function has no external effects.  If any reducer fails, its local
    candidate and all earlier intermediate candidates become unreachable.
    """
    candidate = state
    records: list[EventRecord[ModeT]] = []
    for occurrence in occurrences:
        event = occurrence.event
        before = candidate
        if event.apply is not None:
            try:
                candidate = event.apply(candidate)
            except Exception as exc:
                raise CoordinatorEventApplicationError(
                    f"event {event.name!r} ({event.event_id!r}) reducer failed: {exc}",
                    cause=exc,
                ) from exc
            if not isinstance(candidate, CoordinatedState):
                raise CoordinatorEventApplicationError(
                    f"event {event.name!r} ({event.event_id!r}) reducer must return "
                    "CoordinatedState"
                )
        records.append(
            EventRecord(
                event_id=event.event_id,
                name=event.name,
                priority=event.priority,
                time=occurrence.time,
                state_before=before,
                state_after=candidate,
                terminal=event.terminal,
            )
        )
    return candidate, tuple(records)


class BadaStepCoordinator(Generic[ModeT]):
    """Coordinate one corrected external step without committing model state."""

    def __init__(
        self,
        model: ContinuousSegmentModel[ModeT],
        *,
        time_tolerance: float = 1.0e-6,
        value_tolerance: float = 1.0e-12,
        simultaneous_tolerance: float | None = None,
        max_event_iterations: int = 100,
        scan_subintervals: int = 64,
        max_internal_segments: int = 64,
        max_zero_progress_events: int = 8,
        require_positive_mass: bool = True,
        prevent_distance_regression: bool = True,
        distance_tolerance: float = 0.0,
        state_validator: CoordinatedStateValidator[ModeT] | None = None,
    ) -> None:
        if not isinstance(max_internal_segments, int) or max_internal_segments <= 0:
            raise CoordinatorConfigurationError("max_internal_segments must be positive")
        if not isinstance(max_zero_progress_events, int) or max_zero_progress_events <= 0:
            raise CoordinatorConfigurationError("max_zero_progress_events must be positive")
        self._model = model
        self._time_tolerance = time_tolerance
        self._value_tolerance = value_tolerance
        self._simultaneous_tolerance = simultaneous_tolerance
        self._max_event_iterations = max_event_iterations
        self._scan_subintervals = scan_subintervals
        self._max_internal_segments = max_internal_segments
        self._max_zero_progress_events = max_zero_progress_events
        self._require_positive_mass = require_positive_mass
        self._prevent_distance_regression = prevent_distance_regression
        self._distance_tolerance = distance_tolerance
        self._state_validator = state_validator

    def _integrate(
        self, start: CoordinatedState[ModeT], elapsed: float
    ) -> tuple[CoordinatedState[ModeT], IntegrationDiagnostics]:
        mode = start.mode

        def derivative(numeric: NumericState) -> StateDerivative:
            return self._model.derivative(numeric, mode)

        def validator(stage: str, numeric: NumericState) -> None:
            if self._state_validator is not None:
                self._state_validator(stage, CoordinatedState(numeric, mode))

        result = midpoint_step(
            start.numeric,
            elapsed,
            derivative,
            require_positive_mass=self._require_positive_mass,
            prevent_distance_regression=self._prevent_distance_regression,
            distance_tolerance=self._distance_tolerance,
            state_validator=validator if self._state_validator is not None else None,
        )
        return CoordinatedState(result.state, mode), result.diagnostics

    def advance(self, initial: CoordinatedState[ModeT], dt: float) -> CoordinatedStepResult[ModeT]:
        """Build, but never commit, an immutable proposal for ``dt`` seconds."""
        if not isinstance(initial, CoordinatedState):
            raise CoordinatorConfigurationError("initial must be CoordinatedState")
        if not math.isfinite(dt) or dt <= 0.0:
            raise CoordinatorConfigurationError("dt must be finite and greater than zero")
        if self._state_validator is not None:
            self._state_validator("input", initial)

        current = initial
        elapsed_total = 0.0
        remaining = dt
        records: list[EventRecord[ModeT]] = []
        segments: list[SegmentDiagnostics[ModeT]] = []
        suppressed_at_start: set[str] = set()
        zero_progress_events = 0

        while remaining > 0.0:
            if len(segments) >= self._max_internal_segments:
                raise CoordinatorSegmentLimitError(
                    f"external step exceeded {self._max_internal_segments} internal segments"
                )

            segment_start = current
            events = tuple(self._model.events(current.numeric, current.mode))
            event_ids = [event.event_id for event in events]
            if len(event_ids) != len(set(event_ids)):
                raise CoordinatorConfigurationError("event_id values must be unique")

            def state_at_time(
                start: CoordinatedState[ModeT], trial_dt: float
            ) -> CoordinatedState[ModeT]:
                return self._integrate(start, trial_dt)[0]

            try:
                batch = locate_earliest_events(
                    segment_start,
                    remaining,
                    events,
                    state_at_time,
                    time_tolerance=self._time_tolerance,
                    value_tolerance=self._value_tolerance,
                    simultaneous_tolerance=self._simultaneous_tolerance,
                    max_iterations=self._max_event_iterations,
                    scan_subintervals=self._scan_subintervals,
                    suppressed_at_start=suppressed_at_start,
                    zero_time_iterations=zero_progress_events,
                    max_zero_time_iterations=self._max_zero_progress_events,
                )
            except EventIterationLimitError as exc:
                raise CoordinatorZeroProgressError(str(exc)) from exc
            except EventConfigurationError as exc:
                raise CoordinatorConfigurationError(str(exc)) from exc

            if batch is None:
                current, diagnostics = self._integrate(segment_start, remaining)
                segments.append(
                    SegmentDiagnostics(
                        start_time=elapsed_total,
                        effective_dt=remaining,
                        start_state=segment_start,
                        end_state=current,
                        integration=diagnostics,
                    )
                )
                elapsed_total += remaining
                remaining = 0.0
                break

            event_dt = min(max(batch.time, 0.0), remaining)
            diagnostics: IntegrationDiagnostics | None = None
            if event_dt > 0.0:
                _, diagnostics = self._integrate(segment_start, event_dt)
                event_state = batch.state
            else:
                event_state = segment_start

            absolute_occurrences = tuple(
                EventOccurrence(
                    occurrence.event,
                    elapsed_total + event_dt,
                    event_state,
                    occurrence.value,
                )
                for occurrence in batch.occurrences
            )
            candidate, batch_records = apply_events(event_state, absolute_occurrences)
            if self._state_validator is not None:
                try:
                    self._state_validator("event", candidate)
                except Exception as exc:
                    raise CoordinatorEventApplicationError(
                        f"event batch produced an invalid state: {exc}", cause=exc
                    ) from exc

            applied_ids = tuple(record.event_id for record in batch_records)
            segments.append(
                SegmentDiagnostics(
                    start_time=elapsed_total,
                    effective_dt=event_dt,
                    start_state=segment_start,
                    end_state=event_state,
                    integration=diagnostics,
                    event_ids=applied_ids,
                )
            )
            records.extend(batch_records)
            current = candidate
            elapsed_total += event_dt
            remaining = max(0.0, dt - elapsed_total)
            suppressed_at_start = set(applied_ids)

            if event_dt == 0.0:
                zero_progress_events += 1
                if zero_progress_events >= self._max_zero_progress_events:
                    raise CoordinatorZeroProgressError(
                        f"zero-time event handling exceeded "
                        f"{self._max_zero_progress_events} iterations"
                    )
            else:
                zero_progress_events = 0

            if batch.terminal:
                return CoordinatedStepResult(
                    final_state=current,
                    effective_dt=elapsed_total,
                    event_records=tuple(records),
                    segment_diagnostics=tuple(segments),
                    termination="terminal",
                )

        return CoordinatedStepResult(
            final_state=current,
            effective_dt=elapsed_total,
            event_records=tuple(records),
            segment_diagnostics=tuple(segments),
            termination="completed",
        )
