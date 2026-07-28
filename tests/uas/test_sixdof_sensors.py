from __future__ import annotations

import pytest
from Home.UAS.SixDOF.sensors import GNSSSensor, SensorConfig, SensorSuite
from Home.UAS.SixDOF.types import SixDOFState


def truth(time_s: float = 0.0) -> SixDOFState:
    return SixDOFState(
        time_s,
        (time_s, 0, 20),
        (1, 0, 0),
        (1, 0, 0, 0),
        (0, 0, 0),
        battery_charge_c=100,
    )


def test_each_sensor_frequency_controls_due_count_and_timestamps():
    sensors = (
        GNSSSensor("fast", SensorConfig(100)),
        GNSSSensor("medium", SensorConfig(20)),
        GNSSSensor("slow", SensorConfig(10)),
    )
    suite = SensorSuite(sensors)
    observed = {sensor.sensor_id: [] for sensor in sensors}

    for tick in range(100):
        samples = suite.sample(truth(tick / 100), object(), tick, 100)
        for sensor in sensors:
            sample = samples[sensor.sensor_id]
            if not observed[sensor.sensor_id] or sample.sample_index != observed[sensor.sensor_id][-1].sample_index:
                observed[sensor.sensor_id].append(sample)

    assert {name: len(samples) for name, samples in observed.items()} == {
        "fast": 100,
        "medium": 20,
        "slow": 10,
    }
    assert [sample.time_s for sample in observed["medium"]] == pytest.approx(
        [index / 20 for index in range(20)]
    )
    assert [sample.time_s for sample in observed["slow"]] == pytest.approx(
        [index / 10 for index in range(10)]
    )
    assert [sensor.sample_index for sensor in sensors] == [100, 20, 10]


def test_sensor_frequency_must_be_integer_tick_expressible():
    suite = SensorSuite((GNSSSensor("gnss", SensorConfig(30)),))
    with pytest.raises(ValueError, match="gnss frequency_hz must divide base_hz"):
        suite.sample(truth(), object(), 0, 100)


def test_gnss_delay_is_counted_in_its_own_nominal_samples():
    suite = SensorSuite((GNSSSensor("gnss", SensorConfig(10, delay_samples=3)),))
    released = []
    for tick in range(31):
        sample = suite.sample(truth(tick / 100), object(), tick, 100)["gnss"]
        if sample.value is not None and (not released or sample.sample_index != released[-1].sample_index):
            released.append(sample)

    assert released[0].sample_index == 0
    assert released[0].time_s == pytest.approx(0.0)
    assert released[0].value[0] == pytest.approx(0.0)
    assert suite.sensors[0].sample_index == 4


def test_randomness_is_seed_and_other_sensor_call_independent():
    config = SensorConfig(10, white_noise_std=(1,) * 6, random_walk_std=(0.1,) * 6)
    expected = GNSSSensor("gnss", config, 42)
    actual = GNSSSensor("gnss", config, 42)
    unrelated = GNSSSensor("other", config, 999)

    for index in range(10):
        expected_sample = expected.sample(truth(index / 10), object())
        unrelated.sample(truth(index / 10), object())
        actual_sample = actual.sample(truth(index / 10), object())
        assert actual_sample == expected_sample

    different_seed = GNSSSensor("gnss", config, 43).sample(truth(), object())
    assert different_seed != GNSSSensor("gnss", config, 42).sample(truth(), object())


def test_checkpoint_rollback_restores_delay_walk_hold_and_index():
    config = SensorConfig(10, delay_samples=1, random_walk_std=(0.1,) * 6)
    sensor = GNSSSensor("gnss", config, 7)
    sensor.sample(truth(), object())
    checkpoint = sensor.checkpoint()

    first = sensor.sample(truth(0.1), object())
    assert sensor.sample_index == 2
    sensor.rollback(checkpoint)
    assert sensor.sample_index == 1
    assert sensor.held is not None and sensor.held.dropped
    assert sensor.sample(truth(0.1), object()) == first


def test_random_walk_work_is_linear_in_nominal_sample_count():
    config = SensorConfig(100, random_walk_std=(0.1,) * 6)
    short = GNSSSensor("gnss", config, 1)
    long = GNSSSensor("gnss", config, 1)
    for index in range(100):
        short.sample(truth(index / 100), object())
    for index in range(200):
        long.sample(truth(index / 100), object())

    assert short._random_walk_steps == 100
    assert long._random_walk_steps == 200
    assert long._random_walk_steps / short._random_walk_steps < 2.5
