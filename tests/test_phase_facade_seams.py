import pytest
from Home.BadaAircraftPerformance.phase_facade import (
    configuration_transition,
    plan_flight_phases,
)


@pytest.mark.parametrize(
    ("current", "target", "expected"),
    [
        ("climb", "climb", None),
        ("climb", "cruise", "cruise"),
        ("departure-ground-run", "take-off", "take-off"),
    ],
)
def test_configuration_transition_is_a_pure_idempotent_policy(current, target, expected):
    assert configuration_transition(current, target) == expected


@pytest.mark.parametrize(
    ("domestic", "outbound", "inbound", "expected"),
    [
        (True, False, False, (True, True, True)),
        (False, True, False, (True, False, False)),
        (False, False, True, (False, True, True)),
        (False, False, False, (False, False, False)),
    ],
)
def test_flight_phase_plan_snapshots_legacy_route_classification(
    domestic, outbound, inbound, expected
):
    plan = plan_flight_phases(
        domestic=domestic, outbound=outbound, inbound=inbound
    )
    assert (plan.departure, plan.simulated_arrival, plan.arrival) == expected
