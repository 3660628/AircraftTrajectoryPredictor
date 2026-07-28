"""Thread-safe in-process job store with exactly one serial worker."""

from __future__ import annotations

import inspect
import json
import os
import queue
import shutil
import tempfile
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from Home.api.research import implementation_status, read_json, vv_report
from Home.api.schemas import (
    ErrorBody,
    JobResponse,
    JobState,
    SimulationOutput,
    SimulationRequest,
    SimulationSummary,
)
from Home.api.service import SimulationService
from Home.Persistence.api_jobs import ApiJobRecord, ApiJobRepository
from Home.security import (
    ensure_private_directory,
    make_private_file,
    reject_symlink_components,
    verify_regular_file,
)
from Home.Simulation.cancellation import CancellationToken, SimulationCancelled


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
    interrupt_requested: bool = False
    cancellation_token: CancellationToken = field(default_factory=CancellationToken)
    artifact_paths: dict[str, Path] = field(default_factory=dict)
    implementation_status: dict | None = None
    artifact_integrity: dict[str, tuple[int, str]] = field(default_factory=dict)
    revision: int = 0


class SerialJobManager:
    def __init__(
        self, service: SimulationService, artifact_root: Path, *, explicit_root: bool = False
    ):
        self._service = service
        self._root = ensure_private_directory(artifact_root, explicit=explicit_root)
        self._jobs: OrderedDict[str, _Job] = OrderedDict()
        self._repository = ApiJobRepository(self._root / "api-jobs.sqlite")
        self._load_persisted()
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
            now = datetime.now(UTC)
            for job in self._jobs.values():
                if job.state in (JobState.queued, JobState.running, JobState.cancelling):
                    job.interrupt_requested = True
                    job.cancellation_token.cancel()
                    job.state = (
                        JobState.interrupted
                        if job.state == JobState.queued
                        else JobState.cancelling
                    )
                    job.updated_at = now
                    self._persist(job)
        self._queue.put(None)
        self._worker.join(timeout=5.0)

    def submit(self, request: SimulationRequest) -> JobResponse:
        if self._closed:
            raise RuntimeError("job manager is closed")
        now = datetime.now(UTC)
        job = _Job(uuid4().hex, request, now, now)
        with self._lock:
            self._jobs[job.id] = job
            self._persist(job)
        self._queue.put(job.id)
        return self._view(job)

    def list(self, *, limit: int = 50, cursor: str | None = None) -> tuple[list[JobResponse], str | None]:
        page = self._repository.list_page(limit=limit, cursor=cursor)
        return [self._view(self._from_record(record)) for record in page.records], page.next_cursor

    def get(self, job_id: str) -> JobResponse:
        with self._lock:
            return self._view(self._require(job_id))

    def result(self, job_id: str) -> SimulationOutput:
        with self._lock:
            job = self._require(job_id)
            if job.state != JobState.succeeded or job.output is None:
                raise JobConflictError("simulation result is not available")
            path = self._job_dir(job_id) / "result.json"
            if path.is_file() and not job.output.samples:
                return SimulationOutput.model_validate(read_json(path))
            return job.output

    def cancel(self, job_id: str) -> JobResponse:
        with self._lock:
            job = self._require(job_id)
            if job.state == JobState.cancelled:
                return self._view(job)
            if job.state in (JobState.succeeded, JobState.failed, JobState.interrupted):
                raise JobConflictError("simulation has already finished")
            job.cancel_requested = True
            job.cancellation_token.cancel()
            job.state = (
                JobState.cancelled if job.state == JobState.queued else JobState.cancelling
            )
            job.updated_at = datetime.now(UTC)
            self._persist(job)
            return self._view(job)

    def delete(self, job_id: str) -> None:
        with self._lock:
            job = self._require(job_id)
            if job.state in (JobState.queued, JobState.running, JobState.cancelling):
                raise JobConflictError("active simulation must be cancelled before deletion")
            if not self._repository.delete(job_id, expected_revision=job.revision):
                raise JobConflictError("simulation changed concurrently")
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
            if path is None or artifact is None:
                raise JobNotFoundError("artifact not found")
            expected = job.artifact_integrity.get(artifact_id)
            if expected is None:
                raise JobNotFoundError("artifact integrity metadata is unavailable")
            try:
                verify_regular_file(
                    path,
                    root=self._persisted_run_dir(job_id),
                    expected_size=expected[0],
                    expected_sha256=expected[1],
                )
            except (OSError, ValueError, PermissionError):
                raise JobNotFoundError("artifact not found") from None
            return path, artifact.name, artifact.media_type

    def _require(self, job_id: str) -> _Job:
        if not isinstance(job_id, str) or not job_id or len(job_id) > 128 or not job_id.isalnum():
            raise JobNotFoundError("simulation not found")
        record = self._repository.get(job_id)
        if record is None:
            raise JobNotFoundError("simulation not found")
        cached = self._jobs.get(job_id)
        if cached is not None and cached.revision == record.revision:
            self._jobs.move_to_end(job_id)
            return cached
        job = self._from_record(record)
        self._remember(job)
        return job

    def _job_dir(self, job_id: str) -> Path:
        path = reject_symlink_components(self._root / job_id, allow_missing_leaf=True)
        if not path.is_relative_to(self._root):
            raise ValueError("invalid job identifier")
        return path

    def _run_dir(self, job_id: str) -> Path:
        return self._job_dir(job_id) / "run"

    def _persisted_run_dir(self, job_id: str) -> Path:
        run_directory = self._run_dir(job_id)
        try:
            os.lstat(run_directory)
        except FileNotFoundError:
            return self._job_dir(job_id)
        if not os.path.isdir(run_directory) or os.path.islink(run_directory):
            raise PermissionError("unsafe persisted run directory")
        return run_directory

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
            if job is None or job.state in (JobState.cancelled, JobState.interrupted):
                return
            job.state = JobState.running
            job.updated_at = datetime.now(UTC)
            record = self._repository.update(
                job.id, expected_revision=job.revision, state=job.state.value,
                updated_at=job.updated_at.isoformat(), expected_states=(JobState.queued.value,),
            )
            if record is None:
                self._jobs.pop(job.id, None)
                return
            job.revision = record.revision
            self._remember(job)
        artifact_dir = self._run_dir(job_id)
        try:
            parameters = inspect.signature(self._service.simulate).parameters
            if "cancellation_token" in parameters:
                output = self._service.simulate(
                    job.request, artifact_dir, cancellation_token=job.cancellation_token
                )
            else:
                output = self._service.simulate(job.request, artifact_dir)
            job.cancellation_token.raise_if_cancelled()
            for path in artifact_dir.rglob("*"):
                job.cancellation_token.raise_if_cancelled()
                if os.path.islink(path):
                    raise PermissionError("artifact tree contains a symbolic link")
                if path.is_dir():
                    ensure_private_directory(path)
                elif path.is_file():
                    make_private_file(path)
        except SimulationCancelled:
            with self._lock:
                job.state = (
                    JobState.interrupted if job.interrupt_requested else JobState.cancelled
                )
                job.error = None
                job.updated_at = datetime.now(UTC)
                shutil.rmtree(artifact_dir, ignore_errors=True)
                self._persist(job)
            return
        except Exception as exc:  # genuine failures are never hidden by cancellation
            with self._lock:
                job.state = JobState.failed
                job.error = ErrorBody(code="simulation_failed", message=_safe_message(exc))
                job.updated_at = datetime.now(UTC)
                shutil.rmtree(artifact_dir, ignore_errors=True)
                self._persist(job)
            return
        with self._lock:
            if job.state == JobState.cancelling or job.cancellation_token.is_cancelled:
                job.state = (
                    JobState.interrupted if job.interrupt_requested else JobState.cancelled
                )
                shutil.rmtree(artifact_dir, ignore_errors=True)
            else:
                job.output = output
                job.implementation_status = implementation_status(job.request)
                job.artifact_paths, job.artifact_integrity = self._resolve_artifacts(job_id, output)
                job.state = JobState.succeeded
            job.updated_at = datetime.now(UTC)
            self._persist(job)

    def manifest(self, job_id: str) -> dict:
        with self._lock:
            job = self._require(job_id)
            path = self._persisted_run_dir(job_id) / "manifest.json"
            if job.state != JobState.succeeded or not path.is_file():
                raise JobConflictError("run manifest is not available")
            return read_json(path)

    def report(self, job_id: str) -> dict:
        with self._lock:
            job = self._require(job_id)
            if job.output is not None and not job.output.samples:
                path = self._job_dir(job_id) / "result.json"
                if path.is_file():
                    job.output = SimulationOutput.model_validate(read_json(path))
            if job.state != JobState.succeeded:
                raise JobConflictError("validation report is not available")
            path = self._persisted_run_dir(job_id) / "vv-report.json"
            if not path.is_file():
                report = vv_report(job_id, job.request, self.manifest(job_id))
                path.write_text(json.dumps(report, sort_keys=True) + "\n", encoding="utf-8")
                make_private_file(path)
            return read_json(path)

    def full_state_path(self, job_id: str) -> Path:
        with self._lock:
            job = self._require(job_id)
            match = next((p for p in job.artifact_paths.values() if p.name.endswith(".uas-state.jsonl")), None)
            if match is None:
                raise JobNotFoundError("full state artifact not found")
            return match

    def _persist(self, job: _Job) -> None:
        directory = self._job_dir(job.id)
        ensure_private_directory(directory)
        if job.output is not None:
            self._write_json(directory / "result.json", job.output.model_dump(mode="json"))
        integrity = {key: {"size": value[0], "sha256": value[1]}
                     for key, value in job.artifact_integrity.items()}
        values = dict(
            state=job.state.value, updated_at=job.updated_at.isoformat(),
            error=job.error.model_dump(mode="json") if job.error else None,
            summary=job.output.summary.model_dump(mode="json") if job.output else None,
            artifacts=[item.model_dump(mode="json") for item in job.output.artifacts] if job.output else (),
            implementation_status=job.implementation_status,
            artifact_integrity=integrity,
        )
        if self._repository.get(job.id) is None:
            record = self._repository.create(job_id=job.id, state=job.state.value,
                created_at=job.created_at.isoformat(), updated_at=job.updated_at.isoformat(),
                request=job.request.model_dump(mode="json"))
            if any((values["error"], values["summary"], values["artifacts"],
                    values["implementation_status"], values["artifact_integrity"])):
                record = self._repository.update(job.id, expected_revision=record.revision, **values)
        else:
            record = self._repository.update(job.id, expected_revision=job.revision, **values)
        if record is None:
            raise JobConflictError("simulation changed concurrently")
        job.revision = record.revision
        self._write_json(directory / "job.json", {
            "id": job.id, "request": job.request.model_dump(mode="json"),
            "created_at": job.created_at.isoformat(), "updated_at": job.updated_at.isoformat(),
            "state": job.state.value, "error": values["error"],
            "output": ({"summary": values["summary"], "samples": [], "artifacts": values["artifacts"]}
                       if values["summary"] else None),
            "implementation_status": job.implementation_status,
            "artifact_integrity": integrity,
        })
        self._remember(job)

    @staticmethod
    def _write_json(destination: Path, payload: dict) -> None:
        descriptor, temporary = tempfile.mkstemp(prefix=f".{destination.name}.", dir=destination.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(json.dumps(payload, sort_keys=True) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, destination)
            make_private_file(destination)
        except BaseException:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
            raise

    def _load_persisted(self) -> None:
        # One-time compatibility migration from legacy per-job metadata.
        for path in sorted(self._root.glob("*/job.json")):
            try:
                value = read_json(path)
                if self._repository.get(value["id"]) is not None:
                    continue
                request = SimulationRequest.model_validate(value["request"])
                created = datetime.fromisoformat(value["created_at"])
                updated = datetime.fromisoformat(value["updated_at"])
                job = _Job(value["id"], request, created, updated,
                    state=JobState(value["state"]),
                    output=SimulationOutput.model_validate(value["output"]) if value.get("output") else None,
                    error=ErrorBody.model_validate(value["error"]) if value.get("error") else None,
                    implementation_status=value.get("implementation_status"))
                stored = value.get("artifact_integrity", {})
                job.artifact_integrity = {key: (int(item["size"]), str(item["sha256"]))
                                          for key, item in stored.items()}
                if job.output:
                    job.artifact_paths, discovered = self._resolve_artifacts(job.id, job.output)
                    if not stored:
                        job.artifact_integrity = discovered
                self._persist(job)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        self._repository.interrupt_active(updated_at=datetime.now(UTC).isoformat())
        for record in self._repository.list_page(limit=256).records:
            self._remember(self._from_record(record))

    def _from_record(self, record: ApiJobRecord) -> _Job:
        summary = SimulationSummary.model_validate(record.summary) if record.summary else None
        output = SimulationOutput(summary=summary, samples=[], artifacts=record.artifacts) if summary else None
        # Samples remain cold; result() loads them only when explicitly requested.
        job = _Job(record.id, SimulationRequest.model_validate(record.request),
            datetime.fromisoformat(record.created_at), datetime.fromisoformat(record.updated_at),
            state=JobState(record.state), output=output,
            error=ErrorBody.model_validate(record.error) if record.error else None,
            implementation_status=record.implementation_status,
            artifact_integrity={key: (int(item["size"]), str(item["sha256"]))
                                for key, item in record.artifact_integrity.items()},
            revision=record.revision)
        if output:
            job.artifact_paths, _ = self._resolve_artifacts(job.id, output)
        return job

    def _remember(self, job: _Job) -> None:
        self._jobs[job.id] = job
        self._jobs.move_to_end(job.id)
        while len(self._jobs) > 256:
            candidate_id, candidate = next(iter(self._jobs.items()))
            if candidate.state in (JobState.queued, JobState.running, JobState.cancelling):
                self._jobs.move_to_end(candidate_id)
                if all(
                    x.state in (JobState.queued, JobState.running, JobState.cancelling)
                    for x in self._jobs.values()
                ):
                    break
                continue
            self._jobs.popitem(last=False)

    def _resolve_artifacts(
        self, job_id: str, output: SimulationOutput
    ) -> tuple[dict[str, Path], dict[str, tuple[int, str]]]:
        root = self._persisted_run_dir(job_id)
        resolved: dict[str, Path] = {}
        integrity: dict[str, tuple[int, str]] = {}
        for item in output.artifacts:
            try:
                relative = Path(bytes.fromhex(item.id).decode())
            except (ValueError, UnicodeDecodeError):
                continue
            path = reject_symlink_components(root / relative, allow_missing_leaf=True)
            if not path.is_relative_to(root):
                continue
            try:
                size, digest = verify_regular_file(path, root=root, expected_size=item.size_bytes)
            except (OSError, ValueError, PermissionError):
                continue
            resolved[item.id] = path
            integrity[item.id] = (size, digest)
        return resolved, integrity

    @staticmethod
    def _view(job: _Job) -> JobResponse:
        return JobResponse(
            id=job.id,
            state=job.state,
            created_at=job.created_at,
            updated_at=job.updated_at,
            request=job.request,
            error=job.error,
            implementation_status=job.implementation_status,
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
