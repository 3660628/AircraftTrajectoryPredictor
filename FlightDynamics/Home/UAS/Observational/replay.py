"""Strict parsers and normalized replay artifacts for UAS observations."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Mapping

from Home.UAS.Calibration.observations import Observation


@dataclass(frozen=True, slots=True)
class ChannelSpec:
    channel: str
    fields: tuple[str, ...]
    units: tuple[str, ...]
    frame: str
    source_fields: tuple[str, ...]
    scales: tuple[float, ...]

    def __post_init__(self):
        n = len(self.fields)
        if not n or not (n == len(self.units) == len(self.source_fields) == len(self.scales)):
            raise ValueError("channel mapping dimensions disagree")
        if any(not math.isfinite(x) or x == 0 for x in self.scales):
            raise ValueError("channel scales must be finite and non-zero")


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def parse_csv_observations(
    path,
    *,
    experiment_id,
    flight_id,
    time_field,
    channels: Mapping[str, ChannelSpec],
    time_scale=1.0,
    time_basis="device",
    sample_rate_hz=1.0,
    clock_accuracy_s=0.0,
    calibration_id="uncalibrated",
    quality_field=None,
):
    """Map bench, battery, or telemetry CSV columns into strict observations."""
    rows = []
    with Path(path).open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        required = {time_field} | {x for spec in channels.values() for x in spec.source_fields}
        if reader.fieldnames is None or not required <= set(reader.fieldnames):
            raise ValueError(
                f"missing CSV columns: {sorted(required - set(reader.fieldnames or ()))}"
            )
        for raw in reader:
            quality = raw.get(quality_field, "valid") if quality_field else "valid"
            for spec in channels.values():
                values = tuple(
                    float(raw[name]) * scale for name, scale in zip(spec.source_fields, spec.scales)
                )
                rows.append(
                    Observation(
                        experiment_id,
                        flight_id,
                        spec.channel,
                        float(raw[time_field]) * time_scale,
                        values,
                        time_basis,
                        spec.frame,
                        calibration_id,
                        quality,
                        fields=spec.fields,
                        units=spec.units,
                        sample_rate_hz=sample_rate_hz,
                        clock_accuracy_s=clock_accuracy_s,
                        uncertainty=(0.0,) * len(values),
                        saturated=quality == "saturated",
                        dropout=quality == "dropout",
                    )
                )
    return tuple(rows)


def standard_channel_maps(kind):
    maps = {
        "bench": {
            "rpm": ChannelSpec("rpm", ("rpm",), ("rpm",), "scalar", ("rpm",), (1.0,)),
            "thrust": ChannelSpec("thrust", ("thrust",), ("N",), "scalar", ("thrust_N",), (1.0,)),
            "torque": ChannelSpec(
                "torque", ("torque",), ("N*m",), "scalar", ("torque_Nm",), (1.0,)
            ),
            "current": ChannelSpec(
                "current", ("current",), ("A",), "scalar", ("current_A",), (1.0,)
            ),
        },
        "battery": {
            "voltage": ChannelSpec(
                "voltage",
                ("voltage", "soc", "energy"),
                ("V", "1", "J"),
                "scalar",
                ("voltage_V", "soc", "energy_J"),
                (1.0, 1.0, 1.0),
            ),
            "temperature": ChannelSpec(
                "temperature", ("temperature",), ("K",), "scalar", ("temperature_C",), (1.0,)
            ),
            "current": ChannelSpec(
                "current", ("current",), ("A",), "scalar", ("current_A",), (1.0,)
            ),
        },
        "telemetry": {
            "attitude": ChannelSpec(
                "attitude",
                ("roll", "pitch", "yaw"),
                ("rad", "rad", "rad"),
                "FRD",
                ("roll_deg", "pitch_deg", "yaw_deg"),
                (math.pi / 180,) * 3,
            ),
            "rpm": ChannelSpec(
                "rpm",
                ("m1", "m2", "m3", "m4"),
                ("rpm",) * 4,
                "FRD",
                ("rpm_m1", "rpm_m2", "rpm_m3", "rpm_m4"),
                (1.0,) * 4,
            ),
            "voltage": ChannelSpec(
                "voltage", ("voltage",), ("V",), "scalar", ("vbat_mV",), (0.001,)
            ),
            "wind": ChannelSpec(
                "wind",
                ("x", "y", "z"),
                ("m/s",) * 3,
                "NED",
                ("wind_n", "wind_e", "wind_d"),
                (1.0,) * 3,
            ),
        },
    }
    if kind not in maps:
        raise ValueError("unknown replay dataset kind")
    return maps[kind]


def write_normalized_artifact(
    path, observations, *, source_id, raw_path, evidence_level, platform_id, lineage_independent
):
    if evidence_level not in {"direct-crazyflie", "component-method-other-platform", "synthetic"}:
        raise ValueError("invalid evidence level")
    if evidence_level == "direct-crazyflie" and platform_id != "crazyflie_2_1_public_v1":
        raise ValueError("direct Crazyflie evidence requires the exact platform")
    if evidence_level == "component-method-other-platform" and not lineage_independent:
        raise ValueError("other-platform evidence must declare lineage independence")
    raw_path = Path(raw_path)
    payload = {
        "schema_version": "uas-normalized-observations-v1",
        "source": {"id": source_id, "raw_sha256": sha256_file(raw_path)},
        "evidence": {
            "level": evidence_level,
            "platform_id": platform_id,
            "lineage_independent": bool(lineage_independent),
            "crazyflie_truth": evidence_level == "direct-crazyflie",
        },
        "observations": [asdict(row) for row in observations],
    }
    content = json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n"
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=destination.parent, delete=False
    ) as stream:
        stream.write(content)
        temporary = Path(stream.name)
    temporary.replace(destination)
    return {
        "path": destination.name,
        "sha256": hashlib.sha256(content.encode()).hexdigest(),
        "raw_sha256": payload["source"]["raw_sha256"],
        "count": len(observations),
    }
