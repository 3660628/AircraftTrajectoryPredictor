from __future__ import annotations

from pathlib import Path

import pytest
from Home.Guidance.SimulationResultFile import SimulationResult, TrajectorySample
from Home.Simulation import (
    CancellationToken,
    SimulationCancelled,
    SimulationRequest,
    SimulationRunner,
)
from Home.Simulation.exporters import ExporterRegistry
from Home.UAS import RunnerConfig

from tests.test_uas import initial, system


def completed_result():
    return SimulationResult(
        True, "test", 1, 1, 1, 1,
        samples=(TrajectorySample("A", 0, 0, 0, 1, 1, 1, 0),),
        terminationReason="completed",
    )


def test_pointmass_cancel_checkpoint_precedes_collision_checks():
    token = CancellationToken()
    token.cancel()
    with pytest.raises(SimulationCancelled):
        system().run(initial(), RunnerConfig(1, 2), cancellation_token=token)


def test_exporter_cancel_does_not_publish_partial_artifact(tmp_path):
    class CancellingExporter:
        name = "cancel"
        media_type = "application/octet-stream"
        suffix = ".bin"

        def export(self, context, destination: Path):
            destination.write_bytes(b"partial")
            context.cancellation_token.cancel()

    registry = ExporterRegistry()
    registry.register("cancel", CancellingExporter)
    token = CancellationToken()
    runner = SimulationRunner(exporter_registry=registry, compute=lambda _: completed_result())
    request = SimulationRequest(
        "route", output_root=tmp_path, run_id="cancel-export", exporters=("cancel",)
    )
    with pytest.raises(SimulationCancelled):
        runner.run(request, cancellation_token=token)
    assert not (tmp_path / "cancel-export").exists()
