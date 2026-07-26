from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

import pytest

from scripts import manage_external_data as data


def catalog(tmp_path: Path) -> tuple[Path, dict[str, object]]:
    value = {
        "schemaVersion": "1.0.0",
        "dataLake": "lake",
        "lockFile": "manifests/lock.json",
        "sources": [
            {
                "id": "example",
                "repositoryUrl": "https://github.com/acme/repo",
                "commit": "a" * 40,
                "licenseStatus": "unknown",
                "localDirectory": "sources/example",
                "role": "fixture",
                "include": [{"upstream": "allowed", "local": "."}],
                "excluded": "everything else",
            }
        ],
    }
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(value), encoding="utf-8")
    return path, value


def test_catalog_is_strict_and_rejects_unsafe_paths(tmp_path):
    path, value = catalog(tmp_path)
    assert data.load_catalog(path)["sources"][0]["id"] == "example"
    path.write_text(
        '{"schemaVersion":"1.0.0","schemaVersion":"1.0.0","sources":[]}', encoding="utf-8"
    )
    with pytest.raises(data.ExternalDataError, match="duplicate JSON key"):
        data.load_catalog(path)
    value["sources"][0]["localDirectory"] = "../escape"
    path.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(data.ExternalDataError, match="unsafe relative path"):
        data.load_catalog(path)


def test_remote_plan_selects_only_whitelist_and_rejects_symlink(tmp_path, monkeypatch):
    path, _ = catalog(tmp_path)
    source = data.load_catalog(path)["sources"][0]
    tree = {
        "tree": [
            {"path": "allowed/a.txt", "type": "blob", "mode": "100644", "sha": "1" * 40, "size": 3},
            {"path": "ignored.txt", "type": "blob", "mode": "100644", "sha": "2" * 40, "size": 4},
        ]
    }
    monkeypatch.setattr(data, "_api_json", lambda url: tree)
    assert [entry["path"] for entry in data.remote_plan(source)] == ["a.txt"]
    tree["tree"][0]["mode"] = "120000"
    with pytest.raises(data.ExternalDataError, match="symbolic link rejected"):
        data.remote_plan(source)


def test_fetch_is_idempotent_and_dry_run_has_no_writes(tmp_path, monkeypatch):
    path, _ = catalog(tmp_path)
    loaded = data.load_catalog(path)
    plan = [{"upstream": "allowed/a.txt", "path": "a.txt", "sha": "1" * 40, "size": 3}]
    monkeypatch.setattr(data, "remote_plan", lambda source: plan)
    monkeypatch.setattr(data, "_blob", lambda owner, repo, digest: b"abc")
    lake = tmp_path / "lake"
    data.fetch_sources(loaded, lake, set(), dry_run=True)
    assert not lake.exists()
    data.fetch_sources(loaded, lake, set(), dry_run=False)
    target = lake / "sources/example/a.txt"
    before = target.stat().st_mtime_ns
    data.fetch_sources(loaded, lake, set(), dry_run=False)
    assert target.read_bytes() == b"abc" and target.stat().st_mtime_ns == before


def test_fetch_rejects_symlink_parent(tmp_path, monkeypatch):
    path, _ = catalog(tmp_path)
    loaded = data.load_catalog(path)
    plan = [{"upstream": "allowed/nested/a", "path": "nested/a", "sha": "1" * 40, "size": 1}]
    monkeypatch.setattr(data, "remote_plan", lambda source: plan)
    monkeypatch.setattr(data, "_blob", lambda *args: b"x")
    root = tmp_path / "lake/sources/example"
    root.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "nested").symlink_to(outside, target_is_directory=True)
    with pytest.raises(data.ExternalDataError, match="symbolic-link parent"):
        data.fetch_sources(loaded, tmp_path / "lake", set(), dry_run=False)


def test_lock_is_deterministic_portable_and_detects_changes(tmp_path):
    path, _ = catalog(tmp_path)
    loaded = data.load_catalog(path)
    root = tmp_path / "lake/sources/example"
    root.mkdir(parents=True)
    (root / "b.txt").write_bytes(b"b")
    (root / "a.txt").write_bytes(b"a")
    lock = data.build_lock(loaded, tmp_path / "lake")
    files = lock["sources"][0]["files"]
    assert [item["path"] for item in files] == ["a.txt", "b.txt"]
    assert files[0] == {"path": "a.txt", "size": 1, "sha256": sha256(b"a").hexdigest()}
    assert str(tmp_path) not in json.dumps(lock)
    data.verify_lock(lock, data.build_lock(loaded, tmp_path / "lake"))
    (root / "a.txt").write_bytes(b"changed")
    with pytest.raises(data.ExternalDataError, match="modified: example/a.txt"):
        data.verify_lock(lock, data.build_lock(loaded, tmp_path / "lake"))
    (root / "b.txt").unlink()
    with pytest.raises(data.ExternalDataError, match="missing: example/b.txt"):
        data.verify_lock(lock, data.build_lock(loaded, tmp_path / "lake"))


def test_manifest_and_verify_cli(tmp_path):
    path, _ = catalog(tmp_path)
    root = tmp_path / "lake/sources/example"
    root.mkdir(parents=True)
    (root / "a").write_text("x", encoding="utf-8")
    args = ["--project-root", str(tmp_path), "--catalog", str(path)]
    assert data.main(["manifest", *args]) == 0
    assert data.main(["verify", *args]) == 0
    (root / "a").write_text("y", encoding="utf-8")
    assert data.main(["verify", *args]) == 2


def test_blob_requires_strict_base64_and_matching_git_sha(monkeypatch):
    import base64
    import hashlib

    content = b"verified"
    digest = hashlib.sha1(
        b"blob " + str(len(content)).encode("ascii") + b"\0" + content,
        usedforsecurity=False,
    ).hexdigest()
    monkeypatch.setattr(
        data, "_api_json", lambda url: {"encoding": "base64", "content": base64.b64encode(content).decode()}
    )
    assert data._blob("owner", "repo", digest) == content
    with pytest.raises(data.ExternalDataError, match="SHA mismatch"):
        data._blob("owner", "repo", "0" * 40)
    monkeypatch.setattr(
        data, "_api_json", lambda url: {"encoding": "base64", "content": "not base64!"}
    )
    with pytest.raises(data.ExternalDataError, match="invalid base64"):
        data._blob("owner", "repo", digest)


def test_fetch_rejects_symlink_above_source_root(tmp_path, monkeypatch):
    path, _ = catalog(tmp_path)
    loaded = data.load_catalog(path)
    plan = [{"upstream": "allowed/a", "path": "a", "sha": "1" * 40, "size": 1}]
    monkeypatch.setattr(data, "remote_plan", lambda source: plan)
    monkeypatch.setattr(data, "_blob", lambda *args: b"x")
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "lake").symlink_to(outside, target_is_directory=True)
    with pytest.raises(data.ExternalDataError, match="symbolic-link parent"):
        data.fetch_sources(loaded, tmp_path / "lake", set(), dry_run=False)
