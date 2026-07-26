from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from Home.Validation.adsbiq import (
    ADSBiqError,
    ReconstructionConfig,
    load_normalized_adsbiq,
    normalized_input_inventory,
    reconstruct_adsbiq,
)

pytestmark = [pytest.mark.observational, pytest.mark.golden]

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")


def _write_raw(path: Path, rows: list[dict]) -> dict:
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
        "mach": None,
        "track": None,
        "track_rate": None,
        "calc_track": None,
        "roll": None,
        "mag_heading": None,
        "true_heading": None,
        "nic": None,
        "nic_baro": None,
        "nac_p": None,
        "nac_v": None,
        "sil": None,
        "sil_type": None,
        "sda": None,
        "gva": None,
        "version": None,
        "category": None,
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
            pa.field("gs", pa.int32()),
            pa.field("tas", pa.int32()),
            pa.field("ias", pa.int32()),
            pa.field("mach", pa.float32()),
            pa.field("track", pa.float32()),
            pa.field("track_rate", pa.float32()),
            pa.field("calc_track", pa.float32()),
            pa.field("roll", pa.float32()),
            pa.field("mag_heading", pa.float32()),
            pa.field("true_heading", pa.float32()),
            pa.field("nic", pa.int8()),
            pa.field("nic_baro", pa.int8()),
            pa.field("nac_p", pa.int8()),
            pa.field("nac_v", pa.int8()),
            pa.field("sil", pa.int8()),
            pa.field("sil_type", pa.string()),
            pa.field("sda", pa.int8()),
            pa.field("gva", pa.int8()),
            pa.field("version", pa.int8()),
            pa.field("category", pa.string()),
            pa.field("date", pa.date32()),
            pa.field("mlat_fields", pa.string()),
        ]
    )
    pq.write_table(pa.Table.from_pylist(values, schema=schema), path, row_group_size=2)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "id": "synthetic-adsbiq",
        "revision": "r1",
        "include": [{"path": path.name, "sha256": digest, "assetId": 7}],
        "descriptor": {"dataType": "ADS-B sparse state diffs in Parquet"},
    }


def test_sparse_reconstruction_golden_and_determinism(tmp_path):
    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    raw = tmp_path / "aircraft_diffs_2026-06-28.parquet"
    rows = [
        {
            "hex": "aaa111",
            "ts": t,
            "is_snapshot": True,
            "src": "adsb",
            "type": "adsb_icao",
            "lat": 10.0,
            "lon": 20.0,
            "alt_baro": 1000,
            "alt_geom": 1100,
            "gs": 100,
            "nic": 8,
            "nac_p": 9,
            "sil": 3,
        },
        {"hex": "aaa111", "ts": t + timedelta(seconds=1), "lat": 10.01},
        {
            "hex": "aaa111",
            "ts": t + timedelta(seconds=1),
            "src": "mlat",
            "mlat_fields": "lat,lon",
            "lon": 20.01,
        },
        {"hex": "aaa111", "ts": t + timedelta(seconds=2), "is_removed": True},
        {"hex": "aaa111", "ts": t + timedelta(seconds=3), "lat": 11.0},
        {
            "hex": "aaa111",
            "ts": t + timedelta(seconds=4),
            "is_snapshot": True,
            "src": "adsb",
            "type": "adsb_icao",
            "lat": 12.0,
            "lon": 21.0,
            "baro_rate": 20000,
        },
        {
            "hex": "bbb222",
            "ts": t,
            "is_snapshot": True,
            "src": "adsb",
            "type": "adsb_icao",
            "lat": 30.0,
            "lon": 40.0,
            "gs": 90,
        },
        {"hex": "bbb222", "ts": t + timedelta(seconds=1), "lat": 80.0, "lon": 40.0},
    ]
    source = _write_raw(raw, rows)
    before = raw.read_bytes()
    result = reconstruct_adsbiq(
        source, raw, tmp_path / "normalized", config=ReconstructionConfig(batch_size=2)
    )
    again = reconstruct_adsbiq(
        source, raw, tmp_path / "normalized", config=ReconstructionConfig(batch_size=2)
    )
    assert result == again and raw.read_bytes() == before
    assert result["rows"] == {
        "input_rows": 8,
        "output_rows": 6,
        "removed_rows": 1,
        "rejected_rows": 1,
        "duplicate_timestamp_rows": 1,
        "conflicting_timestamp_rows": 1,
        "anomaly_rows": 4,
        "privacy_excluded_rows": 0,
    }
    assert result["trackCount"] == 2 and result["qualityLayerCounts"] == {"adsb": 5, "mlat": 1}
    output = next((tmp_path / "normalized").glob("*/tracks.parquet"))
    records = pq.read_table(output).to_pylist()
    assert records[1]["longitude_deg"] == 20.0
    assert records[2]["quality_layer"] == "mlat"
    assert records[2]["quality_flags"] == ["conflicting_timestamp_values"]
    assert records[0]["baro_altitude_ft"] == 1000 and records[0]["geom_altitude_ft"] == 1100
    assert records[0]["aircraft_group_id"] != "aaa111"
    assert "position_jump" in records[-1]["quality_flags"]
    raw.unlink()
    loaded, parquet = load_normalized_adsbiq(output.parent)
    assert loaded == result and parquet.metadata.num_rows == 6
    schema = json.loads(
        Path("FlightDynamics/Home/Validation/schema/adsbiq-normalized-v2.schema.json").read_text()
    )
    pytest.importorskip("jsonschema").validate(result, schema)


def test_fail_closed_on_corrupt_schema_and_unsorted_input(tmp_path):
    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    corrupt = tmp_path / "bad.parquet"
    pq.write_table(
        pa.table({"hex": ["a"], "ts": pa.array([t], type=pa.timestamp("us", tz="UTC"))}), corrupt
    )
    source = {
        "id": "bad",
        "revision": "r",
        "include": [
            {"path": "bad.parquet", "sha256": hashlib.sha256(corrupt.read_bytes()).hexdigest()}
        ],
        "descriptor": {"dataType": "bad"},
    }
    with pytest.raises(ADSBiqError, match="missing required"):
        reconstruct_adsbiq(source, corrupt, tmp_path / "out")

    raw = tmp_path / "unsorted.parquet"
    source = _write_raw(
        raw,
        [
            {"hex": "b", "ts": t, "is_snapshot": True},
            {"hex": "a", "ts": t, "is_snapshot": True},
        ],
    )
    with pytest.raises(ADSBiqError, match="not sorted"):
        reconstruct_adsbiq(source, raw, tmp_path / "out2")


def test_type_resolution_privacy_and_no_identifiers(tmp_path):
    from types import SimpleNamespace

    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    raw = tmp_path / "types.parquet"
    source = _write_raw(
        raw,
        [
            {"hex": "aaa111", "ts": t, "is_snapshot": True, "type": "adsb_icao", "t": "A320"},
            {"hex": "bbb222", "ts": t, "is_snapshot": True, "type": "adsb_icao"},
            {"hex": "ccc333", "ts": t, "is_snapshot": True, "t": "A319"},
            {"hex": "ddd444", "ts": t, "is_snapshot": True, "t": "A320"},
            {"hex": "eee555", "ts": t, "is_snapshot": True, "t": "A318", "dbFlags": 1},
            {"hex": "~anon1", "ts": t, "is_snapshot": True, "t": "A321"},
        ],
    )
    catalog = SimpleNamespace(
        typecodes={"aaa111": "A320", "bbb222": "A321", "ddd444": "B738"},
        digest="a" * 64,
        provenance={"source": "synthetic"},
    )
    result = reconstruct_adsbiq(source, raw, tmp_path / "out", aircraft_type_catalog=catalog)
    records = pq.read_table(next((tmp_path / "out").glob("*/tracks.parquet"))).to_pylist()
    assert result["typeResolutionCounts"] == {
        "catalog_only": 1,
        "confirmed": 1,
        "conflict": 1,
        "non_icao": 1,
        "raw_only": 1,
    }
    assert result["privacyExclusionCounts"] == {"military": 1}
    assert records[0]["surveillance_type"] == "adsb_icao"
    assert records[0]["aircraft_typecode"] == "A320"
    assert records[2]["type_resolution_status"] == "raw_only"
    assert records[3]["aircraft_typecode"] is None
    forbidden = {"hex", "r", "flight", "callsign_hash", "catalog_key", "registration", "owner"}
    assert forbidden.isdisjoint(records[0])


def test_publication_requires_private_hmac_and_cache_binds_key(tmp_path):
    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    raw = tmp_path / "privacy.parquet"
    source = _write_raw(raw, [{"hex": "aaa111", "ts": t, "is_snapshot": True, "t": "A320"}])
    with pytest.raises(ADSBiqError, match="publication mode requires"):
        reconstruct_adsbiq(
            source, raw, tmp_path / "out", config=ReconstructionConfig(publication_mode=True)
        )
    a = reconstruct_adsbiq(
        source, raw, tmp_path / "out", config=ReconstructionConfig(salt_id="a"), salt=b"a" * 32
    )
    b = reconstruct_adsbiq(
        source, raw, tmp_path / "out", config=ReconstructionConfig(salt_id="b"), salt=b"b" * 32
    )
    assert a["contentKey"] != b["contentKey"]
    assert "a" * 32 not in json.dumps(a) and "b" * 32 not in json.dumps(b)


@pytest.mark.local_raw
@pytest.mark.adsbiq
@pytest.mark.slow
def test_real_local_adsbiq_over_one_million_rows(tmp_path):
    raw = (
        Path.home()
        / "Library/Application Support/AircraftTrajectoryPredictor/observation-data/raw/adsbiq-2026-06-28/2b1bfe9e533aa773fca2d0ac9a016a11a0eb5125/d40a726a59ea5e1756e4effb376fb6b2cedf5793789b78a00b84de77c6479a64/aircraft_diffs_2026-06-28.parquet"
    )
    if not raw.exists():
        pytest.skip("local ADSBiq raw asset unavailable")
    catalog = json.loads(Path("docs/civil-observation-data-sources.json").read_text())
    result = reconstruct_adsbiq(catalog["sources"][0], raw, tmp_path / "normalized")
    assert result["rows"]["input_rows"] > 1_000_000
    assert result["rows"]["output_rows"] > 0 and result["trackCount"] > 0


def test_privacy_flags_inherit_clear_remove_and_resume_without_jump(tmp_path):
    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    raw = tmp_path / "privacy-state.parquet"
    rows = [
        {"hex": "aaa111", "ts": t, "is_snapshot": True, "dbFlags": 8, "lat": 10.0, "lon": 20.0},
        {"hex": "aaa111", "ts": t + timedelta(seconds=1), "lat": 70.0},
        {"hex": "aaa111", "ts": t + timedelta(seconds=2), "dbFlags": 4},
        {"hex": "aaa111", "ts": t + timedelta(seconds=3), "dbFlags": 1},
        {"hex": "aaa111", "ts": t + timedelta(seconds=4), "dbFlags": 0, "lon": 30.0},
        {"hex": "aaa111", "ts": t + timedelta(seconds=5), "is_removed": True},
        {"hex": "aaa111", "ts": t + timedelta(seconds=6), "dbFlags": 0, "lat": 0.0},
        {
            "hex": "aaa111",
            "ts": t + timedelta(seconds=7),
            "is_snapshot": True,
            "dbFlags": 0,
            "lat": 11.0,
            "lon": 31.0,
        },
    ]
    source = _write_raw(raw, rows)
    result = reconstruct_adsbiq(source, raw, tmp_path / "out")
    records = pq.read_table(next((tmp_path / "out").glob("*/tracks.parquet"))).to_pylist()
    assert result["privacyExclusionCounts"] == {"ladd": 2, "military": 1, "pia": 1}
    assert [row["row_ordinal"] for row in records] == [4, 7]
    assert records[0]["latitude_deg"] == 70.0 and records[0]["longitude_deg"] == 30.0
    assert records[0]["transport_annotations"] == ["privacy_gap"]
    assert "position_jump" not in records[0]["quality_flags"]
    assert records[1]["starts_after_removal"] is True


def test_identical_duplicate_is_transport_audit_but_conflict_is_anomaly(tmp_path):
    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    snapshot = {"hex": "aaa111", "ts": t, "is_snapshot": True, "lat": 10.0, "lon": 20.0}
    raw = tmp_path / "duplicates.parquet"
    source = _write_raw(raw, [snapshot, snapshot, {"hex": "aaa111", "ts": t, "lat": 11.0}])
    result = reconstruct_adsbiq(source, raw, tmp_path / "out")
    records = pq.read_table(next((tmp_path / "out").glob("*/tracks.parquet"))).to_pylist()
    assert records[1]["transport_annotations"] == ["duplicate_timestamp_last_ordinal_wins"]
    assert records[1]["quality_flags"] == []
    assert records[2]["quality_flags"] == ["conflicting_timestamp_values"]
    assert result["rows"]["anomaly_rows"] == 1
    assert result["rows"]["conflicting_timestamp_rows"] == 1


def test_load_rejects_tracks_digest_and_content_directory_tampering(tmp_path):
    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    raw = tmp_path / "digest.parquet"
    source = _write_raw(raw, [{"hex": "aaa111", "ts": t, "is_snapshot": True}])
    result = reconstruct_adsbiq(source, raw, tmp_path / "out")
    artifact = tmp_path / "out" / result["contentKey"]
    moved = tmp_path / ("0" * 64)
    artifact.rename(moved)
    with pytest.raises(ADSBiqError, match="content key"):
        load_normalized_adsbiq(moved)
    moved.rename(artifact)
    with (artifact / "tracks.parquet").open("ab") as stream:
        stream.write(b"tamper")
    with pytest.raises(ADSBiqError, match="byte count|SHA-256"):
        load_normalized_adsbiq(artifact)


def test_multi_date_inventory_is_order_independent_and_privacy_strict(tmp_path):
    t = datetime(2026, 6, 28, tzinfo=timezone.utc)
    artifacts = []
    for index, day in enumerate((date(2026, 6, 28), date(2026, 6, 29))):
        folder = tmp_path / str(index)
        folder.mkdir()
        raw = folder / f"aircraft_diffs_{day.isoformat()}.parquet"
        source = _write_raw(
            raw,
            [{"hex": "aaa111", "ts": t + timedelta(days=index), "date": day, "is_snapshot": True}],
        )
        source["id"] = f"source-{day}"
        result = reconstruct_adsbiq(
            source,
            raw,
            folder / "out",
            config=ReconstructionConfig(salt_id="civil-v1", publication_mode=True),
            salt=b"z" * 32,
        )
        artifacts.append(folder / "out" / result["contentKey"])
    first = normalized_input_inventory(artifacts, expected_key_fingerprint=load_normalized_adsbiq(artifacts[0])[0]["privacy"]["keyFingerprint"], expected_salt_id="civil-v1")
    assert first == normalized_input_inventory(list(reversed(artifacts)), expected_key_fingerprint=load_normalized_adsbiq(artifacts[0])[0]["privacy"]["keyFingerprint"], expected_salt_id="civil-v1")
    with pytest.raises(ADSBiqError, match="cross-date publication"):
        normalized_input_inventory(artifacts)
    rows = [pq.read_table(path / "tracks.parquet").to_pylist()[0] for path in artifacts]
    assert rows[0]["aircraft_group_id"] == rows[1]["aircraft_group_id"]
    other = tmp_path / "other"
    other.mkdir()
    raw = other / "aircraft_diffs_2026-07-09.parquet"
    source = _write_raw(
        raw,
        [
            {
                "hex": "aaa111",
                "ts": t + timedelta(days=11),
                "date": date(2026, 7, 9),
                "is_snapshot": True,
            }
        ],
    )
    result = reconstruct_adsbiq(
        source,
        raw,
        other / "out",
        config=ReconstructionConfig(salt_id="other", publication_mode=True),
        salt=b"y" * 32,
    )
    with pytest.raises(ADSBiqError, match="incompatible"):
        normalized_input_inventory([*artifacts, other / "out" / result["contentKey"]])
    with pytest.raises(ADSBiqError, match="at least 32 bytes"):
        reconstruct_adsbiq(
            source,
            raw,
            other / "weak",
            config=ReconstructionConfig(salt_id="weak", publication_mode=True),
            salt=b"weak",
        )
