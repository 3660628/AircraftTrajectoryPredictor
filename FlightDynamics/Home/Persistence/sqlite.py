"""Standard-library SQLite run repository with WAL and migrations."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from Home.security import ensure_private_file, make_private_file, user_state_directory
from Home.Simulation.models import SimulationRun

DEFAULT_DATABASE_PATH = user_state_directory() / "runs.sqlite"

_MIGRATIONS = (
    (
        1,
        """
CREATE TABLE IF NOT EXISTS runs (
 run_id TEXT PRIMARY KEY, status TEXT NOT NULL, request_json TEXT NOT NULL,
 run_directory TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
 error TEXT, attempt INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS artifacts (
 run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
 exporter TEXT NOT NULL, media_type TEXT NOT NULL, path TEXT NOT NULL,
 size_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL,
 PRIMARY KEY (run_id, exporter)
);
CREATE TABLE IF NOT EXISTS warnings (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 run_id TEXT NOT NULL REFERENCES runs(run_id) ON DELETE CASCADE,
 warning TEXT NOT NULL
);
""",
    ),
)


class SQLiteRunRepository:
    def __init__(self, path: str | Path = DEFAULT_DATABASE_PATH):
        requested = Path(path).expanduser().resolve()
        self.path = ensure_private_file(
            requested, explicit=requested != DEFAULT_DATABASE_PATH.resolve()
        )
        self._migrate()
        make_private_file(self.path)

    def close(self) -> None:
        """Connections are operation-scoped; retained for lifecycle-compatible cleanup."""

    def __enter__(self) -> "SQLiteRunRepository":
        return self

    def __exit__(self, _type, _value, _traceback) -> None:
        self.close()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA busy_timeout=30000")
        make_private_file(self.path)
        make_private_file(Path(f"{self.path}-wal"))
        make_private_file(Path(f"{self.path}-shm"))
        return connection

    def _migrate(self) -> None:
        with self.connect() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY)"
            )
            applied = {
                row[0] for row in connection.execute("SELECT version FROM schema_migrations")
            }
            for version, sql in _MIGRATIONS:
                if version not in applied:
                    connection.executescript(sql)
                    connection.execute(
                        "INSERT INTO schema_migrations(version) VALUES (?)", (version,)
                    )

    def start(self, run: SimulationRun, attempt: int = 1) -> None:
        request = run.request
        request_json = json.dumps(
            {
                "route": request.route,
                "aircraft": request.aircraft,
                "flight_level": request.flight_level,
                "cruise_mach": request.cruise_mach,
                "mass_kg": request.mass_kg,
                "time_step_seconds": request.time_step_seconds,
                "exporters": list(request.exporters),
                "metadata": dict(request.metadata),
            },
            sort_keys=True,
        )
        with self.connect() as connection:
            connection.execute(
                """INSERT INTO runs(run_id,status,request_json,run_directory,started_at,attempt)
                VALUES(?,?,?,?,?,?) ON CONFLICT(run_id) DO UPDATE SET status=excluded.status,
                request_json=excluded.request_json, run_directory=excluded.run_directory,
                started_at=excluded.started_at, finished_at=NULL, error=NULL, attempt=excluded.attempt""",
                (
                    run.run_id,
                    "running",
                    request_json,
                    str(run.directory),
                    run.started_at.isoformat(),
                    attempt,
                ),
            )
            connection.execute("DELETE FROM artifacts WHERE run_id=?", (run.run_id,))
            connection.execute("DELETE FROM warnings WHERE run_id=?", (run.run_id,))

    def finish(self, run: SimulationRun) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE runs SET status=?, finished_at=?, error=? WHERE run_id=?",
                (run.status, run.finished_at.isoformat(), run.error, run.run_id),
            )
            connection.executemany(
                """INSERT INTO artifacts
                (run_id,exporter,media_type,path,size_bytes,sha256) VALUES(?,?,?,?,?,?)""",
                [
                    (
                        run.run_id,
                        item.exporter,
                        item.media_type,
                        str(item.path),
                        item.size_bytes,
                        item.sha256,
                    )
                    for item in run.artifacts
                ],
            )
            connection.executemany(
                "INSERT INTO warnings(run_id,warning) VALUES(?,?)",
                [(run.run_id, item) for item in run.warnings],
            )

    def status(self, run_id: str) -> str | None:
        with self.connect() as connection:
            row = connection.execute("SELECT status FROM runs WHERE run_id=?", (run_id,)).fetchone()
        return None if row is None else str(row["status"])
