import copy

import numpy as np
import pytest
from Home.BadaAircraftPerformance.BadaParameterSetFile import BadaParameterSet
from Home.Experiments.calibration import calibrate
from Home.Experiments.uncertainty import (
    run_experiment,
    sample_lhs,
    sample_monte_carlo,
    sample_oat,
)
from Home.Guidance.SpeedScheduleFile import SpeedConstraint, SpeedSchedule, SpeedTarget


class FakeAtmosphere:
    def getSpeedOfSoundMetersPerSecond(self, altitude):
        return 300.0

    def cas2tas(self, cas, altitude, speed_units, alt_units):
        return cas * (1.0 + altitude / 100000.0)


def test_schedule_resolves_limit_crossover_and_constraint():
    schedule = SpeedSchedule(
        {"climb": SpeedTarget("MACH", 0.78), "climb-CAS": SpeedTarget("CAS", 290.0)},
        crossover_altitude_feet=28000.0,
        constraints=(SpeedConstraint(SpeedTarget("CAS", 210.0, "fix"),
                                     maximum_altitude_feet=8000.0,
                                     phases=("climb",), priority=10),),
    )
    assert schedule.target_before_step("climb", 2000.0).value == 210.0
    crossover = schedule.target_before_step("climb", 3000.0)
    assert crossover.mode == "CAS" and crossover.value == 250.0
    assert schedule.target_before_step("climb", 10000.0).mode == "MACH"
    assert schedule.target_true_air_speed("climb", 10000.0, FakeAtmosphere()) == 234.0


def test_parameter_set_is_immutable_and_digest_is_stable():
    parameters = BadaParameterSet({"drag_scale": 1.0}, {"fuel_scale": 1.1})
    assert parameters.effective["fuel_scale"] == 1.1
    assert parameters.scale("thrust_scale", 100.0) == 100.0
    assert parameters.digest == BadaParameterSet({"drag_scale": 1.0},
                                                 {"fuel_scale": 1.1}).digest
    with pytest.raises(TypeError):
        parameters.overlay["fuel_scale"] = 2.0


def test_parameter_set_deepcopy_reuses_immutable_instance():
    parameters = BadaParameterSet({"drag_scale": 1.0}, {"fuel_scale": 1.1})

    copied = copy.deepcopy(parameters)

    assert copied is parameters
    assert copied.baseline is parameters.baseline
    assert copied.overlay is parameters.overlay


def test_calibration_recovers_synthetic_scale_without_bada():
    observations = np.linspace(1.0, 10.0, 20)
    truth = 1.12

    def residuals(parameters, data):
        return parameters["drag_scale"] * data - truth * data

    result = calibrate(residuals, ("drag_scale",), (1.0,),
                       observations[:15], observations[15:], bounds=(0.8, 1.3))
    assert result.success
    assert result.values[0] == pytest.approx(truth, abs=0.04)
    assert result.validation_rmse < 0.4


def test_uncertainty_sampling_is_seeded_and_records_failures():
    bounds = {"drag_scale": (0.9, 1.1), "fuel_scale": (0.8, 1.2)}
    names, lhs = sample_lhs(bounds, 8, seed=42)
    assert np.array_equal(lhs, sample_lhs(bounds, 8, seed=42)[1])
    assert np.array_equal(sample_monte_carlo(bounds, 8, seed=7)[1],
                          sample_monte_carlo(bounds, 8, seed=7)[1])
    oat_names, oat = sample_oat(bounds)
    assert oat_names == names and oat.shape == (5, 2)

    def model(parameters):
        if parameters["drag_scale"] > 1.05:
            raise RuntimeError("synthetic failure")
        return parameters["drag_scale"] + parameters["fuel_scale"]

    result = run_experiment(model, names, lhs)
    assert result.failures
    assert len(result.outputs) + len(result.failures) == len(lhs)
    assert 0.5 in result.quantiles()
    assert set(result.local_sensitivity()) == set(names)
