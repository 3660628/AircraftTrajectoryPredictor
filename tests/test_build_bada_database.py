from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "build_bada_database.py"
SPEC = importlib.util.spec_from_file_location("build_bada_database", SCRIPT)
assert SPEC and SPEC.loader
BUILDER = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = BUILDER
SPEC.loader.exec_module(BUILDER)


def _write(path: Path, content: str = "data") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _minimal_project(root: Path) -> Path:
    base = root / "FlightDynamics/Home/Bada381DataFiles"
    _write(base / "A320.OPF", "opf")
    _write(base / "A320.APF", "apf")
    _write(base / "BADA.GPF", "project-gpf")
    _write(base / "SYNONYM.LST", "synonyms")
    _write(base / "ignore.txt", "not selected")
    _write(base / "nested/OTHER.OPF", "must not recurse")
    _write(root / "FlightDynamics/Home/BadaAircraftPerformance/SYNONYM.NEW", "runtime synonym")

    recursive_sources = {
        "ExternalDataLake/sources/kau-tbosim-980bc18/bada_311": "3.11",
        "ExternalDataLake/sources/bluesky-performance-54f15bc/BADA": "3.12",
        "PyBADAReference/repository/src/aircraft/BADA3/bada_316": "3.16",
        "PyBADAReference/repository/src/aircraft/BADA3/bada_316_offISA": "3.16-offISA",
        "ExternalDataLake/sources/nasa-nats-aa221380/libbada": "unknown",
        "PyBADAReference/repository/src/aircraft/BADA4/DUMMY": "BADA4 dummy",
        "PyBADAReference/repository/src/aircraft/BADAH/DUMMY": "BADAH dummy",
    }
    for relative, marker in recursive_sources.items():
        source = base / relative
        _write(source / "aircraft/item.OPF", marker)
        if relative != "PyBADAReference/repository/src/aircraft/BADA3/bada_316_offISA":
            _write(source / "ReleaseSummary", marker)
        _write(source / "__pycache__/ignored.pyc", "cache")
        _write(source / ".pytest_cache/state", "cache")
        _write(source / ".DS_Store", "cache")
    repository = base / "PyBADAReference/repository"
    _write(repository / "LICENCE.txt", "EUPL text")
    _write(repository / "AMENDMENT_TO_EUPL_license.md", "amendment")
    return root


def test_build_maps_datasets_and_writes_verifiable_metadata(tmp_path: Path) -> None:
    project = _minimal_project(tmp_path / "project")
    output = tmp_path / "database"

    BUILDER.build(project, output)
    BUILDER.verify(output)

    expected_data_paths = {dataset.target_path for dataset in BUILDER.DATASETS}
    assert all((output / path).is_dir() for path in expected_data_paths)
    runtime = output / "bada3/3.8.1-project-declared/project-runtime/data"
    assert (runtime / "A320.OPF").read_text() == "opf"
    assert (runtime / "SYNONYM.NEW").read_text() == "runtime synonym"
    assert not (runtime / "ignore.txt").exists()
    assert not (runtime / "nested").exists()
    assert not list(output.rglob("__pycache__"))
    assert not list(output.rglob("*.pyc"))
    assert not list(output.rglob(".DS_Store"))

    manifest = json.loads((output / "MANIFEST.json").read_text())
    assert manifest["summary"]["datasetCount"] == 8
    records = {record["id"]: record for record in manifest["datasets"]}
    project_record = records["bada3-3.8.1-project-runtime"]
    assert project_record["versionEvidence"]["evidenceComplete"] is False
    assert project_record["versionEvidence"]["type"] == "project-registry/declaration"
    assert project_record["productionReady"] is False
    assert project_record["dataRole"] == "runtime-authority"
    assert any("production readiness" in item for item in project_record["versionEvidence"]["limitations"])
    offisa = records["bada3-3.16-offisa-pybada"]
    assert offisa["versionEvidence"]["type"] == "derived-from-bada-3.16-layout"
    assert offisa["versionEvidence"]["evidenceComplete"] is False
    assert offisa["versionEvidence"]["baselineEvidencePath"] == "../bada_316/ReleaseSummary"
    assert not (output / offisa["targetPath"] / "ReleaseSummary").exists()
    assert manifest["pyBADA"]["upstreamUrl"] == "https://github.com/NilsBarner/pybada"
    assert records["bada3-unknown-nasa-nats-libbada"]["version"] == "unknown"
    assert records["bada3-unknown-nasa-nats-libbada"]["productionReady"] is False
    for record_id in ("bada4-dummy-pybada", "badah-dummy-pybada"):
        assert records[record_id]["version"] == "DUMMY"
        assert records[record_id]["productionReady"] is False
        assert records[record_id]["dataRole"] == "test-fixture"
    assert manifest["summary"]["fileCount"] == sum(item["fileCount"] for item in records.values())
    assert (output / "licenses/pybada-EUPL-1.2.txt").read_text() == "EUPL text"
    checksums = (output / "CHECKSUMS.sha256").read_text().splitlines()
    assert any(line.endswith("  MANIFEST.json") for line in checksums)
    assert any(line.endswith("  README.md") for line in checksums)
    assert any(line.endswith("  licenses/README.md") for line in checksums)
    assert not any(line.endswith("  CHECKSUMS.sha256") for line in checksums)

    readme = (output / "README.md").read_text(encoding="utf-8")
    assert "[English](#english) | [简体中文](#简体中文)" in readme
    assert '<a id="english"></a>' in readme
    assert '<a id="简体中文"></a>' in readme
    assert readme.index("## English") < readme.index("## 简体中文")
    for boundary in (
        "grants no rights to public redistribution",
        "do not automatically cover accompanying or referenced BADA data",
        "不授予公开再分发",
        "不自动覆盖随附或引用的 BADA 数据",
    ):
        assert boundary in readme


def test_verify_only_cli_succeeds_then_detects_tampering(tmp_path: Path) -> None:
    project = _minimal_project(tmp_path / "project")
    output = tmp_path / "database"
    assert BUILDER.main(["--project-root", str(project), "--output", str(output)]) == 0
    assert BUILDER.main(["--project-root", str(project), "--output", str(output), "--verify-only"]) == 0

    target = output / "bada3/3.12/bluesky-performance/data/aircraft/item.OPF"
    target.write_text("tampered", encoding="utf-8")
    assert BUILDER.main(["--project-root", str(project), "--output", str(output), "--verify-only"]) == 1


def test_recursive_source_symlink_fails_closed_and_preserves_database(tmp_path: Path) -> None:
    project = _minimal_project(tmp_path / "project")
    output = tmp_path / "database"
    output.mkdir()
    marker = output / "keep.txt"
    marker.write_text("old", encoding="utf-8")
    source = project / BUILDER.DATASETS[1].source_path
    (source / "link.OPF").symlink_to(source / "aircraft/item.OPF")

    with pytest.raises(ValueError, match="symbolic links are forbidden"):
        BUILDER.build(project, output)
    assert marker.read_text() == "old"
    assert not (output / "MANIFEST.json").exists()


@pytest.mark.parametrize("kind", ["project", "source", "contains-source"])
def test_dangerous_output_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    project = (tmp_path / "project").resolve()
    source = project / "source-tree"
    source.mkdir(parents=True)
    dataset = BUILDER.Dataset(
        id="synthetic",
        family="synthetic",
        version="test",
        source_id="synthetic",
        source_path="source-tree",
        target_path="synthetic/data",
        data_role="test-fixture",
        version_evidence={"type": "synthetic", "evidenceComplete": True},
        production_ready=False,
        license_status="synthetic",
    )
    monkeypatch.setattr(BUILDER, "DATASETS", (dataset,))
    outputs = {
        "project": project,
        "source": source,
        "contains-source": project.parent,
    }
    with pytest.raises(ValueError, match="output"):
        BUILDER.build(project, outputs[kind])
