"""Deterministic serial batch execution with retry and resume."""

from __future__ import annotations

import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable

from .models import SimulationRequest, SimulationRun
from .runner import SimulationRunner


@dataclass(frozen=True)
class BatchItem:
    request: SimulationRequest
    attempts: int
    run: SimulationRun | None = None
    skipped: bool = False
    error: str | None = None


class BatchRunner:
    def __init__(
        self,
        runner: SimulationRunner,
        *,
        retries: int = 0,
        retry_delay_seconds: float = 0.0,
        resume: bool = True,
    ):
        if retries < 0:
            raise ValueError("retries must be non-negative")
        self.runner = runner
        self.retries = retries
        self.retry_delay_seconds = retry_delay_seconds
        self.resume = resume

    def run(self, requests: Iterable[SimulationRequest]) -> tuple[BatchItem, ...]:
        return tuple(self._run_one(request) for request in requests)

    def _run_one(self, request: SimulationRequest) -> BatchItem:
        if self.resume and request.run_id and self._is_completed(request):
            return BatchItem(request, 0, skipped=True)
        last_error = None
        for attempt in range(1, self.retries + 2):
            attempted = request
            if attempt > 1 and request.run_id:
                attempted = replace(request, run_id=f"{request.run_id}-retry-{attempt}")
            try:
                return BatchItem(request, attempt, run=self.runner.run(attempted, attempt=attempt))
            except Exception as exception:
                last_error = f"{type(exception).__name__}: {exception}"
                if attempt <= self.retries and self.retry_delay_seconds:
                    time.sleep(self.retry_delay_seconds)
        return BatchItem(request, self.retries + 1, error=last_error)

    def _is_completed(self, request: SimulationRequest) -> bool:
        repository = self.runner.repository
        if repository is not None and repository.status(request.run_id) == "completed":
            return True
        manifest = (
            Path(request.output_root).expanduser().resolve() / request.run_id / "manifest.json"
        )
        if manifest.exists():
            import json

            return json.loads(manifest.read_text(encoding="utf-8")).get("status") == "completed"
        return False
