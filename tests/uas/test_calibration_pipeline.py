import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from Home.UAS.Calibration.fit import fit_parameters
from Home.UAS.Calibration.observations import (
    DatasetIdentity,
    Observation,
    SplitManifest,
    align_observations,
    fit_identification_only,
)
from Home.UAS.Calibration.report import error_budget


def identity(name, root, *, battery=None, propeller=None, flight=None, parent=None):
    return DatasetIdentity(
        name,
        "p",
        "h",
        battery or name,
        propeller or name,
        "2026-01-01",
        flight or name,
        name,
        root,
        derived_from=parent,
    )


def test_observation_schema_rejects_values_semantics():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(
        Path("FlightDynamics/Home/UAS/Calibration/schema/observation-v1.schema.json").read_text()
    )
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"values": [1]}, schema)
    assert {"quaternion", "wind", "thrust"} <= set(schema["properties"]["channel"]["enum"])


def test_alignment_no_extrapolation_gap_uncertainty_and_slerp():
    rows = [
        Observation(
            "e",
            "f",
            "quaternion",
            0,
            (1, 0, 0, 0),
            "UTC",
            "FRD",
            "c",
            "valid",
            uncertainty=(0.1,) * 4,
        ),
        Observation(
            "e",
            "f",
            "quaternion",
            1,
            (0, 0, 0, 1),
            "UTC",
            "FRD",
            "c",
            "valid",
            uncertainty=(0.1,) * 4,
        ),
    ]
    result = align_observations(
        (-1, 0.5, 2), rows, max_gap_s=1, method="slerp", return_uncertainty=True
    )
    assert result[0] is None and result[2] is None and np.isclose(np.linalg.norm(result[1][0]), 1)


def test_split_is_frozen_and_blocks_raw_battery_flight_leaks():
    roots = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(3)]
    rows = [identity(f"d{i}", root) for i, root in enumerate(roots)]
    split = SplitManifest.create(rows, seed=2)
    assert (
        split.frozen
        and len(split.digest) == 64
        and set(split.assignments.values()) == {"identification", "development", "release"}
    )
    leaked = [
        identity("a", roots[0], battery="same"),
        identity("b", roots[1], battery="same"),
        identity("c", roots[2]),
    ]
    with pytest.raises(ValueError, match="battery_id"):
        SplitManifest.create(leaked, seed=2)
    propeller_leaked = [
        identity("a", roots[0], propeller="same"),
        identity("b", roots[1], propeller="same"),
        identity("c", roots[2]),
    ]
    with pytest.raises(ValueError, match="propeller_id"):
        SplitManifest.create(propeller_leaked, seed=2)


def test_fit_callback_cannot_receive_release():
    roots = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(3)]
    rows = [identity(f"d{i}", root) for i, root in enumerate(roots)]
    split = SplitManifest.create(rows)
    seen = fit_identification_only(lambda data: {x.source_dataset for x in data}, split, rows)
    assert seen == {name for name, kind in split.assignments.items() if kind == "identification"}


def test_identifiability_multistart_and_block_bootstrap():
    x = np.linspace(0, 1, 12)
    y = 2 * x

    def model(p, data):
        return p["gain"] * data - y[: len(data)]

    result = fit_parameters(
        model,
        ("gain",),
        (1.0,),
        x,
        x,
        bounds=((0.1,), (3.0,)),
        experiment_id="e",
        stage_id="s",
        multistart=3,
        bootstrap=4,
        block_ids=np.repeat(np.arange(4), 3),
        raw_hash_before="a",
        raw_hash_after="a",
        base_hash_before="b",
        base_hash_after="b",
    )
    assert (
        result.diagnostics.condition_verdict == "pass"
        and result.diagnostics.bootstrap_unit == "flight/run/block"
    )
    with pytest.raises(ValueError, match="row bootstrap"):
        fit_parameters(
            model,
            ("gain",),
            (1.0,),
            x,
            x,
            bounds=((0.1,), (3.0,)),
            experiment_id="e",
            stage_id="s",
            bootstrap=2,
        )


def test_raw_base_immutable_and_measurement_floor():
    x = np.arange(4.0)
    with pytest.raises(RuntimeError, match="raw data changed"):
        fit_parameters(
            lambda p, d: p["x"] * d,
            ("x",),
            (1,),
            x,
            x,
            bounds=((0,), (2,)),
            experiment_id="e",
            stage_id="s",
            raw_hash_before="a",
            raw_hash_after="b",
        )
    assert error_budget({"measurement": 2, "model": 1}, 1)["verdict"] == "insufficient"
