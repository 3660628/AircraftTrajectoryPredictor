from dataclasses import replace

import pytest
from Home.BadaAircraftPerformance.BadaAircraftConfigurationFile import (
    AircraftConfiguration,
)
from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import CorrectedMode
from Home.BadaAircraftPerformance.BadaCorrectedPhaseStepFile import (
    CorrectedPhaseContext,
    CorrectedPhaseModel,
)
from Home.BadaAircraftPerformance.BadaIntegratorFile import NumericState
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
    AerodynamicConfiguration as Config,
)
from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
    FlightPhase,
    SpeedLaw,
)
from Home.Environment.AtmosphereModel import (
    FIFTY_FEET_METERS,
    AtmosphereModel,
    geometric_agl_at_or_above,
)
from Home.Environment.GroundSpeedWind import Wind
from Home.Guidance.SpeedScheduleFile import SpeedSchedule


@pytest.mark.parametrize(
    ("height_ft", "reached"),
    [(49.999, False), (50.0, True), (50.001, True)],
)
def test_shared_50ft_policy_uses_geometric_agl(height_ft, reached):
    airport_elevation_m = 2_250.0
    geometric_altitude_m = airport_elevation_m + height_ft * 0.3048

    assert FIFTY_FEET_METERS == 50 * 0.3048
    assert geometric_agl_at_or_above(
        geometric_altitude_m, airport_elevation_m, FIFTY_FEET_METERS
    ) is reached
    assert AircraftConfiguration.initialClimbHeightReached(
        geometric_altitude_m, airport_elevation_m
    ) is reached


def test_corrected_50ft_event_uses_geometric_agl_not_pressure_altitude():
    context = CorrectedPhaseContext(
        object(), AtmosphereModel(), SpeedSchedule(), 45.0, 90.0, Wind(), 0.0,
        2_250.0, 2_250.0, 10_000.0, 3_000.0, 100_000.0, 40_000.0,
    )
    mode = CorrectedMode(FlightPhase.TAKEOFF, Config.TAKEOFF, SpeedLaw.CAS)
    below = NumericState.from_dynamics(
        geometric_altitude_m=context.departure_elevation_m + 49.999 * 0.3048,
        pressure_altitude_geopotential_m=9_000.0,
        tas_mps=100.0,
        distance_m=0.0,
        mass_kg=60_000.0,
    )
    event = next(
        event
        for event in CorrectedPhaseModel(context).events(below, mode)
        if event.event_id == "initial-climb"
    )

    assert event.value(type("Snapshot", (), {"numeric": below})()) < 0.0
    same_geometry = replace(below, pressure_altitude_geopotential_m=-500.0)
    assert event.value(type("Snapshot", (), {"numeric": same_geometry})()) < 0.0
    at_threshold = replace(
        below, geometric_altitude_m=context.departure_elevation_m + FIFTY_FEET_METERS
    )
    assert event.value(type("Snapshot", (), {"numeric": at_threshold})()) == pytest.approx(0.0)


def test_nonstandard_qnh_and_delta_isa_keep_altitude_datums_independent():
    model = AtmosphereModel(
        reference_sea_level_pressure_pa=95_000.0, delta_isa_k=18.0
    )
    first = model.state_at(2_000.0)
    same_geometric = model.state_for_dynamics(
        geometric_altitude_m=2_000.0,
        pressure_altitude_geopotential_m=4_000.0,
    )
    same_pressure = model.state_for_dynamics(
        geometric_altitude_m=3_000.0,
        pressure_altitude_geopotential_m=4_000.0,
    )

    assert first.geometric_altitude_m == 2_000.0
    assert first.pressure_altitude_geopotential_m != pytest.approx(2_000.0)
    assert same_geometric.geometric_altitude_m == first.geometric_altitude_m
    assert same_geometric.pressure_altitude_geopotential_m != first.pressure_altitude_geopotential_m
    assert same_pressure.pressure_altitude_geopotential_m == same_geometric.pressure_altitude_geopotential_m
    assert same_pressure.geometric_altitude_m != same_geometric.geometric_altitude_m
