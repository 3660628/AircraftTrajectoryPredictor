from __future__ import annotations

import json
from hashlib import sha256

import pytest
from Home.Research import BadaDataRegistry, BadaSourceDescriptor, defaultBadaSources


def _write(root, name: str, content: bytes = b"data") -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def _source(root, source_id="one", version="3.8.1", role="reference-only", *, recursive=True):
    return BadaSourceDescriptor(source_id, "BADA3", version, root, role, recursive=recursive)


def test_selection_is_explicit_and_same_names_do_not_overwrite(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    _write(first, "A320__.OPF", b"old")
    _write(second, "A320__.OPF", b"new")
    registry = BadaDataRegistry.scan(
        [
            _source(first, "authority", "3.8.1", "runtime-authority"),
            _source(second, "reference", "3.12"),
        ]
    )

    assert registry.select("authority", "BADA3", "3.8.1").role == "runtime-authority"
    assert registry.select("reference", "bada3", "3.12").role == "reference-only"
    assert registry.filesFor("authority", "BADA3", "3.8.1")[0].sha256 == sha256(b"old").hexdigest()
    assert registry.filesFor("reference", "BADA3", "3.12")[0].sha256 == sha256(b"new").hexdigest()
    with pytest.raises(KeyError):
        registry.select("authority", "BADA3", "3.12")


def test_exact_duplicates_and_conflicts_ignore_dataset_version(tmp_path):
    roots = [tmp_path / name for name in ("a", "b", "c")]
    for root, content in zip(roots, (b"same", b"same", b"different"), strict=True):
        _write(root, "A320__.OPF", content)
    registry = BadaDataRegistry.scan(
        [
            _source(roots[0], "a", "3.8.1"),
            _source(roots[1], "b", "3.11"),
            _source(roots[2], "c", "3.12"),
        ]
    )

    duplicate = registry.duplicateGroups()[0]
    assert (duplicate.aircraft, duplicate.kind) == ("A320", "OPF")
    assert [record.sourceId for record in duplicate.records] == ["a", "b"]
    conflict = registry.conflicts()[0]
    assert {record.version for record in conflict.records} == {"3.8.1", "3.11", "3.12"}
    assert len({record.sha256 for record in conflict.records}) == 2


def test_coverage_and_metadata_inventory(tmp_path):
    root = tmp_path / "data"
    for name in (
        "A320__.OPF",
        "A320__.APF",
        "A320__.PTF",
        "A320__.PTD",
        "B738__.OPF",
        "SYNONYM.NEW",
        "BADA.GPF",
        "FILE.LST",
        "ReleaseSummary.txt",
        "ignored.md",
    ):
        _write(root, name, name.encode())
    registry = BadaDataRegistry.scan([_source(root)])

    full, partial = registry.aircraftCoverage("one", "BADA3", "3.8.1")
    assert full.aircraft == "A320" and full.completeness == 1.0 and not full.missingKinds
    assert partial.aircraft == "B738" and partial.availableKinds == ("OPF",)
    assert partial.missingKinds == ("APF", "PTD", "PTF")
    assert {record.kind for record in registry.filesFor("one", "BADA3", "3.8.1")} == {
        "OPF",
        "APF",
        "PTF",
        "PTD",
        "SYNONYM",
        "GPF",
        "LST",
        "RELEASE_SUMMARY",
    }


def test_symlink_and_root_safety(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    _write(real, "A320__.OPF")
    root_link = tmp_path / "root-link"
    root_link.symlink_to(real, target_is_directory=True)
    with pytest.raises(ValueError, match="root must not be a symlink"):
        BadaDataRegistry.scan([_source(root_link)])

    outside = tmp_path / "outside.OPF"
    outside.write_bytes(b"outside")
    (real / "escape.OPF").symlink_to(outside)
    with pytest.raises(ValueError, match="symlinks are not allowed"):
        BadaDataRegistry.scan([_source(real)])

    with pytest.raises(FileNotFoundError):
        BadaDataRegistry.scan([_source(tmp_path / "missing")])


def test_output_is_deterministic_and_json_serializable(tmp_path):
    z, a = tmp_path / "z", tmp_path / "a"
    _write(z, "nested/B738__.PTF", b"z")
    _write(a, "A320__.OPF", b"a")
    sources = [_source(z, "z", "3.12"), _source(a, "a", "3.11")]

    first = BadaDataRegistry.scan(sources).toDict()
    second = BadaDataRegistry.scan(reversed(sources)).toDict()
    assert first == second
    assert json.loads(json.dumps(first, sort_keys=True)) == first
    assert [source["sourceId"] for source in first["sources"]] == ["a", "z"]


def test_authority_restrictions_and_duplicate_registration(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    with pytest.raises(ValueError, match="restricted"):
        _source(root, version="3.12", role="runtime-authority")
    with pytest.raises(ValueError, match="only one"):
        BadaDataRegistry.scan(
            [
                _source(root, "a", role="runtime-authority"),
                _source(root, "b", role="runtime-authority"),
            ]
        )
    with pytest.raises(ValueError, match="duplicate source"):
        BadaDataRegistry.scan([_source(root), _source(root)])


def test_non_recursive_source_excludes_nested_data_lakes(tmp_path):
    root = tmp_path / "authority"
    _write(root, "A320__.OPF", b"authority")
    _write(root, "ExternalDataLake/source/A320__.OPF", b"external")

    registry = BadaDataRegistry.scan(
        [_source(root, "authority", role="runtime-authority", recursive=False)]
    )

    records = registry.filesFor("authority", "BADA3", "3.8.1")
    assert [record.relativePath for record in records] == ["A320__.OPF"]


def test_default_sources_use_exact_paths_below_repository_bada_root(tmp_path):
    sources = defaultBadaSources(tmp_path)
    base = tmp_path / "FlightDynamics" / "Home" / "Bada381DataFiles"
    expected = {
        ("project-bada-381", "BADA3", "3.8.1"): base,
        ("nasa-nats", "BADA3", "unknown-nats-libbada"): (
            base / "ExternalDataLake" / "sources" / "nasa-nats-aa221380" / "libbada"
        ),
        ("kau-tbosim", "BADA3", "3.11"): (
            base / "ExternalDataLake" / "sources" / "kau-tbosim-980bc18" / "bada_311"
        ),
        ("bluesky-performance", "BADA3", "3.12"): (
            base / "ExternalDataLake" / "sources" / "bluesky-performance-54f15bc" / "BADA"
        ),
        ("pybada", "BADA3", "bada_316"): (
            base / "PyBADAReference" / "repository" / "src" / "aircraft" / "BADA3" / "bada_316"
        ),
        ("pybada-offisa", "BADA3", "bada_316_offISA"): (
            base
            / "PyBADAReference"
            / "repository"
            / "src"
            / "aircraft"
            / "BADA3"
            / "bada_316_offISA"
        ),
        ("pybada", "BADA4", "DUMMY"): (
            base / "PyBADAReference" / "repository" / "src" / "aircraft" / "BADA4" / "DUMMY"
        ),
        ("pybada", "BADAH", "DUMMY"): (
            base / "PyBADAReference" / "repository" / "src" / "aircraft" / "BADAH" / "DUMMY"
        ),
    }
    actual = {(source.sourceId, source.family, source.version): source.root for source in sources}

    assert actual == expected
    authority = next(source for source in sources if source.sourceId == "project-bada-381")
    assert authority.role == "runtime-authority"
    assert authority.recursive is False
    pybada = [source for source in sources if source.sourceId.startswith("pybada")]
    assert all(source.role == "external-oracle" for source in pybada)
    assert next(source for source in pybada if source.family == "BADA4").dummyOnly
    assert next(source for source in pybada if source.family == "BADAH").dummyOnly
