import numpy as np
import pytest
from Home.UAS.Platforms.errors import PlatformCapabilityError
from Home.UAS.Platforms.registry import resolve_platform
from Home.UAS.SixDOF.actuators import MultirotorAllocator, Wrench
from Home.UAS.SixDOF.aerodynamics import MultirotorBodyDrag
from Home.UAS.SixDOF.energy import BatteryLimits, ContinuousEnergyLimitError, TheveninBattery
from Home.UAS.SixDOF.environment import ConstantWind, Environment, FlatTerrain
from Home.UAS.SixDOF.integrators import rk4_step
from Home.UAS.SixDOF.propulsion import (
    ESC,
    DCMotor,
    MapBoundaryMode,
    PropellerMap2D,
    PropellerMapEnvelopeError,
    RotorAssembly,
)
from Home.UAS.SixDOF.rigid_body import RigidBodyParameters
from Home.UAS.SixDOF.system import (
    ElectricQuadrotorSystem,
    GroundEffectModel,
    TrimInput,
    build_electric_quadrotor,
)
from Home.UAS.SixDOF.types import SixDOFState, StateLayout


def make_system(*, wind=(0,0,0), resistance=.08, current_limit=20, boundary=MapBoundaryMode.ERROR, ground=None, raise_limit=True):
    rigid=RigidBodyParameters(1, np.diag((.02,.02,.04)))
    battery=TheveninBattery(10000,10,12,resistance,resistance,.02,1000,500,10,BatteryLimits(5,13,current_limit,5))
    motor=DCMotor(.2,.01,.02,.02,.001)
    esc=ESC(8,.95,.05,.1)
    prop=PropellerMap2D(.2,(100,20000),(-2,2),((.1,.08),(.11,.09)),((.01,.008),(.011,.009)),boundary)
    positions=((.2,.2,0),(.2,-.2,0),(-.2,-.2,0),(-.2,.2,0))
    directions=(1,-1,1,-1)
    rotors=tuple(RotorAssembly((0,0,-1),p,d,prop) for p,d in zip(positions,directions,strict=True))
    return ElectricQuadrotorSystem(rigid,Environment(wind=ConstantWind(wind),terrain=FlatTerrain()),battery,(motor,)*4,(esc,)*4,rotors,MultirotorBodyDrag((.2,.2,.3),(1,1,1)),ground or GroundEffectModel(.1),raise_on_energy_limit=raise_limit)

def state(speed=500,current=1,velocity=(0,0,0),rates=(0,0,0),height=2):
    return SixDOFState(0,(0,0,height),velocity,(1,0,0,0),rates,motor_speeds_radps=(speed,)*4,motor_currents_a=(current,)*4,battery_charge_c=8000)

def test_crazyflie_requires_complete_calibration():
    resolved=resolve_platform(vehicle_type="multirotor",dynamics="six_dof_v1",platform_id="crazyflie_2_1_public_v1")
    with pytest.raises(PlatformCapabilityError) as exc:
        build_electric_quadrotor(resolved,Environment())
    assert "propulsion.motor.resistance_ohm" in exc.value.missing_parameters

def test_equal_thrust_has_zero_moments_and_single_rotor_signs():
    system=make_system()
    _,diag=system.evaluate(state(),TrimInput(motor_commands=(.5,)*4))
    loads=[r.loads(500,0,1.2)[0] for r in system.rotors]
    total=loads[0]+loads[1]+loads[2]+loads[3]
    assert np.allclose(total.moment_frd_nm,0,atol=1e-12)
    assert loads[0].moment_frd_nm[0] == pytest.approx(-loads[2].moment_frd_nm[0])
    assert diag.rotors[0].torque_nm > 0

def test_motor_battery_derivatives_nonzero_and_bus_sag_reduces_voltage():
    low=make_system(resistance=.01)
    high=make_system(resistance=.4)
    derivative,diag_low=low.evaluate(state(),TrimInput(motor_commands=(1,)*4))
    _,diag_high=high.evaluate(state(),TrimInput(motor_commands=(1,)*4))
    assert any(abs(x)>0 for x in derivative.motor_speeds_radps2)
    assert any(abs(x)>0 for x in derivative.motor_currents_aps) and derivative.battery_charge_cps < 0
    assert diag_high.bus_voltage_v < diag_low.bus_voltage_v

def test_local_inflow_omega_cross_r_and_wind_body_drag():
    system=make_system(wind=(3,0,0))
    derivative,diag=system.evaluate(state(velocity=(0,0,0),rates=(0,2,0)),TrimInput(motor_commands=(.5,)*4))
    assert diag.rotors[0].axial_inflow_mps != diag.rotors[2].axial_inflow_mps
    assert derivative.velocity_enu_mps2[0] > 0

def test_map_fail_and_clamp_audit():
    strict=make_system()
    with pytest.raises(PropellerMapEnvelopeError):
        strict.evaluate(state(speed=5),TrimInput(motor_commands=(.2,)*4))
    clamp=make_system(boundary=MapBoundaryMode.CLAMP)
    _,diag=clamp.evaluate(state(speed=5),TrimInput(motor_commands=(.2,)*4))
    assert diag.rotors[0].map_query.violated

def test_allocator_bounded_residual_and_named_wrench():
    allocator=MultirotorAllocator(((1,1,0),(1,-1,0),(-1,-1,0),(-1,1,0)),((0,0,-1),)*4,(1,-1,1,-1),.1,0,.2)
    result=allocator.allocate(Wrench(-10,1,1,1))
    assert any(result.saturation) and np.linalg.norm(result.residual)>0
    assert max(result.thrusts_n)<=.2

def test_ground_effect_disabled_far_field_and_envelope():
    disabled=GroundEffectModel(.1)
    enabled=GroundEffectModel(.1,enabled=True)
    assert disabled.multiplier(.11)==1 and enabled.multiplier(1)==1
    assert enabled.multiplier(.2)>1
    with pytest.raises(ValueError):
        enabled.multiplier(.05)

def test_energy_limit_reports_actual_and_rk4_rejection_is_pure():
    system=make_system(current_limit=.1,raise_limit=True)
    s=state(current=5)
    with pytest.raises(ContinuousEnergyLimitError) as exc:
        system.derivative(s,TrimInput(motor_commands=(1,)*4))
    assert exc.value.result.actual_current_a < exc.value.result.requested_current_a
    assert s.motor_currents_a == (5,)*4

def test_rk4_convergence_for_coupled_motor_state():
    system=make_system(raise_limit=False,boundary=MapBoundaryMode.CLAMP)
    s=state(speed=500,current=.2)
    trim=TrimInput(motor_commands=(.4,)*4)
    layout=StateLayout(0,4)
    full=rk4_step(s,1e-3,layout,lambda x: system.derivative(x,trim))
    half=rk4_step(rk4_step(s,5e-4,layout,lambda x: system.derivative(x,trim)),5e-4,layout,lambda x: system.derivative(x,trim))
    assert abs(full.motor_speeds_radps[0]-half.motor_speeds_radps[0]) < 1e-4

def test_battery_energy_closure_diagnostic_is_finite():
    system=make_system(raise_limit=False)
    _,diag=system.evaluate(state(),TrimInput(motor_commands=(.5,)*4))
    assert np.isfinite(diag.energy_closure_w) and diag.actual_power_w == pytest.approx(diag.bus_voltage_v*diag.bus_current_a)


def test_mechanical_energy_boundaries_match_independent_hand_calculation():
    system = make_system(raise_limit=False, boundary=MapBoundaryMode.CLAMP)
    _, diagnostic = system.evaluate(
        state(speed=700, current=1.3, velocity=(1.0, -0.4, 0.2), rates=(0.2, -0.1, 0.3)),
        TrimInput(motor_commands=(0.45, 0.5, 0.55, 0.6)),
    )
    motor = (
        diagnostic.motor_mechanical_power_w
        - diagnostic.motor_rotor_storage_power_w
        - diagnostic.propeller_work_w
        - diagnostic.motor_viscous_dissipation_w
    )
    rigid = (
        diagnostic.propulsive_body_power_w
        - diagnostic.rigid_body_energy_rate_w
        - diagnostic.body_drag_dissipation_w
    )
    full = (
        diagnostic.motor_mechanical_power_w
        - diagnostic.motor_rotor_storage_power_w
        - diagnostic.motor_viscous_dissipation_w
        - diagnostic.propeller_airflow_power_w
        - diagnostic.rigid_body_energy_rate_w
        - diagnostic.body_drag_dissipation_w
    )
    assert diagnostic.motor_mechanical_balance_residual_w == pytest.approx(motor, abs=1e-12)
    assert diagnostic.rigid_body_balance_residual_w == pytest.approx(rigid, abs=1e-12)
    assert diagnostic.full_electromechanical_balance_residual_w == pytest.approx(full, abs=1e-12)
    assert diagnostic.gravity_kinetic_power_w == pytest.approx(
        -diagnostic.potential_energy_rate_w, abs=1e-12
    )
    wrong_sign = diagnostic.propulsive_body_power_w + diagnostic.rigid_body_energy_rate_w
    assert abs(wrong_sign) > 1e-6
