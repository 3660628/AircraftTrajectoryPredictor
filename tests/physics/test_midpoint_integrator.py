import math

import pytest
from Home.BadaAircraftPerformance.BadaIntegratorFile import (
    IntegrationError,
    InvalidPhysicalStateError,
    NonFiniteIntegrationError,
    NumericState,
    StateDerivative,
    midpoint_step,
)


def test_constant_derivative_and_diagnostics():
    state = NumericState(altitude=1000.0, tas=100.0, distance=10.0, mass=5000.0)
    derivative = StateDerivative(altitude=5.0, tas=2.0, distance=100.0, mass=-1.0)

    result = midpoint_step(state, 2.0, lambda _: derivative)

    assert result.state == NumericState(1010.0, 104.0, 210.0, 4998.0)
    assert result.diagnostics.k1 == derivative
    assert result.diagnostics.k2 == derivative
    assert result.diagnostics.effective_dt == 2.0


def test_linear_ode_has_second_order_convergence():
    initial = NumericState(altitude=1.0, tas=0.0, distance=0.0, mass=1.0)

    def rhs(state):
        return StateDerivative(state.altitude, 0.0, 0.0, 0.0)

    def solve(step):
        state = initial
        for _ in range(round(1.0 / step)):
            state = midpoint_step(state, step, rhs).state
        return state.altitude

    exact = math.e
    coarse_error = abs(solve(0.2) - exact)
    fine_error = abs(solve(0.1) - exact)
    assert coarse_error / fine_error > 3.5


def test_all_coupled_components_use_the_same_midpoint_snapshot():
    initial = NumericState(altitude=2.0, tas=3.0, distance=5.0, mass=7.0)

    def rhs(state):
        return StateDerivative(
            altitude=state.tas,
            tas=state.altitude,
            distance=state.mass,
            mass=-state.distance,
        )

    result = midpoint_step(initial, 0.2, rhs, prevent_distance_regression=False)

    assert result.diagnostics.k1 == StateDerivative(3.0, 2.0, 7.0, -5.0)
    assert result.diagnostics.k2 == StateDerivative(3.2, 2.3, 6.5, -5.7)
    assert result.state.altitude == pytest.approx(2.64)
    assert result.state.tas == pytest.approx(3.46)
    assert result.state.distance == pytest.approx(6.3)
    assert result.state.mass == pytest.approx(5.86)


@pytest.mark.parametrize("dt", [0.0, -1.0, math.inf, math.nan])
def test_invalid_dt_is_rejected(dt):
    state = NumericState(0.0, 0.0, 0.0, 1.0)
    with pytest.raises(IntegrationError, match="dt"):
        midpoint_step(state, dt, lambda _: StateDerivative(0.0, 0.0, 0.0, 0.0))


def test_non_finite_input_derivative_midpoint_and_output_are_rejected():
    valid = NumericState(0.0, 0.0, 0.0, 1.0)
    with pytest.raises(NonFiniteIntegrationError, match="input"):
        midpoint_step(
            NumericState(math.nan, 0.0, 0.0, 1.0),
            1.0,
            lambda _: StateDerivative(0.0, 0.0, 0.0, 0.0),
        )
    with pytest.raises(NonFiniteIntegrationError, match="k1"):
        midpoint_step(valid, 1.0, lambda _: StateDerivative(math.inf, 0.0, 0.0, 0.0))

    def finite_k1_non_finite_k2(state):
        if state.altitude == 0.0:
            return StateDerivative(1.0, 0.0, 0.0, 0.0)
        return StateDerivative(math.nan, 0.0, 0.0, 0.0)

    with pytest.raises(NonFiniteIntegrationError, match="k2"):
        midpoint_step(valid, 1.0, finite_k1_non_finite_k2)

    huge = NumericState(1.0e308, 0.0, 0.0, 1.0)
    with pytest.raises(NonFiniteIntegrationError, match="midpoint"):
        midpoint_step(huge, 2.0, lambda _: StateDerivative(1.0e308, 0.0, 0.0, 0.0))

    def finite_midpoint_non_finite_output(state):
        altitude_rate = 1.0 if state.altitude == 1.0 else 1.0e308
        return StateDerivative(altitude_rate, 0.0, 0.0, 0.0)

    with pytest.raises(NonFiniteIntegrationError, match="output"):
        midpoint_step(
            NumericState(1.0, 0.0, 0.0, 1.0),
            2.0,
            finite_midpoint_non_finite_output,
        )


def test_invalid_mass_and_distance_regression_are_configurable():
    invalid_mass = NumericState(0.0, 0.0, 0.0, 0.0)
    zero = StateDerivative(0.0, 0.0, 0.0, 0.0)
    with pytest.raises(InvalidPhysicalStateError, match="mass"):
        midpoint_step(invalid_mass, 1.0, lambda _: zero)

    state = NumericState(0.0, 0.0, 10.0, 1.0)
    backwards = StateDerivative(0.0, 0.0, -1.0, 0.0)
    with pytest.raises(InvalidPhysicalStateError, match="distance"):
        midpoint_step(state, 1.0, lambda _: backwards)
    assert (
        midpoint_step(
            state, 1.0, lambda _: backwards, prevent_distance_regression=False
        ).state.distance
        == 9.0
    )


def test_midpoint_distance_regression_is_rejected_before_k2():
    state = NumericState(0.0, 0.0, 10.0, 1.0)
    calls = []

    def backwards(snapshot):
        calls.append(snapshot)
        return StateDerivative(0.0, 0.0, -1.0, 0.0)

    with pytest.raises(InvalidPhysicalStateError, match="midpoint distance"):
        midpoint_step(state, 1.0, backwards)
    assert calls == [state]


def test_state_validator_runs_for_input_midpoint_and_output():
    state = NumericState(100.0, 50.0, 0.0, 10.0)
    stages = []

    def validator(stage, snapshot):
        stages.append((stage, snapshot))

    midpoint_step(
        state,
        2.0,
        lambda _: StateDerivative(1.0, 2.0, 50.0, -0.5),
        state_validator=validator,
    )
    assert [stage for stage, _ in stages] == ["input", "midpoint", "output"]
    assert stages[1][1] == NumericState(101.0, 52.0, 50.0, 9.5)
    assert stages[2][1] == NumericState(102.0, 54.0, 100.0, 9.0)


def test_state_validator_exception_is_not_swallowed():
    state = NumericState(100.0, 50.0, 0.0, 10.0)

    def validator(stage, _):
        if stage == "midpoint":
            raise InvalidPhysicalStateError("outside envelope")

    with pytest.raises(InvalidPhysicalStateError, match="outside envelope"):
        midpoint_step(
            state,
            1.0,
            lambda _: StateDerivative(1.0, 0.0, 1.0, 0.0),
            state_validator=validator,
        )
