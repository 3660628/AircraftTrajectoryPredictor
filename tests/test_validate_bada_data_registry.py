from __future__ import annotations

import json
from pathlib import Path

from scripts import validate_bada_data_registry as command


def _write(root: Path, relative: str, content: bytes) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def _synthetic_repository(root: Path) -> None:
    base = root / "FlightDynamics" / "Home" / "Bada381DataFiles"
    paths = {
        "A320__.OPF": b"authority",
        "ExternalDataLake/sources/nasa-nats-aa221380/libbada/A320__.OPF": b"same",
        "ExternalDataLake/sources/kau-tbosim-980bc18/bada_311/A320__.OPF": b"same",
        "ExternalDataLake/sources/bluesky-performance-54f15bc/BADA/A320__.OPF": b"different",
        "PyBADAReference/repository/src/aircraft/BADA3/bada_316/A320__.OPF": b"same",
        "PyBADAReference/repository/src/aircraft/BADA3/bada_316_offISA/A320__.PTF": b"offisa",
        "PyBADAReference/repository/src/aircraft/BADA4/DUMMY/DUMMY4.PTF": b"dummy4",
        "PyBADAReference/repository/src/aircraft/BADAH/DUMMY/DUMMYH.PTF": b"dummyh",
    }
    for relative, content in paths.items():
        _write(base, relative, content)


def test_main_emits_portable_deterministic_report_and_summary(tmp_path):
    project = tmp_path / "repository"
    _synthetic_repository(project)
    output = tmp_path / "report.json"

    assert command.main(["--project-root", str(project), "--output", str(output)]) == 0
    first_bytes = output.read_bytes()
    report = json.loads(first_bytes)
    assert command.main(["--project-root", str(project), "--output", str(output)]) == 0
    assert output.read_bytes() == first_bytes

    expected_root = "FlightDynamics/Home/Bada381DataFiles"
    roots = {source["sourceId"]: source["root"] for source in report["sources"]}
    assert roots["project-bada-381"] == expected_root
    assert roots["nasa-nats"] == (
        expected_root + "/ExternalDataLake/sources/nasa-nats-aa221380/libbada"
    )
    assert all(not Path(source["root"]).is_absolute() for source in report["sources"])

    summary = report["summary"]
    by_id = {item["sourceId"]: item for item in summary["sources"]}
    authority = by_id["project-bada-381"]
    assert authority == {
        "sourceId": "project-bada-381",
        "family": "BADA3",
        "version": "3.8.1",
        "role": "runtime-authority",
        "dummyOnly": False,
        "recursive": False,
        "fileCount": 1,
        "aircraftCount": 1,
        "kindCounts": {"OPF": 1},
    }
    assert summary["exactDuplicateGroupCount"] == 1
    assert summary["conflictCount"] == 1


def test_atomic_write_replaces_existing_output(tmp_path):
    project = tmp_path / "repository"
    _synthetic_repository(project)
    output = tmp_path / "nested" / "report.json"
    output.parent.mkdir()
    output.write_text("old", encoding="utf-8")

    assert command.main(["--project-root", str(project), "--output", str(output)]) == 0
    assert json.loads(output.read_text(encoding="utf-8"))["schemaVersion"] == "1.0.0"
    assert not list(output.parent.glob(f".{output.name}.*"))


def test_error_returns_two_writes_stderr_and_preserves_output(tmp_path, capsys):
    output = tmp_path / "report.json"
    output.write_text("previous", encoding="utf-8")

    status = command.main(["--project-root", str(tmp_path / "missing"), "--output", str(output)])

    assert status == 2
    assert "BADA data registry validation failed" in capsys.readouterr().err
    assert output.read_text(encoding="utf-8") == "previous"


def test_atomic_failure_cleans_temporary_and_preserves_output(tmp_path, monkeypatch, capsys):
    project = tmp_path / "repository"
    _synthetic_repository(project)
    output = tmp_path / "report.json"
    output.write_text("previous", encoding="utf-8")

    def fail_replace(source, destination):
        raise OSError("replace failed")

    monkeypatch.setattr(command.os, "replace", fail_replace)
    status = command.main(["--project-root", str(project), "--output", str(output)])

    assert status == 2
    assert "replace failed" in capsys.readouterr().err
    assert output.read_text(encoding="utf-8") == "previous"
    assert not list(tmp_path.glob(f".{output.name}.*"))
