from __future__ import annotations

import sqlite3
from pathlib import Path

from codex_telegram_bridge.models import ThreadRecord


class CodexStateStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def list_threads(self, limit: int = 20, archived: bool = False) -> list[ThreadRecord]:
        query = """
            SELECT
                id,
                rollout_path,
                created_at,
                updated_at,
                source,
                model_provider,
                cwd,
                title,
                sandbox_policy,
                approval_mode,
                archived,
                cli_version
            FROM threads
            WHERE archived = ?
            ORDER BY updated_at DESC
            LIMIT ?
        """
        with self._connect() as connection:
            rows = connection.execute(query, (1 if archived else 0, limit)).fetchall()
        return [ThreadRecord.from_row(dict(row)) for row in rows]

    def get_thread(self, thread_id: str) -> ThreadRecord | None:
        query = """
            SELECT
                id,
                rollout_path,
                created_at,
                updated_at,
                source,
                model_provider,
                cwd,
                title,
                sandbox_policy,
                approval_mode,
                archived,
                cli_version
            FROM threads
            WHERE id = ?
        """
        with self._connect() as connection:
            row = connection.execute(query, (thread_id,)).fetchone()
        return ThreadRecord.from_row(dict(row)) if row else None
