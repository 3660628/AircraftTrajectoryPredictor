from __future__ import annotations

import binascii
import json
import math
import os
import struct
from pathlib import Path

import pytest
from Home.Data.acquisition import load_catalog
from Home.UAS.Observational import (
    CrazyPADDecodeError,
    CrazyPADStream,
    EvidenceRecord,
    claim_scoped_verdict,
    condition_manifest,
    field_contract,
    normalize_crazypad,
    run_identity,
)


def binary(*, version=2, event_id=7, timestamp=10_000, value=1.5, trailer=b""):
    fields = [
        *(f"motor.m{i}(I)" for i in range(1, 5)),
        *(f"pwm.m{i}_pwm(I)" for i in range(1, 5)),
        "pm.vbatMV(H)",
        "stateEstimate.x(f)",
        "stateEstimate.y(f)",
        "stateEstimate.z(f)",
        "stateEstimate.vx(f)",
        "stateEstimate.vy(f)",
        "stateEstimate.vz(f)",
        "stateEstimate.ax(f)",
        "stateEstimate.ay(f)",
        "stateEstimate.az(f)",
        "stateEstimate.roll(f)",
        "stateEstimate.yaw(f)",
    ]
    data = bytearray(b"\xbc" + struct.pack("<HH", version, 1))
    data += struct.pack("<H", event_id) + b"fixedFrequency\0" + struct.pack("<H", len(fields))
    for field in fields:
        data += field.encode() + b"\0"
    data += struct.pack("<H", event_id)
    data += struct.pack("<Q" if version == 2 else "<I", timestamp)
    data += struct.pack("<IIIIIIIIHfffffffffff", *(0,) * 9, value, *(0.0,) * 10) + trailer
    return bytes(data) + struct.pack("<I", binascii.crc32(data))


def decode(tmp_path, content, **kwargs):
    path = tmp_path / "log"
    path.write_bytes(content)
    decoder = CrazyPADStream(path, **kwargs)
    return decoder, list(decoder.events())


def test_strict_little_endian_decode_and_clock(tmp_path):
    decoder, events = decode(tmp_path, binary())
    assert decoder.version == 2 and decoder.raw_crc32
    assert events[0].timestamp_us == 10_000 and events[0].relative_time_s == 0
    assert events[0].values[9] == pytest.approx(1.5)


def test_v1_parseable_but_not_production(tmp_path):
    with pytest.raises(CrazyPADDecodeError, match="version"):
        decode(tmp_path, binary(version=1))
    decoder, _ = decode(tmp_path, binary(version=1), production=False)
    assert decoder.version == 1


@pytest.mark.parametrize(
    "mutation,match",
    [
        (lambda data: b"X" + data[1:], "magic"),
        (lambda data: data[:-1] + bytes([data[-1] ^ 1]), "CRC32"),
        (lambda data: data[:-7], "CRC|truncated|trailing"),
        (
            lambda data: binary(event_id=8).replace(struct.pack("<H", 8), struct.pack("<H", 9), 1),
            "unknown",
        ),
        (lambda data: binary(value=math.nan), "NaN/Inf"),
    ],
)
def test_corruption_fails_closed(tmp_path, mutation, match):
    with pytest.raises(CrazyPADDecodeError, match=match):
        decode(tmp_path, mutation(binary()))


def test_frozen_dictionary_conditions_and_identity():
    catalog = load_catalog(Path("docs/uas-public-data-sources.json"))
    source = next(row for row in catalog["sources"] if row["id"] == "crazypad-observations")
    assert len(source["include"]) == 460
    assert len(condition_manifest(source)["conditions"]) == 60
    assert field_contract("motor.m1")[1] == "dimensionless_uint"
    assert field_contract("controller.accelz")[1] == "unknown"
    item = next(row for row in source["include"] if "E8_log" in row["path"])
    identity = run_identity(item["path"], item)
    assert identity["vehicle_id"] == "crazyflie_radio_e8" and identity["battery_id"] == "unknown"
    assert identity["paired_run_id"] is None


def test_claim_scoped_negative_gates():
    record = EvidenceRecord(
        "f",
        "direct-crazyflie",
        "crazyflie_2_1_public_v1",
        "flight_response",
        "release",
        "r",
        True,
        True,
    )
    assert (
        claim_scoped_verdict(
            "flight_response_observational", [record], measurement_floors={"position": 0.01}
        )["verdict"]
        == "insufficient"
    )
    assert (
        claim_scoped_verdict("flight_response_observational", [record], measurement_floors={})[
            "verdict"
        ]
        == "insufficient"
    )
    assert (
        claim_scoped_verdict(
            "flight_response_observational",
            [record],
            measurement_floors={"position": 0.01},
            comparison_kind="teacher_forced",
        )["verdict"]
        == "unsupported"
    )
    assert (
        claim_scoped_verdict(
            "flight_response_observational",
            [record],
            measurement_floors={"position": 0.01},
            comparison_kind="closed_loop",
            truth_in_loop=True,
        )["verdict"]
        == "unsupported"
    )


def _normalization_source(tmp_path):
    content = binary()
    relative = "data/controller_data/normal_flight/E8_log00"
    raw = tmp_path / "raw"
    path = raw / relative
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    digest = __import__("hashlib").sha256(content).hexdigest()
    include = [
        {
            "path": f"data/controller_data/condition_{index:02d}/E8_log00",
            "sha256": digest,
            "size": 0,
            "assetId": index + 2,
            "gitBlob": f"blob-{index:02d}",
        }
        for index in range(59)
    ]
    include.append(
        {
            "path": relative,
            "sha256": digest,
            "size": len(content),
            "assetId": 1,
            "gitBlob": "blob-main",
        }
    )
    for item in include[:-1]:
        item_path = raw / item["path"]
        item_path.parent.mkdir(parents=True, exist_ok=True)
        item_path.write_bytes(content)
        item["size"] = len(content)
    source = {
        "id": "crazypad",
        "revision": "r1",
        "include": include,
        "descriptor": {"dataType": "Crazyflie binary logs"},
    }
    return source, raw


@pytest.mark.parquet
def test_persistent_normalization_reuses_concurrent_winner(tmp_path, monkeypatch):
    source, raw = _normalization_source(tmp_path)
    persist = tmp_path / "normalized"
    lake = tmp_path / "lake"
    lake.mkdir()
    real_replace = os.replace
    raced = False

    def replace_with_winner(stage, target):
        nonlocal raced
        if not raced and Path(stage).name.startswith(".crazypad."):
            raced = True
            winner = Path(str(stage) + ".winner")
            Path(stage).rename(winner)
            real_replace(winner, target)
            raise FileExistsError(target)
        return real_replace(stage, target)

    monkeypatch.setattr(os, "replace", replace_with_winner)
    result = normalize_crazypad(
        source, raw, persist_root=persist, lake_root=lake, cap=10_000_000
    )
    target = Path(result["decode_output"])
    assert target.is_dir()
    assert json.loads((target / "metadata.json").read_text())["normalized_artifact"]


@pytest.mark.parquet
def test_persistent_normalization_rejects_inconsistent_concurrent_winner(tmp_path, monkeypatch):
    source, raw = _normalization_source(tmp_path)
    persist = tmp_path / "normalized"
    lake = tmp_path / "lake"
    lake.mkdir()
    real_replace = os.replace
    raced = False

    def replace_with_bad_winner(stage, target):
        nonlocal raced
        if not raced and Path(stage).name.startswith(".crazypad."):
            raced = True
            winner = Path(str(stage) + ".winner")
            Path(stage).rename(winner)
            metadata = json.loads((winner / "metadata.json").read_text())
            metadata["revision"] = "raced"
            (winner / "metadata.json").write_text(json.dumps(metadata))
            real_replace(winner, target)
            raise OSError("target appeared")
        return real_replace(stage, target)

    monkeypatch.setattr(os, "replace", replace_with_bad_winner)
    with pytest.raises(CrazyPADDecodeError, match="metadata does not match"):
        normalize_crazypad(
            source, raw, persist_root=persist, lake_root=lake, cap=10_000_000
        )
