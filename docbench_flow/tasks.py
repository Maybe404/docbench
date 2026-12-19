"""Persistent task state for the local DocBench Flow service.

The parser itself writes immutable run artifacts.  This module only stores the
small state needed to resume queued work after a process restart.  It never
stores provider credentials or raw provider responses.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any


STATUSES = {"queued", "running", "completed", "failed", "cancelled"}


class TaskStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "tasks.sqlite3"
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS tasks (
                    run_id TEXT PRIMARY KEY,
                    task_type TEXT NOT NULL DEFAULT 'parse',
                    status TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    input_path TEXT NOT NULL,
                    engines_json TEXT NOT NULL,
                    idempotency_key TEXT UNIQUE,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    started_at REAL,
                    finished_at REAL,
                    result_path TEXT,
                    error TEXT,
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS tasks_status_idx ON tasks(status, updated_at);
                """
            )
            self._conn.commit()

    @staticmethod
    def _decode(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        item = dict(row)
        item["engines"] = json.loads(item.pop("engines_json"))
        item["metadata"] = json.loads(item.pop("metadata_json"))
        return item

    def create(
        self,
        run_id: str,
        *,
        filename: str,
        input_path: Path,
        engines: tuple[str, ...],
        task_type: str = "parse",
        idempotency_key: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            try:
                self._conn.execute(
                    """
                    INSERT INTO tasks
                    (run_id, task_type, status, filename, input_path, engines_json,
                     idempotency_key, created_at, updated_at, metadata_json)
                    VALUES (?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        task_type,
                        filename,
                        str(input_path),
                        json.dumps(list(engines), ensure_ascii=False),
                        idempotency_key,
                        now,
                        now,
                        json.dumps(metadata or {}, ensure_ascii=False),
                    ),
                )
                self._conn.commit()
            except sqlite3.IntegrityError:
                if idempotency_key:
                    existing = self.by_idempotency(idempotency_key)
                    if existing:
                        return existing
                raise
            return self.get(run_id)  # type: ignore[return-value]

    def get(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._decode(self._conn.execute("SELECT * FROM tasks WHERE run_id = ?", (run_id,)).fetchone())

    def by_idempotency(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            return self._decode(
                self._conn.execute("SELECT * FROM tasks WHERE idempotency_key = ?", (key,)).fetchone()
            )

    def by_metadata(
        self, key: str, value: Any, *, task_type: str | None = None
    ) -> dict[str, Any] | None:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tasks WHERE (? IS NULL OR task_type = ?) ORDER BY created_at DESC",
                (task_type, task_type),
            ).fetchall()
            for row in rows:
                item = self._decode(row)
                if item and item.get("metadata", {}).get(key) == value:
                    return item
            return None

    def update(self, run_id: str, *, status: str | None = None, **fields: Any) -> dict[str, Any] | None:
        if status is not None and status not in STATUSES:
            raise ValueError(f"unknown task status {status}")
        allowed = {
            "attempts",
            "started_at",
            "finished_at",
            "result_path",
            "error",
            "metadata",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"unknown task fields {sorted(unknown)}")
        assignments: list[str] = ["updated_at = ?"]
        values: list[Any] = [time.time()]
        if status is not None:
            assignments.append("status = ?")
            values.append(status)
        for key, value in fields.items():
            column = "metadata_json" if key == "metadata" else key
            assignments.append(f"{column} = ?")
            values.append(json.dumps(value, ensure_ascii=False) if key == "metadata" else value)
        values.append(run_id)
        with self._lock:
            self._conn.execute(f"UPDATE tasks SET {', '.join(assignments)} WHERE run_id = ?", values)
            self._conn.commit()
            return self.get(run_id)

    def claim(self, run_id: str) -> bool:
        """Atomically claim one queued task for a worker in this process."""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE tasks SET status = 'running', attempts = attempts + 1, started_at = ?, updated_at = ? "
                "WHERE run_id = ? AND status = 'queued'",
                (time.time(), time.time(), run_id),
            )
            self._conn.commit()
            return cur.rowcount == 1

    def active(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tasks WHERE status IN ('queued', 'running') ORDER BY created_at"
            ).fetchall()
            return [self._decode(row) for row in rows]  # type: ignore[list-item]

    def count_active(self) -> int:
        with self._lock:
            return int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM tasks WHERE status IN ('queued', 'running')"
                ).fetchone()[0]
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()
