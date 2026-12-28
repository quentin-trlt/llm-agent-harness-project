"""SQLite persistence of task states and proposals, so a paused task can resume later."""

import json
import sqlite3
from pathlib import Path

from .state import TaskState


class StateStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self._connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS tasks (task_id TEXT PRIMARY KEY, status TEXT, state TEXT)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS proposals (proposal_id TEXT PRIMARY KEY, task_id TEXT, payload TEXT, sent INTEGER DEFAULT 0)"
            )

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def save(self, state: TaskState) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO tasks (task_id, status, state) VALUES (?, ?, ?)",
                (state.task_id, state.status, state.model_dump_json()),
            )

    def load(self, task_id: str) -> TaskState:
        with self._connect() as db:
            row = db.execute("SELECT state FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        if row is None:
            raise KeyError(f"unknown task: {task_id}")
        return TaskState.model_validate_json(row[0])

    def save_proposal(self, proposal_id: str, task_id: str, payload: dict) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO proposals (proposal_id, task_id, payload) VALUES (?, ?, ?)",
                (proposal_id, task_id, json.dumps(payload, default=str)),
            )

    def mark_sent(self, proposal_id: str) -> bool:
        with self._connect() as db:
            cursor = db.execute("UPDATE proposals SET sent = 1 WHERE proposal_id = ? AND sent = 0", (proposal_id,))
        return cursor.rowcount == 1
