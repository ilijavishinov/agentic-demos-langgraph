"""Keeps finished runs with all their events, so that the page can show them again."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any


class Traces:
    def __init__(self, path: Path) -> None:
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY, thread TEXT, lab TEXT, created REAL,
                request TEXT, status TEXT, answer TEXT, events TEXT)"""
        )
        self.db.execute("CREATE INDEX IF NOT EXISTS by_thread ON runs (thread)")

    def save(self, thread: str, lab: str, request: dict[str, Any], events: list[dict]) -> None:
        last = events[-1] if events else {}
        self.db.execute(
            "INSERT INTO runs (thread, lab, created, request, status, answer, events)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                thread,
                lab,
                time.time(),
                json.dumps(request),
                last.get("status", "stopped"),
                last.get("answer", ""),
                json.dumps(events),
            ),
        )

    def threads(self, lab: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            """SELECT thread, MIN(created), COUNT(*),
                 (SELECT request FROM runs AS r WHERE r.thread = runs.thread ORDER BY id LIMIT 1)
               FROM runs WHERE lab = ? GROUP BY thread ORDER BY MAX(id) DESC LIMIT 30""",
            (lab,),
        )
        return [
            {"id": thread, "created": created, "runs": count, "text": json.loads(request)["text"]}
            for thread, created, count, request in rows
        ]

    def runs(self, thread: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT lab, request, status, events FROM runs WHERE thread = ? ORDER BY id", (thread,)
        )
        return [
            {
                "lab": lab,
                "request": json.loads(request),
                "status": status,
                "events": json.loads(events),
            }
            for lab, request, status, events in rows
        ]

    def last_request(self, thread: str) -> tuple[str, dict[str, Any]] | None:
        row = self.db.execute(
            "SELECT lab, request FROM runs WHERE thread = ? ORDER BY id DESC LIMIT 1", (thread,)
        ).fetchone()
        return (row[0], json.loads(row[1])) if row else None

    def delete(self, thread: str) -> None:
        self.db.execute("DELETE FROM runs WHERE thread = ?", (thread,))

    def close(self) -> None:
        self.db.close()
