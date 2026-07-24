"""Thread-safe in-process job store with exactly one serial worker."""

from __future__ import annotations

import queue
import shutil
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from Home.api.schemas import ErrorBody, JobResponse, JobState, SimulationOutput, SimulationRequest
from Home.api.service import SimulationService
from Home.security import ensure_private_directory, make_private_file


class JobNotFoundError(LookupError):
    pass


class JobConflictError(RuntimeError):
    pass


@dataclass
class _Job:
    id: str
    request: SimulationRequest
    created_at: datetime
    updated_at: datetime
    state: JobState = JobState.queued
    output: SimulationOutput | None = None
    error: ErrorBody | None = None
    cancel_requested: bool = False
    artifact_paths: dict[str, Path] = field(default_factory=dict)


class SerialJobManager:
    def __init__(
        self, service: SimulationService, artifact_root: Path, *, explicit_root: bool = False
    ):
        self._service = service
        self._root = ensure_private_directory(artifact_root, explicit=explicit_root)
        self._jobs: dict[str, _Job] = {}
        self._lock = threading.RLock()
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._worker = threading.Thread(target=self._work, name="trajectory-worker", daemon=True)
        self._closed = False
        self._worker.start()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self._queue.put(None)
        self._worker.join(timeout=5.0)

    def submit(self, request: SimulationRequest) -> JobResponse:
        if self._closed:
            raise RuntimeError("job manager is closed")
        now = datetime.now(UTC)
        job = _Job(uuid4().hex, request, now, now)
        with self._lock:
            self._jobs[job.id] = job
        self._queue.put(job.id)
        return self._view(job)

    def list(self) -> list[JobResponse]:
        with self._lock:
            return [self._view(job) for job in reversed(self._jobs.values())]

    def get(self, job_id: str) -> JobResponse:
        with self._lock:
            return self._view(self._require(job_id))

    def result(self, job_id: str) -> SimulationOutput:
        with self._lock:
            job = self._require(job_id)
            if job.state != JobState.succeeded or job.output is None:
                raise JobConflictError("simulation result is not available")
            return job.output

    def cancel(self, job_id: str) -> JobResponse:
        with self._lock:
            job = self._require(job_id)
            if job.state in (JobState.succeeded, JobState.failed, JobState.cancelled):
                raise JobConflictError("simulation has already finished")
            job.cancel_requested = True
            if job.state == JobState.queued:
                job.state = JobState.cancelled
                job.updated_at = datetime.now(UTC)
            return self._view(job)

    def delete(self, job_id: str) -> None:
        with self._lock:
            job = self._require(job_id)
            if job.state in (JobState.queued, JobState.running):
                raise JobConflictError("active simulation must be cancelled before deletion")
            del self._jobs[job_id]
        shutil.rmtree(self._job_dir(job_id), ignore_errors=True)

    def artifact(self, job_id: str, artifact_id: str) -> tuple[Path, str, str]:
        with self._lock:
            job = self._require(job_id)
            path = job.artifact_paths.get(artifact_id)
            artifact = next(
                (a for a in (job.output.artifacts if job.output else []) if a.id == artifact_id),
                None,
            )
            if path is None or artifact is None or not path.is_file():
                raise JobNotFoundError("artifact not found")
            return path, artifact.name, artifact.media_type

    def _require(self, job_id: str) -> _Job:
        if not isinstance(job_id, str) or not job_id or len(job_id) > 128 or not job_id.isalnum():
            raise JobNotFoundError("simulation not found")
        try:
            return self._jobs[job_id]
        except KeyError as exc:
            raise JobNotFoundError("simulation not found") from exc

    def _job_dir(self, job_id: str) -> Path:
        path = (self._root / job_id).resolve()
        if not path.is_relative_to(self._root):
            raise ValueError("invalid job identifier")
        return path

    def _work(self) -> None:
        while True:
            job_id = self._queue.get()
            if job_id is None:
                return
            try:
                self._execute(job_id)
            finally:
                self._queue.task_done()

    def _execute(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.state == JobState.cancelled:
                return
            job.state = JobState.running
            job.updated_at = datetime.now(UTC)
        try:
            artifact_dir = self._job_dir(job_id)
            output = self._service.simulate(job.request, artifact_dir)
            for path in artifact_dir.rglob("*"):
                if path.is_dir():
                    ensure_private_directory(path)
                elif path.is_file():
                    make_private_file(path)
        except Exception as exc:  # converted to a stable public error; traceback stays server-side
            with self._lock:
                job.state = JobState.cancelled if job.cancel_requested else JobState.failed
                job.error = (
                    None
                    if job.cancel_requested
                    else ErrorBody(code="simulation_failed", message=_safe_message(exc))
                )
                job.updated_at = datetime.now(UTC)
            return
        with self._lock:
            if job.cancel_requested:
                job.state = JobState.cancelled
                shutil.rmtree(self._job_dir(job_id), ignore_errors=True)
            else:
                job.output = output
                job.artifact_paths = self._resolve_artifacts(job_id, output)
                job.state = JobState.succeeded
            job.updated_at = datetime.now(UTC)

    def _resolve_artifacts(self, job_id: str, output: SimulationOutput) -> dict[str, Path]:
        root = self._job_dir(job_id)
        resolved: dict[str, Path] = {}
        for item in output.artifacts:
            try:
                relative = Path(bytes.fromhex(item.id).decode())
            except (ValueError, UnicodeDecodeError):
                continue
            path = (root / relative).resolve()
            if path.is_relative_to(root) and path.is_file():
                resolved[item.id] = path
        return resolved

    @staticmethod
    def _view(job: _Job) -> JobResponse:
        return JobResponse(
            id=job.id,
            state=job.state,
            created_at=job.created_at,
            updated_at=job.updated_at,
            request=job.request,
            error=job.error,
        )


def _safe_message(exc: Exception) -> str:
    # Domain messages can contain configured filesystem paths. Keep transport errors path-free.
    from Home.exceptions import DataConfigurationError, DataLoadError, RouteResolutionError

    if isinstance(exc, DataConfigurationError):
        return "required aircraft data is unavailable or invalid"
    if isinstance(exc, DataLoadError):
        return "required navigation data could not be loaded"
    if isinstance(exc, RouteResolutionError):
        return "route could not be resolved safely"
    if isinstance(exc, (ValueError, AssertionError)):
        return "simulation input is invalid"
    return "simulation failed"
