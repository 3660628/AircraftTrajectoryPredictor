"""Shared CSV data-source helpers for the Environment databases."""

from __future__ import annotations

import csv
from collections.abc import Iterator, Sequence
from pathlib import Path

ENVIRONMENT_DIRECTORY = Path(__file__).resolve().parent


def resolve_data_path(path: str | Path | None, default_name: str) -> Path:
    """Return an injected path or a module-relative default data path."""
    return Path(path).expanduser() if path is not None else ENVIRONMENT_DIRECTORY / default_name


def read_csv_rows(path: Path, required_fields: Sequence[str]) -> Iterator[dict[str, str]]:
    """Yield CSV rows after validating that all required columns are present."""
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames is None:
            raise ValueError(f"CSV file has no header: {path}")
        missing = set(required_fields).difference(reader.fieldnames)
        if missing:
            names = ", ".join(sorted(missing))
            raise ValueError(f"CSV file {path} is missing columns: {names}")
        yield from reader
