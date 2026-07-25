from __future__ import annotations

from pathlib import Path

import pytest
from Home.Guidance.SimulationResultFile import SimulationResult, TrajectorySample
from Home.Simulation.exporters import ParquetExporter
from Home.Simulation.models import ExportContext, SimulationRequest


def test_parquet_exporter_round_trip(tmp_path: Path) -> None:
    pq = pytest.importorskip(
        "pyarrow.parquet", reason="Parquet tests require the parquet extra"
    )
    sample = TrajectorySample("TOU", 0.0, 43.6, 1.4, 1200.0, 90.0, 85.0, 25.0)
    result = SimulationResult(
        True,
        "domestic",
        0.0,
        0.0,
        62000.0,
        62000.0,
        samples=(sample,),
        terminationReason="completed",
    )
    request = SimulationRequest("route", output_root=tmp_path)
    destination = tmp_path / "trajectory.parquet"

    ParquetExporter().export(ExportContext("smoke", tmp_path, request, result), destination)

    table = pq.read_table(destination)
    assert table.num_rows == 1
    assert table.column("name").to_pylist() == ["TOU"]
    assert table.column("altitudeMeters").to_pylist() == [1200.0]
