from __future__ import annotations

import json
from pathlib import Path

import pytest
from Home.api.schemas import PhysicsConfig, SimulationRequest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

pytestmark = pytest.mark.api


def test_api_accepts_explicit_experimental_hybrid_flag():
    config = PhysicsConfig.model_validate(
        {"mode": "hybrid", "experimental_hybrid_enabled": True}
    )
    assert config.experimental_hybrid_enabled is True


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


@pytest.mark.parametrize("schema_version", [1, 2])
@pytest.mark.parametrize("mode", ["legacy", "hybrid"])
@pytest.mark.parametrize(
    "atmosphere,valid",
    [
        ({}, True),
        ({"delta_isa_kelvin": 0.0}, True),
        ({"sea_level_pressure_pascal": 101_325.0}, True),
        ({"reference_sea_level_pressure_pascal": 101_325.0}, True),
        ({"pressure_profile_mode": "standard_isa"}, True),
        ({"pressure_profile_mode": "bada_isa_deviation"}, True),
        ({"delta_isa_kelvin": 1.0}, False),
        ({"sea_level_pressure_pascal": 99_500.0}, False),
        ({"reference_sea_level_pressure_pascal": 99_500.0}, False),
        ({"pressure_profile_mode": "hydrostatic_delta_isa"}, False),
        (
            {
                "sea_level_pressure_pascal": 101_325.0,
                "reference_sea_level_pressure_pascal": 101_325.0,
            },
            False,
        ),
    ],
)
def test_fixed_isa_atmosphere_contract_matches_json_and_api_schemas(
        schema_version, mode, atmosphere, valid):
    payload = {
        "version": schema_version,
        "name": "atmosphere-contract",
        "route": "ABC",
        "simulation": {"physics": {"mode": mode, "atmosphere": atmosphere}},
    }
    if schema_version == 2:
        payload["data"] = {"domains": []}
    schema_path = (
        Path(__file__).parents[2]
        / f"FlightDynamics/Home/Scenarios/schema/scenario-v{schema_version}.schema.json"
    )
    validator = Draft202012Validator(json.loads(schema_path.read_text()))
    schema_valid = not list(validator.iter_errors(payload))

    try:
        SimulationRequest.model_validate(
            {"route": "ABC", "physics": {"mode": mode, "atmosphere": atmosphere}}
        )
    except ValidationError:
        api_valid = False
    else:
        api_valid = True

    assert (schema_valid, api_valid) == (valid, valid)


@pytest.mark.parametrize("schema_version", [1, 2])
@pytest.mark.parametrize(
    "atmosphere",
    [
        {"delta_isa_kelvin": 5.0},
        {"sea_level_pressure_pascal": 99_500.0},
        {"reference_sea_level_pressure_pascal": 99_500.0},
        {"pressure_profile_mode": "hydrostatic_delta_isa"},
    ],
)
def test_corrected_nonstandard_atmosphere_matches_json_and_api_schemas(
        schema_version, atmosphere):
    payload = {
        "version": schema_version,
        "name": "corrected-atmosphere",
        "route": "ABC",
        "simulation": {
            "physics": {"mode": "corrected", "atmosphere": atmosphere}
        },
    }
    if schema_version == 2:
        payload["data"] = {"domains": []}
    schema_path = (
        Path(__file__).parents[2]
        / f"FlightDynamics/Home/Scenarios/schema/scenario-v{schema_version}.schema.json"
    )
    validator = Draft202012Validator(json.loads(schema_path.read_text()))
    assert not list(validator.iter_errors(payload))
    SimulationRequest.model_validate(
        {"route": "ABC", "physics": {"mode": "corrected", "atmosphere": atmosphere}}
    )


def test_api_rejects_fixed_isa_violation_before_job_submission(tmp_path):
    from fastapi.testclient import TestClient
    from Home.api.app import create_app

    app = create_app(artifact_root=tmp_path)
    api = TestClient(app, headers={"X-ATP-Session-Token": app.state.session_token})
    response = api.post(
        "/api/v1/simulations",
        json={
            "route": "ABC",
            "physics": {
                "mode": "legacy",
                "atmosphere": {"sea_level_pressure_pascal": 99_500.0},
            },
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"

    with pytest.raises(
        ValidationError, match="legacy physics uses the fixed standard ISA atmosphere"
    ):
        SimulationRequest.model_validate(
            {
                "route": "ABC",
                "physics": {
                    "mode": "legacy",
                    "atmosphere": {"sea_level_pressure_pascal": 99_500.0},
                },
            }
        )
