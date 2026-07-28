from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest
from Home.Persistence.api_jobs import (
    ApiJobRecord,
    ApiJobRecordCorruptError,
    ApiJobRepository,
    InvalidApiJobCursorError,
)

_CREATED_AT = "2026-01-01T00:00:00+00:00"
_UPDATED_AT = "2026-01-02T00:00:00+00:00"


def _create_finished_job(
    repository: ApiJobRepository,
    job_id: str,
    created_at: str,
    *,
    state: str = "succeeded",
) -> ApiJobRecord:
    created = repository.create(
        job_id=job_id,
        state="queued",
        created_at=created_at,
        updated_at=created_at,
        request={"route": "ABC"},
    )
    updated = repository.update(
        job_id,
        expected_revision=created.revision,
        state=state,
        updated_at=created_at,
        summary={"sample_count": 100_000},
        artifacts=[],
    )
    assert updated is not None
    return updated


def test_cursor_pagination_is_stable_without_duplicates(tmp_path: Path) -> None:
    repository = ApiJobRepository(tmp_path / "jobs.sqlite")
    created_at = datetime.now(UTC).isoformat()
    for index in range(125):
        _create_finished_job(repository, f"job{index:03d}", created_at)

    job_ids: list[str] = []
    cursor: str | None = None
    while True:
        page = repository.list_page(limit=17, cursor=cursor)
        job_ids.extend(record.id for record in page.records)
        cursor = page.next_cursor
        if cursor is None:
            break

    assert len(job_ids) == 125
    assert len(set(job_ids)) == 125
    assert job_ids == sorted(job_ids, reverse=True)


def test_revision_cas_allows_only_one_manager_claim(tmp_path: Path) -> None:
    database_path = tmp_path / "jobs.sqlite"
    first_manager = ApiJobRepository(database_path)
    second_manager = ApiJobRepository(database_path)
    queued = first_manager.create(
        job_id="claim",
        state="queued",
        created_at=_CREATED_AT,
        updated_at=_CREATED_AT,
        request={"route": "ABC"},
    )

    claimed = first_manager.update(
        "claim",
        expected_revision=queued.revision,
        state="running",
        updated_at=queued.updated_at,
        expected_states=("queued",),
    )
    competing_claim = second_manager.update(
        "claim",
        expected_revision=queued.revision,
        state="running",
        updated_at=queued.updated_at,
        expected_states=("queued",),
    )

    assert claimed is not None
    assert competing_claim is None


def test_restart_interrupts_active_with_typed_reason(tmp_path: Path) -> None:
    repository = ApiJobRepository(tmp_path / "jobs.sqlite")
    repository.create(
        job_id="active",
        state="running",
        created_at=_CREATED_AT,
        updated_at=_CREATED_AT,
        request={"route": "ABC"},
    )

    assert repository.interrupt_active(updated_at=_UPDATED_AT) == 1
    record = repository.get("active")

    assert record is not None
    assert record.state == "interrupted"
    assert record.error is not None
    assert record.error["code"] == "simulation_interrupted"


def test_large_history_query_is_bounded_and_does_not_store_samples(
    tmp_path: Path,
) -> None:
    repository = ApiJobRepository(tmp_path / "jobs.sqlite")
    insert_sql = """
        INSERT INTO api_jobs(
            id, state, created_at, updated_at, request_json, summary_json
        ) VALUES (?, ?, ?, ?, ?, ?)
    """
    rows = (
        (
            f"job{index:06d}",
            "succeeded",
            f"2026-01-01T00:00:{index % 60:02d}+00:00",
            f"2026-01-01T00:00:{index % 60:02d}+00:00",
            '{"route":"ABC"}',
            '{"sample_count":100000}',
        )
        for index in range(100_000)
    )
    with repository.connect() as connection:
        connection.executemany(insert_sql, rows)

    page = repository.list_page(limit=50)

    assert len(page.records) == 50
    assert page.next_cursor is not None
    with sqlite3.connect(repository.path) as connection:
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(api_jobs)")
        }
    assert "samples_json" not in columns


def test_invalid_cursor_raises_specific_error(tmp_path: Path) -> None:
    repository = ApiJobRepository(tmp_path / "jobs.sqlite")

    with pytest.raises(InvalidApiJobCursorError, match="invalid history cursor"):
        repository.list_page(cursor="not-a-cursor")


def test_corrupt_record_raises_specific_error(tmp_path: Path) -> None:
    repository = ApiJobRepository(tmp_path / "jobs.sqlite")
    insert_sql = """
        INSERT INTO api_jobs(id, state, created_at, updated_at, request_json)
        VALUES (?, ?, ?, ?, ?)
    """
    with repository.connect() as connection:
        connection.execute(
            insert_sql,
            ("bad", "failed", _CREATED_AT, _UPDATED_AT, "{"),
        )

    with pytest.raises(
        ApiJobRecordCorruptError,
        match="request_json.*invalid JSON",
    ):
        repository.get("bad")
