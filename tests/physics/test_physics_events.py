from dataclasses import dataclass

import pytest
from Home.BadaAircraftPerformance.BadaEventsFile import (
    EventConfigurationError,
    EventConvergenceError,
    EventIterationLimitError,
    EventValueError,
    PhysicsEvent,
    locate_earliest_events,
)


@dataclass(frozen=True)
class TrialState:
    position: float
    calls: tuple[float, ...] = ()


def linear_trial(initial, elapsed):
    return TrialState(initial.position + elapsed, initial.calls + (elapsed,))


def test_locates_single_event_without_mutating_input_state():
    initial = TrialState(0.0)
    event = PhysicsEvent("target", lambda state: state.position - 0.3)

    batch = locate_earliest_events(initial, 1.0, [event], linear_trial)

    assert batch is not None
    assert batch.time == pytest.approx(0.3, abs=1.0e-6)
    assert batch.state.position == pytest.approx(0.3, abs=1.0e-6)
    occurrence = batch.occurrences[0]
    assert occurrence.state == batch.state
    assert occurrence.value == event.value(occurrence.state)
    assert initial == TrialState(0.0)


def test_multiple_events_return_only_the_earliest():
    events = [
        PhysicsEvent("later", lambda state: state.position - 0.8),
        PhysicsEvent("earlier", lambda state: state.position - 0.2),
    ]
    batch = locate_earliest_events(TrialState(0.0), 1.0, events, linear_trial)
    assert batch is not None
    assert [occurrence.event.name for occurrence in batch.occurrences] == ["earlier"]
    assert batch.time == pytest.approx(0.2, abs=1.0e-6)


def test_direction_filters_crossings():
    rising = PhysicsEvent("rising", lambda state: state.position - 0.5, direction=1)
    wrong = PhysicsEvent("wrong", lambda state: state.position - 0.5, direction=-1)
    falling = PhysicsEvent("falling", lambda state: 0.5 - state.position, direction=-1)

    batch = locate_earliest_events(TrialState(0.0), 1.0, [wrong, rising, falling], linear_trial)
    assert batch is not None
    assert [item.event.name for item in batch.occurrences] == ["falling", "rising"]


def test_simultaneous_events_are_stably_sorted_by_priority_then_name():
    events = [
        PhysicsEvent("zulu", lambda state: state.position - 0.5, priority=20),
        PhysicsEvent("bravo", lambda state: state.position - 0.5, priority=10),
        PhysicsEvent("alpha", lambda state: state.position - 0.5, priority=10, terminal=True),
    ]
    batch = locate_earliest_events(TrialState(0.0), 1.0, events, linear_trial)
    assert batch is not None
    assert [item.event.name for item in batch.occurrences] == ["alpha", "bravo", "zulu"]
    assert batch.terminal is True


@pytest.mark.parametrize(("target", "expected"), [(0.0, 0.0), (1.0, 1.0)])
def test_endpoint_events_are_detected(target, expected):
    event = PhysicsEvent("endpoint", lambda state: state.position - target)
    batch = locate_earliest_events(TrialState(0.0), 1.0, [event], linear_trial)
    assert batch is not None
    assert batch.time == expected


def test_no_event_returns_none():
    event = PhysicsEvent("outside", lambda state: state.position - 2.0)
    assert locate_earliest_events(TrialState(0.0), 1.0, [event], linear_trial) is None


def test_time_tolerance_converges_when_value_tolerance_is_unreachable():
    def quadratic_trial(initial, elapsed):
        return TrialState(initial.position + elapsed**2, initial.calls + (elapsed,))

    event = PhysicsEvent("scaled", lambda state: 1.0e20 * (state.position - 0.2))

    batch = locate_earliest_events(
        TrialState(0.0),
        1.0,
        [event],
        quadratic_trial,
        time_tolerance=1.0e-6,
        value_tolerance=1.0e-12,
    )

    assert batch is not None
    assert abs(batch.time - 0.2**0.5) <= 1.0e-6
    occurrence = batch.occurrences[0]
    assert occurrence.time == batch.time
    assert occurrence.state == batch.state
    assert occurrence.value == event.value(occurrence.state)


@pytest.mark.parametrize(
    ("direction", "value", "feasible"),
    [
        (1, lambda state: state.position - 0.7, lambda residual: residual <= 0.0),
        (-1, lambda state: 0.7 - state.position, lambda residual: residual >= 0.0),
    ],
)
def test_directional_bisection_returns_pre_crossing_feasible_side(
    direction, value, feasible
):
    event = PhysicsEvent("terminal", value, direction=direction, terminal=True)

    batch = locate_earliest_events(
        TrialState(0.0),
        1.0,
        [event],
        linear_trial,
        time_tolerance=0.1,
        value_tolerance=0.1,
        scan_subintervals=1,
    )

    assert batch is not None
    occurrence = batch.occurrences[0]
    assert feasible(occurrence.value)
    assert occurrence.value == event.value(occurrence.state)
    assert occurrence.state == batch.state


def test_directionless_bisection_returns_nearest_bracket_side():
    event = PhysicsEvent("nearest", lambda state: state.position**2 - 0.1)

    batch = locate_earliest_events(
        TrialState(0.0),
        1.0,
        [event],
        linear_trial,
        time_tolerance=0.1,
        value_tolerance=0.0,
        scan_subintervals=1,
    )

    assert batch is not None
    assert batch.time == pytest.approx(0.3125)
    assert abs(batch.occurrences[0].value) < abs(0.375**2 - 0.1)


def test_non_convergence_raises_typed_error_when_time_tolerance_is_not_met():
    event = PhysicsEvent("target", lambda state: state.position - 0.3)
    with pytest.raises(EventConvergenceError, match="did not converge"):
        locate_earliest_events(
            TrialState(0.0),
            1.0,
            [event],
            linear_trial,
            time_tolerance=1.0e-12,
            value_tolerance=0.0,
            max_iterations=1,
        )


def test_repeated_zero_time_events_have_an_explicit_iteration_guard():
    event = PhysicsEvent("stuck", lambda state: state.position)
    with pytest.raises(EventIterationLimitError, match="zero-time"):
        locate_earliest_events(
            TrialState(0.0),
            1.0,
            [event],
            linear_trial,
            zero_time_iterations=3,
            max_zero_time_iterations=3,
        )


def test_scan_finds_first_rising_root_among_three():
    event = PhysicsEvent(
        "multi",
        lambda state: (state.position - 0.2) * (state.position - 0.5) * (state.position - 0.8),
        direction=1,
    )
    batch = locate_earliest_events(TrialState(0.0), 1.0, [event], linear_trial)
    assert batch is not None
    assert batch.time == pytest.approx(0.2, abs=1.0e-6)


def test_scan_detects_even_number_of_roots_with_equal_endpoint_signs():
    event = PhysicsEvent("two", lambda state: (state.position - 0.2) * (state.position - 0.8))
    batch = locate_earliest_events(TrialState(0.0), 1.0, [event], linear_trial)
    assert batch is not None
    assert batch.time == pytest.approx(0.2, abs=1.0e-6)


def test_scan_subintervals_must_be_positive_integer():
    event = PhysicsEvent("target", lambda state: state.position - 0.3)
    with pytest.raises(ValueError, match="scan_subintervals"):
        locate_earliest_events(TrialState(0.0), 1.0, [event], linear_trial, scan_subintervals=0)


def test_handled_start_event_rearms_after_leaving_zero_band():
    event = PhysicsEvent("boundary", lambda state: (state.position - 1.0) * (state.position - 1.5))
    at_step_tail = TrialState(1.0)
    assert (
        locate_earliest_events(
            at_step_tail,
            0.25,
            [event],
            linear_trial,
            handled_event_names={"boundary"},
        )
        is None
    )
    batch = locate_earliest_events(
        at_step_tail,
        1.0,
        [event],
        linear_trial,
        handled_event_names={"boundary"},
    )
    assert batch is not None
    assert batch.time == pytest.approx(0.5, abs=1.0e-6)


def test_simultaneous_tolerance_does_not_pull_later_root_early():
    events = [
        PhysicsEvent("early", lambda state: state.position - 0.2),
        PhysicsEvent("later", lambda state: state.position - 0.2000005),
    ]
    batch = locate_earliest_events(
        TrialState(0.0),
        1.0,
        events,
        linear_trial,
        simultaneous_tolerance=1.0e-5,
        value_tolerance=1.0e-10,
    )
    assert batch is not None
    assert [occurrence.event.name for occurrence in batch.occurrences] == ["early"]


@pytest.mark.parametrize("bad_value", [None, "not-a-number"])
def test_invalid_event_values_are_wrapped_with_cause(bad_value):
    event = PhysicsEvent("bad", lambda _: bad_value)
    with pytest.raises(EventValueError) as exc_info:
        locate_earliest_events(TrialState(0.0), 1.0, [event], linear_trial)
    assert isinstance(exc_info.value.__cause__, (TypeError, ValueError))


def test_direction_at_start_requires_motion_in_requested_direction():
    rising = PhysicsEvent("rising", lambda state: state.position, direction=1)
    falling = PhysicsEvent("falling", lambda state: state.position, direction=-1)
    batch = locate_earliest_events(TrialState(0.0), 1.0, [falling, rising], linear_trial)
    assert batch is not None
    assert [occurrence.event.name for occurrence in batch.occurrences] == ["rising"]


@pytest.mark.parametrize("direction", [-1, 1])
def test_directional_grid_zero_requires_a_true_crossing(direction):
    event = PhysicsEvent(
        "tangent",
        lambda state: (state.position - 0.5) ** 2,
        direction=direction,
    )

    assert (
        locate_earliest_events(TrialState(0.0), 1.0, [event], linear_trial, scan_subintervals=2)
        is None
    )


def test_directionless_event_counts_a_tangent_zero_contact():
    event = PhysicsEvent("tangent", lambda state: (state.position - 0.5) ** 2)

    batch = locate_earliest_events(TrialState(0.0), 1.0, [event], linear_trial, scan_subintervals=2)

    assert batch is not None
    assert batch.time == 0.5


def test_invalid_earliest_direction_anchor_advances_to_next_valid_root():
    tangent = PhysicsEvent(
        "tangent",
        lambda state: (state.position - 0.25) ** 2,
        direction=1,
    )
    crossing = PhysicsEvent("crossing", lambda state: state.position - 0.75, direction=1)

    batch = locate_earliest_events(
        TrialState(0.0),
        1.0,
        [tangent, crossing],
        linear_trial,
        scan_subintervals=4,
    )

    assert batch is not None
    assert batch.time == 0.75
    assert [occurrence.event.event_id for occurrence in batch.occurrences] == ["crossing"]


def test_same_name_distinct_ids_are_suppressed_independently():
    events = [
        PhysicsEvent("boundary", lambda state: state.position, event_id="first"),
        PhysicsEvent("boundary", lambda state: state.position, event_id="second"),
    ]

    batch = locate_earliest_events(
        TrialState(0.0),
        1.0,
        events,
        linear_trial,
        suppressed_at_start={"first"},
    )

    assert batch is not None
    assert [occurrence.event.event_id for occurrence in batch.occurrences] == ["second"]


def test_duplicate_event_ids_are_rejected():
    events = [
        PhysicsEvent("one", lambda state: state.position, event_id="duplicate"),
        PhysicsEvent("two", lambda state: state.position, event_id="duplicate"),
    ]

    with pytest.raises(EventConfigurationError, match="event_id.*unique"):
        locate_earliest_events(TrialState(0.0), 1.0, events, linear_trial)


def test_ambiguous_handled_name_alias_is_rejected():
    events = [
        PhysicsEvent("same", lambda state: state.position, event_id="one"),
        PhysicsEvent("same", lambda state: state.position, event_id="two"),
    ]

    with pytest.raises(EventConfigurationError, match="ambiguous"):
        locate_earliest_events(
            TrialState(0.0),
            1.0,
            events,
            linear_trial,
            handled_event_names={"same"},
        )


def test_scan_grid_states_are_shared_across_events():
    calls = []

    def counted_trial(initial, elapsed):
        calls.append(elapsed)
        return TrialState(initial.position + elapsed)

    events = [
        PhysicsEvent(f"outside-{index}", lambda state, index=index: state.position + index + 1.0)
        for index in range(10)
    ]

    assert (
        locate_earliest_events(TrialState(0.0), 1.0, events, counted_trial, scan_subintervals=64)
        is None
    )
    assert len(calls) <= 65


def test_event_callable_error_identifies_event_id():
    event = PhysicsEvent("bad", lambda _: None, event_id="bad-token")

    with pytest.raises(EventValueError, match="bad-token"):
        locate_earliest_events(TrialState(0.0), 1.0, [event], linear_trial)


def test_only_invalid_direction_anchor_returns_none():
    event = PhysicsEvent("tangent", lambda state: (state.position - 0.5) ** 2, direction=-1)

    assert (
        locate_earliest_events(TrialState(0.0), 1.0, [event], linear_trial, scan_subintervals=2)
        is None
    )


def test_same_name_distinct_ids_can_be_simultaneous():
    events = [
        PhysicsEvent("limit", lambda state: state.position - 0.5, event_id="altitude"),
        PhysicsEvent("limit", lambda state: state.position - 0.5, event_id="speed"),
    ]

    batch = locate_earliest_events(TrialState(0.0), 1.0, events, linear_trial)

    assert batch is not None
    assert {occurrence.event.event_id for occurrence in batch.occurrences} == {
        "altitude",
        "speed",
    }


def test_suppressed_event_id_rearms_after_leaving_zero_band():
    event = PhysicsEvent(
        "boundary",
        lambda state: (state.position - 1.0) * (state.position - 1.5),
        event_id="boundary-id",
    )

    batch = locate_earliest_events(
        TrialState(1.0),
        1.0,
        [event],
        linear_trial,
        suppressed_at_start={"boundary-id"},
    )

    assert batch is not None
    assert batch.time == pytest.approx(0.5, abs=1.0e-6)


def test_directed_crossing_survives_value_tolerance_larger_than_tiny_probe_slope():
    event = PhysicsEvent("slow-rise", lambda state: state.position - 0.5, direction=1)

    batch = locate_earliest_events(
        TrialState(0.0), 1.0, [event], linear_trial,
        time_tolerance=1e-6, value_tolerance=0.1, scan_subintervals=32,
    )

    assert batch is not None
    assert batch.time == pytest.approx(0.5, abs=0.1)


@pytest.mark.parametrize(("target", "expected"), [(0.0, 0.0), (1.0, 1.0), (0.5, 0.5)])
def test_directed_exact_zero_accepts_tiny_same_direction_neighbors(target, expected):
    event = PhysicsEvent(
        "slow", lambda state: 1.0e-9 * (state.position - target), direction=1
    )

    batch = locate_earliest_events(
        TrialState(0.0), 1.0, [event], linear_trial,
        value_tolerance=1.0e-6, scan_subintervals=2,
    )

    assert batch is not None
    assert batch.time == expected


def test_suppressed_directed_start_zero_does_not_repeat_before_rearming():
    event = PhysicsEvent("slow", lambda state: 1.0e-9 * state.position, direction=1)

    assert locate_earliest_events(
        TrialState(0.0), 1.0, [event], linear_trial, value_tolerance=1.0e-6,
        suppressed_at_start={"slow"},
    ) is None


def test_directed_event_accepts_exact_sampled_endpoint_contact():
    event = PhysicsEvent(
        "endpoint", lambda state: state.position - 1.0, direction=1
    )

    batch = locate_earliest_events(
        TrialState(0.0), 1.0, [event], linear_trial, scan_subintervals=4
    )

    assert batch is not None
    assert batch.time == pytest.approx(1.0)
    assert batch.occurrences[0].value == 0.0
