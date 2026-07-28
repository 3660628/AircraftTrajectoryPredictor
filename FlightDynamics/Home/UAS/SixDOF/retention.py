"""Bounded retention and streaming contracts for six-DOF runs."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Callable, Protocol


class RetentionPolicy(StrEnum):
    """Controls in-memory state retention; output samples remain bounded by output_hz."""

    OUTPUT = "output"
    FULL = "full"


class FullStateSink(Protocol):
    def write(self, sample: object) -> None: ...
    def close(self) -> Path: ...
    def abort(self) -> None: ...


@dataclass(slots=True)
class AtomicJsonlSink:
    """Write JSONL incrementally to a hidden staging file, then publish atomically."""

    destination: Path
    encode: Callable[[object], str]
    _stream: object | None = None
    _temporary: Path | None = None

    def __post_init__(self) -> None:
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{self.destination.name}.", suffix=".staging", dir=self.destination.parent
        )
        self._temporary = Path(temporary)
        self._stream = os.fdopen(descriptor, "w", encoding="utf-8")

    def write(self, sample: object) -> None:
        if self._stream is None:
            raise RuntimeError("full-state sink is closed")
        self._stream.write(self.encode(sample))
        self._stream.write("\n")

    def close(self) -> Path:
        if self._stream is not None:
            self._stream.flush()
            os.fsync(self._stream.fileno())
            self._stream.close()
            self._stream = None
        if self._temporary is not None:
            os.replace(self._temporary, self.destination)
            self._temporary = None
        return self.destination

    def abort(self) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None
        if self._temporary is not None:
            self._temporary.unlink(missing_ok=True)
            self._temporary = None


@dataclass(slots=True)
class CompositeFullStateSink:
    sinks: tuple[FullStateSink, ...]

    def write(self, sample: object) -> None:
        for sink in self.sinks:
            sink.write(sample)

    def close(self) -> Path:
        paths = tuple(sink.close() for sink in self.sinks)
        return paths[0] if paths else Path()

    def abort(self) -> None:
        for sink in self.sinks:
            sink.abort()
