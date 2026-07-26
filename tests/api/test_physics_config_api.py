from __future__ import annotations

import json
from pathlib import Path

import pytest
from Home.api.schemas import SimulationRequest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

pytestmark = pytest.mark.api


def test_uas_schema_and_api_request_forbid_physics():
    payload = {
        "version": 1,
        "name": "uas",
        "simulation": {
            "vehicle_family": "uas",
            "uas": {
                "vehicle_type": "multirotor",
                "waypoints": [{"east_m": 1, "north_m": 0, "up_m": 20}],
            },
            "physics": {"mode": "legacy"},
        },
    }
    schema_path = (
        Path(__file__).parents[2]
        / "FlightDynamics/Home/Scenarios/schema/scenario-v1.schema.json"
    )
    validator = Draft202012Validator(json.loads(schema_path.read_text()))
    assert list(validator.iter_errors(payload))

    with pytest.raises(ValidationError, match="do not accept physics"):
        SimulationRequest.model_validate(
            {
                "vehicle_family": "uas",
                "uas": {
                    "vehicle_type": "multirotor",
                    "waypoints": [{"east_m": 1, "north_m": 0, "up_m": 20}],
                },
                "physics": {"mode": "legacy"},
            }
        )


@pytest.mark.parametrize(
    "atmosphere,valid",
    [
        ({"sea_level_pressure_pascal": 99_500.0}, True),
        ({"sea_level_pressure_pascal": None}, False),
        ({"reference_sea_level_pressure_pascal": 99_500.0}, True),
        (
            {
                "sea_level_pressure_pascal": 99_500.0,
                "reference_sea_level_pressure_pascal": 99_500.0,
            },
            False,
        ),
        ({"pressure_profile_mode": "standard_isa"}, True),
        (
            {
                "pressure_profile_mode": "standard_isa",
                "delta_isa_kelvin": 0.0,
                "reference_sea_level_pressure_pascal": 101_325.0,
            },
            True,
        ),
        ({"pressure_profile_mode": "standard_isa", "delta_isa_kelvin": 1.0}, False),
        (
            {
                "pressure_profile_mode": "standard_isa",
                "reference_sea_level_pressure_pascal": 100_000.0,
            },
            False,
        ),
        (
            {
                "pressure_profile_mode": "standard_isa",
                "sea_level_pressure_pascal": 100_000.0,
            },
            False,
        ),
    ],
)
def test_atmosphere_contract_matches_json_and_api_schemas(atmosphere, valid):
    payload = {
        "version": 1,
        "name": "atmosphere-contract",
        "route": "ABC",
        "simulation": {"physics": {"atmosphere": atmosphere}},
    }
    schema_path = (
        Path(__file__).parents[2]
        / "FlightDynamics/Home/Scenarios/schema/scenario-v1.schema.json"
    )
    validator = Draft202012Validator(json.loads(schema_path.read_text()))
    schema_valid = not list(validator.iter_errors(payload))

    try:
        SimulationRequest.model_validate(
            {"route": "ABC", "physics": {"atmosphere": atmosphere}}
        )
    except ValidationError:
        api_valid = False
    else:
        api_valid = True

    assert (schema_valid, api_valid) == (valid, valid)
