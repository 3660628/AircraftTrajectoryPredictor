from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from Home.Validation.adsbiq import (
    ADSBiqError,
    ReconstructionConfig,
    load_normalized_adsbiq,
    reconstruct_adsbiq,
)
from Home.Validation.flight_segments import (
    SegmentationConfig,
    build_flight_segments,
    classify_phases,
)

pytestmark = [pytest.mark.observational, pytest.mark.invariant]

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")


def _artifact(
    tmp_path: Path,
    rows: list[dict],
    *,
    source_id: str = "synthetic",
    salt: bytes | None = None,
    salt_id: str | None = None,
) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    observation_date = next(
        (row["date"] for row in rows if row.get("date") is not None),
        date(2026, 6, 28),
    )
    raw = tmp_path / f"aircraft_diffs_{observation_date.isoformat()}.parquet"
    defaults = {
        "is_snapshot": False,
        "is_removed": False,
        "src": None,
        "type": None,
        "t": None,
        "dbFlags": None,
        "lat": None,
        "lon": None,
        "alt_baro": None,
        "alt_geom": None,
        "ground": None,
        "baro_rate": None,
        "geom_rate": None,
        "gs": None,
        "tas": None,
        "ias": None,
        "track": None,
        "track_rate": None,
        "nic": None,
        "nac_p": None,
        "nac_v": None,
        "sil": None,
        "sil_type": None,
        "date": date(2026, 6, 28),
        "mlat_fields": None,
    }
    values = [{**defaults, **row} for row in rows]
    schema = pa.schema(
        [
            pa.field("hex", pa.string()),
            pa.field("ts", pa.timestamp("us", tz="UTC")),
            pa.field("is_snapshot", pa.bool_()),
            pa.field("is_removed", pa.bool_()),
            pa.field("src", pa.string()),
            pa.field("type", pa.string()),
            pa.field("t", pa.string()),
            pa.field("dbFlags", pa.int8()),
            pa.field("lat", pa.float64()),
            pa.field("lon", pa.float64()),
            pa.field("alt_baro", pa.int32()),
            pa.field("alt_geom", pa.int32()),
            pa.field("ground", pa.bool_()),
            pa.field("baro_rate", pa.int32()),
            pa.field("geom_rate", pa.int32()),
            pa.field("gs", pa.float64()),
            pa.field("tas", pa.float64()),
            pa.field("ias", pa.float64()),
            pa.field("track", pa.float64()),
            pa.field("track_rate", pa.float64()),
            pa.field("nic", pa.int8()),
            pa.field("nac_p", pa.int8()),
            pa.field("nac_v", pa.int8()),
            pa.field("sil", pa.int8()),
            pa.field("sil_type", pa.string()),
            pa.field("date", pa.date32()),
            pa.field("mlat_fields", pa.string()),
        ]
    )
    pq.write_table(pa.Table.from_pylist(values, schema=schema), raw)
    import hashlib

    source = {
        "id": source_id,
        "revision": "r1",
        "include": [
            {"path": raw.name, "sha256": hashlib.sha256(raw.read_bytes()).hexdigest(), "assetId": 1}
        ],
        "descriptor": {"dataType": "ADS-B sparse state diffs"},
    }
    reconstruct_adsbiq(
        source,
        raw,
        tmp_path / "normalized",
        config=ReconstructionConfig(
            batch_size=7,
            salt_id=salt_id,
            publication_mode=salt is not None,
        ),
        salt=salt,
    )
    return next((tmp_path / "normalized").glob("*"))


def _row(ts, **values):
    return {
        "hex": "abc123",
        "ts": ts,
        "src": "adsb",
        "type": "adsb_icao",
        "t": "A320",
        "lat": 40.0,
        "lon": -73.0,
        "alt_baro": 10000,
        "ground": False,
        "baro_rate": 1000,
        "gs": 300,
        "track": 90.0,
        "track_rate": 0.1,
        "nic": 8,
        "nac_p": 9,
        "sil": 3,
        **values,
    }


def test_boundaries_same_timestamp_type_quality_turn_and_date_insufficiency(tmp_path):
    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    rows = [_row(t, is_snapshot=True), _row(t + timedelta(seconds=30))]
    rows += [
        _row(t + timedelta(seconds=200), is_snapshot=True),
        _row(t + timedelta(seconds=200), track=91.0),
    ]
    rows += [
        _row(t + timedelta(seconds=230), lat=70.0),
        _row(t + timedelta(seconds=260), is_removed=True),
    ]
    rows += [
        _row(t + timedelta(seconds=300), is_snapshot=True, ground=True),
        _row(t + timedelta(seconds=330), ground=False),
    ]
    artifact = _artifact(tmp_path, rows)
    result = build_flight_segments(
        artifact, tmp_path / "derived", config=SegmentationConfig(phase_min_duration_seconds=20)
    )
    target = next((tmp_path / "derived").glob("*"))
    segments = pq.read_table(target / "segments.parquet").to_pylist()
    split = json.loads((target / "split-manifest.json").read_text())
    assert len(segments) >= 4
    assert len({row["segment_id"] for row in segments}) == len(segments)
    assert all("abc123" not in row["segment_id"] for row in segments)
    assert result["status"] == "insufficient"
    assert split["mode"] == "date-aircraft-components" and split["members"]["release"] == []
    assert split["constraints"]["releaseUsedForThresholdFitting"] is False
    assert (
        build_flight_segments(
            artifact, tmp_path / "derived", config=SegmentationConfig(phase_min_duration_seconds=20)
        )
        == result
    )


def test_phase_hysteresis_and_no_forced_transition():
    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    rows = [
        {
            "timestamp": t + timedelta(seconds=i * 30),
            "baro_rate_fpm": rate,
            "geom_rate_fpm": None,
            "on_ground": False,
        }
        for i, rate in enumerate([600, 550, 300, 200, 0, 0, 0])
    ]
    phases = classify_phases(
        rows, SegmentationConfig(smoothing_points=1, phase_min_duration_seconds=60)
    )
    assert phases[:3] == ["climb"] * 3
    assert phases[-3:] == ["cruise"] * 3
    assert all(
        phase in {"climb", "cruise", "transition", "ground", "level", "descent"} for phase in phases
    )


def test_eligible_windows_require_explicit_type_quality_and_low_turn(tmp_path):
    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    rows = [
        _row(t + timedelta(seconds=i * 30), is_snapshot=i == 0, lat=40 + i * 0.001)
        for i in range(36)
    ]
    artifact = _artifact(tmp_path, rows)
    config = SegmentationConfig(
        phase_min_duration_seconds=30, horizons_seconds=(60, 300, 900), window_stride_seconds=60
    )
    result = build_flight_segments(artifact, tmp_path / "derived", config=config)
    target = next((tmp_path / "derived").glob("*"))
    windows = pq.read_table(target / "window-index.parquet").to_pylist()
    assert {row["horizon_seconds"] for row in windows} == {60, 300, 900}
    assert len([row for row in windows if row["horizon_seconds"] == 60]) == 17
    assert result["funnel"]["climb"]["300"]["accepted"] > 0
    assert result["counts"]["eligibleWindowsByType"]["A320"] == len(windows)

    bad = [
        _row(t + timedelta(seconds=i * 30), is_snapshot=i == 0, t="B738", track_rate=2.0)
        for i in range(36)
    ]
    bad_artifact = _artifact(tmp_path / "bad", bad)
    bad_result = build_flight_segments(bad_artifact, tmp_path / "bad-derived", config=config)
    assert bad_result["counts"]["windows"] == 0
    assert bad_result["counts"]["typeRows"]["unsupported"] == 36


@pytest.mark.local_raw
@pytest.mark.adsbiq
@pytest.mark.slow
def test_real_local_type_coverage_and_insufficient(tmp_path):
    pytest.skip("superseded by v2 catalog-backed local reconstruction report")


def test_periodic_snapshots_preserve_one_segment(tmp_path):
    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    rows = [
        _row(t + timedelta(seconds=i * 30), is_snapshot=i % 3 == 0, lat=40 + i * 0.001)
        for i in range(10)
    ]
    artifact = _artifact(tmp_path, rows)
    build_flight_segments(
        artifact, tmp_path / "derived", config=SegmentationConfig(phase_min_duration_seconds=30)
    )
    target = next((tmp_path / "derived").glob("*"))
    segments = pq.read_table(target / "segments.parquet").to_pylist()
    assert len(segments) == 1


def test_window_endpoint_uses_first_overshoot_and_stride(tmp_path):
    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    seconds = [0, 20, 40, 70, 90, 120, 140, 180]
    rows = [
        _row(t + timedelta(seconds=value), is_snapshot=i == 0) for i, value in enumerate(seconds)
    ]
    artifact = _artifact(tmp_path, rows)
    result = build_flight_segments(
        artifact,
        tmp_path / "derived",
        config=SegmentationConfig(
            phase_min_duration_seconds=20,
            horizons_seconds=(60,),
            window_stride_seconds=60,
        ),
    )
    target = next((tmp_path / "derived").glob("*"))
    windows = pq.read_table(target / "window-index.parquet").to_pylist()
    assert [(w["start_timestamp"], w["end_timestamp"]) for w in windows] == [
        (t, t + timedelta(seconds=70)),
        (t + timedelta(seconds=70), t + timedelta(seconds=140)),
    ]
    assert result["funnel"]["climb"]["60"]["accepted"] == 2


def test_window_builder_large_track_has_bounded_output(tmp_path):
    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    rows = [_row(t + timedelta(seconds=i), is_snapshot=i == 0) for i in range(5000)]
    artifact = _artifact(tmp_path, rows)
    result = build_flight_segments(
        artifact,
        tmp_path / "derived",
        config=SegmentationConfig(
            phase_min_duration_seconds=20,
            horizons_seconds=(60, 300, 900),
            window_stride_seconds=60,
        ),
    )
    assert result["counts"]["windows"] <= 3 * ((len(rows) + 59) // 60)
    schema = json.loads(
        Path("FlightDynamics/Home/Validation/schema/civil-eligibility-v2.schema.json").read_text()
    )
    pytest.importorskip("jsonschema").validate(result, schema)


def test_date_aircraft_components_never_leak_across_splits():
    from Home.Validation.flight_segments import _split_manifest

    group = "g" * 32
    segments = [
        {
            "segment_id": f"s{i}",
            "aircraft_group_id": group if i < 2 else f"h{i}",
            "observation_date": day,
        }
        for i, day in enumerate((date(2026, 6, 28), date(2026, 6, 29), date(2026, 7, 9)))
    ]
    manifest = _split_manifest(segments, {"inventoryDigest": "a" * 64}, "b" * 64)
    assignment = {
        member: split for split, members in manifest["members"].items() for member in members
    }
    assert assignment["s0"] == assignment["s1"]
    assert manifest["status"] == "insufficient"
    assert manifest["members"]["release"]


def test_multi_artifact_segmentation_requires_correct_explicit_trust(tmp_path):
    start = datetime(2026, 6, 28, tzinfo=timezone.utc)
    artifacts = []
    for index, day in enumerate((date(2026, 6, 28), date(2026, 6, 29))):
        artifact = _artifact(
            tmp_path / str(index),
            [
                _row(
                    start + timedelta(days=index),
                    date=day,
                    is_snapshot=True,
                )
            ],
            source_id=f"synthetic-{day}",
            salt=b"z" * 32,
            salt_id="civil-v1",
        )
        artifacts.append(artifact)
    fingerprint = load_normalized_adsbiq(artifacts[0])[0]["privacy"]["keyFingerprint"]

    with pytest.raises(ADSBiqError, match="cross-date publication"):
        build_flight_segments(artifacts, tmp_path / "missing-trust")
    with pytest.raises(ADSBiqError, match="cross-date publication"):
        build_flight_segments(
            artifacts,
            tmp_path / "wrong-trust",
            expected_key_fingerprint="0" * 64,
            expected_salt_id="civil-v1",
        )

    result = build_flight_segments(
        artifacts,
        tmp_path / "trusted",
        expected_key_fingerprint=fingerprint,
        expected_salt_id="civil-v1",
    )
    assert len(result["inputInventory"]["artifacts"]) == 2
    assert result["inputInventory"]["compatibility"]["saltId"] == "civil-v1"


def test_multi_artifact_segmentation_accepts_verified_normalization_receipt(tmp_path):
    start = datetime(2026, 6, 28, tzinfo=timezone.utc)
    artifacts = [
        _artifact(
            tmp_path / str(index),
            [_row(start + timedelta(days=index), date=day, is_snapshot=True)],
            source_id=f"synthetic-{day}",
            salt=b"z" * 32,
            salt_id="civil-v1",
        )
        for index, day in enumerate((date(2026, 6, 28), date(2026, 6, 29)))
    ]
    metadata = [load_normalized_adsbiq(path)[0] for path in artifacts]
    receipt = {
        "inventoryContentKeys": sorted(item["contentKey"] for item in metadata),
        "keyFingerprint": metadata[0]["privacy"]["keyFingerprint"],
        "saltId": "civil-v1",
    }
    result = build_flight_segments(
        artifacts,
        tmp_path / "receipt-trusted",
        normalization_receipt=receipt,
    )
    assert result["inputInventory"]["inventoryDigest"]


def test_replay_hashes_normalized_tracks_once_per_artifact(tmp_path, monkeypatch):
    import Home.Validation.adsbiq as adsbiq
    from Home.Simulation.civil_open_loop import CivilModel, ModelPolicy
    from Home.Validation.civil_prediction import evaluate_civil_artifact

    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    rows = [
        _row(t + timedelta(seconds=i * 20), is_snapshot=i == 0, lat=40 + i * 0.001)
        for i in range(16)
    ]
    artifact = _artifact(tmp_path / "source", rows)
    build_flight_segments(
        artifact, tmp_path / "derived",
        config=SegmentationConfig(phase_min_duration_seconds=20, horizons_seconds=(60,),
                                  window_stride_seconds=60),
    )
    segments = next((tmp_path / "derived").glob("*"))
    window_count = pq.read_table(segments / "window-index.parquet").num_rows
    assert window_count > 1
    original = adsbiq._file_sha256
    calls = []

    def counted(path):
        if Path(path).name == "tracks.parquet":
            calls.append(Path(path))
        return original(path)

    monkeypatch.setattr(adsbiq, "_file_sha256", counted)
    report = evaluate_civil_artifact(
        artifact, segments, tmp_path / "replay", [ModelPolicy(CivilModel.CV_GS)],
        prehistory_seconds=0.0,
    )
    assert calls == [artifact / "tracks.parquet"]
    assert report["coverage"]["cv-gs"]["eligible"] == window_count


def test_run_snapshot_rejects_tracks_replacement(tmp_path):
    from Home.Validation.civil_windows import (
        CivilWindowError,
        build_verified_normalized_snapshot,
        load_civil_window,
    )

    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    artifact = _artifact(
        tmp_path / "source",
        [_row(t + timedelta(seconds=i * 20), is_snapshot=i == 0) for i in range(8)],
    )
    build_flight_segments(
        artifact, tmp_path / "derived",
        config=SegmentationConfig(phase_min_duration_seconds=20, horizons_seconds=(60,),
                                  window_stride_seconds=60),
    )
    segments = next((tmp_path / "derived").glob("*"))
    window_id = pq.read_table(segments / "window-index.parquet").to_pylist()[0]["window_id"]
    snapshot = build_verified_normalized_snapshot(artifact)
    tracks = artifact / "tracks.parquet"
    replacement = artifact / "replacement.parquet"
    replacement.write_bytes(tracks.read_bytes())
    replacement.replace(tracks)
    with pytest.raises(CivilWindowError, match="changed after verification"):
        load_civil_window(
            artifact, segments, window_id,
            _normalized_snapshots_by_key={artifact.name: snapshot},
        )
