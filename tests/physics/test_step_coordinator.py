import math
from dataclasses import FrozenInstanceError

import pytest
from Home.BadaAircraftPerformance.BadaEventsFile import PhysicsEvent
from Home.BadaAircraftPerformance.BadaIntegratorFile import NumericState, StateDerivative
from Home.BadaAircraftPerformance.BadaStepCoordinatorFile import (
    BadaStepCoordinator,
    CoordinatedState,
    CoordinatorConfigurationError,
    CoordinatorEventApplicationError,
    CoordinatorSegmentLimitError,
    CoordinatorZeroProgressError,
)


def state(altitude=0.0, mode="first"):
    return CoordinatedState(NumericState(altitude, 0.0, 0.0, 1.0), mode)


class Model:
    def __init__(self, derivative, events=lambda _numeric, _mode: ()):
        self._derivative = derivative
        self._events = events
        self.calls = []

    def derivative(self, numeric, mode):
        self.calls.append((numeric, mode))
        return self._derivative(numeric, mode)

    def events(self, numeric, mode):
        return self._events(numeric, mode)


def coordinator(model, **kwargs):
    return BadaStepCoordinator(
        model,
        require_positive_mass=False,
        prevent_distance_regression=False,
        **kwargs,
    )


def altitude_rate(rate):
    return lambda _numeric, _mode: StateDerivative(rate, 0.0, 0.0, 0.0)


def test_no_event_uses_midpoint_and_returns_diagnostics_without_commit():
    initial = state(1.0)
    model = Model(lambda numeric, _mode: StateDerivative(numeric.altitude, 0.0, 0.0, 0.0))

    result = coordinator(model).advance(initial, 0.5)

    assert result.final_state.numeric.altitude == pytest.approx(1.625)
    assert result.effective_dt == 0.5
    assert result.termination == "completed"
    assert result.event_records == ()
    assert len(result.segment_diagnostics) == 1
    assert result.segment_diagnostics[0].integration.k1.altitude == 1.0
    assert result.segment_diagnostics[0].integration.k2.altitude == 1.25
    assert initial == state(1.0)
    with pytest.raises(FrozenInstanceError):
        result.final_state.mode = "changed"


def test_phase_transition_splits_step_and_recomputes_derivatives_in_new_mode():
    def events(_numeric, mode):
        if mode != "first":
            return ()
        return (
            PhysicsEvent(
                "transition",
                lambda snapshot: snapshot.numeric.altitude - 0.5,
                direction=1,
                apply=lambda snapshot: CoordinatedState(snapshot.numeric, "second"),
            ),
        )

    model = Model(
        lambda _numeric, mode: StateDerivative(1.0 if mode == "first" else 2.0, 0, 0, 0),
        events,
    )
    result = coordinator(model).advance(state(), 1.0)

    assert result.final_state.mode == "second"
    assert result.final_state.numeric.altitude == pytest.approx(1.5, abs=2e-6)
    assert [segment.effective_dt for segment in result.segment_diagnostics] == pytest.approx(
        [0.5, 0.5], abs=2e-6
    )
    assert {mode for _, mode in model.calls} == {"first", "second"}


def test_simultaneous_events_apply_by_priority_to_local_candidate():
    def events(_numeric, mode):
        if mode != "start":
            return ()
        def at_one(snapshot):
            return snapshot.numeric.altitude - 1.0

        return (
            PhysicsEvent(
                "later-priority",
                at_one,
                priority=20,
                apply=lambda snapshot: CoordinatedState(snapshot.numeric, snapshot.mode + "-B"),
            ),
            PhysicsEvent(
                "earlier-priority",
                at_one,
                priority=10,
                apply=lambda snapshot: CoordinatedState(snapshot.numeric, snapshot.mode + "-A"),
            ),
        )

    result = coordinator(Model(altitude_rate(1.0), events)).advance(state(mode="start"), 2.0)

    assert result.final_state.mode == "start-A-B"
    assert [record.name for record in result.event_records] == [
        "earlier-priority",
        "later-priority",
    ]
    assert result.event_records[1].state_before.mode == "start-A"


def test_terminal_event_stops_before_requested_dt():
    event = PhysicsEvent(
        "ground",
        lambda snapshot: snapshot.numeric.altitude - 0.25,
        direction=1,
        terminal=True,
    )
    result = coordinator(Model(altitude_rate(1.0), lambda *_: (event,))).advance(state(), 1.0)

    assert result.termination == "terminal"
    assert result.effective_dt == pytest.approx(0.25, abs=2e-6)
    assert result.effective_dt < 1.0
    assert result.final_state.numeric.altitude == pytest.approx(0.25, abs=2e-6)


def test_multiple_events_are_processed_across_remaining_time():
    def events(_numeric, mode):
        transitions = {
            "first": (0.25, "second"),
            "second": (0.75, "third"),
        }
        if mode not in transitions:
            return ()
        target, next_mode = transitions[mode]
        return (
            PhysicsEvent(
                mode,
                lambda snapshot, target=target: snapshot.numeric.altitude - target,
                direction=1,
                apply=lambda snapshot, next_mode=next_mode: CoordinatedState(
                    snapshot.numeric, next_mode
                ),
            ),
        )

    result = coordinator(Model(altitude_rate(1.0), events)).advance(state(), 1.0)

    assert [record.event_id for record in result.event_records] == ["first", "second"]
    assert result.final_state.mode == "third"
    assert result.final_state.numeric.altitude == pytest.approx(1.0, abs=3e-6)
    assert sum(item.effective_dt for item in result.segment_diagnostics) == pytest.approx(1.0)


def test_zero_time_event_is_suppressed_after_one_application():
    event = PhysicsEvent(
        "start",
        lambda snapshot: snapshot.numeric.altitude,
        apply=lambda snapshot: CoordinatedState(snapshot.numeric, "after"),
        event_id="start-id",
    )
    model = Model(altitude_rate(1.0), lambda *_: (event,))

    result = coordinator(model).advance(state(), 1.0)

    assert [record.event_id for record in result.event_records] == ["start-id"]
    assert result.final_state.mode == "after"
    assert result.effective_dt == pytest.approx(1.0)


def test_event_reducer_failure_is_atomic_and_preserves_input():
    initial = state(mode="original")

    def fail(_snapshot):
        raise LookupError("boom")

    events = (
        PhysicsEvent(
            "first",
            lambda snapshot: snapshot.numeric.altitude - 0.5,
            apply=lambda snapshot: CoordinatedState(snapshot.numeric, "partially-changed"),
            priority=1,
        ),
        PhysicsEvent(
            "second",
            lambda snapshot: snapshot.numeric.altitude - 0.5,
            apply=fail,
            priority=2,
        ),
    )
    with pytest.raises(CoordinatorEventApplicationError, match="second") as exc_info:
        coordinator(Model(altitude_rate(1.0), lambda *_: events)).advance(initial, 1.0)

    assert isinstance(exc_info.value.__cause__, LookupError)
    assert initial == state(mode="original")


def test_duplicate_ids_and_zero_progress_loop_fail_with_typed_errors():
    duplicates = (
        PhysicsEvent("one", lambda snapshot: snapshot.numeric.altitude, event_id="same"),
        PhysicsEvent("two", lambda snapshot: snapshot.numeric.altitude, event_id="same"),
    )
    with pytest.raises(CoordinatorConfigurationError, match="unique"):
        coordinator(Model(altitude_rate(0.0), lambda *_: duplicates)).advance(state(), 1.0)

    counter = 0

    def alternating_events(_numeric, _mode):
        nonlocal counter
        counter += 1
        event_id = f"stuck-{counter}"
        return (PhysicsEvent(event_id, lambda snapshot: snapshot.numeric.altitude),)

    with pytest.raises(CoordinatorZeroProgressError, match="zero-time"):
        coordinator(
            Model(altitude_rate(0.0), alternating_events), max_zero_progress_events=3
        ).advance(state(), 1.0)


def test_max_internal_segments_has_typed_failure():
    event = PhysicsEvent(
        "transition",
        lambda snapshot: snapshot.numeric.altitude - 0.5,
        direction=1,
        apply=lambda snapshot: CoordinatedState(snapshot.numeric, "next"),
    )
    with pytest.raises(CoordinatorSegmentLimitError, match="internal segments"):
        coordinator(
            Model(altitude_rate(1.0), lambda numeric, mode: (event,) if mode == "first" else ()),
            max_internal_segments=1,
        ).advance(state(), 1.0)


def test_validator_sees_midpoint_output_and_post_event_state():
    seen = []

    def validator(stage, snapshot):
        seen.append((stage, snapshot.mode, snapshot.numeric.altitude))
        if stage == "event" and snapshot.mode != "valid":
            raise ValueError("invalid mode")

    event = PhysicsEvent(
        "transition",
        lambda snapshot: snapshot.numeric.altitude - 0.5,
        direction=1,
        apply=lambda snapshot: CoordinatedState(snapshot.numeric, "valid"),
    )
    coordinator(
        Model(altitude_rate(1.0), lambda _numeric, mode: (event,) if mode == "first" else ()),
        state_validator=validator,
    ).advance(state(), 1.0)

    stages = {stage for stage, _, _ in seen}
    assert {"input", "midpoint", "output", "event"} <= stages
    assert ("event", "valid", pytest.approx(0.5, abs=2e-6)) in seen


def test_validator_failure_after_event_is_transactional():
    initial = state()
    event = PhysicsEvent(
        "bad",
        lambda snapshot: snapshot.numeric.altitude - 0.5,
        apply=lambda snapshot: CoordinatedState(snapshot.numeric, "invalid"),
    )

    def validator(stage, snapshot):
        if stage == "event" and snapshot.mode == "invalid":
            raise ValueError("rejected")

    with pytest.raises(CoordinatorEventApplicationError, match="rejected") as caught:
        coordinator(
            Model(altitude_rate(1.0), lambda *_: (event,)), state_validator=validator
        ).advance(initial, 1.0)
    assert isinstance(caught.value.__cause__, ValueError)
    assert initial == state()


def _solve_exponential(step, with_phase_event=False):
    current = state(1.0)

    def events(_numeric, mode):
        if not with_phase_event or mode != "first":
            return ()
        return (
            PhysicsEvent(
                "fixed-time-via-distance",
                lambda snapshot: snapshot.numeric.distance - 0.5,
                direction=1,
                apply=lambda snapshot: CoordinatedState(snapshot.numeric, "second"),
            ),
        )

    model = Model(
        lambda numeric, _mode: StateDerivative(numeric.altitude, 0.0, 1.0, 0.0), events
    )
    engine = coordinator(model)
    for _ in range(round(1.0 / step)):
        current = engine.advance(current, step).final_state
    return current.numeric.altitude


@pytest.mark.parametrize("with_phase_event", [False, True])
def test_second_order_convergence_with_and_without_fixed_time_phase_event(with_phase_event):
    coarse_error = abs(_solve_exponential(0.125, with_phase_event) - math.e)
    fine_error = abs(_solve_exponential(0.0625, with_phase_event) - math.e)
    assert coarse_error / fine_error > 3.5
