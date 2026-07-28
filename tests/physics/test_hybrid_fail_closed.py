from __future__ import annotations

import json
from pathlib import Path

import pytest
from Home import cli
from Home.BadaAircraftPerformance.BadaAircraftFile import BadaAircraft
from Home.Simulation.physics import (
    HybridPhysicsError,
    HybridRejectionReason,
    PhysicsConfig,
)
from jsonschema import Draft202012Validator


def _hybrid_aircraft(*, enabled: bool) -> BadaAircraft:
    aircraft = BadaAircraft.__new__(BadaAircraft)
    aircraft.physics_mode = "hybrid"
    aircraft.physics_config = PhysicsConfig(
        mode="hybrid", experimental_hybrid_enabled=enabled
    )
    return aircraft


def test_hybrid_default_rejects_before_corrected_or_legacy(monkeypatch):
    aircraft = _hybrid_aircraft(enabled=False)
    monkeypatch.setattr(
        aircraft, "_fly_corrected", lambda *args, **kwargs: pytest.fail("corrected called")
    )
    monkeypatch.setattr(
        aircraft, "_fly_legacy", lambda *args, **kwargs: pytest.fail("legacy called")
    )

    with pytest.raises(HybridPhysicsError) as raised:
        aircraft.fly()

    assert raised.value.reason is HybridRejectionReason.EXPERIMENTAL_DISABLED


@pytest.mark.parametrize(
    "exception",
    [
        pytest.param("capability", id="capability"),
        pytest.param("schedule", id="schedule"),
    ],
)
def test_experimental_hybrid_errors_never_call_legacy(monkeypatch, exception):
    from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import (
        CorrectedCapabilityError,
    )
    from Home.Guidance.SpeedScheduleFile import SpeedScheduleUnavailableError

    aircraft = _hybrid_aircraft(enabled=True)
    error = (
        CorrectedCapabilityError("unsupported phase")
        if exception == "capability"
        else SpeedScheduleUnavailableError(
            band="climb", provenance="test", reason="missing APF schedule"
        )
    )
    monkeypatch.setattr(aircraft, "_fly_corrected", lambda *args, **kwargs: (_ for _ in ()).throw(error))
    monkeypatch.setattr(
        aircraft, "_fly_legacy", lambda *args, **kwargs: pytest.fail("legacy called")
    )

    with pytest.raises(HybridPhysicsError) as raised:
        aircraft.fly()

    expected = (
        HybridRejectionReason.CORRECTED_CAPABILITY
        if exception == "capability"
        else HybridRejectionReason.SPEED_SCHEDULE_UNAVAILABLE
    )
    assert raised.value.reason is expected
    assert raised.value.__cause__ is error


def test_hybrid_flag_is_consistent_across_cli_and_v2_schema():
    parsed = cli.build_parser().parse_args(
        ["--physics-mode", "hybrid", "--experimental-hybrid"]
    )
    assert parsed.experimental_hybrid is True

    schema_path = (
        Path(__file__).parents[2]
        / "FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json"
    )
    validator = Draft202012Validator(json.loads(schema_path.read_text()))
    payload = {
        "version": 2,
        "name": "experimental-hybrid",
        "route": "ABC",
        "simulation": {
            "physics": {
                "mode": "hybrid",
                "experimental_hybrid_enabled": True,
            }
        },
        "data": {"domains": []},
    }
    assert not list(validator.iter_errors(payload))


def test_legacy_hybrid_config_still_parses_but_remains_disabled():
    config = PhysicsConfig.from_mapping({"mode": "hybrid"})
    assert config.mode == "hybrid"
    assert config.experimental_hybrid_enabled is False
