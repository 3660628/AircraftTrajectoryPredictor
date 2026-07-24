"""输出文件路径工具。"""

from __future__ import annotations

import os
from pathlib import Path

OUTPUT_DIRECTORY_ENV = "AIRCRAFT_TRAJECTORY_OUTPUT_DIR"
DEFAULT_OUTPUT_DIRECTORY = Path(__file__).resolve().parent.parent / "ResultsFiles"


def resolve_output_path(
    file_name: str | os.PathLike[str],
    output_dir: str | os.PathLike[str] | None = None,
) -> Path:
    """返回安全的输出路径，并确保父目录存在。"""
    base_dir = Path(output_dir or os.environ.get(OUTPUT_DIRECTORY_ENV, DEFAULT_OUTPUT_DIRECTORY))
    base_dir = base_dir.expanduser().resolve()
    base_dir.mkdir(parents=True, exist_ok=True)
    path = base_dir / Path(file_name).name
    path.parent.mkdir(parents=True, exist_ok=True)
    return path
