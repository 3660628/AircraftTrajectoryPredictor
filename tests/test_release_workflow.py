from __future__ import annotations

import importlib.util
import json
import tarfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
SCRIPT = ROOT / "scripts" / "verify_release.py"
SPEC = importlib.util.spec_from_file_location("verify_release", SCRIPT)
assert SPEC and SPEC.loader
RELEASE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RELEASE)


def workflow_text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_release_triggers_and_manual_dry_run_are_fail_safe() -> None:
    text = workflow_text()
    assert 'tags:\n      - "v*"' in text
    assert "workflow_dispatch:" in text
    assert "dry_run:" in text and "default: true" in text
    assert "if: ${{ github.event_name == 'push' || inputs.dry_run == false }}" in text
    assert "pull_request:" not in text and "schedule:" not in text


def test_publish_job_has_protected_environment_and_id_token_only() -> None:
    text = workflow_text()
    publish = text.split("  publish-pypi:\n", 1)[1]
    header = publish.split("    steps:\n", 1)[0]
    assert "environment: pypi" in header
    assert "permissions:\n      id-token: write" in header
    assert "contents:" not in header and "attestations:" not in header
    assert "gh-action-pypi-publish@" in publish


def test_release_builds_once_and_preserves_artifact_identity() -> None:
    text = workflow_text()
    assert text.count("python -m build") == 1
    assert "artifact-ids: ${{ needs.build-verify-attest.outputs.artifact-id }}" in text
    assert "packages-dir: release-bundle/dist/" in text
    assert "scripts/check_distribution.py" in text
    assert "npm run check:static" in text
    assert "packaged-api.spec.ts" in text
    assert "attest-build-provenance@" in text
    assert "SHA256SUMS" in text and "release-sbom.cdx.json" in text


def test_all_action_references_are_pinned_to_full_sha() -> None:
    import re

    references = re.findall(r"uses:\s+[^@\s]+@([^\s#]+)", workflow_text())
    assert references
    assert all(re.fullmatch(r"[0-9a-f]{40}", reference) for reference in references)


def test_tag_must_equal_pyproject_version(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\nname = "x"\nversion = "1.2.3"\n', encoding="utf-8")
    assert RELEASE.verify_tag("v1.2.3", pyproject) == "1.2.3"
    with pytest.raises(ValueError, match="does not match"):
        RELEASE.verify_tag("v1.2.4", pyproject)
    with pytest.raises(ValueError, match="must match"):
        RELEASE.verify_tag("1.2.3", pyproject)


def _release_files(dist: Path, version: str) -> None:
    dist.mkdir(parents=True)
    wheel = dist / f"aircraft_trajectory_predictor-{version}-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr(
            f"aircraft_trajectory_predictor-{version}.dist-info/METADATA",
            f"Metadata-Version: 2.4\nName: aircraft-trajectory-predictor\nVersion: {version}\n",
        )
    sdist = dist / f"aircraft_trajectory_predictor-{version}.tar.gz"
    metadata = f"Metadata-Version: 2.4\nName: aircraft-trajectory-predictor\nVersion: {version}\n".encode()
    with tarfile.open(sdist, "w:gz") as archive:
        info = tarfile.TarInfo(f"aircraft_trajectory_predictor-{version}/PKG-INFO")
        info.size = len(metadata)
        import io

        archive.addfile(info, io.BytesIO(metadata))


def test_manifest_binds_exact_distribution_and_sbom_identity(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    _release_files(bundle / "dist", "1.2.3")
    (bundle / "release-sbom.cdx.json").write_text("{}\n", encoding="utf-8")
    manifest = bundle / "release-manifest.json"
    RELEASE.create_manifest(bundle, "1.2.3", manifest)
    RELEASE.verify_manifest(bundle, manifest, "1.2.3")
    document = json.loads(manifest.read_text(encoding="utf-8"))
    assert set(document["sha256"]) == {
        "SHA256SUMS",
        "dist/aircraft_trajectory_predictor-1.2.3-py3-none-any.whl",
        "dist/aircraft_trajectory_predictor-1.2.3.tar.gz",
        "release-sbom.cdx.json",
    }
    (bundle / "release-sbom.cdx.json").write_text("tampered\n", encoding="utf-8")
    with pytest.raises(ValueError, match="digest mismatch"):
        RELEASE.verify_manifest(bundle, manifest, "1.2.3")
