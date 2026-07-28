from __future__ import annotations

import json
import tracemalloc
from dataclasses import replace

from Home.Simulation import SimulationRequest, SimulationRunner, UASConfig, UASPoint


def _request(tmp_path, **changes):
    values = dict(
        vehicle_type="fixed-wing", dynamics="six_dof_v1",
        waypoints=(UASPoint(10000, 0, 100),), initial_position=UASPoint(0, 0, 100),
        max_duration_s=0.2, integration_step_seconds=0.01, output_hz=10,
        low_battery_soc=None,
    )
    values.update(changes)
    return SimulationRequest(
        vehicle_family="uas", uas=UASConfig(**values), output_root=tmp_path,
        run_id="bounded", exporters=(),
    )


def test_default_retention_is_output_bounded(tmp_path):
    result = SimulationRunner().run(_request(tmp_path)).result
    assert result.stateRetentionPolicy == "output"
    assert result.fullStateSamples == ()
    assert len(result.samples) == result.outputSampleCount
    assert result.integrationTickCount > result.outputSampleCount
    assert result.samples[-1].terminationReason == "max_duration"


def test_full_retention_is_explicit_compatibility_mode(tmp_path):
    request = _request(tmp_path, state_retention_policy="full")
    result = SimulationRunner().run(request).result
    assert result.stateRetentionPolicy == "full"
    assert result.fullStateSamples


def test_state_jsonl_streams_and_publishes_without_staging_files(tmp_path):
    request = _request(tmp_path)
    request = replace(request, exporters=("uas-state-jsonl",), physics=None)
    run = SimulationRunner().run(request)
    artifact = run.directory / "trajectory.uas-state.jsonl"
    rows = [json.loads(line) for line in artifact.open()]
    assert rows[0]["record_type"] == "metadata"
    assert len(rows) == run.result.integrationTickCount + 1
    assert not tuple(run.directory.glob("*.staging"))
    assert run.result.fullStateSamples == ()


def _peak_for_duration(tmp_path, duration_s):
    request = _request(tmp_path, max_duration_s=duration_s)
    tracemalloc.start()
    try:
        result = SimulationRunner().run(request).result
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return result, peak


def test_duration_growth_is_bounded_by_output_rate(tmp_path):
    short, short_peak = _peak_for_duration(tmp_path / "short", 1.0)
    long, long_peak = _peak_for_duration(tmp_path / "long", 2.0)
    assert short.fullStateSamples == long.fullStateSamples == ()
    assert long.integrationTickCount == 2 * short.integrationTickCount
    assert long.outputSampleCount <= 2 * short.outputSampleCount + 1
    assert long_peak < short_peak * 2.5
