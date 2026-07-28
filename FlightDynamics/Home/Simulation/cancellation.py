"""Cooperative cancellation primitives shared by simulation layers."""

from __future__ import annotations

import threading


class SimulationCancelled(RuntimeError):
    """Raised at a simulation cancellation checkpoint."""


class CancellationToken:
    """Thread-safe, one-way cooperative cancellation signal."""

    def __init__(self, event: threading.Event | None = None) -> None:
        self._event = event or threading.Event()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        self._event.set()

    def raise_if_cancelled(self) -> None:
        if self.is_cancelled:
            raise SimulationCancelled("simulation cancelled")
