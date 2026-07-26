from __future__ import annotations

import json
from pathlib import Path

import pytest
from Home.Validation import (
    BaselineValidationError,
    generate_builtin_baseline,
    load_baseline,
    validate_baseline,
    write_baseline,
)

from scripts.manage_scientific_baselines import main

BASELINES = Path("FlightDynamics/Home/Validation/baselines")


@pytest.mark.golden
@pytest.mark.parametrize("name", ["synthetic-corrected-high-altitude-cruise", "uas-point-mass-v1"])
def test_committed_builtin_baseline_matches_deterministic_generator(name):
    assert load_baseline(BASELINES / f"{name}.json") == generate_builtin_baseline(name)


@pytest.mark.invariant
def test_baseline_rejects_nonfinite_numbers_and_absolute_paths():
    value = generate_builtin_baseline("uas-point-mass-v1")
    value["metrics"]["bad"] = float("nan")
    with pytest.raises(BaselineValidationError, match="non-finite"):
        validate_baseline(value)
    value["metrics"].pop("bad")
    value["provenance"]["source"] = "/private/licensed/BADA"
    with pytest.raises(BaselineValidationError, match="absolute path"):
        validate_baseline(value)


def test_strict_loader_rejects_nan_token(tmp_path):
    value = generate_builtin_baseline("uas-point-mass-v1")
    text = json.dumps(value).replace('"sample_count": 6', '"sample_count": NaN')
    path = tmp_path / "invalid.json"
    path.write_text(text)
    with pytest.raises(BaselineValidationError, match="NaN"):
        load_baseline(path)


def test_generate_and_verify_cli_round_trip(tmp_path):
    path = tmp_path / "baseline.json"
    assert main(["generate", "uas-point-mass-v1", "--output", str(path)]) == 0
    assert main(["verify", str(path)]) == 0
    assert load_baseline(path)["classification"] == "project-regression-not-ground-truth"


def test_write_baseline_is_strict_json(tmp_path):
    path = tmp_path / "strict.json"
    write_baseline(path, generate_builtin_baseline("uas-point-mass-v1"))
    assert "NaN" not in path.read_text()


def test_local_a320_generation_requires_explicit_data(monkeypatch, tmp_path):
    monkeypatch.delenv("ATP_BADA_DIR", raising=False)
    with pytest.raises(SystemExit, match="requires ATP_BADA_DIR"):
        main(
            [
                "generate-local-a320",
                "--scenario",
                str(tmp_path / "scenario.json"),
                "--output",
                str(tmp_path / "baseline.json"),
            ]
        )


def test_local_a320_verifier_rejects_non_a320_baseline(tmp_path):
    path = tmp_path / "uas.json"
    write_baseline(path, generate_builtin_baseline("uas-point-mass-v1"))
    with pytest.raises(SystemExit, match="licensed-data A320"):
        main(["verify-local-a320", str(path)])
