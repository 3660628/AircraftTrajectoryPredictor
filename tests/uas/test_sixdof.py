import ast
import math
from pathlib import Path

import numpy as np
import pytest
from Home.UAS.SixDOF.actuators import MultirotorAllocator
from Home.UAS.SixDOF.aerodynamics import FixedWingAerodynamics
from Home.UAS.SixDOF.energy import BatteryLimits, TheveninBattery
from Home.UAS.SixDOF.frames import euler_to_quaternion, quaternion_to_dcm, quaternion_to_euler
from Home.UAS.SixDOF.integrators import rk4_step
from Home.UAS.SixDOF.parameters import load_builtin
from Home.UAS.SixDOF.propulsion import DCMotor, PropellerMap
from Home.UAS.SixDOF.registry import create_model
from Home.UAS.SixDOF.rigid_body import BodyLoads, RigidBodyParameters, rigid_body_derivative
from Home.UAS.SixDOF.types import SixDOFState, StateDerivative, StateLayout


def state(**kw):
    d = dict(
        time_s=0,
        position_enu_m=(0, 0, 0),
        velocity_ground_enu_mps=(0, 0, 0),
        quaternion_body_to_enu_wxyz=(1, 0, 0, 0),
        body_rates_frd_radps=(0, 0, 0),
        battery_charge_c=100,
    )
    d.update(kw)
    return SixDOFState(**d)


def test_frames_round_trip_and_dcm():
    q = euler_to_quaternion(0.2, -0.3, 0.4)
    assert np.allclose(quaternion_to_dcm(q).T @ quaternion_to_dcm(q), np.eye(3))
    assert np.allclose(quaternion_to_euler(q), (0.2, -0.3, 0.4))


def test_state_layout_stable_roundtrip():
    layout = StateLayout(1, 1)
    s = state(
        actuator_positions=(0.1,),
        actuator_rates=(0.2,),
        motor_speeds_radps=(3,),
        motor_currents_a=(4,),
    )
    assert layout.unpack(layout.pack(s)) == s
    assert layout.size == 21


def test_free_fall_and_constant_force():
    p = RigidBodyParameters(2, np.eye(3))
    _, a, _, _ = rigid_body_derivative(state(), BodyLoads((2, 0, 0)), p)
    assert np.allclose(a, (1, 0, -9.80665))


def test_constant_torque_and_torque_free_rotation():
    p = RigidBodyParameters(1, ((2, 0, 0), (0, 3, 0), (0, 0, 4)))
    _, _, _, wd = rigid_body_derivative(
        state(body_rates_frd_radps=(1, 0, 0)), BodyLoads((0, 0, 0), (2, 0, 0)), p
    )
    assert np.allclose(wd, (1, 0, 0))


def test_rk4_fourth_order():
    layout = StateLayout()
    s = state()

    def derivative(x):
        return StateDerivative((x.position_enu_m[0], 1, 0), (0, 0, 0), (0, 0, 0, 0), (0, 0, 0))

    # y'=y with y(0)=1 encoded in east position
    s = state(position_enu_m=(1, 0, 0))
    e1 = abs(rk4_step(s, 0.2, layout, derivative).position_enu_m[0] - math.exp(0.2))
    e2 = abs(rk4_step(s, 0.1, layout, derivative).position_enu_m[0] - math.exp(0.1))
    assert e1 / e2 > 25


def test_aero_lateral_symmetry():
    a = FixedWingAerodynamics(1, 2, 0.3, {"CY_beta": -0.5, "Cl_beta": -0.1, "Cn_beta": 0.1})
    lp = a.loads((10, 1, 0), (0, 0, 0), (0, 0, 0), 1.2)
    lm = a.loads((10, -1, 0), (0, 0, 0), (0, 0, 0), 1.2)
    assert np.allclose(np.asarray(lp.force_frd_n)[[0, 2]], np.asarray(lm.force_frd_n)[[0, 2]])
    assert lp.force_frd_n[1] == pytest.approx(-lm.force_frd_n[1])


def test_motor_propeller_step():
    m = DCMotor(1, 0.1, 0.1, 0.1, 0.01)
    di, dw = m.derivatives(12, 0, 0, 0)
    assert di > 0 and dw == 0
    p = PropellerMap(0.25, (0, 1), (0.1, 0.05), (0.01, 0.005))
    assert p.loads(500, 0, 1.2)[0] > 0


def test_battery_energy_and_charge_sign():
    b = TheveninBattery(1000, 10, 12, 0.2, 0.1, 0.05, 100, 500, 5, BatteryLimits(5, 13, 20, 10))
    v, dq, _, _ = b.derivatives(500, 0, 298, 2, 298)
    assert v > 0 and dq == -2


def test_allocator_and_residual():
    pos = ((1, 1, 0), (1, -1, 0), (-1, -1, 0), (-1, 1, 0))
    axes = ((0, 0, -1),) * 4
    a = MultirotorAllocator(pos, axes, (1, -1, 1, -1), 0.1, 0, 10)
    result = a.allocate((-4, 0, 0, 0))
    assert np.allclose(result.residual, 0, atol=1e-10)


def test_parameters_and_registry():
    assert load_builtin("research_fixed_wing_v1").provenance["source"].endswith("not-real-aircraft")
    assert create_model("point_mass_v1")
    assert create_model("six_dof_v1")


def test_sixdof_never_imports_bada_performance():
    root = Path("FlightDynamics/Home/UAS/SixDOF")
    for path in root.glob("*.py"):
        tree = ast.parse(path.read_text())
        names = []
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                names.extend(x.name for x in n.names)
            elif isinstance(n, ast.ImportFrom):
                names.append(n.module or "")
        assert not any("BadaAircraftPerformance" in x for x in names)
