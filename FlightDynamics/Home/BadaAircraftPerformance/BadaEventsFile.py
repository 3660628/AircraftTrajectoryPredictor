"""Pure event-location primitives for corrected flight-dynamics kernels."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Collection, Generic, Protocol, TypeVar

StateT = TypeVar("StateT")


class EventError(RuntimeError):
    """Base class for event-location failures."""


class EventConfigurationError(EventError, ValueError):
    """An event or locator option is invalid."""


class EventConvergenceError(EventError):
    """An event bracket could not be reduced to the requested tolerance."""


class EventIterationLimitError(EventError):
    """Repeated zero-time handling exceeded its explicit safety limit."""


class EventValueError(EventError, ValueError):
    """An event predicate returned an invalid or non-finite value."""


class StateAtTime(Protocol[StateT]):
    """Return a trial state at elapsed time without mutating the input state."""

    def __call__(self, initial_state: StateT, elapsed: float) -> StateT: ...


@dataclass(frozen=True, slots=True)
class PhysicsEvent(Generic[StateT]):
    """A scalar zero-contact definition independent of any BADA object.

    ``direction == 0`` accepts any zero contact, including a tangency. Directed
    events require a genuine crossing in the requested direction. When bisection
    stops short of an exact zero, directed events return the pre-crossing feasible
    side: non-positive for ``direction == 1`` and non-negative for ``direction == -1``.
    """

    name: str
    value: Callable[[StateT], float]
    direction: int = 0
    priority: int = 0
    terminal: bool = False
    apply: Callable[[StateT], StateT] | None = None
    event_id: str | None = None

    def __post_init__(self) -> None:
        if not self.name:
            raise EventConfigurationError("event name must not be empty")
        if self.direction not in (-1, 0, 1):
            raise EventConfigurationError("event direction must be -1, 0, or 1")
        if self.event_id is None:
            object.__setattr__(self, "event_id", self.name)
        elif not self.event_id:
            raise EventConfigurationError("event_id must not be empty")


@dataclass(frozen=True, slots=True)
class EventOccurrence(Generic[StateT]):
    """One located event and its immutable trial state."""

    event: PhysicsEvent[StateT]
    time: float
    state: StateT
    value: float


@dataclass(frozen=True, slots=True)
class EventBatch(Generic[StateT]):
    """The earliest event time and all simultaneous events in priority order."""

    time: float
    state: StateT
    occurrences: tuple[EventOccurrence[StateT], ...]

    @property
    def terminal(self) -> bool:
        return any(occurrence.event.terminal for occurrence in self.occurrences)


def _event_value(event: PhysicsEvent[StateT], state: StateT) -> float:
    try:
        value = float(event.value(state))
    except (TypeError, ValueError) as exc:
        raise EventValueError(
            f"event {event.name!r} ({event.event_id!r}) returned an invalid value"
        ) from exc
    if not math.isfinite(value):
        raise EventValueError(
            f"event {event.name!r} ({event.event_id!r}) returned a non-finite value"
        )
    return value


def _directed_crossing(left: float, right: float, direction: int, tolerance: float) -> bool:
    del tolerance
    if direction == 1:
        return left <= 0.0 and right >= 0.0 and left < right
    if direction == -1:
        return left >= 0.0 and right <= 0.0 and left > right
    return True


def _bisect_bracket(
    event: PhysicsEvent[StateT],
    initial_state: StateT,
    state_at_time: StateAtTime[StateT],
    low_time: float,
    high_time: float,
    low_value: float,
    high_value: float,
    *,
    time_tolerance: float,
    value_tolerance: float,
    max_iterations: int,
) -> EventOccurrence[StateT]:
    def bracket_result() -> EventOccurrence[StateT]:
        if event.direction == 1:
            result_time = low_time if low_value <= 0.0 else high_time
        elif event.direction == -1:
            result_time = low_time if low_value >= 0.0 else high_time
        else:
            result_time = low_time if abs(low_value) <= abs(high_value) else high_time
        result_state = state_at_time(initial_state, result_time)
        result_value = _event_value(event, result_state)
        return EventOccurrence(event, result_time, result_state, result_value)

    for _ in range(max_iterations):
        if high_time - low_time <= time_tolerance:
            return bracket_result()

        mid_time = 0.5 * (low_time + high_time)
        mid_state = state_at_time(initial_state, mid_time)
        mid_value = _event_value(event, mid_state)
        if mid_value == 0.0:
            return EventOccurrence(event, mid_time, mid_state, mid_value)
        if (low_value < 0.0) == (mid_value < 0.0):
            low_time, low_value = mid_time, mid_value
        else:
            high_time, high_value = mid_time, mid_value

        value_converged = abs(mid_value) <= value_tolerance
        feasible_side = (
            event.direction == 0
            or (event.direction == 1 and mid_value <= 0.0)
            or (event.direction == -1 and mid_value >= 0.0)
        )
        if value_converged and feasible_side:
            return EventOccurrence(event, mid_time, mid_state, mid_value)
        if high_time - low_time <= time_tolerance:
            return bracket_result()

    raise EventConvergenceError(
        f"event {event.name!r} did not converge in {max_iterations} iterations"
    )


def _locate_one(
    event: PhysicsEvent[StateT],
    initial_state: StateT,
    times: tuple[float, ...],
    states: tuple[StateT, ...],
    state_at_time: StateAtTime[StateT],
    *,
    time_tolerance: float,
    value_tolerance: float,
    max_iterations: int,
    suppressed_at_start: bool,
) -> EventOccurrence[StateT] | None:
    values = tuple(_event_value(event, state) for state in states)
    count = len(values)
    index = 0

    if suppressed_at_start and abs(values[0]) <= value_tolerance:
        while index < count and (
            abs(values[index]) <= value_tolerance
            if event.direction == 0 else values[index] == 0.0
        ):
            index += 1
        if index == count:
            return None

    while index < count:
        value = values[index]
        if (event.direction == 0 and abs(value) <= value_tolerance) or (
            event.direction != 0 and value == 0.0
        ):
            zero_start = index
            while index + 1 < count and (
                (event.direction == 0 and abs(values[index + 1]) <= value_tolerance)
                or (event.direction != 0 and values[index + 1] == 0.0)
            ):
                index += 1
            zero_end = index
            left = values[zero_start - 1] if zero_start > 0 else None
            right = values[zero_end + 1] if zero_end + 1 < count else None
            accepted = event.direction == 0
            if event.direction != 0:
                if left is not None and right is not None:
                    accepted = _directed_crossing(left, right, event.direction, value_tolerance)
                elif left is None and right is not None:
                    accepted = (event.direction == 1 and right > 0.0) or (
                        event.direction == -1 and right < 0.0
                    )
                elif left is not None:
                    accepted = (event.direction == 1 and left < 0.0) or (
                        event.direction == -1 and left > 0.0
                    )
            if accepted:
                return EventOccurrence(
                    event, times[zero_start], states[zero_start], values[zero_start]
                )
            index += 1
            continue

        if index + 1 < count:
            next_value = values[index + 1]
            if value * next_value < 0.0 and _directed_crossing(
                value, next_value, event.direction, value_tolerance
            ):
                return _bisect_bracket(
                    event,
                    initial_state,
                    state_at_time,
                    times[index],
                    times[index + 1],
                    value,
                    next_value,
                    time_tolerance=time_tolerance,
                    value_tolerance=value_tolerance,
                    max_iterations=max_iterations,
                )
        index += 1
    return None


def _direction_valid_at_time(
    event: PhysicsEvent[StateT],
    initial_state: StateT,
    dt: float,
    event_time: float,
    state_at_time: StateAtTime[StateT],
    time_tolerance: float,
    value_tolerance: float,
) -> bool:
    if event.direction == 0:
        return True
    probe = min(max(time_tolerance * 2.0, dt * 1.0e-7), dt / 2.0)
    for _ in range(32):
        low_time = max(0.0, event_time - probe)
        high_time = min(dt, event_time + probe)
        if low_time == high_time:
            return False
        low_state = initial_state if low_time == 0.0 else state_at_time(initial_state, low_time)
        high_state = state_at_time(initial_state, high_time)
        low_value = _event_value(event, low_state)
        high_value = _event_value(event, high_state)
        if event_time == 0.0:
            if (event.direction == 1 and high_value > 0.0) or (
                event.direction == -1 and high_value < 0.0
            ):
                return True
        elif event_time == dt:
            if (event.direction == 1 and low_value < 0.0) or (
                event.direction == -1 and low_value > 0.0
            ):
                return True
        elif _directed_crossing(low_value, high_value, event.direction, value_tolerance):
            return True
        if low_time == 0.0 and high_time == dt:
            return False
        probe = min(dt, probe * 2.0)
    return False


def _resolve_name_aliases(
    events: Collection[PhysicsEvent[StateT]], names: Collection[str]
) -> set[str]:
    resolved: set[str] = set()
    for name in names:
        matches = [event.event_id for event in events if event.name == name]
        if len(matches) > 1:
            raise EventConfigurationError(f"handled event name {name!r} is ambiguous; use event_id")
        if matches:
            resolved.add(matches[0])
    return resolved


def locate_earliest_events(
    initial_state: StateT,
    dt: float,
    events: tuple[PhysicsEvent[StateT], ...] | list[PhysicsEvent[StateT]],
    state_at_time: StateAtTime[StateT],
    *,
    time_tolerance: float = 1.0e-6,
    value_tolerance: float = 1.0e-12,
    simultaneous_tolerance: float | None = None,
    max_iterations: int = 100,
    scan_subintervals: int = 64,
    suppressed_at_start: Collection[str] = (),
    handled_event_names: Collection[str] = (),
    zero_time_iterations: int = 0,
    max_zero_time_iterations: int = 8,
) -> EventBatch[StateT] | None:
    """Locate the earliest sampled zero contact in ``[0, dt]``.

    Event identities must be unique. ``suppressed_at_start`` contains event IDs.
    ``handled_event_names`` remains as a deprecated name alias and rejects
    ambiguous names. Directionless events include tangencies; directed events
    require a genuine sign crossing.
    """
    if not math.isfinite(dt) or dt <= 0.0:
        raise EventConfigurationError("dt must be finite and greater than zero")
    if not math.isfinite(time_tolerance) or time_tolerance <= 0.0:
        raise EventConfigurationError("time_tolerance must be finite and positive")
    if not math.isfinite(value_tolerance) or value_tolerance < 0.0:
        raise EventConfigurationError("value_tolerance must be finite and non-negative")
    simultaneous = time_tolerance if simultaneous_tolerance is None else simultaneous_tolerance
    if not math.isfinite(simultaneous) or simultaneous < 0.0:
        raise EventConfigurationError("simultaneous_tolerance must be finite and non-negative")
    if (
        not isinstance(scan_subintervals, int)
        or isinstance(scan_subintervals, bool)
        or scan_subintervals <= 0
    ):
        raise EventConfigurationError("scan_subintervals must be a positive integer")
    if max_iterations <= 0 or max_zero_time_iterations <= 0 or zero_time_iterations < 0:
        raise EventConfigurationError("iteration limits must be positive")

    event_ids = [event.event_id for event in events]
    if len(event_ids) != len(set(event_ids)):
        raise EventConfigurationError("event_id values must be unique")
    suppressed = set(suppressed_at_start) | _resolve_name_aliases(events, handled_event_names)

    times = tuple(dt * index / scan_subintervals for index in range(scan_subintervals + 1))
    states = (initial_state,) + tuple(state_at_time(initial_state, time) for time in times[1:])
    occurrences = [
        occurrence
        for event in events
        if (
            occurrence := _locate_one(
                event,
                initial_state,
                times,
                states,
                state_at_time,
                time_tolerance=time_tolerance,
                value_tolerance=value_tolerance,
                max_iterations=max_iterations,
                suppressed_at_start=event.event_id in suppressed,
            )
        )
        is not None
    ]

    while occurrences:
        earliest = min(occurrences, key=lambda occurrence: occurrence.time)
        earliest_time = earliest.time
        if earliest_time <= time_tolerance and zero_time_iterations >= max_zero_time_iterations:
            raise EventIterationLimitError(
                f"zero-time event handling exceeded {max_zero_time_iterations} iterations"
            )

        event_state = (
            initial_state if earliest_time == 0.0 else state_at_time(initial_state, earliest_time)
        )
        simultaneous_occurrences = []
        for occurrence in occurrences:
            if abs(occurrence.time - earliest_time) > simultaneous:
                continue
            value = _event_value(occurrence.event, event_state)
            if occurrence is not earliest and abs(value) > value_tolerance:
                continue
            if not _direction_valid_at_time(
                occurrence.event,
                initial_state,
                dt,
                earliest_time,
                state_at_time,
                time_tolerance,
                value_tolerance,
            ):
                continue
            simultaneous_occurrences.append(
                EventOccurrence(occurrence.event, earliest_time, event_state, value)
            )

        normalized = tuple(
            sorted(
                simultaneous_occurrences,
                key=lambda occurrence: (
                    occurrence.event.priority,
                    occurrence.event.name,
                    occurrence.event.event_id,
                ),
            )
        )
        if normalized:
            return EventBatch(earliest_time, event_state, normalized)
        occurrences = [
            occurrence
            for occurrence in occurrences
            if abs(occurrence.time - earliest_time) > simultaneous
        ]
    return None
