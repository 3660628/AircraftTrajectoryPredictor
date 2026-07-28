from __future__ import annotations

import os
from pathlib import Path

import pytest
from Home.OutputFiles import resolve_output_path
from Home.Research import RunManifest, SimulationContext
from Home.security import (
    create_private_file,
    ensure_private_directory,
    reject_symlink_components,
    verify_regular_file,
)


def _symlink(target: Path | str, link: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlinks unavailable: {exc}")


@pytest.mark.parametrize("position", ["root", "intermediate", "leaf", "broken"])
def test_private_directory_rejects_every_symlink_position(tmp_path, position):
    real = tmp_path / "real"
    real.mkdir()
    if position == "root":
        link = tmp_path / "root-link"
        _symlink(real, link)
        candidate = link
    elif position == "intermediate":
        link = tmp_path / "middle"
        _symlink(real, link)
        candidate = link / "child"
    elif position == "leaf":
        target = real / "target"
        target.mkdir()
        link = tmp_path / "leaf"
        _symlink(target, link)
        candidate = link
    else:
        link = tmp_path / "broken"
        _symlink(tmp_path / "missing", link)
        candidate = link

    with pytest.raises(PermissionError, match="symbolic links"):
        ensure_private_directory(candidate)


def test_output_path_rejects_broken_symlink_leaf(tmp_path):
    link = tmp_path / "track.kml"
    _symlink(tmp_path / "missing", link)
    with pytest.raises(PermissionError, match="symbolic links"):
        resolve_output_path("track.kml", tmp_path)


def test_exclusive_private_file_creation_rejects_existing_leaf(tmp_path):
    path = tmp_path / "artifact.json"
    descriptor = create_private_file(path)
    os.close(descriptor)
    with pytest.raises(FileExistsError):
        create_private_file(path)


def test_regular_file_verification_rechecks_path_identity(tmp_path, monkeypatch):
    root = ensure_private_directory(tmp_path / "root")
    path = root / "artifact.bin"
    path.write_bytes(b"trusted")
    replacement = root / "replacement.bin"
    replacement.write_bytes(b"trusted")
    original_read = os.read
    swapped = False

    def swapping_read(descriptor, size):
        nonlocal swapped
        block = original_read(descriptor, size)
        if block and not swapped:
            replacement.replace(path)
            swapped = True
        return block

    monkeypatch.setattr(os, "read", swapping_read)
    with pytest.raises(PermissionError, match="changed during verification"):
        verify_regular_file(path, root=root)


def test_manifest_write_rejects_symlink_destination(tmp_path):
    from datetime import datetime, timezone

    run = ensure_private_directory(tmp_path / "run")
    target = tmp_path / "outside.json"
    target.write_text("outside", encoding="utf-8")
    destination = run / "manifest.json"
    _symlink(target, destination)
    manifest = RunManifest(SimulationContext(datetime.now(timezone.utc)))
    with pytest.raises(PermissionError, match="symbolic links"):
        manifest.writeAtomic(destination)
    assert target.read_text(encoding="utf-8") == "outside"


def test_reject_symlink_components_uses_lexical_containment(tmp_path):
    candidate = reject_symlink_components(tmp_path / "new" / "leaf", allow_missing_leaf=True)
    assert candidate == tmp_path / "new" / "leaf"
