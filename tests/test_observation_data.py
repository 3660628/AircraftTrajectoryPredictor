from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from Home.Data import acquisition as data
from Home.Data.observations import (
    DEFAULT_LAKE_CAP_BYTES,
    enforce_lake_cap,
    inventory_binary_logs,
    observation_lake_cap,
    parquet_metadata,
)


def release_source(content=b"parquet"):
    return {
        "id": "civil",
        "kind": "github-release",
        "title": "Civil",
        "upstream": "https://github.com/acme/data",
        "revision": "a" * 40,
        "tree": "b" * 40,
        "include": [
            {
                "path": "day.parquet",
                "assetId": 12,
                "releaseId": 34,
                "tag": "2026-06",
                "sha256": hashlib.sha256(content).hexdigest(),
                "size": len(content),
                "mediaType": "application/vnd.apache.parquet",
            }
        ],
        "license": {
            "spdx": "ODbL-1.0",
            "termsUrl": "https://example.test/license",
            "attribution": "network",
            "access": "allowed",
            "runtime": "allowed",
            "derivative": "allowed",
            "redistribution": "allowed",
        },
        "purpose": "test",
        "download": True,
        "limits": {"maxFiles": 2, "maxFileBytes": 1024, "maxTotalBytes": 2048},
        "notes": "test",
        "allowedHosts": ["api.github.com", "github.com"],
        "provenance": {"publisher": "acme", "retrievedAt": "2026-07-26T00:00:00Z", "immutableReference": "a" * 40},
        "descriptor": {
            "dataType": "ADS-B sparse state diffs in Parquet",
            "evidenceGrade": "direct-observational",
            "observationLevel": "network",
            "automaticPass": False,
            "sparseDiffSemantics": True,
            "attribution": "network",
        },
    }


def test_release_asset_fetch_and_metadata_lock(tmp_path):
    content = b"parquet"
    source = release_source(content)
    release = {
        "id": 34,
        "assets": [
            {
                "id": 12,
                "name": "day.parquet",
                "size": len(content),
                "digest": "sha256:" + hashlib.sha256(content).hexdigest(),
            }
        ],
    }

    def transport(url, headers, limit):
        if "/releases/tags/" in url:
            return data.Response(json.dumps(release).encode(), {})
        return data.Response(content, {"ETag": "asset"})

    receipt = data.fetch_source(source, tmp_path, transport)
    assert receipt["files"][0]["sha256"] == hashlib.sha256(content).hexdigest()
    assert (
        data.verify_source(
            source, tmp_path / "civil" / ("a" * 40) / data.tree_digest(source["include"])
        )
        == receipt
    )
    release["assets"][0]["size"] += 1
    other = tmp_path / "other"
    with pytest.raises(data.AcquisitionError, match="release metadata drift"):
        data.fetch_source(source, other, transport)


def test_catalogs_and_global_cap(tmp_path):
    uas = data.load_catalog(Path("docs/uas-public-data-sources.json"))
    civil = data.load_catalog(Path("docs/civil-observation-data-sources.json"))
    crazy = next(s for s in uas["sources"] if s["id"] == "crazypad-observations")
    assert crazy["download"] and len(crazy["include"]) == 460
    assert sum(i["size"] for i in crazy["include"]) < 150_000_000
    assert civil["sources"][0]["include"][0]["assetId"] == 465432928
    large = tmp_path / "x"
    large.write_bytes(b"x" * 11)
    with pytest.raises(data.AcquisitionError, match="exceeds"):
        enforce_lake_cap(tmp_path, 10)


def test_lake_cap_defaults_to_two_gib_and_allows_overrides(monkeypatch):
    monkeypatch.delenv("AIRCRAFT_TRAJECTORY_OBSERVATION_LAKE_CAP_BYTES", raising=False)
    assert observation_lake_cap() == DEFAULT_LAKE_CAP_BYTES == 2 * 1024**3
    monkeypatch.setenv("AIRCRAFT_TRAJECTORY_OBSERVATION_LAKE_CAP_BYTES", str(3 * 1024**3))
    assert observation_lake_cap() == 3 * 1024**3
    assert observation_lake_cap(4 * 1024**3) == 4 * 1024**3
    monkeypatch.setenv("AIRCRAFT_TRAJECTORY_OBSERVATION_LAKE_CAP_BYTES", "invalid")
    with pytest.raises(data.AcquisitionError, match="invalid observation lake cap"):
        observation_lake_cap()


def test_binary_inventory_is_metadata_only(tmp_path):
    source = release_source()
    source["id"] = "crazy"
    source["descriptor"]["dataType"] = "Crazyflie binary logs"
    source["include"] = [
        {"path": "data/controller_data/normal_flight/E8_log00", "size": 3, "sha256": "c" * 64}
    ]
    result = inventory_binary_logs(source, Path("raw/logical"), tmp_path)
    assert result["decoded"] is False and result["automaticPass"] is False
    assert result["runGroups"] == {"controller_data/normal_flight": 1}


def test_parquet_metadata_sparse_semantics(tmp_path):
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    source = release_source()
    raw = tmp_path / "day.parquet"
    table = pa.table(
        {
            "hex": ["abc", "abc"],
            "ts": pa.array([1, 2], type=pa.timestamp("s")),
            "src": ["adsb", "mlat"],
            "lat": [1.0, None],
            "is_snapshot": [True, False],
            "is_removed": [False, False],
        }
    )
    pq.write_table(table, raw)
    source["include"][0]["sha256"] = hashlib.sha256(raw.read_bytes()).hexdigest()
    result = parquet_metadata(source, raw, tmp_path / "normalized")
    assert result["rowCount"] == 2 and result["missingness"]["lat"]["nullCount"] == 1
    assert result["sourceCounts"] == {"adsb": 1, "mlat": 1}
    assert result["automaticPass"] is False and "forward-fill" in result["reconstruction"]
