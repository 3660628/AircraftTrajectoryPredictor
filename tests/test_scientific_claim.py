from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.check_scientific_claim import check_claim, main
from tests.test_trusted_artifact_supply_chain import arguments, bundle

pytestmark = pytest.mark.release_gate


def test_none_and_development_allow_software_release_without_validation_claim():
    assert check_claim("none")["scientificClaim"] == "not-claimed"
    result = check_claim("development")
    assert result["softwareRelease"] == "pass"
    assert result["scientificClaim"] == "development-only"
    assert result["limitations"]


def test_observational_claim_requires_trusted_artifacts(tmp_path):
    with pytest.raises(ValueError, match="requires"):
        check_claim("observational-validation")
    output = tmp_path / "limitations.json"
    assert main(["--claim", "observational-validation", "--output", str(output)]) == 2
    result = json.loads(output.read_text())
    assert result["softwareRelease"] == "pass"
    assert result["scientificClaim"] == "insufficient"


def test_trusted_bundle_builds_complete_claim_invocation(tmp_path):
    root, digest = bundle(tmp_path)
    key = "a" * 64
    invocation = arguments(root, digest)
    assert invocation[:2] == ["--claim", "observational-validation"]
    assert "--statistics" in invocation and "--civil-replay" in invocation
    assert "--segment-artifact" in invocation and "--normalized-map" in invocation
    mapping = invocation[invocation.index("--normalized-map") + 1]
    assert mapping.startswith(f"{key}=")
    assert Path(mapping.partition("=")[2]).is_absolute()


@pytest.mark.parametrize("relative", ["/tmp/outside", "../outside", "normalized/*"])
def test_trusted_bundle_rejects_unsafe_normalized_paths(tmp_path, relative):
    root, digest = bundle(tmp_path)
    key = "a" * 64
    manifest_path = root / "bundle-manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["normalizedArtifacts"][key] = relative
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises((OSError, ValueError), match="relative|escapes|No such file"):
        arguments(root, digest)
