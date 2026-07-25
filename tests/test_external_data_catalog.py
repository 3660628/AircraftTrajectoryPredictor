from __future__ import annotations

from hashlib import sha256

import pytest
from Home.Research import ExternalDataCatalog, ExternalDataset, scanBlueSkyResources


def _write(root, relative_path: str, content: bytes = b"data") -> None:
    path = root / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def _by_name(catalog: ExternalDataCatalog) -> dict[str, ExternalDataset]:
    return {dataset.name: dataset for dataset in catalog.datasets}


def test_catalog_is_deterministic_and_uses_only_relative_paths(tmp_path):
    resources = tmp_path / "resources"
    _write(resources, "navdata/airports.dat", b"BBB\n")
    _write(resources, "navdata/awy.dat", b"A1 FIXA FIXB\n")
    _write(resources, "navdata/fir/z.txt", b"z")
    _write(resources, "navdata/fir/a.txt", b"a")

    first = scanBlueSkyResources(resources, revision="fixed-revision")
    second = scanBlueSkyResources(resources, revision="fixed-revision")

    assert first == second
    assert first.toDict() == second.toDict()
    assert first.revision == "fixed-revision"
    assert first.sourceName == "BlueSky"
    assert first.license == "GPL-3.0"
    assert first.sourceUrl.startswith("https://")
    assert all(not dataset.relativePath.startswith(str(tmp_path)) for dataset in first.datasets)

    datasets = _by_name(first)
    assert "supplemental legacy" in datasets["nav.airports"].reason
    assert "does not imply runtime authority" in datasets["nav.airports"].reason
    assert "airway topology source" in datasets["nav.airways"].reason
    assert "does not imply authority for all navigation data" in datasets["nav.airways"].reason

    fir = datasets["nav.fir"]
    expected = sha256(b"a.txt\x001\x00a\x00z.txt\x001\x00z\x00").hexdigest()
    assert (fir.fileCount, fir.sizeBytes, fir.sha256) == (2, 2, expected)


def test_empty_and_legacy_navigation_data_are_classified(tmp_path):
    resources = tmp_path / "resources"
    _write(resources, "navdata/fix.dat", b"")
    _write(resources, "navdata/nav.dat", b"")
    _write(resources, "navdata/waypoints-old.dat", b"legacy waypoints")
    _write(resources, "navdata/apt.zip", b"archive")

    datasets = _by_name(scanBlueSkyResources(resources))

    assert datasets["nav.fix"].status == "rejected"
    assert datasets["nav.fix"].reason == "dataset is empty"
    assert datasets["nav.navaids"].status == "rejected"
    assert datasets["nav.waypoints-old"].status == "reference-only"
    assert "legacy" in datasets["nav.waypoints-old"].reason
    assert datasets["nav.apt-zip"].status == "reference-only"


def test_missing_paths_are_reported_without_failure(tmp_path):
    catalog = scanBlueSkyResources(tmp_path / "missing-resources")

    assert len(catalog.datasets) == 14
    assert all(dataset.status == "rejected" for dataset in catalog.datasets)
    assert all(dataset.fileCount == 0 and dataset.sizeBytes == 0 for dataset in catalog.datasets)
    assert all(dataset.sha256 is None for dataset in catalog.datasets)
    assert _by_name(catalog)["nav.airports"].reason == "dataset path is missing"


def test_performance_sources_docs_and_empty_bada_are_cataloged(tmp_path):
    resources = tmp_path / "resources"
    _write(resources, "performance/OpenAP/model.csv", b"openap")
    _write(resources, "performance/BS/aircraft.xml", b"bs")
    _write(resources, "performance/AC Performance Validation Results.docx", b"doc-a")
    _write(resources, "performance/BADA Validation Results.docx", b"doc-b")
    _write(resources, "performance/BADA/README.md", b"licensed data goes here")

    datasets = _by_name(scanBlueSkyResources(resources))

    for name in (
        "performance.openap",
        "performance.bs",
        "performance.validation-aircraft",
        "performance.validation-bada",
    ):
        assert datasets[name].status == "reference-only"
    bada = datasets["performance.bada"]
    assert bada.status == "rejected"
    assert "no licensed performance data" in bada.reason
    assert bada.fileCount == 0
    assert bada.sizeBytes == 0


def test_bada_payload_is_rejected_without_content_fingerprint(tmp_path):
    resources = tmp_path / "resources"
    _write(resources, "performance/BADA/A320.OPF", b"must not be inspected")

    bada = _by_name(scanBlueSkyResources(resources))["performance.bada"]

    assert bada.status == "rejected"
    assert "outside catalog authorization" in bada.reason
    assert bada.fileCount == 0
    assert bada.sizeBytes == 0
    assert bada.sha256 is None


def _assert_bada_outside_authorization(resources) -> None:
    bada = _by_name(scanBlueSkyResources(resources))["performance.bada"]

    assert bada.status == "rejected"
    assert "outside catalog authorization" in bada.reason
    assert bada.fileCount == 0
    assert bada.sizeBytes == 0
    assert bada.sha256 is None


def test_nested_bada_payload_is_rejected_without_content_fingerprint(tmp_path):
    resources = tmp_path / "resources"
    _write(resources, "performance/BADA/nested/models/A320.OPF", b"must not be inspected")

    _assert_bada_outside_authorization(resources)


def test_nested_bada_synonym_is_rejected_without_content_fingerprint(tmp_path):
    resources = tmp_path / "resources"
    _write(resources, "performance/BADA/nested/tables/SYNONYM.NEW", b"must not be inspected")

    _assert_bada_outside_authorization(resources)


@pytest.mark.parametrize("target_is_directory", [True, False])
def test_bada_symlink_is_rejected_without_content_fingerprint(tmp_path, target_is_directory):
    resources = tmp_path / "resources"
    bada = resources / "performance/BADA"
    bada.mkdir(parents=True)
    target = tmp_path / "target"
    if target_is_directory:
        target.mkdir()
        link = bada / "nested"
    else:
        target.write_bytes(b"must not be inspected")
        link = bada / "README.md"
    try:
        link.symlink_to(target, target_is_directory=target_is_directory)
    except (NotImplementedError, OSError):
        pytest.skip("symlinks are not supported on this platform")

    _assert_bada_outside_authorization(resources)


def test_bada_root_symlink_is_rejected_without_content_fingerprint(tmp_path):
    resources = tmp_path / "resources"
    bada = resources / "performance/BADA"
    bada.parent.mkdir(parents=True)
    target = tmp_path / "target"
    target.mkdir()
    try:
        bada.symlink_to(target, target_is_directory=True)
    except (NotImplementedError, OSError):
        pytest.skip("symlinks are not supported on this platform")

    _assert_bada_outside_authorization(resources)
