from __future__ import annotations

import warnings

import pytest
from Home.Data import (
    DataCatalog,
    DataSelection,
    DataSelectionError,
    DatasetKey,
    DatasetRole,
    DomainSelection,
    LicenseGrant,
    Permission,
    descriptor_from_path,
    resolve_runtime_bundle,
)
from Home.Scenarios import Scenario, ScenarioValidationError


def test_v1_migration_is_deterministic_and_warns():
    payload = {"version": 1, "name": "old", "route": "ABC", "simulation": {}}
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        first = Scenario.from_dict(payload)
        second = Scenario.from_dict(payload)
    assert first.to_dict() == second.to_dict()
    assert first.to_dict()["simulation"]["aircraft"] == "A320"
    assert first.legacy_profile == "legacy-defaults-v1" and len(caught) == 2


def test_v2_strict_data_selection_roundtrip():
    key = {"domain": "weather", "source_id": "test", "dataset_id": "grid", "version": "1"}
    payload = {
        "version": 2,
        "name": "v2",
        "route": "ABC",
        "simulation": {},
        "data": {"domains": [{"domain": "weather", "keys": [key]}]},
    }
    parsed = Scenario.from_dict(payload)
    assert Scenario.from_dict(parsed.to_dict()) == parsed
    assert parsed.data.domains[0].keys[0].dataset_id == "grid"
    with pytest.raises(ScenarioValidationError, match="invalid data"):
        Scenario.from_dict(payload | {"data": {"domains": [], "extra": True}})


def test_runtime_binding_detects_digest_drift_and_digest_is_path_independent(tmp_path):
    path = tmp_path / "weather.nc"
    path.write_bytes(b"one")
    key = DatasetKey("weather", "test", "grid", "1")
    grant = LicenseGrant("test", Permission.ALLOWED, Permission.ALLOWED)
    descriptor = descriptor_from_path(
        key=key,
        path=path,
        role=DatasetRole.RUNTIME_AUTHORITY,
        format="netcdf",
        schema="cf-v1",
        source_revision="1",
        license=grant,
        uri="weather.nc",
    )
    selection = DataSelection((DomainSelection("weather", (key,)),))
    bundle = resolve_runtime_bundle(DataCatalog((descriptor,)), selection, {key: path})
    assert bundle.digest == bundle.resolved.digest
    path.write_bytes(b"two")
    with pytest.raises(DataSelectionError, match="drift"):
        bundle.validate()
