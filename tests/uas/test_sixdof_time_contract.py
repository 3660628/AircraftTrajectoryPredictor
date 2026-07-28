from __future__ import annotations

import pytest
from Home.Simulation.models import SimulationRequest as DomainRequest
from Home.Simulation.models import UASConfig, UASPoint
from Home.UAS.SixDOF.scheduler import MultiRateScheduler, RateConfig


def _uas(**changes):
    values = dict(
        vehicle_type="multirotor",
        dynamics="six_dof_v1",
        waypoints=(UASPoint(10, 0, 20),),
        max_duration_s=1.0,
    )
    values.update(changes)
    return UASConfig(**values)


@pytest.mark.parametrize(("dt", "intervals"), [(0.01, 100), (0.005, 200)])
def test_one_second_interval_count_refines_with_dt(dt, intervals):
    scheduler = MultiRateScheduler(RateConfig.from_time_contract(dt, output_hz=10))
    for _ in range(intervals):
        scheduler.advance()
    assert scheduler.tick == intervals
    assert scheduler.time_s == pytest.approx(1.0)
    assert scheduler.dt_s == pytest.approx(dt)


def test_output_rate_must_divide_base_clock():
    with pytest.raises(ValueError, match="output_hz.*divide base_hz"):
        RateConfig.from_time_contract(0.01, output_hz=30)


def test_domain_rejects_non_integral_base_clock_and_excessive_ticks():
    with pytest.raises(ValueError, match="reciprocal integer"):
        _uas(integration_step_seconds=0.03)
    with pytest.raises(ValueError, match="maximum tick count"):
        _uas(integration_step_seconds=0.000001, max_duration_s=100.0)


def test_legacy_time_step_maps_to_sixdof_effective_step():
    request = DomainRequest(vehicle_family="uas", time_step_seconds=0.01, uas=_uas())
    assert request.uas_integration_step_seconds == pytest.approx(0.01)
    assert request.uas_output_hz == 10


def test_explicit_sixdof_step_overrides_legacy_time_step():
    request = DomainRequest(
        vehicle_family="uas",
        time_step_seconds=1.0,
        uas=_uas(integration_step_seconds=0.01, output_hz=20),
    )
    assert request.uas_integration_step_seconds == pytest.approx(0.01)
    assert request.uas_output_hz == 20
