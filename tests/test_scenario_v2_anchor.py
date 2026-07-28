from __future__ import annotations

import json
from pathlib import Path

import pytest
from Home.Environment.geodesy import ScenarioAnchor
from Home.Scenarios import Scenario, ScenarioValidationError
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads(
    (ROOT / "FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json").read_text()
)


def uas_payload(*, frame_mode: str, anchor=None, exports=None):
    uas = {
        "vehicle_type": "multirotor",
        "frame_mode": frame_mode,
        "waypoints": [{"east_m": 0, "north_m": 0, "up_m": 20}],
    }
    if anchor is not None:
        uas["anchor"] = anchor
    return {
        "version": 2,
        "name": "anchor-contract",
        "simulation": {"vehicle_family": "uas", "uas": uas},
        "data": {"domains": []},
        "exports": [] if exports is None else exports,
    }


def test_wgs84_anchor_wire_adapter_roundtrips_canonical_names():
    anchor = {
        "latitude_degrees": 43.6,
        "longitude_degrees": 1.44,
        "orthometric_height_m": 150.0,
        "geoid_offset_m": 48.2,
        "horizontal_datum": "WGS84",
        "vertical_datum": "EGM96",
    }
    scenario = Scenario.from_dict(uas_payload(frame_mode="wgs84", anchor=anchor))

    assert scenario.uas.anchor == ScenarioAnchor(43.6, 1.44, 150.0, 48.2, "WGS84", "EGM96")
    assert scenario.to_dict()["simulation"]["uas"]["anchor"] == anchor
    assert Scenario.from_dict(scenario.to_dict()) == scenario


@pytest.mark.parametrize(
    ("anchor", "message"),
    [
        (None, "requires anchor"),
        (
            {
                "latitude_degrees": 91,
                "longitude_degrees": 1.44,
                "orthometric_height_m": 0,
                "geoid_offset_m": 0,
                "horizontal_datum": "WGS84",
                "vertical_datum": "EGM96",
            },
            "latitude",
        ),
        (
            {
                "latitude_degrees": 43.6,
                "longitude_degrees": float("inf"),
                "orthometric_height_m": 0,
                "geoid_offset_m": 0,
                "horizontal_datum": "WGS84",
                "vertical_datum": "EGM96",
            },
            "finite",
        ),
    ],
)
def test_wgs84_frame_rejects_missing_or_invalid_anchor(anchor, message):
    with pytest.raises(ScenarioValidationError, match=message):
        Scenario.from_dict(uas_payload(frame_mode="wgs84", anchor=anchor))


def test_local_only_is_explicit_and_cannot_export_wgs84_formats():
    scenario = Scenario.from_dict(uas_payload(frame_mode="local-only"))
    assert scenario.to_dict()["simulation"]["uas"]["frame_mode"] == "local-only"
    assert "anchor" not in scenario.to_dict()["simulation"]["uas"]

    with pytest.raises(ScenarioValidationError, match="WGS84 export requires anchor"):
        Scenario.from_dict(uas_payload(frame_mode="local-only", exports=["geojson"]))


def test_v2_rejects_implicit_origin_and_anchor_in_local_only_mode():
    payload = uas_payload(frame_mode="local-only")
    del payload["simulation"]["uas"]["frame_mode"]
    with pytest.raises(ScenarioValidationError, match="frame_mode"):
        Scenario.from_dict(payload)

    with pytest.raises(ScenarioValidationError, match="must not include anchor"):
        Scenario.from_dict(
            uas_payload(
                frame_mode="local-only",
                anchor={
                    "latitude_degrees": 0,
                    "longitude_degrees": 0,
                    "orthometric_height_m": 0,
                    "geoid_offset_m": 0,
                    "horizontal_datum": "WGS84",
                    "vertical_datum": "EGM96",
                },
            )
        )


def test_schema_and_examples_follow_anchor_contract():
    validator = Draft202012Validator(SCHEMA)
    for path in (ROOT / "examples/scenarios").glob("*-v2.json"):
        document = json.loads(path.read_text())
        assert not list(validator.iter_errors(document)), path
        parsed = Scenario.from_dict(document)
        assert Scenario.from_dict(parsed.to_dict()) == parsed

