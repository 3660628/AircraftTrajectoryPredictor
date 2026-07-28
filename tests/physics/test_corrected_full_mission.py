from dataclasses import replace
from pathlib import Path

import pytest
from Home.BadaAircraftPerformance.BadaAircraftFile import BadaAircraft
from Home.BadaAircraftPerformance.BadaAirlineProcedureFile import (
    load_airline_procedure_schedule,
)
from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import (
    CorrectedMode,
)
from Home.BadaAircraftPerformance.BadaCorrectedPhaseStepFile import (
    CorrectedPhaseContext,
    advance_phase,
)
from Home.BadaAircraftPerformance.BadaIntegratorFile import NumericState
from Home.BadaAircraftPerformance.BadaKernelParametersFile import (
    BadaKernelParameters,
)
from Home.BadaAircraftPerformance.BadaStepCoordinatorFile import (
    CoordinatedState,
    CoordinatorEventApplicationError,
)
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
    AerodynamicConfiguration,
    FlightPhase,
    SpeedLaw,
)
from Home.Environment.Atmosphere import Atmosphere
from Home.Environment.AtmosphereModel import AtmosphereModel, cas_to_tas
from Home.Environment.Earth import Earth
from Home.Environment.GroundSpeedWind import Wind
from Home.Guidance.SpeedScheduleFile import (
    BADA_GPF_RULES_UNAVAILABLE,
    SpeedSchedule,
    SpeedScheduleUnavailableError,
    SpeedTarget,
)
from Home.Guidance.WayPointFile import WayPoint
from Home.Simulation.physics import PhysicsConfig

pytestmark = [pytest.mark.local_bada, pytest.mark.licensed_data]


PHASES = [
    "departure-ground-run", "take-off", "initial-climb", "climb", "cruise",
    "descent", "approach", "landing", "arrival-ground-run",
]


def _mission(dt=2.0, *, arpm_bands=None):
    root = Path(__file__).parents[2] / "FlightDynamics/Home/Bada381DataFiles"
    aircraft = BadaAircraft(
        "A320", "A320 corrected mission", str(root / "A320__.OPF"),
        Atmosphere(), Earth(), physics_config=PhysicsConfig(mode="corrected"))
    aircraft.setAircraftMassKilograms(62_000.0)
    schedule = load_airline_procedure_schedule(
        root / "A320__.APF", expected_opf_stem="A320__", current_mass=62.0,
        engine_type="Jet", arpm_band_speeds_knots=arpm_bands,
    ).schedule
    if arpm_bands is not None:
        phase_targets = dict(schedule.phase_targets)
        phase_targets["descent"] = SpeedTarget("CAS", 170.0, "synthetic-fixture")
        phase_targets["descent-CAS"] = SpeedTarget("CAS", 170.0, "synthetic-fixture")
        schedule = replace(schedule, phase_targets=phase_targets)
    aircraft.setSpeedSchedule(schedule)
    aircraft.setTargetCruiseFlightLevel(50.0, 0.0)
    aircraft.setTargetCruiseMach(0.70)
    aircraft.departureAirportAltitudeMSLmeters = 0.0
    aircraft.approachWayPoint = WayPoint("APP", 0.0, 1.0, 1_000.0)
    aircraft.arrivalRunWayTouchDownWayPoint = WayPoint("TD", 0.0, 2.0, 0.0)
    aircraft.initStateVector(0.0, 0.1, 0.0)
    position = WayPoint("P", 45.0, 0.0, 0.0)
    elapsed = 0.0
    seen = []
    for _ in range(20_000):
        if not seen or seen[-1] != aircraft.aircraftCurrentConfiguration:
            seen.append(aircraft.aircraftCurrentConfiguration)
        remaining = max(1.0, 300_000.0 - aircraft.StateVector.getCurrentDistanceFlownMeters())
        ended, distance, altitude = aircraft.fly(
            elapsed, dt, remaining, position, remaining,
            wind=Wind(), targetTrackDegrees=90.0)
        elapsed += aircraft.lastFlyDeltaTimeSeconds
        position = position.getWayPointAtDistanceBearing("", distance, 90.0)
        position.setAltitudeMeanSeaLevelMeters(altitude)
        if ended:
            break
    else:
        pytest.fail("corrected A320 mission did not terminate")
    return aircraft, seen, elapsed


def _synthetic_low_altitude_bands():
    return {
        "climb-below-1500": {"target_cas_knots": 160, "source_role": "synthetic-fixture", "ruleset_id": "capability-probe-v1"},
        "climb-1500-3000": {"target_cas_knots": 170, "source_role": "synthetic-fixture", "ruleset_id": "capability-probe-v1"},
        "climb-3000-4000": {"target_cas_knots": 180, "source_role": "synthetic-fixture", "ruleset_id": "capability-probe-v1"},
        "climb-4000-5000": {"target_cas_knots": 190, "source_role": "synthetic-fixture", "ruleset_id": "capability-probe-v1"},
        "climb-5000-6000": {"target_cas_knots": 200, "source_role": "synthetic-fixture", "ruleset_id": "capability-probe-v1"},
        "descent-below-1000": {"target_cas_knots": 170, "source_role": "synthetic-fixture", "ruleset_id": "capability-probe-v1"},
        "descent-1000-1500": {"target_cas_knots": 170, "source_role": "synthetic-fixture", "ruleset_id": "capability-probe-v1"},
        "descent-1500-2000": {"target_cas_knots": 170, "source_role": "synthetic-fixture", "ruleset_id": "capability-probe-v1"},
        "descent-2000-3000": {"target_cas_knots": 160, "source_role": "synthetic-fixture", "ruleset_id": "capability-probe-v1"},
    }


def test_ground_to_airborne_nominal_requires_version_matched_gpf_rules():
    with pytest.raises(CoordinatorEventApplicationError) as caught:
        _mission()
    unavailable = caught.value.__cause__
    assert isinstance(unavailable, SpeedScheduleUnavailableError)
    assert unavailable.reason == BADA_GPF_RULES_UNAVAILABLE
    assert unavailable.logical_id == "BADA.GPF"
    assert unavailable.required_family == "BADA3"
    assert unavailable.required_version == "3.8.1"


def test_ground_to_airborne_capture_completes_with_fixture_rules():
    aircraft, phases, _ = _mission(arpm_bands=_synthetic_low_altitude_bands())
    event_ids = [
        event_id
        for sample in aircraft.canonicalTrajectorySamples
        for event_id in sample.eventIds
    ]
    assert "liftoff" in event_ids
    assert "speed-captured" in event_ids
    assert event_ids.index("liftoff") < event_ids.index("speed-captured")
    assert phases[:3] == ["departure-ground-run", "take-off", "initial-climb"]


def _airborne_phase_chain(dt):
    root = Path(__file__).parents[2] / "FlightDynamics/Home/Bada381DataFiles"
    parameters = BadaKernelParameters.from_opf_path(root / "A320__.OPF", aircraft_id="A320")
    parsed = load_airline_procedure_schedule(
        root / "A320__.APF", expected_opf_stem="A320__", current_mass=62.0,
        engine_type="Jet",
    ).schedule
    schedule_hold = parsed.phase_targets["climb-CAS"]
    assert schedule_hold.source_role == "apf"
    schedule = SpeedSchedule({
        key: schedule_hold for key in (
            "climb", "climb-CAS", "cruise", "cruise-CAS",
            "descent", "descent-CAS",
        )
    })
    atmosphere = AtmosphereModel(reference_sea_level_pressure_pa=98_000.0)
    context = CorrectedPhaseContext(
        parameters, atmosphere, schedule, 45.0, 90.0, Wind(), 0.0,
        0.0, 0.0, 7_000.0, 5_000.0, 75_000.0, parameters.mass.minimum_kg,
    )
    geometric_altitude = 6_300.0
    pressure_altitude = 6_800.0
    state_at_start = atmosphere.state_for_dynamics(geometric_altitude, pressure_altitude)
    current = CoordinatedState(
        NumericState.from_dynamics(
            geometric_altitude_m=geometric_altitude,
            pressure_altitude_geopotential_m=pressure_altitude,
            tas_mps=cas_to_tas(schedule_hold.value * 0.514444444, state_at_start),
            distance_m=0.0,
            mass_kg=62_000.0,
        ),
        CorrectedMode(FlightPhase.CLIMB, AerodynamicConfiguration.CLEAN, SpeedLaw.CAS),
    )
    events = []
    elapsed = 0.0
    for _ in range(round(1_000.0 / dt)):
        result = advance_phase(current, dt, context)
        events.extend(record.event_id for record in result.event_records)
        current = result.final_state
        elapsed += result.effective_dt
        assert current.numeric.geometric_altitude_m != pytest.approx(
            current.numeric.pressure_altitude_geopotential_m, abs=1.0
        )
        if current.mode.phase is FlightPhase.DESCENT:
            return current, tuple(events), elapsed
    pytest.fail("airborne APF schedule-hold chain did not reach descent")


def test_real_apf_airborne_phase_chain_preserves_dual_hp_and_event_order():
    final, events, elapsed = _airborne_phase_chain(2.0)
    assert events == ("top-of-climb", "top-of-descent")
    assert final.mode.phase is FlightPhase.DESCENT
    assert final.numeric.pressure_altitude_geopotential_m != pytest.approx(
        final.numeric.geometric_altitude_m, abs=1.0
    )
    assert elapsed > 0.0


def test_real_apf_airborne_phase_chain_has_stable_dt_refinement():
    coarse, coarse_events, coarse_time = _airborne_phase_chain(4.0)
    fine, fine_events, fine_time = _airborne_phase_chain(2.0)
    assert coarse_events == fine_events == ("top-of-climb", "top-of-descent")
    assert abs(coarse_time - fine_time) <= 4.0
    assert abs(coarse.numeric.mass - fine.numeric.mass) < 2.0
    assert abs(coarse.numeric.distance - fine.numeric.distance) < 500.0
