"""Weather-source abstraction."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from .models import WeatherDataset


@runtime_checkable
class WeatherSource(Protocol):
    """A source capable of producing one canonical weather dataset."""

    def load(self, location: str | Path) -> WeatherDataset: ...
