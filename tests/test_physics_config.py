from __future__ import annotations

import json
import math
import os
import warnings
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

import pytest
from Home import cli
from Home.api.schemas import SimulationRequest as ApiSimulationRequest
from Home.Guidance.SimulationResultFile import SimulationResult
from Home.Guidance.WayPointFile import WayPoint
from Home.Scenarios import Scenario, ScenarioRepository, ScenarioValidationError
from Home.Simulation import (
    AtmosphereConfig,
    PhysicsConfig,
    SimulationRequest,
    SimulationRunner,
)
from jsonschema import Draft202012Validator
from pydantic import ValidationError


def _legacy_result() -> SimulationResult:
    # Project-owned orchestration baseline; no licensed BADA numerical data is embedded.
    return SimulationResult(
        completed=True,
        flightType="synthetic",
        elapsedTimeSeconds=12.5,
        distanceMeters=3456.0,
        initialMassKilograms=62000.0,
        finalMassKilograms=61987.5,
        terminationReason="completed",
    )


def test_physics_config_is_strict_and_defaults_to_legacy():
    assert PhysicsConfig().mode == "legacy"
    assert PhysicsConfig().implementation == "legacy"
    assert PhysicsConfig().availability == "available"
    assert PhysicsConfig(mode="corrected").implementation == "corrected"
    assert PhysicsConfig(mode="corrected").availability == "available"
    assert PhysicsConfig(mode="hybrid").implementation == "hybrid"
    with pytest.raises(ValueError, match="finite"):
        AtmosphereConfig(delta_isa_kelvin=float("nan"))
    with pytest.raises(ValueError, match="between"):
        AtmosphereConfig(reference_sea_level_pressure_pascal=0)
    with pytest.raises(ValueError, match="iterations"):
        PhysicsConfig(event_max_iterations=0)
    with pytest.raises(ValueError, match="unknown physics"):
        PhysicsConfig.from_mapping({"unknown": 1})
    with pytest.raises(ValueError, match="unknown atmosphere"):
        PhysicsConfig.from_mapping({"atmosphere": {"lapse_rate": -0.0065}})


def test_injected_manifest_serialization_is_truthful(tmp_path):
    request = SimulationRequest(
        "synthetic-route", output_root=tmp_path, run_id="injected", exporters=()
    )
    run = SimulationRunner(compute=lambda _: _legacy_result()).run(request)
    manifest = json.loads((run.directory / "manifest.json").read_text())
    physics = manifest["metadata"]["request"]["physics"]
    assert physics["implementation"] == "legacy"
    assert physics["availability"] == "available"
    assert manifest["metadata"]["request"]["computeProvider"] == "injected"


def test_explicit_corrected_reaches_compute(tmp_path):
    called = False

    def compute(_):
        nonlocal called
        called = True
        return _legacy_result()

    run = SimulationRunner(compute=compute).run(
        SimulationRequest(
            "synthetic-route", output_root=tmp_path,
            physics=PhysicsConfig(mode="corrected"), exporters=(),
        )
    )
    assert called is True
    assert run.completed


def test_legacy_rejects_corrected_only_tuning_instead_of_ignoring_it(tmp_path):
    with pytest.raises(ValueError, match="tuning parameters require the corrected kernel"):
        SimulationRunner(compute=lambda _: _legacy_result()).run(
            SimulationRequest(
                "synthetic-route", output_root=tmp_path, exporters=(),
                physics=PhysicsConfig(event_max_iterations=41),
            )
        )

def test_scenario_v1_old_and_physics_roundtrip(tmp_path):
    old = Scenario.from_dict(
        {"version": 1, "name": "old", "route": "ABC", "simulation": {}}
    )
    assert old.physics == PhysicsConfig()
    configured = Scenario(
        "physics",
        "ABC",
        physics=PhysicsConfig(
            mode="legacy",
            event_max_iterations=64,
            atmosphere=AtmosphereConfig(5.0, 100000.0),
        ),
    )
    repository = ScenarioRepository(tmp_path)
    assert repository.load(repository.save(configured)) == configured


def _uas_payload():
    return {
        "version": 1,
        "name": "uas",
        "simulation": {
            "vehicle_family": "uas",
            "uas": {
                "vehicle_type": "multirotor",
                "waypoints": [{"east_m": 1, "north_m": 0, "up_m": 20}],
            },
        },
    }


def test_uas_forbids_physics_across_schema_python_api_and_serializer():
    payload = _uas_payload()
    schema_path = (
        __import__("pathlib").Path(__file__).parents[1]
        / "FlightDynamics/Home/Scenarios/schema/scenario-v1.schema.json"
    )
    validator = Draft202012Validator(json.loads(schema_path.read_text()))
    assert list(validator.iter_errors(payload)) == []
    with_physics = json.loads(json.dumps(payload))
    with_physics["simulation"]["physics"] = {"mode": "legacy"}
    assert list(validator.iter_errors(with_physics))
    with pytest.raises(ScenarioValidationError, match="do not accept"):
        Scenario.from_dict(with_physics)
    with pytest.raises(ValidationError, match="do not accept physics"):
        ApiSimulationRequest.model_validate({
            "vehicle_family": "uas",
            "uas": payload["simulation"]["uas"],
            "physics": {"mode": "legacy"},
        })
    scenario = Scenario.from_dict(payload)
    assert "physics" not in scenario.to_dict()["simulation"]

def test_cli_physics_flags_and_old_namespace_compatibility(tmp_path, monkeypatch):
    captured = []

    def fake_run(self, request):
        captured.append(request)
        return SimpleNamespace(completed=True, directory=tmp_path / "run")

    monkeypatch.setattr("Home.Simulation.SimulationRunner.run", fake_run)
    base = dict(
        route="ABC", aircraft="A320", flight_level=310, cruise_mach=.78, mass_kg=62000,
        time_step=1, initial_altitude_m=None, initial_speed_mps=None, bada_dir=None,
        output_dir=tmp_path / "out", scenario=None, exporters=(), database=None, run_id=None,
    )
    cli.run(Namespace(**base))
    assert captured[-1].physics == PhysicsConfig()
    cli.run(
        Namespace(
            **base, physics_mode="legacy", delta_isa_k=0.0,
            sea_level_pressure_pa=100000.0
        )
    )
    assert captured[-1].physics == PhysicsConfig(
        mode="legacy", atmosphere=AtmosphereConfig(0.0, 100000.0)
    )


def test_atmosphere_wire_alias_migrates_and_new_name_is_serialized():
    with pytest.warns(DeprecationWarning, match="deprecated"):
        config = PhysicsConfig.from_mapping(
            {"atmosphere": {"sea_level_pressure_pascal": 100_000.0}}
        )
    assert config.atmosphere.reference_sea_level_pressure_pascal == 100_000.0
    atmosphere = config.to_dict()["atmosphere"]
    assert atmosphere["reference_sea_level_pressure_pascal"] == 100_000.0
    assert "sea_level_pressure_pascal" not in atmosphere
    assert atmosphere["pressure_profile_mode"] == "bada_isa_deviation"


def test_scenario_legacy_pressure_key_reads_but_writes_new_name(tmp_path):
    payload = {
        "version": 1,
        "name": "legacy-atmosphere",
        "route": "ABC",
        "simulation": {
            "physics": {
                "atmosphere": {"sea_level_pressure_pascal": 99_500.0}
            }
        },
    }
    with pytest.warns(DeprecationWarning):
        scenario = Scenario.from_dict(payload)
    serialized = scenario.to_dict()["simulation"]["physics"]["atmosphere"]
    assert serialized["reference_sea_level_pressure_pascal"] == 99_500.0
    assert "sea_level_pressure_pascal" not in serialized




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
        (
            {
                "pressure_profile_mode": "standard_isa",
                "delta_isa_kelvin": 1.0,
            },
            False,
        ),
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
def test_atmosphere_contract_matches_schema_domain_and_api(atmosphere, valid):
    payload = {
        "version": 1,
        "name": "atmosphere-contract",
        "route": "ABC",
        "simulation": {"physics": {"atmosphere": atmosphere}},
    }
    schema_path = (
        Path(__file__).parents[1]
        / "FlightDynamics/Home/Scenarios/schema/scenario-v1.schema.json"
    )
    validator = Draft202012Validator(json.loads(schema_path.read_text()))
    schema_valid = not list(validator.iter_errors(payload))

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            Scenario.from_dict(payload)
    except ScenarioValidationError:
        domain_valid = False
    else:
        domain_valid = True

    api_payload = {
        "route": "ABC",
        "physics": {"atmosphere": atmosphere},
    }
    try:
        ApiSimulationRequest.model_validate(api_payload)
    except ValidationError:
        api_valid = False
    else:
        api_valid = True

    assert (schema_valid, domain_valid, api_valid) == (valid, valid, valid)

def _synthetic_legacy_aircraft():
    from Home.BadaAircraftPerformance.BadaAircraftFile import BadaAircraft
    from test_phase2_invariants import _cruise_configuration_for_fly_state

    base = _cruise_configuration_for_fly_state()
    aircraft = BadaAircraft.__new__(BadaAircraft)
    aircraft.__dict__.update(base.__dict__)
    aircraft.physics_mode = "legacy"
    aircraft.physics_config = PhysicsConfig()
    aircraft.speedSchedule = None
    aircraft.aircraftMass.getCurrentMassKilograms = (
        lambda: aircraft.aircraftMass.mass_kilograms
    )
    return aircraft


def test_synthetic_legacy_fly_numerical_baseline(monkeypatch):
    aircraft = _synthetic_legacy_aircraft()
    legacy_calls = 0
    original = aircraft._fly_legacy

    def spy(*args, **kwargs):
        nonlocal legacy_calls
        legacy_calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(aircraft, "_fly_legacy", spy)
    terminated, distance_m, altitude_m = aircraft.fly(
        0.0, 1.0, 100_000.0, WayPoint("P", 0.0, 0.0, 3_000.0), 100_000.0
    )
    state = list(aircraft.StateVector.aircraftStateHistory[-1].values())[0]
    assert legacy_calls == 1
    assert terminated is False
    assert len(aircraft.StateVector.aircraftStateHistory) == 2
    assert distance_m == pytest.approx(100.0)
    assert altitude_m == pytest.approx(3_000.0)
    assert state[:5] == pytest.approx([3_000.0, 100.0, 100.0, 100_000.0, 10_000.0])
    assert aircraft.aircraftMass.mass_kilograms == pytest.approx(10_000.0)


def test_bada_corrected_dispatch_never_calls_legacy(monkeypatch):
    aircraft = _synthetic_legacy_aircraft()
    aircraft.physics_mode = "corrected"
    monkeypatch.setattr(
        aircraft, "_fly_legacy",
        lambda *args, **kwargs: pytest.fail("corrected dispatched to legacy"),
    )
    with pytest.raises(AttributeError, match="badaPerformanceFilePath"):
        aircraft.fly(
            0.0, 1.0, 100_000.0,
            WayPoint("P", 0.0, 0.0, 3_000.0), 100_000.0,
        )



@pytest.mark.local_bada
def test_local_bada_381_a320_legacy_one_step_contract(monkeypatch):
    from Home.BadaAircraftPerformance.BadaAircraftDatabaseFile import BADA_DIRECTORY_ENV
    from Home.BadaAircraftPerformance.BadaAircraftFile import BadaAircraft
    from Home.Environment.Atmosphere import Atmosphere
    from Home.Environment.Earth import Earth

    def require(condition, field_name):
        if not condition:
            pytest.fail(f"local BADA invariant failed: {field_name}", pytrace=False)

    default_bada_dir = (
        Path(__file__).parents[1] / "FlightDynamics/Home/Bada381DataFiles"
    )
    bada_dir = Path(os.environ.get(BADA_DIRECTORY_ENV, default_bada_dir))
    opf_path = bada_dir / "A320__.OPF"
    required = os.environ.get("ATP_REQUIRE_LOCAL_BADA") == "1"
    if not opf_path.is_file():
        if required:
            pytest.fail("local BADA A320 OPF is required but unavailable", pytrace=False)
        pytest.skip("local BADA A320 OPF is unavailable")
    aircraft = BadaAircraft(
        "A320", "local-bada-381-a320-test", str(opf_path), Atmosphere(), Earth(),
        physics_config=PhysicsConfig(),
    )
    aircraft.setAircraftMassKilograms(62_000.0)
    aircraft.setTargetCruiseFlightLevel(310.0, 0.0)
    aircraft.setTargetCruiseMach(0.78)
    aircraft.initializeAirborneState(0.0, 150.0, 3_000.0, configuration="cruise")
    aircraft.setTargetApproachWayPoint(WayPoint("APP", 0.0, 1.0, 1_000.0))
    aircraft.setArrivalRunwayTouchDownWayPoint(
        WayPoint("TD", 0.0, 1.1, 100.0)
    )
    initial_mass = aircraft.getAircraftCurrentMassKilograms()
    initial_history_length = len(aircraft.StateVector.aircraftStateHistory)
    legacy_calls = 0
    original = aircraft._fly_legacy

    def spy(*args, **kwargs):
        nonlocal legacy_calls
        legacy_calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(aircraft, "_fly_legacy", spy)
    terminated, distance_m, altitude_m = aircraft.fly(
        0.0, 1.0, 100_000.0, WayPoint("P", 0.0, 0.0, 3_000.0), 100_000.0
    )
    sample = aircraft.StateVector.aircraftStateHistory[-1]
    current_mass = aircraft.getAircraftCurrentMassKilograms()
    finite_fields = {
        "distance_m": distance_m,
        "altitude_m": altitude_m,
        "state_altitude": sample.altitudeMeanSeaLevelMeters,
        "state_speed": sample.trueAirSpeedMetersPerSecond,
        "state_distance": sample.totalDistanceFlownMeters,
        "state_remaining_distance": sample.distanceStillToFlyMeters,
        "state_mass": sample.aircraftMassKilograms,
        "state_flight_path_angle": sample.flightPathAngleDegrees,
        "state_thrust": sample.thrustNewtons,
        "state_drag": sample.dragNewtons,
        "state_lift": sample.liftNewtons,
        "state_bank_angle": sample.bankAngleDegrees,
        "aircraft_mass": current_mass,
    }

    require(legacy_calls == 1, "legacy_call_count")
    require(
        len(aircraft.StateVector.aircraftStateHistory) == initial_history_length + 1,
        "history_length",
    )
    require(isinstance(terminated, bool) and not terminated, "termination")
    require(aircraft.aircraftCurrentConfiguration == "cruise", "configuration")
    for field_name, value in finite_fields.items():
        require(math.isfinite(value), field_name)
    require(distance_m > 0.0, "distance_positive")
    require(current_mass <= initial_mass, "mass_non_increasing")
    require(
        aircraft.getMinimumMassKilograms()
        <= current_mass
        <= aircraft.getMaximumMassKilograms(),
        "mass_envelope",
    )
    require(
        math.isclose(sample.aircraftMassKilograms, current_mass),
        "state_aircraft_mass_consistency",
    )

