from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from codex_telegram_bridge.models import ChatBinding


SCHEMA = """
CREATE TABLE IF NOT EXISTS telegram_chats (
    chat_id TEXT PRIMARY KEY,
    chat_type TEXT,
    username TEXT,
    first_seen_at TEXT,
    last_seen_at TEXT,
    authorized INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS chat_bindings (
    chat_id TEXT PRIMARY KEY,
    codex_session_id TEXT NOT NULL,
    workspace_path TEXT NOT NULL,
    binding_state TEXT NOT NULL,
    last_bound_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id TEXT,
    codex_session_id TEXT,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    last_error TEXT,
    command_json TEXT
);

CREATE TABLE IF NOT EXISTS messages (
    telegram_update_id TEXT,
    chat_id TEXT NOT NULL,
    telegram_message_id TEXT,
    direction TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


class BridgeStateStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def initialize(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(SCHEMA)
            connection.commit()

    def upsert_chat(
        self,
        *,
        chat_id: str,
        chat_type: str,
        username: str | None,
        authorized: bool,
        seen_at: str,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO telegram_chats (
                    chat_id,
                    chat_type,
                    username,
                    first_seen_at,
                    last_seen_at,
                    authorized
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    chat_type = excluded.chat_type,
                    username = excluded.username,
                    last_seen_at = excluded.last_seen_at,
                    authorized = excluded.authorized
                """,
                (
                    chat_id,
                    chat_type,
                    username,
                    seen_at,
                    seen_at,
                    1 if authorized else 0,
                ),
            )
            connection.commit()

    def get_binding(self, chat_id: str) -> ChatBinding | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT
                    chat_id,
                    codex_session_id,
                    workspace_path,
                    binding_state,
                    last_bound_at
                FROM chat_bindings
                WHERE chat_id = ?
                """,
                (chat_id,),
            ).fetchone()
        return ChatBinding.from_row(dict(row)) if row else None

    def set_binding(
        self,
        *,
        chat_id: str,
        codex_session_id: str,
        workspace_path: str,
        binding_state: str,
        bound_at: str,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO chat_bindings (
                    chat_id,
                    codex_session_id,
                    workspace_path,
                    binding_state,
                    last_bound_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    codex_session_id = excluded.codex_session_id,
                    workspace_path = excluded.workspace_path,
                    binding_state = excluded.binding_state,
                    last_bound_at = excluded.last_bound_at
                """,
                (
                    chat_id,
                    codex_session_id,
                    workspace_path,
                    binding_state,
                    bound_at,
                ),
            )
            connection.commit()

    def clear_binding(self, chat_id: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM chat_bindings WHERE chat_id = ?", (chat_id,))
            connection.commit()

    def record_message(
        self,
        *,
        chat_id: str,
        direction: str,
        text: str,
        created_at: str,
        telegram_update_id: str | None = None,
        telegram_message_id: str | None = None,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO messages (
                    telegram_update_id,
                    chat_id,
                    telegram_message_id,
                    direction,
                    text,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    telegram_update_id,
                    chat_id,
                    telegram_message_id,
                    direction,
                    text,
                    created_at,
                ),
            )
            connection.commit()

    def latest_run_status(self, chat_id: str) -> str | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT status
                FROM runs
                WHERE chat_id = ?
                ORDER BY run_id DESC
                LIMIT 1
                """,
                (chat_id,),
            ).fetchone()
        return str(row["status"]) if row else None

    def list_authorized_private_chat_ids(self) -> list[str]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT chat_id
                FROM telegram_chats
                WHERE authorized = 1 AND chat_type = 'private'
                ORDER BY last_seen_at DESC
                """
            ).fetchall()
        return [str(row["chat_id"]) for row in rows]

    def get_recent_messages(self, chat_id: str, *, limit: int = 6) -> list[dict[str, str]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT direction, text, created_at
                FROM messages
                WHERE chat_id = ?
                ORDER BY rowid DESC
                LIMIT ?
                """,
                (chat_id, limit),
            ).fetchall()
        return [
            {
                "direction": str(row["direction"]),
                "text": str(row["text"]),
                "created_at": str(row["created_at"]),
            }
            for row in rows
        ]

    def create_run(
        self,
        *,
        status: str,
        started_at: str,
        codex_session_id: str | None = None,
        chat_id: str | None = None,
        command: list[str] | None = None,
    ) -> int:
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO runs (
                    chat_id,
                    codex_session_id,
                    status,
                    started_at,
                    command_json
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    chat_id,
                    codex_session_id,
                    status,
                    started_at,
                    json.dumps(command) if command else None,
                ),
            )
            connection.commit()
            return int(cursor.lastrowid)

    def finish_run(
        self,
        run_id: int,
        *,
        status: str,
        finished_at: str,
        codex_session_id: str | None = None,
        last_error: str | None = None,
        command: list[str] | None = None,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE runs
                SET
                    codex_session_id = COALESCE(?, codex_session_id),
                    status = ?,
                    finished_at = ?,
                    last_error = ?,
                    command_json = COALESCE(?, command_json)
                WHERE run_id = ?
                """,
                (
                    codex_session_id,
                    status,
                    finished_at,
                    last_error,
                    json.dumps(command) if command else None,
                    run_id,
                ),
            )
            connection.commit()
