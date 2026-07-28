"""输出文件路径工具。"""

from __future__ import annotations

import os
from pathlib import Path

from Home.security import ensure_private_directory, reject_symlink_components, user_state_directory

OUTPUT_DIRECTORY_ENV = "AIRCRAFT_TRAJECTORY_OUTPUT_DIR"
DEFAULT_OUTPUT_DIRECTORY = user_state_directory() / "runs"


def resolve_output_path(
    file_name: str | os.PathLike[str],
    output_dir: str | os.PathLike[str] | None = None,
) -> Path:
    """返回包目录之外的、不覆盖已有文件的安全输出路径。"""
    configured_dir = output_dir or os.environ.get(OUTPUT_DIRECTORY_ENV)
    base_dir = Path(configured_dir) if configured_dir else DEFAULT_OUTPUT_DIRECTORY
    base_dir = ensure_private_directory(base_dir, explicit=configured_dir is not None)

    requested = base_dir / Path(file_name).name
    candidate = requested
    suffix = 1
    while os.path.lexists(candidate):
        reject_symlink_components(candidate)
        candidate = requested.with_name(f"{requested.stem}-{suffix}{requested.suffix}")
        suffix += 1
    return reject_symlink_components(candidate, allow_missing_leaf=True)
