"""Private local storage primitives for sensitive trajectory data."""

from __future__ import annotations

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


def ensure_private_directory(path: str | Path, *, explicit: bool = False) -> Path:
    """Create a private directory and reject unsafe existing explicit locations."""
    directory = Path(path).expanduser().resolve()
    if directory.exists():
        if not directory.is_dir():
            raise ValueError(f"not a directory: {directory}")
        if explicit:
            _check_owned(directory)
            if os.name == "posix" and stat.S_IMODE(directory.stat().st_mode) & 0o022:
                raise PermissionError(f"directory is writable by other users: {directory}")
    else:
        directory.mkdir(parents=True, mode=0o700)
    _chmod(directory, 0o700)
    return directory


def ensure_private_file(path: str | Path, *, explicit: bool = False) -> Path:
    """Validate an existing file location and constrain its permissions."""
    file_path = Path(path).expanduser().resolve()
    ensure_private_directory(file_path.parent, explicit=explicit)
    if file_path.exists():
        if not file_path.is_file():
            raise ValueError(f"not a regular file: {file_path}")
        if explicit:
            _check_owned(file_path)
            if os.name == "posix" and stat.S_IMODE(file_path.stat().st_mode) & 0o022:
                raise PermissionError(f"file is writable by other users: {file_path}")
        _chmod(file_path, 0o600)
    return file_path


def make_private_file(path: str | Path) -> Path:
    file_path = Path(path)
    if file_path.exists():
        _chmod(file_path, 0o600)
    return file_path


def _check_owned(path: Path) -> None:
    if os.name == "posix" and path.stat().st_uid != os.geteuid():
        raise PermissionError(f"path is not owned by the current user: {path}")


def _chmod(path: Path, mode: int) -> None:
    if os.name == "posix":
        path.chmod(mode)
