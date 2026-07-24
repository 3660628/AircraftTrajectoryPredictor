from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from Home.BadaAircraftPerformance.BadaAircraftStateVectorFile import (
    AircraftStateSample,
    StateVector,
)
from Home.Environment.Atmosphere import Atmosphere
from Home.Environment.GroundSpeedWind import GroundSpeed, Wind
from Home.Guidance.SimulationResultFile import SimulationResult, TrajectorySample
from Home.Research import Artifact, DataFingerprint, RunManifest, SimulationContext, canonicalJson


def test_aircraft_state_sample_keeps_legacy_mapping_and_stable_id():
    state = StateVector("A320", Atmosphere())
    state.initStateVector(10.0, 100.0, 1_000.0, 60_000.0)

    sample = state.aircraftStateSamples[0]
    assert isinstance(sample, AircraftStateSample)
    assert state.aircraftStateSamples is state.aircraftStateHistory
    assert list(sample.items()) == [(10.0, [1_000.0, 100.0, 0.0, 0.0, 60_000.0,
                                           0.0, 0.0, 0.0, 0.0, 0.0])]
    assert sample.sampleId == AircraftStateSample.makeSampleId(0, 10.0)
    assert sample.altitudeMeanSeaLevelMeters == 1_000.0


def test_state_sample_records_the_exact_integrated_wind_solution():
    sample = AircraftStateSample(2.0, [1_000.0, 100.0, 0.0, 0.0, 60_000.0,
                                       0.0, 0.0, 0.0, 0.0, 0.0], 1)
    wind = Wind(15.0, 180.0)
    solution = GroundSpeed(wind).solveForTrack(100.0, 90.0)
    sample.setIntegrationResult(latitudeDegrees=44.0, longitudeDegrees=2.0,
                                wind=wind, solution=solution)

    assert sample.groundSpeedMetersPerSecond == solution.groundSpeedMetersPerSecond
    assert sample.groundTrackDegrees == solution.groundTrackDegrees
    assert sample.headingDegrees == solution.headingDegrees
    assert sample.windSpeedMetersPerSecond == 15.0
    assert sample.windDirectionDegrees == 180.0


def test_result_exposes_compatible_track_and_profile_samples():
    sample = TrajectorySample("FIX", 2.0, 44.0, 2.0, 1_000.0, sampleId="state-1")
    result = SimulationResult(True, "domestic", 2.0, 100.0, 60_000.0, 59_999.0,
                              samples=(sample,))
    assert result.trackSamples == (sample,)
    assert result.profileSamples == (sample,)
    assert sample.trackDegrees is sample.groundTrackDegrees
    fallback = TrajectorySample("FIX", 2.0, 44.0, 2.0, 1_000.0)
    assert fallback.sampleId.startswith("trajectory-")
    assert fallback.sampleId == TrajectorySample("FIX", 2.0, 44.0, 2.0, 1_000.0).sampleId


def test_simulation_context_requires_utc_and_finite_settings():
    context = SimulationContext(datetime(2026, 7, 24, tzinfo=timezone.utc), seed=42,
                                datum="WGS84", numericalSettings={"stepSeconds": 1.0})
    assert context.toDict()["startTimeUtc"] == "2026-07-24T00:00:00Z"
    with pytest.raises(ValueError, match="UTC"):
        SimulationContext(datetime(2026, 7, 24), seed=1)
    with pytest.raises(ValueError, match="UTC"):
        SimulationContext(datetime(2026, 7, 24, tzinfo=timezone(timedelta(hours=2))))
    with pytest.raises(ValueError, match="NaN"):
        SimulationContext(datetime.now(timezone.utc), numericalSettings={"step": float("nan")})


def test_manifest_is_canonical_hashed_atomic_and_fingerprinted(tmp_path):
    data = tmp_path / "data.csv"
    data.write_bytes(b"a,b\n1,2\n")
    artifact_file = tmp_path / "track.json"
    artifact_file.write_text("{}", encoding="utf-8")
    context = SimulationContext(datetime(2026, 7, 24, tzinfo=timezone.utc), seed=7,
                                numericalSettings={"tolerance": 1e-9})
    manifest = RunManifest(
        context,
        dataFingerprints=(DataFingerprint.fromFile("weather", data),),
        artifacts=(Artifact.fromFile(artifact_file, "application/json"),),
        metadata={"z": 1, "a": "研究"},
    )

    text = manifest.canonicalJson()
    assert text == canonicalJson(json.loads(text))
    assert "NaN" not in text and "Infinity" not in text
    assert len(manifest.manifestHash) == 64
    destination = manifest.writeAtomic(tmp_path / "run" / "manifest.json")
    assert destination.read_text(encoding="utf-8") == text + "\n"
    assert not list(destination.parent.glob(".manifest.json.*"))


def test_manifest_rejects_non_finite_metadata():
    context = SimulationContext(datetime(2026, 7, 24, tzinfo=timezone.utc))
    with pytest.raises(ValueError, match="NaN"):
        RunManifest(context, metadata={"bad": float("inf")}).canonicalJson()
