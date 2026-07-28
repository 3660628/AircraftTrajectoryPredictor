from __future__ import annotations

import hashlib
import json

import pytest
from Home.Data import acquisition

from scripts.check_trusted_artifact_bundle import claim_arguments


def source(content=b"ok"):
    return {
        "id": "x",
        "kind": "https",
        "title": "x",
        "upstream": "https://data.example.test/file",
        "revision": "a" * 40,
        "tree": "b" * 40,
        "include": [
            {
                "path": "file",
                "gitBlob": acquisition.git_blob_digest(content),
                "sha256": hashlib.sha256(content).hexdigest(),
                "size": len(content),
                "mediaType": "application/octet-stream",
            }
        ],
        "license": {
            "spdx": "MIT",
            "termsUrl": "https://data.example.test/license",
            "attribution": "x",
            "access": "allowed",
            "runtime": "allowed",
            "derivative": "allowed",
            "redistribution": "allowed",
        },
        "purpose": "test",
        "download": True,
        "limits": {"maxFiles": 1, "maxFileBytes": 10, "maxTotalBytes": 10},
        "notes": "test",
        "allowedHosts": ["data.example.test"],
        "provenance": {
            "publisher": "test",
            "retrievedAt": "2026-07-26T00:00:00Z",
            "immutableReference": "a" * 40,
        },
    }


def test_acquisition_rejects_redirect_host_and_digest_without_network(tmp_path):
    item = source()
    with pytest.raises(acquisition.AcquisitionError, match="allowlisted"):
        acquisition.fetch_source(
            item,
            tmp_path,
            lambda u, h, limit: acquisition.Response(b"ok", {}, "https://evil.test/file"),
        )
    item = source(b"expected")
    with pytest.raises(acquisition.AcquisitionError, match="digest drift"):
        acquisition.fetch_source(
            item, tmp_path / "other", lambda u, h, limit: acquisition.Response(b"tamper", {}, u)
        )


def bundle(tmp_path):
    root = tmp_path / "bundle"
    key = "a" * 64
    for directory in (root / "replay", root / "segments", root / "normalized" / key):
        directory.mkdir(parents=True)
    (root / "statistics").mkdir()
    (root / "statistics/report.json").write_text("{}")
    files = {}
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        files[rel] = {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "size": path.stat().st_size,
            "mediaType": "application/json",
        }
    inv = [[n, v["size"], v["sha256"], v["mediaType"]] for n, v in sorted(files.items())]
    digest = hashlib.sha256(json.dumps(inv, separators=(",", ":")).encode()).hexdigest()
    manifest = {
        "schemaVersion": "trusted-observational-bundle-v2",
        "producer": {
            "repository": "acme/repo",
            "workflow": ".github/workflows/nightly-public-evidence.yml",
            "runId": 42,
            "headSha": "b" * 40,
            "event": "schedule",
            "protectedIdentity": True,
        },
        "bundleSha256": digest,
        "files": files,
        "validationStatus": "validated",
        "statistics": "statistics/report.json",
        "civilReplay": "replay",
        "segmentArtifact": "segments",
        "normalizedArtifacts": {key: f"normalized/{key}"},
    }
    (root / "bundle-manifest.json").write_text(json.dumps(manifest))
    return root, digest


def arguments(root, digest, **overrides):
    values = {
        "expected_repository": "acme/repo",
        "expected_run_id": 42,
        "expected_head_sha": "b" * 40,
        "expected_bundle_sha256": digest,
    } | overrides
    return claim_arguments(root, **values)


def test_bundle_binds_external_identity_and_rejects_acquisition_only(tmp_path):
    root, digest = bundle(tmp_path)
    assert "--statistics" in arguments(root, digest)
    with pytest.raises(ValueError, match="identity"):
        arguments(root, digest, expected_run_id=43)
    manifest = json.loads((root / "bundle-manifest.json").read_text())
    manifest["validationStatus"] = "acquisition-only"
    (root / "bundle-manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="acquisition-only"):
        arguments(root, digest)


def test_bundle_rejects_top_level_and_file_tamper(tmp_path):
    root, digest = bundle(tmp_path)
    with pytest.raises(ValueError, match="top-level"):
        arguments(root, "0" * 64)
    (root / "statistics/report.json").write_text("tampered")
    with pytest.raises(ValueError, match="digest/metadata"):
        arguments(root, digest)
