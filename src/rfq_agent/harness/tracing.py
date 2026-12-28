"""JSONL traces. Event vocabulary: task_*, node_*, transition, tool, skill, provider, usage, error."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

SENSITIVE_KEYS = {"buyer_id", "api_key", "token"}


def _scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: "[redacted]" if key in SENSITIVE_KEYS else _scrub(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    return value


class Tracer:
    def __init__(self, path: Path, task_id: str, listener: Callable[[dict], None] | None = None):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.task_id = task_id
        self.listener = listener
        self.events: list[dict] = []

    def record(self, event: str, **details: Any) -> None:
        row = {"time": datetime.now(timezone.utc).isoformat(), "task_id": self.task_id, "event": event, **_scrub(details)}
        self.events.append(row)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        if self.listener is not None:
            self.listener(row)
