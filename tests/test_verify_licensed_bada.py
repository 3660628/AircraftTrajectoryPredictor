from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "verify_licensed_bada.py"
SPEC = importlib.util.spec_from_file_location("verify_licensed_bada", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
validate_installation = MODULE.validate_installation


def _write_manifest(root: Path, entries: list[tuple[str, str]]) -> Path:
    manifest = root / "SHA256SUMS"
    manifest.write_text(
        "".join(f"{digest}  {name}\n" for digest, name in entries),
        encoding="utf-8",
    )
    return manifest


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_valid_manifest_accepts_matching_digest(tmp_path):
    root = tmp_path / "bada"
    root.mkdir()
    data = b"licensed-bada-data" * 100_000
    (root / "aircraft.dat").write_bytes(data)
    manifest = _write_manifest(root, [(_digest(data), "aircraft.dat")])

    assert validate_installation(root, manifest, require_read_only=False) == 1


def test_rejects_symlink_root(tmp_path):
    actual = tmp_path / "actual"
    actual.mkdir()
    (actual / "aircraft.dat").write_bytes(b"data")
    _write_manifest(actual, [(_digest(b"data"), "aircraft.dat")])
    root = tmp_path / "bada"
    root.symlink_to(actual, target_is_directory=True)

    with pytest.raises(ValueError, match="symlink"):
        validate_installation(root, root / "SHA256SUMS", require_read_only=False)


@pytest.mark.parametrize("symlink_kind", ["entry", "intermediate"])
def test_rejects_symlink_manifest_entry_components(tmp_path, symlink_kind):
    root = tmp_path / "bada"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "aircraft.dat").write_bytes(b"data")
    if symlink_kind == "entry":
        (root / "aircraft.dat").symlink_to(outside / "aircraft.dat")
        relative_name = "aircraft.dat"
    else:
        (root / "models").symlink_to(outside, target_is_directory=True)
        relative_name = "models/aircraft.dat"
    manifest = _write_manifest(root, [(_digest(b"data"), relative_name)])

    with pytest.raises(ValueError, match="symlink"):
        validate_installation(root, manifest, require_read_only=False)


def test_rejects_digest_mismatch(tmp_path):
    root = tmp_path / "bada"
    root.mkdir()
    (root / "aircraft.dat").write_bytes(b"actual")
    manifest = _write_manifest(root, [(_digest(b"expected"), "aircraft.dat")])

    with pytest.raises(ValueError, match="digest mismatch"):
        validate_installation(root, manifest, require_read_only=False)


def test_rejects_manifest_path_traversal(tmp_path):
    root = tmp_path / "bada"
    root.mkdir()
    (tmp_path / "outside.dat").write_bytes(b"data")
    manifest = _write_manifest(root, [(_digest(b"data"), "../outside.dat")])

    with pytest.raises(ValueError, match="unsafe manifest path"):
        validate_installation(root, manifest, require_read_only=False)


def test_rejects_empty_manifest(tmp_path):
    root = tmp_path / "bada"
    root.mkdir()
    manifest = _write_manifest(root, [])

    with pytest.raises(ValueError, match="contains no files"):
        validate_installation(root, manifest, require_read_only=False)
