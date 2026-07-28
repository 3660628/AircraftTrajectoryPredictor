"""Private local storage primitives for sensitive trajectory data."""

from __future__ import annotations

import errno
import hashlib
import os
import stat
import sys
from pathlib import Path

_APPLICATION_NAME = "AircraftTrajectoryPredictor"


def user_state_directory() -> Path:
    """Return the platform-specific per-user application state directory."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        return Path(base) / _APPLICATION_NAME if base else Path.home() / "AppData" / "Local" / _APPLICATION_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / _APPLICATION_NAME
    base = os.environ.get("XDG_STATE_HOME")
    return (Path(base).expanduser() if base else Path.home() / ".local" / "state") / "aircraft-trajectory-predictor"


def _absolute(path: str | Path) -> Path:
    return Path(os.path.abspath(os.fspath(Path(path).expanduser())))


def _components(path: Path):
    current = Path(path.anchor)
    yield current
    for part in path.parts[1:]:
        current /= part
        yield current


def reject_symlink_components(path: str | Path, *, allow_missing_leaf: bool = False) -> Path:
    """Lexically normalize a path and reject symlinks in every existing component."""
    candidate = _absolute(path)
    components = tuple(_components(candidate))
    for index, component in enumerate(components):
        try:
            info = os.lstat(component)
        except FileNotFoundError:
            if allow_missing_leaf and index == len(components) - 1:
                return candidate
            # Missing ancestors are valid for directory creation; no later component can exist.
            if not any(os.path.lexists(item) for item in components[index + 1 :]):
                return candidate
            raise
        if stat.S_ISLNK(info.st_mode):
            raise PermissionError(f"symbolic links are not allowed: {component}")
    return candidate


def ensure_private_directory(path: str | Path, *, explicit: bool = False) -> Path:
    """Create a private directory without traversing symbolic links."""
    directory = reject_symlink_components(path)
    for component in tuple(_components(directory))[1:]:
        try:
            info = os.lstat(component)
        except FileNotFoundError:
            try:
                os.mkdir(component, 0o700)
            except FileExistsError:
                pass
            info = os.lstat(component)
        if stat.S_ISLNK(info.st_mode):
            raise PermissionError(f"symbolic links are not allowed: {component}")
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"not a directory: {component}")
    # Recheck after creation to make component-swap races observable and fail closed.
    reject_symlink_components(directory)
    if explicit:
        _check_owned(directory)
        info = os.lstat(directory)
        if os.name == "posix" and stat.S_IMODE(info.st_mode) & 0o022:
            raise PermissionError(f"directory is writable by other users: {directory}")
    _chmod(directory, 0o700)
    reject_symlink_components(directory)
    return directory


def ensure_private_file(path: str | Path, *, explicit: bool = False) -> Path:
    """Validate an existing regular file location without following symlinks."""
    file_path = reject_symlink_components(path, allow_missing_leaf=True)
    ensure_private_directory(file_path.parent, explicit=explicit)
    try:
        info = os.lstat(file_path)
    except FileNotFoundError:
        return file_path
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise ValueError(f"not a regular file: {file_path}")
    if explicit:
        _check_owned(file_path)
        if os.name == "posix" and stat.S_IMODE(info.st_mode) & 0o022:
            raise PermissionError(f"file is writable by other users: {file_path}")
    _chmod(file_path, 0o600)
    return file_path


def create_private_directory(path: str | Path) -> Path:
    """Atomically create one private directory after securing its parent."""
    directory = reject_symlink_components(path, allow_missing_leaf=True)
    ensure_private_directory(directory.parent)
    os.mkdir(directory, 0o700)
    info = os.lstat(directory)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise PermissionError(f"unsafe directory created: {directory}")
    reject_symlink_components(directory)
    return directory


def create_private_file(path: str | Path) -> int:
    """Atomically create a new private regular file and return its descriptor."""
    file_path = reject_symlink_components(path, allow_missing_leaf=True)
    ensure_private_directory(file_path.parent)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(file_path, flags, 0o600)
    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode):
        os.close(descriptor)
        raise ValueError(f"not a regular file: {file_path}")
    return descriptor


def verify_regular_file(
    path: str | Path,
    *,
    root: str | Path,
    expected_size: int | None = None,
    expected_sha256: str | None = None,
) -> tuple[int, str]:
    """Open and verify a contained regular file without following its leaf symlink."""
    root_path = reject_symlink_components(root)
    file_path = reject_symlink_components(path)
    if not file_path.is_relative_to(root_path):
        raise PermissionError("file is outside the permitted root")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(file_path, flags)
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENOENT}:
            raise FileNotFoundError(file_path) from exc
        raise
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            raise ValueError(f"not a regular file: {file_path}")
        digest = hashlib.sha256()
        size = 0
        while block := os.read(descriptor, 1024 * 1024):
            size += len(block)
            digest.update(block)
        actual_digest = digest.hexdigest()
        after = os.fstat(descriptor)
        current = os.lstat(file_path)
        if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino) or (
            after.st_dev,
            after.st_ino,
        ) != (current.st_dev, current.st_ino):
            raise PermissionError("file changed during verification")
        reject_symlink_components(file_path)
        if expected_size is not None and size != expected_size:
            raise PermissionError("file size does not match artifact metadata")
        if expected_sha256 is not None and actual_digest != expected_sha256:
            raise PermissionError("file digest does not match artifact metadata")
        return size, actual_digest
    finally:
        os.close(descriptor)


def make_private_file(path: str | Path) -> Path:
    file_path = ensure_private_file(path)
    if os.path.lexists(file_path):
        _chmod(file_path, 0o600)
    return file_path


def _check_owned(path: Path) -> None:
    if os.name == "posix" and os.lstat(path).st_uid != os.geteuid():
        raise PermissionError(f"path is not owned by the current user: {path}")


def _chmod(path: Path, mode: int) -> None:
    if os.name == "posix":
        os.chmod(path, mode, follow_symlinks=False)
