from __future__ import annotations

from argparse import Namespace
from types import SimpleNamespace

import pytest
from Home import cli
from Home.BadaAircraftPerformance.BadaAircraftFile import BadaAircraft
from Home.exceptions import SimulationIncompleteError
from Home.Guidance.FlightPathFile import FlightPath
from Home.Guidance.SimulationResultFile import SimulationResult


def test_cli_does_not_export_incomplete_simulation(tmp_path, monkeypatch):
    exported = []

    class FailedFlightPath:
        def __init__(self, **kwargs): pass
        def computeFlight(self, **kwargs):
            return SimulationResult(False, 'outbound', 1, 2, 3, 2,
                                    terminationReason='fuel-exhausted')
        def createFlightOutputFiles(self): exported.append(True)

    monkeypatch.setattr('Home.Guidance.FlightPathFile.FlightPath', FailedFlightPath)
    args = Namespace(route='ADEP/LFBO/32R-TOU', aircraft='A320', flight_level=310,
                     cruise_mach=.78, mass_kg=62000, time_step=1, bada_dir=None,
                     output_dir=tmp_path, initial_altitude_m=None, initial_speed_mps=None)
    with pytest.raises(SimulationIncompleteError, match='fuel-exhausted'):
        cli.run(args)
    assert exported == []


def test_cli_main_returns_nonzero_for_domain_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, 'run', lambda args: (_ for _ in ()).throw(
        SimulationIncompleteError('stopped')))
    assert cli.main(['--output-dir', str(tmp_path)]) == 2


def bare_bada_aircraft():
    aircraft = object.__new__(BadaAircraft)
    aircraft.StateVector = SimpleNamespace(aircraftStateHistory=[{0.0: [1000.0, 100.0]}])
    aircraft.atmosphere = SimpleNamespace(
        getSpeedOfSoundMetersPerSecond=lambda altitude: 320.0)
    return aircraft


def test_real_bada_constraint_protocol_tracks_gradually_and_verifies_mach():
    aircraft = bare_bada_aircraft()
    aircraft.setConstraintTrueAirSpeed(110.0)
    history_before = tuple(aircraft.StateVector.aircraftStateHistory[-1][0.0])
    speed, altitude = aircraft._applyConstraintTargets(2.0, 100.0, 1000.0)
    assert speed == pytest.approx(102.0)
    assert altitude is None
    assert tuple(aircraft.StateVector.aircraftStateHistory[-1][0.0]) == history_before
    aircraft.setConstraintMach(0.5)
    speed, _ = aircraft._applyConstraintTargets(1.0, speed, 1000.0)
    assert speed == pytest.approx(103.0)


def test_real_bada_constraint_protocol_tracks_altitude_without_teleporting():
    aircraft = bare_bada_aircraft()
    aircraft.setConstraintAltitude(2000.0)
    history_before = tuple(aircraft.StateVector.aircraftStateHistory[-1][0.0])
    speed, altitude = aircraft._applyConstraintTargets(2.0, 100.0, 1000.0)
    assert speed is None
    assert altitude == pytest.approx(1030.0)
    assert tuple(aircraft.StateVector.aircraftStateHistory[-1][0.0]) == history_before


def test_real_bada_airborne_initialization_never_uses_departure_ground_run():
    aircraft = object.__new__(BadaAircraft)
    calls = []
    aircraft.initStateVector = lambda *args: calls.append(args)
    aircraft.setClimbConfiguration = lambda elapsed: calls.append('climb')
    aircraft.setCruiseConfiguration = lambda elapsed: calls.append('cruise')
    aircraft.setDescentConfiguration = lambda elapsed: calls.append('descent')
    aircraft.initializeAirborneState(0.0, 120.0, 3000.0, 'descent')
    assert calls[0] == (0.0, 120.0, 3000.0)
    assert calls[1] == 'descent'


def test_inbound_requires_explicit_initial_state_before_flying():
    flight = object.__new__(FlightPath)
    flight.className = 'FlightPath'
    flight.aircraft = SimpleNamespace()
    flight.fixList = ['A', 'B']
    from Home.Guidance.WayPointFile import WayPoint
    flight.wayPointsDict = {'A': WayPoint('A', 0, 0), 'B': WayPoint('B', 0, 1)}
    flight.departureAirport = flight.departureRunway = None
    flight.arrivalAirport = flight.arrivalRunway = object()
    flight.initialAltitudeMeters = None
    flight.initialTrueAirSpeedMetersSecond = None
    flight.isDomestic = lambda: False
    flight.isOutBound = lambda: False
    flight.isInBound = lambda: True
    flight.getFirstWayPoint = lambda: flight.wayPointsDict['A']
    with pytest.raises(ValueError, match='explicit initial altitude'):
        flight.computeFlight(1.0)
