from dataclasses import fields

import pytest
from Home.UAS.SixDOF.propulsion import MapBoundaryMode
from Home.UAS.SixDOF.system import ElectricPlantDiagnostics, TrimInput

from tests.uas.test_electric_plant import make_system, state

EXPECTED_DIAGNOSTIC_FIELDS = (
    "bus_voltage_v",
    "bus_current_a",
    "requested_bus_current_a",
    "requested_power_w",
    "actual_power_w",
    "energy_limited",
    "rotors",
    "desired_wrench",
    "achieved_wrench",
    "residual_wrench",
    "energy_closure_w",
    "battery_chemical_power_w",
    "battery_terminal_power_w",
    "battery_ohmic_dissipation_w",
    "battery_rc_storage_power_w",
    "battery_rc_dissipation_w",
    "battery_thermal_storage_power_w",
    "battery_thermal_rejection_w",
    "motor_electrical_input_w",
    "motor_copper_dissipation_w",
    "motor_magnetic_storage_power_w",
    "motor_mechanical_power_w",
    "motor_rotor_storage_power_w",
    "propeller_work_w",
    "motor_viscous_dissipation_w",
    "electrical_balance_residual_w",
    "motor_mechanical_balance_residual_w",
    "rigid_body_energy_rate_w",
    "propulsive_body_power_w",
    "body_drag_dissipation_w",
    "gravity_kinetic_power_w",
    "potential_energy_rate_w",
    "rigid_body_balance_residual_w",
    "propeller_airflow_power_w",
    "full_electromechanical_balance_residual_w",
)


def test_electric_evaluate_snapshot_preserves_derivative_and_diagnostics_contract():
    system = make_system(raise_limit=False, boundary=MapBoundaryMode.CLAMP)

    derivative, diagnostic = system.evaluate(
        state(
            speed=700,
            current=1.3,
            velocity=(1.0, -0.4, 0.2),
            rates=(0.2, -0.1, 0.3),
        ),
        TrimInput(motor_commands=(0.45, 0.5, 0.55, 0.6)),
    )

    assert tuple(item.name for item in fields(ElectricPlantDiagnostics)) == (
        EXPECTED_DIAGNOSTIC_FIELDS
    )
    assert derivative.velocity_enu_mps2 == pytest.approx(
        (-0.12247648285073101, 0.019596237256116963, -18.88766229696897)
    )
    assert derivative.body_rates_frd_radps2 == pytest.approx(
        (0.03873274647087142, 0.05563362676455182, -5.204170427930421e-16)
    )
    assert derivative.motor_speeds_radps2 == pytest.approx(
        (-19.361768980136475, -19.370501726607362, -19.374868099842796, -19.366135353371927)
    )
    assert derivative.motor_currents_aps == pytest.approx(
        (-982.64, -927.2199999999999, -871.8, -816.3800000000002)
    )
    assert (
        derivative.battery_charge_cps,
        derivative.battery_rc_voltage_vps,
        derivative.battery_temperature_kps,
    ) == pytest.approx(
        (-2.736842105263158, 0.002736842105263158, -0.0008041512457193691)
    )
    assert (
        diagnostic.bus_voltage_v,
        diagnostic.bus_current_a,
        diagnostic.requested_bus_current_a,
        diagnostic.requested_power_w,
        diagnostic.actual_power_w,
    ) == pytest.approx(
        (11.381052631578948, 2.736842105263158, 5.2, 58.1568, 31.14814404432133)
    )
    assert tuple(rotor.axial_inflow_mps for rotor in diagnostic.rotors) == pytest.approx(
        (0.26, 0.18, 0.14, 0.22000000000000003)
    )
    assert tuple(rotor.thrust_n for rotor in diagnostic.rotors) == pytest.approx(
        (2.2680884490068243, 2.2685250863303676, 2.26874340499214, 2.268306767668596)
    )
    assert diagnostic.energy_closure_w == pytest.approx(-2.1094237467877974e-15)
    assert diagnostic.electrical_balance_residual_w == pytest.approx(-1.4210854715202004e-14)
    assert diagnostic.motor_mechanical_balance_residual_w == pytest.approx(0.0)
    assert diagnostic.rigid_body_balance_residual_w == pytest.approx(-3.0531133177191805e-16)
    assert diagnostic.full_electromechanical_balance_residual_w == pytest.approx(
        2.3592239273284576e-15
    )
    assert system.last_diagnostics is diagnostic


def test_electric_energy_diagnostic_aliases_preserve_boundary_invariants():
    system = make_system(raise_limit=False, boundary=MapBoundaryMode.CLAMP)
    _, diagnostic = system.evaluate(
        state(speed=700, current=1.3, velocity=(1.0, -0.4, 0.2), rates=(0.2, -0.1, 0.3)),
        TrimInput(motor_commands=(0.45, 0.5, 0.55, 0.6)),
    )

    assert diagnostic.rigid_mechanical_energy_rate_w == diagnostic.rigid_body_energy_rate_w
    assert diagnostic.external_mechanical_work_w == diagnostic.propulsive_body_power_w
    assert diagnostic.body_dissipative_work_w == diagnostic.body_drag_dissipation_w
    assert diagnostic.propeller_dissipative_work_w == diagnostic.propeller_airflow_power_w
    assert diagnostic.mechanical_balance_residual_w == diagnostic.rigid_body_balance_residual_w
    assert diagnostic.gravity_kinetic_power_w == pytest.approx(
        -diagnostic.potential_energy_rate_w, abs=1e-12
    )
