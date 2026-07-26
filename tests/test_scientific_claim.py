from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.check_scientific_claim import check_claim, main
from scripts.check_trusted_artifact_bundle import claim_arguments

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


def _trusted_bundle(tmp_path: Path) -> tuple[Path, str]:
    bundle = tmp_path / "bundle"
    key = "a" * 64
    for directory in (bundle / "replay", bundle / "segments", bundle / "normalized" / key):
        directory.mkdir(parents=True)
    statistics = bundle / "statistics" / "report.json"
    statistics.parent.mkdir()
    statistics.write_text("{}")
    (bundle / "bundle-manifest.json").write_text(
        json.dumps(
            {
                "schemaVersion": "trusted-observational-bundle-v1",
                "statistics": "statistics/report.json",
                "civilReplay": "replay",
                "segmentArtifact": "segments",
                "normalizedArtifacts": {key: f"normalized/{key}"},
            }
        )
    )
    return bundle, key


def test_trusted_bundle_builds_complete_claim_invocation(tmp_path):
    bundle, key = _trusted_bundle(tmp_path)
    arguments = claim_arguments(bundle)
    assert arguments[:2] == ["--claim", "observational-validation"]
    assert "--statistics" in arguments and "--civil-replay" in arguments
    assert "--segment-artifact" in arguments and "--normalized-map" in arguments
    mapping = arguments[arguments.index("--normalized-map") + 1]
    assert mapping.startswith(f"{key}=")
    assert Path(mapping.partition("=")[2]).is_absolute()


@pytest.mark.parametrize("relative", ["/tmp/outside", "../outside", "normalized/*"])
def test_trusted_bundle_rejects_unsafe_normalized_paths(tmp_path, relative):
    bundle, key = _trusted_bundle(tmp_path)
    manifest_path = bundle / "bundle-manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["normalizedArtifacts"][key] = relative
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises((OSError, ValueError), match="relative|escapes|No such file"):
        claim_arguments(bundle)
