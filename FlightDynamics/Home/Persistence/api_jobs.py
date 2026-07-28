"""SQLite/WAL repository for API job metadata and cursor history."""

from __future__ import annotations

import base64
import binascii
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from Home.security import ensure_private_file, make_private_file

_CREATE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS api_jobs (
    id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    request_json TEXT NOT NULL,
    error_json TEXT,
    summary_json TEXT,
    artifacts_json TEXT NOT NULL DEFAULT '[]',
    implementation_status_json TEXT,
    artifact_integrity_json TEXT NOT NULL DEFAULT '{}',
    revision INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS api_jobs_history
    ON api_jobs(created_at DESC, id DESC);
"""

_INSERT_JOB_SQL = """
INSERT INTO api_jobs(id, state, created_at, updated_at, request_json)
VALUES (?, ?, ?, ?, ?)
"""

_SELECT_JOB_SQL = "SELECT * FROM api_jobs WHERE id = ?"

_SELECT_FIRST_PAGE_SQL = """
SELECT * FROM api_jobs
ORDER BY created_at DESC, id DESC
LIMIT ?
"""

_SELECT_CURSOR_PAGE_SQL = """
SELECT * FROM api_jobs
WHERE created_at < ? OR (created_at = ? AND id < ?)
ORDER BY created_at DESC, id DESC
LIMIT ?
"""

_UPDATE_JOB_PREFIX_SQL = """
UPDATE api_jobs
SET state = ?,
    updated_at = ?,
    error_json = ?,
    summary_json = ?,
    artifacts_json = ?,
    implementation_status_json = ?,
    artifact_integrity_json = ?,
    revision = revision + 1
WHERE id = ? AND revision = ?
"""

_INTERRUPT_ACTIVE_SQL = """
UPDATE api_jobs
SET state = 'interrupted',
    updated_at = ?,
    error_json = ?,
    revision = revision + 1
WHERE state IN ('queued', 'running', 'cancelling')
"""

_DELETE_JOB_SQL = "DELETE FROM api_jobs WHERE id = ? AND revision = ?"


class ApiJobRecordCorruptError(RuntimeError):
    """A persisted API job contains malformed JSON or an invalid row shape."""


class InvalidApiJobCursorError(ValueError):
    """A history cursor cannot be decoded or does not have the expected shape."""


@dataclass(frozen=True)
class ApiJobRecord:
    id: str
    state: str
    created_at: str
    updated_at: str
    request: dict[str, Any]
    error: dict[str, Any] | None
    summary: dict[str, Any] | None
    artifacts: list[dict[str, Any]]
    implementation_status: dict[str, Any] | None
    artifact_integrity: dict[str, dict[str, Any]]
    revision: int


@dataclass(frozen=True)
class ApiJobPage:
    records: list[ApiJobRecord]
    next_cursor: str | None


class ApiJobRepository:
    """Persist API job summaries with operation-scoped SQLite transactions."""

    def __init__(self, path: str | Path):
        requested_path = Path(path).expanduser().resolve()
        self.path = ensure_private_file(requested_path, explicit=True)
        self._migrate()
        make_private_file(self.path)

    def connect(self) -> sqlite3.Connection:
        """Open a configured connection; callers own its transaction boundary."""
        connection = sqlite3.connect(self.path, timeout=30.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA busy_timeout=30000")
        self._secure_database_files()
        return connection

    def _secure_database_files(self) -> None:
        for path in (
            self.path,
            Path(f"{self.path}-wal"),
            Path(f"{self.path}-shm"),
        ):
            make_private_file(path)

    def _migrate(self) -> None:
        with self.connect() as connection:
            connection.executescript(_CREATE_SCHEMA_SQL)

    def create(
        self,
        *,
        job_id: str,
        state: str,
        created_at: str,
        updated_at: str,
        request: dict[str, Any],
    ) -> ApiJobRecord:
        parameters = (
            job_id,
            state,
            created_at,
            updated_at,
            _dump_json(request),
        )
        with self.connect() as connection:
            connection.execute(_INSERT_JOB_SQL, parameters)

        record = self.get(job_id)
        if record is None:
            raise RuntimeError("created API job could not be reloaded")
        return record

    def get(self, job_id: str) -> ApiJobRecord | None:
        with self.connect() as connection:
            row = connection.execute(_SELECT_JOB_SQL, (job_id,)).fetchone()
        if row is None:
            return None
        return _record_from_row(row)

    def list_page(
        self,
        *,
        limit: int = 50,
        cursor: str | None = None,
    ) -> ApiJobPage:
        if limit <= 0:
            raise ValueError("history page limit must be positive")

        fetch_limit = limit + 1
        if cursor is None:
            sql = _SELECT_FIRST_PAGE_SQL
            parameters: Sequence[object] = (fetch_limit,)
        else:
            created_at, job_id = _decode_cursor(cursor)
            sql = _SELECT_CURSOR_PAGE_SQL
            parameters = (created_at, created_at, job_id, fetch_limit)

        with self.connect() as connection:
            rows = connection.execute(sql, parameters).fetchall()

        records = [_record_from_row(row) for row in rows[:limit]]
        next_cursor = _next_cursor(records, has_more=len(rows) > limit)
        return ApiJobPage(records=records, next_cursor=next_cursor)

    def update(
        self,
        job_id: str,
        *,
        expected_revision: int,
        state: str,
        updated_at: str,
        error: dict[str, Any] | None = None,
        summary: dict[str, Any] | None = None,
        artifacts: Iterable[dict[str, Any]] = (),
        implementation_status: dict[str, Any] | None = None,
        artifact_integrity: dict[str, dict[str, Any]] | None = None,
        expected_states: Iterable[str] | None = None,
    ) -> ApiJobRecord | None:
        allowed_states = tuple(expected_states or ())
        sql = _UPDATE_JOB_PREFIX_SQL
        parameters: list[object] = [
            state,
            updated_at,
            _dump_nullable_json(error),
            _dump_nullable_json(summary),
            _dump_json(list(artifacts)),
            _dump_nullable_json(implementation_status),
            _dump_json(artifact_integrity or {}),
            job_id,
            expected_revision,
        ]
        if allowed_states:
            placeholders = ", ".join("?" for _ in allowed_states)
            sql = f"{sql} AND state IN ({placeholders})"
            parameters.extend(allowed_states)

        with self.connect() as connection:
            result = connection.execute(sql, parameters)
            updated = result.rowcount == 1

        if not updated:
            return None
        return self.get(job_id)

    def interrupt_active(self, *, updated_at: str) -> int:
        error = {
            "code": "simulation_interrupted",
            "message": "simulation was interrupted by process restart",
        }
        parameters = (updated_at, _dump_json(error))
        with self.connect() as connection:
            result = connection.execute(_INTERRUPT_ACTIVE_SQL, parameters)
        return result.rowcount

    def delete(self, job_id: str, *, expected_revision: int) -> bool:
        with self.connect() as connection:
            result = connection.execute(
                _DELETE_JOB_SQL,
                (job_id, expected_revision),
            )
        return result.rowcount == 1


def _dump_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _dump_nullable_json(value: object | None) -> str | None:
    if value is None:
        return None
    return _dump_json(value)


def _load_json_field(
    row: sqlite3.Row,
    field_name: str,
    *,
    nullable: bool = False,
) -> object | None:
    value = row[field_name]
    if value is None and nullable:
        return None
    if not isinstance(value, str):
        raise ApiJobRecordCorruptError(
            f"API job field {field_name!r} is not JSON text"
        )
    try:
        return json.loads(value)
    except json.JSONDecodeError as exc:
        raise ApiJobRecordCorruptError(
            f"API job field {field_name!r} contains invalid JSON"
        ) from exc


def _require_json_object(value: object | None, field_name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ApiJobRecordCorruptError(
            f"API job field {field_name!r} must contain a JSON object"
        )
    return value


def _nullable_json_object(
    value: object | None,
    field_name: str,
) -> dict[str, Any] | None:
    if value is None:
        return None
    return _require_json_object(value, field_name)


def _json_object_list(value: object | None, field_name: str) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ApiJobRecordCorruptError(
            f"API job field {field_name!r} must contain a list of JSON objects"
        )
    return value


def _record_from_row(row: sqlite3.Row) -> ApiJobRecord:
    try:
        request = _require_json_object(
            _load_json_field(row, "request_json"),
            "request_json",
        )
        error = _nullable_json_object(
            _load_json_field(row, "error_json", nullable=True),
            "error_json",
        )
        summary = _nullable_json_object(
            _load_json_field(row, "summary_json", nullable=True),
            "summary_json",
        )
        artifacts = _json_object_list(
            _load_json_field(row, "artifacts_json"),
            "artifacts_json",
        )
        implementation_status = _nullable_json_object(
            _load_json_field(row, "implementation_status_json", nullable=True),
            "implementation_status_json",
        )
        artifact_integrity = _require_json_object(
            _load_json_field(row, "artifact_integrity_json"),
            "artifact_integrity_json",
        )
        revision = int(row["revision"])
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ApiJobRecordCorruptError("API job row has an invalid shape") from exc

    return ApiJobRecord(
        id=str(row["id"]),
        state=str(row["state"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        request=request,
        error=error,
        summary=summary,
        artifacts=artifacts,
        implementation_status=implementation_status,
        artifact_integrity=artifact_integrity,
        revision=revision,
    )


def _next_cursor(records: list[ApiJobRecord], *, has_more: bool) -> str | None:
    if not has_more or not records:
        return None
    last_record = records[-1]
    return _encode_cursor(last_record.created_at, last_record.id)


def _encode_cursor(created_at: str, job_id: str) -> str:
    payload = _dump_json([created_at, job_id]).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str) -> tuple[str, str]:
    try:
        padding = "=" * (-len(cursor) % 4)
        payload = base64.b64decode(
            cursor + padding,
            altchars=b"-_",
            validate=True,
        )
        value = json.loads(payload)
    except (
        binascii.Error,
        UnicodeDecodeError,
        json.JSONDecodeError,
        ValueError,
    ) as exc:
        raise InvalidApiJobCursorError("invalid history cursor") from exc

    valid = (
        isinstance(value, list)
        and len(value) == 2
        and all(isinstance(item, str) for item in value)
    )
    if not valid:
        raise InvalidApiJobCursorError("invalid history cursor")
    return value[0], value[1]
