"""输出文件路径工具。"""

from __future__ import annotations

import os
from pathlib import Path

OUTPUT_DIRECTORY_ENV = "AIRCRAFT_TRAJECTORY_OUTPUT_DIR"
DEFAULT_OUTPUT_DIRECTORY = Path.home() / "AircraftTrajectoryPredictorResults"


def resolve_output_path(
    file_name: str | os.PathLike[str],
    output_dir: str | os.PathLike[str] | None = None,
) -> Path:
    """返回包目录之外的、不覆盖已有文件的安全输出路径。"""
    configured_dir = output_dir or os.environ.get(OUTPUT_DIRECTORY_ENV)
    base_dir = Path(configured_dir) if configured_dir else DEFAULT_OUTPUT_DIRECTORY
    base_dir = base_dir.expanduser().resolve()
    base_dir.mkdir(parents=True, exist_ok=True)

    requested = base_dir / Path(file_name).name
    candidate = requested
    suffix = 1
    while candidate.exists():
        candidate = requested.with_name(f"{requested.stem}-{suffix}{requested.suffix}")
        suffix += 1
    return candidate
