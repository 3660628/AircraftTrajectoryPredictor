import numpy as np
import pytest
from Home.UAS.SixDOF.aerodynamics import FixedWingAerodynamics
from Home.UAS.SixDOF.environment import ConstantWind, Environment, FlatTerrain
from Home.UAS.SixDOF.frames import euler_to_quaternion
from Home.UAS.SixDOF.integrators import rk4_step
from Home.UAS.SixDOF.parameters import load_builtin
from Home.UAS.SixDOF.registry import create_model
from Home.UAS.SixDOF.rigid_body import BodyLoads, rigid_body_derivative
from Home.UAS.SixDOF.system import TrimInput, build_fixed_wing
from Home.UAS.SixDOF.types import SixDOFState, StateLayout


def _state(*, velocity=(0, 0, 0), attitude=(1, 0, 0, 0)):
    return SixDOFState(0, (0, 0, 100), velocity, attitude, (0, 0, 0))


def _plant():
    model = create_model("six_dof_v1", model_id="research_fixed_wing_v1")
    environment = Environment(wind=ConstantWind((0, 0, 0)), terrain=FlatTerrain(0))
    return build_fixed_wing(model, environment)


def _trim_case():
    parameters = load_builtin("research_fixed_wing_v1").parameters
    trim = parameters["validated_trim"]
    state = _state(
        velocity=(trim["airspeed_mps"], 0, 0),
        attitude=tuple(euler_to_quaternion(0, trim["pitch_rad"], 0)),
    )
    command = TrimInput((trim["elevator_rad"], 0, 0, trim["throttle"]))
    return state, command


@pytest.mark.parametrize(
    "attitude",
    [(1, 0, 0, 0), tuple(euler_to_quaternion(0.7, -0.4, 1.2))],
)
def test_freefall_is_gravity_only_for_any_attitude(attitude):
    rigid = create_model("six_dof_v1").rigid_body
    _, acceleration, _, _ = rigid_body_derivative(_state(attitude=attitude), BodyLoads(), rigid)
    assert acceleration == pytest.approx((0, 0, -rigid.gravity_mps2))


def test_aerodynamic_loads_scale_with_speed_squared_and_beta_is_symmetric():
    parameters = load_builtin("research_fixed_wing_v1").parameters
    aero = FixedWingAerodynamics(
        parameters["area_m2"],
        parameters["span_m"],
        parameters["chord_m"],
        parameters["aerodynamic_coefficients"],
    )
    low = aero.loads((10, 0, 0), (0, 0, 0), (0, 0, 0), 1.225)
    high = aero.loads((20, 0, 0), (0, 0, 0), (0, 0, 0), 1.225)
    assert np.asarray(high.force_frd_n) == pytest.approx(4 * np.asarray(low.force_frd_n))
    positive = aero.loads((15, 1, 0), (0, 0, 0), (0, 0, 0), 1.225)
    negative = aero.loads((15, -1, 0), (0, 0, 0), (0, 0, 0), 1.225)
    assert positive.force_frd_n[1] == pytest.approx(-negative.force_frd_n[1])
    assert positive.moment_frd_nm[0] == pytest.approx(-negative.moment_frd_nm[0])
    assert positive.moment_frd_nm[2] == pytest.approx(-negative.moment_frd_nm[2])


def test_validated_trim_residual_and_ten_second_drift():
    plant = _plant()
    state, command = _trim_case()
    derivative = plant.derivative(state, command)
    residual = (*derivative.velocity_enu_mps2, *derivative.body_rates_frd_radps2)
    assert np.linalg.norm(residual) < 1e-6
    for _ in range(1000):
        state = rk4_step(state, 0.01, StateLayout(), lambda value: plant.derivative(value, command))
    assert abs(state.position_enu_m[2] - 100) < 0.01
    assert np.linalg.norm(np.asarray(state.velocity_ground_enu_mps) - (15, 0, 0)) < 0.01


def test_fixed_wing_rk4_step_size_converges():
    plant = _plant()
    initial, command = _trim_case()
    initial = SixDOFState(
        initial.time_s,
        initial.position_enu_m,
        (14.5, 0.2, 0.1),
        initial.quaternion_body_to_enu_wxyz,
        (0.02, -0.01, 0.015),
    )

    def integrate(dt):
        state = initial
        for _ in range(round(1 / dt)):
            state = rk4_step(state, dt, StateLayout(), lambda value: plant.derivative(value, command))
        return np.asarray((*state.position_enu_m, *state.velocity_ground_enu_mps))

    reference = integrate(0.0025)
    coarse = np.linalg.norm(integrate(0.02) - reference)
    fine = np.linalg.norm(integrate(0.01) - reference)
    assert fine < coarse / 8


def test_propulsion_and_surface_commands_are_physical_loads():
    plant = _plant()
    state, _ = _trim_case()
    zero = plant.loads(state, TrimInput())
    throttle = plant.loads(state, TrimInput((0, 0, 0, 1)))
    elevator = plant.loads(state, TrimInput((0.1, 0, 0, 0)))
    assert throttle.force_frd_n[0] - zero.force_frd_n[0] == pytest.approx(20.0)
    assert throttle.moment_frd_nm == pytest.approx(zero.moment_frd_nm)
    assert elevator.moment_frd_nm[1] != pytest.approx(0.1)
