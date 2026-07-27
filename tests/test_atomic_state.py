from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest
from Home.BadaAircraftPerformance.BadaAircraftFile import BadaAircraft
from Home.BadaAircraftPerformance.BadaAircraftStateVectorFile import StateVector
from Home.Guidance.WayPointFile import WayPoint
from Home.Simulation.atomic import StepInput, StepProposal


class _Mass:
    def __init__(self):
        self.currentMassKilograms = 10_000.0

    def getCurrentMassKilograms(self):
        return self.currentMassKilograms


def _aircraft():
    aircraft = object.__new__(BadaAircraft)
    aircraft.physics_mode = "legacy"
    aircraft.speedSchedule = None
    aircraft.aircraftCurrentConfiguration = "cruise"
    aircraft.constraintTargetTrueAirSpeedMetersSecond = None
    aircraft.constraintTargetMach = None
    aircraft.constraintTargetAltitudeMeters = None
    aircraft.aircraftMass = _Mass()
    aircraft.StateVector = StateVector.__new__(StateVector)
    aircraft.StateVector.aircraftStateHistory = []
    aircraft.StateVector.initStateVector(0.0, 100.0, 1000.0, 10_000.0)
    aircraft.canonicalTrajectorySamples = []
    aircraft.lastStepProposal = None
    aircraft.lastTerminationReason = None
    aircraft.energyShareFactor = SimpleNamespace(currentSpeedConfiguration="cas")
    aircraft.atmosphere = SimpleNamespace(getSpeedOfSoundMetersPerSecond=lambda _: 320.0)
    return aircraft


def test_step_contract_is_immutable_and_validates_effective_dt():
    step = StepInput(0.0, 1.0, 45.0, 2.0, 1000.0, 100.0, 10_000.0, "cruise")
    proposal = StepProposal(step, 0.5, 50.0, 1000.0, 100.0, 9999.0, "cruise")
    proposal.validate()
    with pytest.raises(Exception):
        step.requested_dt = 2.0


def test_failed_legacy_candidate_rolls_back_every_mutation(monkeypatch):
    aircraft = _aircraft()
    original = tuple(next(iter(aircraft.StateVector.aircraftStateHistory[-1].values())))

    def failing_super(self, *args, **kwargs):
        self.aircraftMass.currentMassKilograms -= 10.0
        self.aircraftCurrentConfiguration = "descent"
        self.StateVector.updateAircraftStateVector(
            1.0, 101.0, 1001.0, 101.0, 900.0, 9990.0, 0.0, 1.0, 2.0, 3.0, False)
        raise RuntimeError("candidate failed")

    monkeypatch.setattr(
        "Home.BadaAircraftPerformance.BadaAircraftConfigurationFile.AircraftConfiguration.fly",
        failing_super)
    position = WayPoint("P", 45.0, 2.0, 1000.0)
    with pytest.raises(RuntimeError, match="candidate failed"):
        aircraft._fly_legacy(0.0, 1.0, 1000.0, position, 1000.0)
    assert len(aircraft.StateVector.aircraftStateHistory) == 1
    assert tuple(next(iter(aircraft.StateVector.aircraftStateHistory[-1].values()))) == original
    assert aircraft.aircraftMass.currentMassKilograms == 10_000.0
    assert aircraft.aircraftCurrentConfiguration == "cruise"
    assert aircraft.canonicalTrajectorySamples == []


def test_state_vector_pressure_altitude_metadata_survives_deepcopy():
    aircraft = _aircraft()
    sample = aircraft.StateVector.aircraftStateHistory[-1]
    sample.pressureAltitudeGeopotentialMeters = 1234.5

    copied = copy.deepcopy(aircraft.StateVector)

    assert copied.getCurrentPressureAltitudeGeopotentialMeters() == 1234.5
    assert copied.aircraftStateHistory[-1] is not sample
