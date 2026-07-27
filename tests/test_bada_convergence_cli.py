from __future__ import annotations

import json
from pathlib import Path

import pytest
from Home.Experiments.bada_convergence import main


def test_cli_requires_explicit_local_data_directory(tmp_path, capsys):
    with pytest.raises(SystemExit):
        main(["--bada-dir", str(tmp_path / "missing"), "--output", str(tmp_path / "out.json")])
    assert "BADA" in capsys.readouterr().err


def test_cli_validate_rejects_non_strict_report(tmp_path):
    report = tmp_path / "bad.json"
    report.write_text(json.dumps({"schema_version": 1}))
    with pytest.raises(SystemExit):
        main(["--validate", str(report)])


def test_cli_synthetic_fixture_is_pre_registered(tmp_path):
    fixture = Path("tests/fixtures/bada/convergence-run-manifest-v1.json")
    manifest = json.loads(fixture.read_text())
    assert manifest["authority"] == "repo-synthetic-fixture"
    assert len(manifest["manifest_sha256"]) == 64


@pytest.mark.local_bada
@pytest.mark.licensed_data
@pytest.mark.slow
def test_local_bada_full_grid(tmp_path, monkeypatch):
    import os

    root = os.environ.get("ATP_BADA_DIR")
    if not root:
        pytest.skip("ATP_BADA_DIR is required for the full licensed grid")
    output = tmp_path / "bada-convergence.json"
    assert main(["--bada-dir", root, "--output", str(output)]) == 0
    assert main(["--validate", str(output), "--run-manifest", str(output) + ".manifest.json", "--bada-dir", root]) == 0
    report = json.loads(output.read_text())
    assert report["summary"]["total"] > 0
    assert {item["input"]["aircraft"] for item in report["cells"]} == {"A319", "A320", "A321"}


def test_run_duration_mass_closure_uses_rk2_midpoint_derivative(monkeypatch):
    from types import SimpleNamespace

    import Home.Experiments.bada_convergence as experiment

    state = SimpleNamespace(
        geometric_altitude_m=0.0,
        pressure_altitude_geopotential_m=0.0,
        tas_mps=100.0,
        distance_m=0.0,
        mass_kg=1000.0,
    )

    def evaluate(numeric, mode, context):
        # Endpoint fuel values deliberately do not equal the RK2 quadrature.
        return SimpleNamespace(
            energy_residual_watts=0.0,
            fuel_flow_kgps=1.0 + numeric.distance_m**2,
        )

    def advance(coordinated, dt, context, scan_subintervals):
        numeric = SimpleNamespace(**vars(coordinated.numeric))
        midpoint_fuel = 2.0
        numeric.mass_kg -= dt * midpoint_fuel
        numeric.distance_m += dt
        integration = SimpleNamespace(
            k2=SimpleNamespace(mass_rate_kgps=-midpoint_fuel)
        )
        segment = SimpleNamespace(
            effective_dt=dt,
            start_state=coordinated,
            end_state=SimpleNamespace(numeric=numeric, mode=coordinated.mode),
            integration=integration,
        )
        return SimpleNamespace(
            final_state=SimpleNamespace(numeric=numeric, mode=coordinated.mode),
            effective_dt=dt,
            event_records=(),
            segment_diagnostics=(segment,),
            termination="completed",
        )

    monkeypatch.setattr(experiment, "evaluate_phase_derivative", evaluate)
    monkeypatch.setattr(experiment, "advance_phase", advance)
    result = experiment._run_duration(state, object(), object(), 2.0, 1.0)

    assert result["terminal"]["fuel_kg"] == pytest.approx(4.0)
    assert result["integrated_mass_residual_kg"] == pytest.approx(0.0)


def test_real_run_duration_clips_non_divisible_duration(monkeypatch):
    from types import SimpleNamespace

    import Home.Experiments.bada_convergence as experiment

    state = SimpleNamespace(
        geometric_altitude_m=0.0,
        pressure_altitude_geopotential_m=0.0,
        tas_mps=100.0,
        distance_m=0.0,
        mass_kg=1000.0,
    )

    def evaluate(numeric, mode, context):
        derivative = SimpleNamespace()
        return SimpleNamespace(energy_residual_watts=0.0, fuel_flow_kgps=0.0, derivative=derivative)

    def advance(coordinated, dt, context, scan_subintervals):
        numeric = SimpleNamespace(**vars(coordinated.numeric))
        numeric.distance_m += dt * 100.0
        integration = SimpleNamespace(k2=SimpleNamespace(mass_rate_kgps=0.0))
        segment = SimpleNamespace(
            effective_dt=dt,
            start_state=coordinated,
            end_state=SimpleNamespace(numeric=numeric, mode=coordinated.mode),
            integration=integration,
        )
        return SimpleNamespace(
            final_state=SimpleNamespace(numeric=numeric, mode=coordinated.mode),
            effective_dt=dt,
            event_records=(),
            segment_diagnostics=(segment,),
            termination=None,
        )

    monkeypatch.setattr(experiment, "evaluate_phase_derivative", evaluate)
    monkeypatch.setattr(experiment, "advance_phase", advance)
    result = experiment._run_duration(state, object(), object(), 2.3, 1.0)
    assert result["elapsed_s"] == pytest.approx(2.3)
    assert result["terminal"]["distance_m"] == pytest.approx(230.0)
