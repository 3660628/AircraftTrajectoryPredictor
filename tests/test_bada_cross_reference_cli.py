from __future__ import annotations

import json
import os

import Home.Experiments.bada_cross_reference as cli
import pytest
from Home.Validation.bada_cross_reference import validate_report


def test_cli_synthetic_report_is_strict_and_current_release_insufficient(tmp_path):
    output = tmp_path / "report.json"
    assert cli.main(["--output", str(output)]) == 0
    report = json.loads(output.read_text())
    manifest_path = output.with_suffix(output.suffix + ".manifest.json")
    manifest = json.loads(manifest_path.read_text())
    with pytest.raises(ValueError, match="authority|trusted|digest"):
        validate_report(report, point_manifest=manifest)
    assert report["summary"]["overall_status"] == "evidence-insufficient"
    assert report["layers"]["adsbiq_development_reference"]["status"] == "evidence-insufficient"
    with pytest.raises(SystemExit):
        cli.main(["--validate", str(output), "--point-manifest", str(manifest_path)])
    assert cli.main([
        "--validate", str(output), "--point-manifest", str(manifest_path),
        "--expected-manifest-digest", manifest["manifest_digest"],
    ]) == 0


def test_ptd_rocd_adapter_applies_climb_power_reduction_only():
    assert cli._ptd_pressure_rocd(10.0, "climb", 0.8) == pytest.approx(8.0)
    assert cli._ptd_pressure_rocd(-10.0, "descent", None) == pytest.approx(-10.0)


def test_oracle_environment_excludes_home_tokens_cloud_and_config(monkeypatch):
    monkeypatch.setenv("HOME", "/private/home")
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    monkeypatch.setenv("AWS_CONFIG_FILE", "/private/aws")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/private/gcp")
    env = cli._safe_env()
    assert "HOME" not in env
    assert not any("TOKEN" in key or "CLOUD" in key or "CONFIG" in key or "CREDENTIAL" in key for key in env)


def _write_pybada_stub(repo, module_body: str) -> None:
    package = repo / "src" / "pyBADA"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "bada3.py").write_text(module_body)


def test_pybada_worker_code_tree_matches_parent_digest(tmp_path):
    repo = tmp_path / "pybada"
    _write_pybada_stub(repo, "class Bada3Aircraft: pass\nclass PTF: pass\n")

    expected = cli._tree_digest(repo / "src")
    result = cli._query_pybada(
        repo,
        {"aircraft": [], "altitudes": [], "project": []},
        expected_code_tree=expected,
    )

    assert result["code_tree"] == expected


def test_pybada_worker_failure_reports_sanitized_last_exception(tmp_path):
    repo = tmp_path / "pybada"
    _write_pybada_stub(
        repo,
        'raise RuntimeError("oracle fixture unavailable at /licensed/private; LICENSE=ABC123")\n',
    )

    with pytest.raises(ValueError) as caught:
        cli._query_pybada(
            repo,
            {"aircraft": [], "altitudes": [], "project": []},
            expected_code_tree=cli._tree_digest(repo / "src"),
        )

    diagnostic = str(caught.value)
    assert "RuntimeError" in diagnostic
    assert "oracle fixture unavailable" in diagnostic
    assert "/licensed/private" not in diagnostic
    assert "ABC123" not in diagnostic
    assert "Traceback" not in diagnostic


def test_cli_writes_report_with_verified_pybada_identity(tmp_path, monkeypatch):
    manifest = json.loads(cli.SYNTHETIC_MANIFEST.read_text())
    oracle = {
        "raw": [{"metric": "A320:cruise:tas", "project": 1.0, "oracle": 1.0}],
        "version": "3.16",
        "commit": "1" * 40,
        "code_tree": "2" * 64,
        "data_tree": "3" * 64,
        "request_digest": "4" * 64,
    }
    monkeypatch.setattr(cli, "_same_version", lambda *_args, **_kwargs: ([], manifest))
    monkeypatch.setattr(cli, "_project_oracle_points", lambda *_args: [
        {"aircraft": "A320", "phase": "cruise", "field": "tas", "index": 0, "value": 1.0}
    ])
    monkeypatch.setattr(cli, "_query_pybada", lambda *_args, **_kwargs: oracle)
    output = tmp_path / "oracle.json"

    assert cli.main([
        "--bada-dir", str(tmp_path / "bada"),
        "--pybada-repo", str(tmp_path / "pybada"),
        "--expected-pybada-code-tree", oracle["code_tree"],
        "--output", str(output),
    ]) == 0

    report = json.loads(output.read_text())
    assert report["layers"]["pybada_316_cross_version"]["identity"] == {
        key: oracle[key] for key in ("version", "commit", "code_tree", "data_tree", "request_digest")
    } | {"execution_trust": "trusted-local-code", "isolation": "environment-hygiene-only"}


@pytest.mark.local_bada
@pytest.mark.licensed_data
def test_local_bada_cross_reference_report(tmp_path):
    root = os.environ.get("ATP_BADA_DIR")
    if not root:
        pytest.skip("ATP_BADA_DIR is required")
    output = tmp_path / "local.json"
    assert cli.main(["--bada-dir", root, "--output", str(output)]) == 0
    assert cli.main(["--validate", str(output), "--point-manifest", str(output.with_suffix(output.suffix + ".manifest.json")), "--bada-dir", root]) == 0


@pytest.mark.external_oracle
def test_real_pybada_316_aggregate(tmp_path):
    repo = os.environ.get("PYBADA_REFERENCE_REPO")
    bada = os.environ.get("ATP_BADA_DIR")
    if not repo or not bada:
        pytest.skip("PYBADA_REFERENCE_REPO and ATP_BADA_DIR are required")
    repo_path = cli.Path(repo).resolve()
    commit = cli.subprocess.run(
        ["git", "-C", str(repo_path), "rev-parse", "HEAD"], check=True, capture_output=True,
        text=True, timeout=5,
    ).stdout.strip()
    code_tree = cli._tree_digest(repo_path / "src")
    output = tmp_path / "oracle.json"
    trusted = ["--expected-pybada-commit", commit, "--expected-pybada-code-tree", code_tree]
    assert cli.main(["--bada-dir", bada, "--pybada-repo", repo, *trusted,
                     "--output", str(output)]) == 0
    report = json.loads(output.read_text())
    assert report["layers"]["pybada_316_cross_version"]["status"] in {"informational", "evidence-insufficient"}
    manifest_path = output.with_suffix(output.suffix + ".manifest.json")
    manifest = json.loads(manifest_path.read_text())
    assert report["layers"]["pybada_316_cross_version"]["identity"]["execution_trust"] == "trusted-local-code"
    assert cli.main(["--validate", str(output), "--point-manifest", str(manifest_path),
                     "--expected-manifest-digest", manifest["manifest_digest"],
                     "--bada-dir", bada, "--pybada-repo", repo, *trusted]) == 0


def test_fixed_isa_is_not_fabricated_as_display_quantization():
    from Home.Validation.bada_tables import FieldValue, TablePoint
    point = TablePoint("climb", "NOMINAL", FieldValue(200.0, "FL", 1.0),
                       {"mass": FieldValue(70000.0, "kg", 1.0)})
    inputs, resolutions = cli._field_inputs(point)
    assert inputs["delta_isa_k"] == 0.0
    assert "delta_isa_k" not in resolutions
