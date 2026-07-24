"""Filesystem repository for Scenario v1 JSON documents."""

from __future__ import annotations

import json
from pathlib import Path

from .model import Scenario


class ScenarioRepository:
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()

    def load(self, name_or_path: str | Path) -> Scenario:
        requested = Path(name_or_path)
        path = requested if requested.is_absolute() else self.root / requested
        if path.suffix.lower() != ".json":
            path = path.with_suffix(".json")
        path = path.resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("scenario path escapes the repository")
        data = json.loads(
            path.read_text(encoding="utf-8"),
            parse_constant=lambda value: (_ for _ in ()).throw(
                ValueError(f"invalid JSON constant: {value}")
            ),
        )
        return Scenario.from_dict(data)

    def save(self, scenario: Scenario, name: str | None = None) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        safe_name = Path(name or scenario.name).name
        path = (self.root / safe_name).with_suffix(".json")
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(scenario.to_dict(), indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)
        return path

    def list(self) -> tuple[Path, ...]:
        return tuple(sorted(self.root.glob("*.json"))) if self.root.exists() else ()
