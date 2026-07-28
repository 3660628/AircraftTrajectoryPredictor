from __future__ import annotations

import json
from argparse import Namespace
from types import SimpleNamespace

import pytest
from Home import cli
from Home.Data import DataSelectionError, DatasetKey, unregistered_local_bundle
from Home.Data.application_catalog import application_catalog, resolve_application_runtime_bundle


def _key(value: DatasetKey) -> dict[str, str]:
    return {
        "domain": value.domain,
        "source_id": value.source_id,
        "dataset_id": value.dataset_id,
        "version": value.version,
    }


def test_application_catalog_registers_only_bindable_packaged_uas_data():
    catalog = application_catalog()
    parameters = catalog.require_unambiguous("uas-platform-parameters")
    assert parameters.coverage["platform_id"] == "crazyflie_2_1_public_v1"
    assert catalog.list("uas") == ()
    assert catalog.list_prefix("uas") == (parameters,)


def test_runtime_selection_rejects_unregistered_and_duplicate_overlay_base():
    unknown = {"domains": [{"domain": "weather", "keys": [{
        "domain": "weather", "source_id": "local", "dataset_id": "grid", "version": "1"
    }]}]}
    with pytest.raises(DataSelectionError, match="not registered"):
        resolve_application_runtime_bundle(unknown)

    parameters = application_catalog().require_unambiguous("uas-platform-parameters")
    duplicate = {"domains": [{
        "domain": parameters.key.domain,
        "keys": [_key(parameters.key)],
        "merge_policy": "overlay-explicit",
        "overlays": [_key(parameters.key)],
    }]}
    with pytest.raises(DataSelectionError, match="overlay"):
        resolve_application_runtime_bundle(duplicate)


def test_cli_scenario_v2_passes_resolved_bundle_and_manifest_digest(tmp_path, monkeypatch):
    parameters = application_catalog().require_unambiguous("uas-platform-parameters")
    scenario = {
        "version": 2,
        "name": "catalog-bound",
        "simulation": {
            "vehicle_family": "uas",
            "uas": {
                "vehicle_type": "multirotor",
                "dynamics": "point_mass_v1",
                "waypoints": [{"east_m": 1, "north_m": 0, "up_m": 20}],
                "frame_mode": "local-only",
            },
        },
        "data": {"domains": [{"domain": parameters.key.domain, "keys": [_key(parameters.key)]}]},
        "exports": ["json"],
    }
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps(scenario), encoding="utf-8")
    captured = {}

    def fake_run(self, request):
        captured["request"] = request
        return SimpleNamespace(completed=True, directory=tmp_path / "run")

    monkeypatch.setattr("Home.Simulation.SimulationRunner.run", fake_run)
    cli.run(Namespace(
        route="unused", aircraft="A320", flight_level=310, cruise_mach=.78,
        mass_kg=62000, time_step=1, initial_altitude_m=None, initial_speed_mps=None,
        bada_dir=None, output_dir=tmp_path / "out", scenario=path, exporters=None,
        database=None, run_id=None,
    ))
    request = captured["request"]
    assert request.data_bundle is not None
    assert request.metadata["dataSelectionDigest"] == request.data_bundle.digest


def test_unregistered_local_data_requires_explicit_license_provenance(tmp_path):
    weather = tmp_path / "weather.nc"
    weather.write_bytes(b"local")
    with pytest.raises(DataSelectionError, match="explicit license provenance"):
        unregistered_local_bundle(weather_path=weather, weather_format="netcdf")
