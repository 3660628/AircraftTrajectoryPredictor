from __future__ import annotations

import math
from dataclasses import FrozenInstanceError

import pytest
from Home.Data import (
    CatalogConflictError,
    DataCatalog,
    DataSelection,
    DataSelectionError,
    DatasetDescriptor,
    DatasetKey,
    DatasetResolver,
    DatasetRole,
    DomainSelection,
    LicenseError,
    LicenseGrant,
    Lineage,
    MergePolicy,
    OverlayError,
    PatchAction,
    PatchOperation,
    Permission,
    UnsafePathError,
    apply_record_overlay,
    bada_registry_descriptors,
    canonical_digest,
    canonical_json,
    tree_digest,
)
from Home.Research import BadaDataRegistry, BadaSourceDescriptor

D0 = "0" * 64


def descriptor(key, digest=D0, *, runtime=Permission.ALLOWED, role=DatasetRole.REFERENCE_ONLY):
    return DatasetDescriptor(
        key,
        role,
        "json",
        "records-v1",
        "rev",
        digest,
        1,
        2,
        LicenseGrant(
            "synthetic", Permission.ALLOWED, runtime, Permission.PROHIBITED, Permission.ALLOWED
        ),
        {"region": "test"},
        {"validated": True},
    )


def test_canonical_json_is_strict_deterministic_and_models_are_immutable():
    assert canonical_json({"b": 2, "a": [1, True]}) == '{"a":[1,true],"b":2}'
    assert canonical_digest({"a": 1, "b": 2}) == canonical_digest({"b": 2, "a": 1})
    with pytest.raises(ValueError):
        canonical_json({"bad": math.nan})
    with pytest.raises(TypeError):
        canonical_json({1: "bad"})
    item = descriptor(DatasetKey("weather", "synthetic", "grid", "1"))
    with pytest.raises(FrozenInstanceError):
        item.mutable = True
    with pytest.raises(TypeError):
        item.coverage["region"] = "changed"


def test_catalog_fails_closed_on_duplicate_drift_license_and_ambiguity():
    key = DatasetKey("weather", "a", "grid", "1")
    catalog = DataCatalog([descriptor(key)])
    with pytest.raises(CatalogConflictError, match="duplicate"):
        catalog.register(descriptor(key))
    with pytest.raises(CatalogConflictError, match="drift"):
        catalog.register(descriptor(key, "1" * 64))
    with pytest.raises(LicenseError):
        DataCatalog(
            [descriptor(key, runtime=Permission.UNKNOWN, role=DatasetRole.RUNTIME_AUTHORITY)]
        )
    catalog.register(descriptor(DatasetKey("weather", "b", "grid", "1")))
    with pytest.raises(DataSelectionError, match="explicit selection"):
        catalog.require_unambiguous("weather")


def test_selection_rejects_implicit_order_policies_and_bundle_digest_is_stable():
    keys = (DatasetKey("weather", "a", "grid", "1"), DatasetKey("weather", "b", "grid", "1"))
    catalog = DataCatalog(descriptor(key) for key in reversed(keys))
    with pytest.raises(ValueError):
        DomainSelection("weather", keys)
    with pytest.raises(ValueError):
        MergePolicy("newest")
    with pytest.raises(TypeError):
        DomainSelection("weather", (keys[0],), "first")
    selection = DataSelection((DomainSelection("weather", keys, MergePolicy.RETAIN_CONFLICTS),))
    first = DatasetResolver(catalog).resolve(selection, runtime=False)
    second = DatasetResolver(DataCatalog(descriptor(key) for key in keys)).resolve(
        selection, runtime=False
    )
    assert first.digest == second.digest


def test_unknown_license_defaults_to_non_redistributable_and_runtime_is_blocked():
    grant = LicenseGrant()
    assert grant.redistribution is Permission.UNKNOWN
    key = DatasetKey("terrain", "restricted", "dem", "1")
    catalog = DataCatalog([descriptor(key, runtime=Permission.UNKNOWN)])
    with pytest.raises(LicenseError):
        DatasetResolver(catalog).resolve(DataSelection((DomainSelection("terrain", (key,)),)))


def test_overlay_is_deterministic_checks_base_and_old_values_and_preserves_base():
    base = {"A": {"value": 1}, "B": {"value": 2}}
    base_digest = canonical_digest(base)
    operations = (
        PatchOperation(
            PatchAction.REPLACE, "A", base_digest, canonical_digest(base["A"]), {"value": 3}
        ),
        PatchOperation(PatchAction.DEPRECATE, "B", base_digest, canonical_digest(base["B"])),
        PatchOperation(PatchAction.ADD, "C", base_digest, value={"value": 4}),
    )
    result = apply_record_overlay(base, operations)
    assert base == {"A": {"value": 1}, "B": {"value": 2}}
    assert result["A"]["value"] == 3 and result["B"]["deprecated"] is True
    assert canonical_digest(result) == canonical_digest(apply_record_overlay(base, operations))
    bad = PatchOperation(PatchAction.DELETE, "A", "1" * 64, canonical_digest(base["A"]))
    with pytest.raises(OverlayError, match="base digest"):
        apply_record_overlay(base, (bad,))
    stale = PatchOperation(PatchAction.DELETE, "A", base_digest, "2" * 64)
    with pytest.raises(OverlayError, match="old value"):
        apply_record_overlay(base, (stale,))


def test_tree_digest_sorts_paths_and_rejects_symlinks(tmp_path):
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "z").write_bytes(b"z")
    (tree / "a").write_bytes(b"a")
    first = tree_digest(tree)
    assert first[1:] == (2, 2)
    assert first == tree_digest(tree)
    outside = tmp_path / "outside"
    outside.write_bytes(b"x")
    try:
        (tree / "link").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unsupported")
    with pytest.raises(UnsafePathError):
        tree_digest(tree)


def test_bada_registry_mapping_preserves_role_coverage_and_metadata_only_digest(tmp_path):
    root = tmp_path / "bada"
    root.mkdir()
    (root / "A320__.OPF").write_bytes(b"opf")
    registry = BadaDataRegistry.scan((BadaSourceDescriptor("test", "BADA3", "3.11", root),))
    mapped = bada_registry_descriptors(registry)[0]
    assert mapped.key == DatasetKey("aircraft-performance", "test", "bada3", "3.11")
    assert mapped.role is DatasetRole.REFERENCE_ONLY
    assert mapped.file_count == 1 and mapped.coverage["A320"]["completeness"] == 0.25
    assert mapped.license.redistribution is Permission.PROHIBITED


def test_descriptor_rejects_absolute_uri():
    with pytest.raises(ValueError, match="absolute"):
        DatasetDescriptor(
            DatasetKey("x", "x", "x", "1"),
            DatasetRole.REFERENCE_ONLY,
            "json",
            "v1",
            "r",
            D0,
            0,
            0,
            uri="/private/data.json",
        )


def test_lineage_changes_descriptor_digest_and_is_canonical():
    parent = DatasetKey("weather", "source", "raw", "1")
    child = DatasetKey("weather", "project", "corrected", "1")
    first = DatasetDescriptor(
        child,
        DatasetRole.SUPPLEMENT,
        "json",
        "v1",
        "rev",
        D0,
        1,
        1,
        LicenseGrant("synthetic", Permission.ALLOWED, Permission.ALLOWED),
        lineage=Lineage((parent,), "quality correction", canonical_digest({"method": "fixed"})),
    )
    second = DatasetDescriptor(
        child,
        DatasetRole.SUPPLEMENT,
        "json",
        "v1",
        "rev",
        D0,
        1,
        1,
        LicenseGrant("synthetic", Permission.ALLOWED, Permission.ALLOWED),
        lineage=Lineage((parent,), "other correction", canonical_digest({"method": "fixed"})),
    )
    assert first.lineage.parents == (parent,)
    assert first.digest != second.digest
