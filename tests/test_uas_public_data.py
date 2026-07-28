from __future__ import annotations

import base64
import hashlib
import io
import json
import tarfile
import zipfile
from pathlib import Path

import pytest
from Home.Data import acquisition as data

from scripts import manage_uas_public_data as cli


def blob(content):
    return hashlib.sha1(
        b"blob " + str(len(content)).encode() + b"\0" + content, usedforsecurity=False
    ).hexdigest()


def source(content=b"abc", path="a.txt"):
    sha = hashlib.sha256(content).hexdigest()
    b = blob(content)
    return {
        "id": "example",
        "kind": "github",
        "title": "Example",
        "upstream": "https://github.com/acme/repo",
        "revision": "a" * 40,
        "tree": "b" * 40,
        "include": [
            {
                "path": path,
                "gitBlob": b,
                "sha256": sha,
                "size": len(content),
                "mediaType": "text/plain",
            }
        ],
        "license": {
            "spdx": "MIT",
            "termsUrl": "https://example.test/license",
            "attribution": "Example",
            "access": "allowed",
            "runtime": "allowed",
            "derivative": "allowed",
            "redistribution": "allowed",
        },
        "purpose": "test",
        "download": True,
        "limits": {"maxFiles": 4, "maxFileBytes": 1024, "maxTotalBytes": 2048},
        "notes": "test",
        "allowedHosts": ["api.github.com", "github.com", "raw.githubusercontent.com"],
        "provenance": {
            "publisher": "acme",
            "retrievedAt": "2026-07-29T00:00:00Z",
            "immutableReference": "a" * 40,
        },
    }


def catalog(s):
    return {
        "schemaVersion": "1.0.0",
        "catalogId": "test",
        "defaults": {"maxFiles": 4, "maxFileBytes": 1024, "maxTotalBytes": 2048},
        "sources": [s],
    }


def transport_for(s, content=b"abc"):
    tree = {
        "sha": s["tree"],
        "truncated": False,
        "tree": [
            {
                "path": s["include"][0]["path"],
                "type": "blob",
                "mode": "100644",
                "sha": s["include"][0]["gitBlob"],
                "size": len(content),
            }
        ],
    }

    def transport(url, headers, limit):
        if "/commits/" in url:
            body = json.dumps({"sha": s["revision"], "tree": {"sha": s["tree"]}}).encode()
        elif "/trees/" in url:
            body = json.dumps(tree).encode()
        else:
            body = json.dumps(
                {"encoding": "base64", "content": base64.b64encode(content).decode()}
            ).encode()
        return data.Response(
            body,
            {"ETag": "etag", "Last-Modified": "date"},
            url,
        )

    return transport


def test_catalog_strict_license_and_unknown_fails_closed(tmp_path):
    s = source()
    p = tmp_path / "catalog.json"
    p.write_text(json.dumps(catalog(s)))
    assert data.load_catalog(p)["sources"][0]["license"]["spdx"] == "MIT"
    s["license"].pop("redistribution")
    p.write_text(json.dumps(catalog(s)))
    with pytest.raises(data.AcquisitionError, match="license"):
        data.load_catalog(p)


def test_fetch_is_content_addressed_idempotent_and_receipted(tmp_path):
    s = source()
    receipt = data.fetch_source(s, tmp_path, transport_for(s))
    root = tmp_path / s["id"] / s["revision"] / data.tree_digest(s["include"])
    before = (root / "a.txt").stat().st_mtime_ns
    again = data.fetch_source(s, tmp_path, transport_for(s))
    assert receipt == again and (root / "a.txt").stat().st_mtime_ns == before
    text = (root / "receipt.json").read_text()
    assert str(tmp_path) not in text and "Authorization" not in text
    assert receipt["files"][0]["etag"] == "etag"
    (root / "a.txt").write_bytes(b"bad")
    with pytest.raises(data.AcquisitionError, match="digest drift"):
        data.fetch_source(s, tmp_path, transport_for(s))


def test_mock_transport_rejects_symlink_and_size_drift(tmp_path):
    s = source()
    tree = json.loads(transport_for(s)("/trees/", {}, 100).body)
    tree["tree"][0]["mode"] = "120000"

    base_transport = transport_for(s)

    def symlink(url, headers, limit):
        if "/trees/" in url:
            return data.Response(json.dumps(tree).encode(), {}, url)
        return base_transport(url, headers, limit)

    with pytest.raises(data.AcquisitionError, match="non-blob"):
        data.fetch_source(s, tmp_path, symlink)
    s = source(b"abcd")
    with pytest.raises(data.AcquisitionError, match="metadata drift"):
        data.fetch_source(s, tmp_path, transport_for(s, b"abc"))


def test_direct_acquisition_rejects_missing_security_fields_as_typed_error(tmp_path):
    invalid = source()
    invalid.pop("allowedHosts")
    with pytest.raises(data.AcquisitionError, match="strict schema|allowlist"):
        data.fetch_source(invalid, tmp_path, transport_for(invalid))
    with pytest.raises(data.AcquisitionError, match="strict schema|allowlist"):
        data.verify_source(invalid, tmp_path / "missing")


def test_archive_traversal_and_bomb_rejected():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        z.writestr("../escape", b"x")
    with pytest.raises(data.AcquisitionError, match="unsafe relative"):
        data.check_archive(stream.getvalue(), "x.zip", 10, 100)
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as t:
        info = tarfile.TarInfo("large")
        info.size = 100
        t.addfile(info, io.BytesIO(b"x" * 100))
    with pytest.raises(data.AcquisitionError, match="bomb"):
        data.check_archive(stream.getvalue(), "x.tar", 10, 10)


def test_cli_list_manifest_fetch_verify(tmp_path, monkeypatch, capsys):
    s = source()
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(catalog(s)))
    state = tmp_path / "state"
    monkeypatch.setattr(data, "default_transport", transport_for(s))
    monkeypatch.setattr(
        cli,
        "fetch_source",
        lambda source, root: data.fetch_source(source, root, transport_for(source)),
    )
    args = [
        "--project-root",
        str(tmp_path),
        "--catalog",
        str(catalog_path),
        "--state-root",
        str(state),
    ]
    assert cli.main(["list", *args]) == 0 and '"spdx": "MIT"' in capsys.readouterr().out
    assert cli.main(["fetch", *args]) == 0
    assert cli.main(["manifest", *args]) == 0
    assert cli.main(["verify", *args]) == 0


def test_real_catalog_metadata_only_unknown_is_not_downloadable():
    catalog = data.load_catalog(Path("docs/uas-public-data-sources.json"))
    unknown = next(s for s in catalog["sources"] if s["id"] == "nanodrone-sysid-observations")
    assert (
        unknown["download"] is False
        and unknown["license"]["redistribution"] == "unknown"
        and unknown["include"] == []
    )
