from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

from app.chat_context import MAX_CHAT_TEXT_CHARS
from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread
from app.sql_join_guard import build_safe_numeric_in_clause, execute_guarded_join_query
from app.tenant_context import current_tenant_user_id

logger = logging.getLogger(__name__)


class SessionDeleteApprovalRequired(Exception):
    pass


class SessionsPlugin:
    manifest = PluginManifest(
        plugin_id="sessions",
        display_name="Chat Sessions",
        description="Sohbetleri oturum kimliğiyle yerel SQLite'ta saklar.",
        actions=("list", "create", "append_turn", "messages", "context", "delete", "judge_report"),
    )

    default_context_messages: ClassVar[int] = 20
    max_context_messages: ClassVar[int] = 40

    def __init__(self, database_path: str | Path | None = None) -> None:
        if database_path is None:
            data_root = resolve_ai_data_dir()
            database_path = data_root / "memory.db"
        self.database_path = Path(database_path).expanduser().resolve()

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        handlers = {
            "list": self._list,
            "create": self._create,
            "append_turn": self._append_turn,
            "messages": self._messages,
            "context": self._context,
            "delete": self._delete,
            "judge_report": self._judge_report,
        }
        handler = handlers.get(action)
        if handler is None:
            raise ValueError(f"Unsupported session action: {action}")
        return await run_thread(partial(handler, payload), logger)

    def _connect(self) -> sqlite3.Connection:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_sessions (
                session_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                owner_user_id TEXT NOT NULL DEFAULT ''
            )
            """
        )
        session_cols = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(chat_sessions)").fetchall()
        }
        if "owner_user_id" not in session_cols:
            connection.execute(
                "ALTER TABLE chat_sessions ADD COLUMN owner_user_id TEXT NOT NULL DEFAULT ''"
            )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_chat_sessions_owner ON chat_sessions(owner_user_id, updated_at DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_messages (
                message_id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                created_at TEXT NOT NULL,
                metadata_json TEXT NOT NULL DEFAULT '{}'
            )
            """
        )
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(chat_messages)").fetchall()
        }
        if "metadata_json" not in columns:
            connection.execute(
                "ALTER TABLE chat_messages ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{}'"
            )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON chat_messages(session_id, message_id)"
        )
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _create(self, payload: dict[str, Any]) -> dict[str, Any]:
        session_id = str(uuid.uuid4())
        title = self._text(payload.get("title", "Yeni sohbet"), "title", 200)
        now = self._now()
        owner = current_tenant_user_id()
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO chat_sessions(session_id, title, created_at, updated_at, owner_user_id) VALUES (?, ?, ?, ?, ?)",
                (session_id, title, now, now, owner),
            )
        return {"session_id": session_id, "title": title, "created_at": now}

    def _append_turn(self, payload: dict[str, Any]) -> dict[str, Any]:
        session_id = self._text(payload.get("session_id", ""), "session_id", 80)
        user_message = self._text(payload.get("user_message", ""), "user_message", 20_000)
        assistant_message = self._text(
            payload.get("assistant_message", ""), "assistant_message", MAX_CHAT_TEXT_CHARS,
        )
        title = self._text(payload.get("title", user_message[:80]), "title", 200)
        metadata = payload.get("assistant_metadata")
        if metadata is not None and not isinstance(metadata, dict):
            raise ValueError("assistant_metadata must be an object when supplied.")
        metadata_json = json.dumps(metadata or {}, ensure_ascii=False, separators=(",", ":"))
        if len(metadata_json.encode("utf-8")) > 16_384:
            raise ValueError("assistant_metadata must be at most 16384 bytes.")
        now = self._now()
        owner = current_tenant_user_id()
        with self._connection() as connection:
            if owner:
                existing = connection.execute(
                    "SELECT owner_user_id FROM chat_sessions WHERE session_id = ?", (session_id,)
                ).fetchone()
                if existing is not None and existing["owner_user_id"] != owner:
                    raise ValueError("Session belongs to another tenant user.")
            connection.execute(
                """
                INSERT INTO chat_sessions(session_id, title, created_at, updated_at, owner_user_id)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET updated_at = excluded.updated_at
                """,
                (session_id, title, now, now, owner),
            )
            connection.executemany(
                "INSERT INTO chat_messages(session_id, role, content, created_at, metadata_json) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    (session_id, "user", user_message, now, "{}"),
                    (session_id, "assistant", assistant_message, now, metadata_json),
                ),
            )
        return {"session_id": session_id, "saved_messages": 2, "updated_at": now}

    def _list(self, payload: dict[str, Any]) -> dict[str, Any]:
        limit = self._limit(payload.get("limit"), default=20, maximum=100)
        owner = current_tenant_user_id()
        with self._connection() as connection:
            if owner:
                rows = connection.execute(
                    """
                    SELECT s.session_id, s.title, s.created_at, s.updated_at,
                        (SELECT COUNT(*) FROM chat_messages m WHERE m.session_id = s.session_id) AS message_count
                    FROM chat_sessions s WHERE s.owner_user_id = ? ORDER BY s.updated_at DESC LIMIT ?
                    """,
                    (owner, limit),
                ).fetchall()
            else:
                rows = connection.execute(
                    """
                    SELECT s.session_id, s.title, s.created_at, s.updated_at,
                        (SELECT COUNT(*) FROM chat_messages m WHERE m.session_id = s.session_id) AS message_count
                    FROM chat_sessions s ORDER BY s.updated_at DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return {"sessions": [dict(row) for row in rows]}

    def _messages(self, payload: dict[str, Any]) -> dict[str, Any]:
        session_id = self._text(payload.get("session_id", ""), "session_id", 80)
        limit = self._limit(payload.get("limit"), default=100, maximum=200)
        owner = current_tenant_user_id()
        with self._connection() as connection:
            if owner:
                owned = connection.execute(
                    "SELECT 1 FROM chat_sessions WHERE session_id = ? AND owner_user_id = ?",
                    (session_id, owner),
                ).fetchone()
                if owned is None:
                    return {"session_id": session_id, "messages": []}
            rows = connection.execute(
                """
                SELECT message_id, session_id, role, content, created_at, metadata_json
                FROM chat_messages WHERE session_id = ? ORDER BY message_id DESC LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        messages = []
        for row in reversed(rows):
            message = dict(row)
            raw_metadata = message.pop("metadata_json", "{}")
            try:
                metadata = json.loads(raw_metadata)
            except (TypeError, ValueError):
                logger.warning("Corrupt chat message metadata ignored for message %s", message["message_id"])
                metadata = {}
            message["metadata"] = metadata if isinstance(metadata, dict) else {}
            messages.append(message)
        return {"session_id": session_id, "messages": messages}

    def _context(self, payload: dict[str, Any]) -> dict[str, Any]:
        session_id = self._text(payload.get("session_id", ""), "session_id", 80)
        limit = self._limit(payload.get("limit"), default=self.default_context_messages, maximum=self.max_context_messages)
        owner = current_tenant_user_id()
        with self._connection() as connection:
            if owner:
                owned = connection.execute(
                    "SELECT 1 FROM chat_sessions WHERE session_id = ? AND owner_user_id = ?",
                    (session_id, owner),
                ).fetchone()
                if owned is None:
                    return {"session_id": session_id, "messages": []}
            rows = connection.execute(
                """
                SELECT role, content FROM chat_messages
                WHERE session_id = ? ORDER BY message_id DESC LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        messages = [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]
        return {"session_id": session_id, "messages": messages}

    def _delete(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise SessionDeleteApprovalRequired("Deleting a session requires approved=true.")
        session_id = self._text(payload.get("session_id", ""), "session_id", 80)
        owner = current_tenant_user_id()
        with self._connection() as connection:
            if owner:
                cursor = connection.execute(
                    "DELETE FROM chat_sessions WHERE session_id = ? AND owner_user_id = ?",
                    (session_id, owner),
                )
            else:
                cursor = connection.execute("DELETE FROM chat_sessions WHERE session_id = ?", (session_id,))
        return {"session_id": session_id, "deleted": cursor.rowcount > 0}

    def _judge_report(self, payload: dict[str, Any]) -> dict[str, Any]:
        limit = self._limit(payload.get("limit"), default=100, maximum=1000)
        since_hours = payload.get("since_hours")
        if since_hours is not None and (
            isinstance(since_hours, bool)
            or not isinstance(since_hours, int)
            or not 1 <= since_hours <= 8_760
        ):
            raise ValueError("since_hours must be an integer from 1 to 8760.")
        provider = payload.get("provider")
        if provider is not None and (
            not isinstance(provider, str) or not 1 <= len(provider.strip()) <= 80
        ):
            raise ValueError("provider must be a non-empty string up to 80 characters.")
        provider_filter = provider.strip().casefold() if isinstance(provider, str) else None
        since = (
            datetime.now(UTC) - timedelta(hours=since_hours)
            if isinstance(since_hours, int)
            else None
        )
        owner = current_tenant_user_id()
        msg_id_sql = ""
        msg_id_params: tuple[int | float, ...] = ()
        if payload.get("message_ids") is not None:
            in_frag, msg_id_params, _ = build_safe_numeric_in_clause(
                "m.message_id" if owner else "message_id",
                payload["message_ids"],
                strict_integer=True,
            )
            msg_id_sql = f" AND {in_frag}"
        with self._connection() as connection:
            if owner:
                rows, _diag = execute_guarded_join_query(
                    connection,
                    f"""
                    SELECT m.metadata_json, m.created_at
                    FROM chat_messages m
                    JOIN chat_sessions s ON s.session_id = m.session_id
                    WHERE m.role = 'assistant' AND m.metadata_json <> '{{}}'
                      AND s.owner_user_id = ?{msg_id_sql}
                      AND (? IS NULL OR m.created_at >= ?)
                    ORDER BY m.message_id DESC LIMIT ?
                    """,
                    (
                        owner,
                        *msg_id_params,
                        since.isoformat(timespec="seconds") if since else None,
                        since.isoformat(timespec="seconds") if since else None,
                        limit,
                    ),
                    context_label="sessions.judge_report",
                    strict=True,
                )
            else:
                rows = connection.execute(
                    f"""
                    SELECT metadata_json, created_at
                    FROM chat_messages
                    WHERE role = 'assistant' AND metadata_json <> '{{}}'{msg_id_sql}
                      AND (? IS NULL OR created_at >= ?)
                    ORDER BY message_id DESC LIMIT ?
                    """,
                    (
                        *msg_id_params,
                        since.isoformat(timespec="seconds") if since else None,
                        since.isoformat(timespec="seconds") if since else None,
                        limit,
                    ),
                ).fetchall()

        audits: list[dict[str, Any]] = []
        for row in rows:
            try:
                metadata = json.loads(row["metadata_json"])
            except (TypeError, ValueError):
                continue
            audit = metadata.get("judge_audit") if isinstance(metadata, dict) else None
            if isinstance(audit, dict) and (
                provider_filter is None
                or str(audit.get("provider", "")).casefold() == provider_filter
            ):
                audits.append(audit)
        completed = [audit for audit in audits if audit.get("status") == "ok"]
        confidence = [
            audit["confidence"]
            for audit in completed
            if isinstance(audit.get("confidence"), int)
        ]
        return {
            "sample_size": len(audits),
            "completed": len(completed),
            "approved": sum(audit.get("accepted") is True for audit in completed),
            "rejected": sum(audit.get("accepted") is False for audit in completed),
            "repair_suggestions": sum(audit.get("repair_suggested") is True for audit in completed),
            "unavailable": sum(audit.get("status") == "unavailable" for audit in audits),
            "average_confidence": round(sum(confidence) / len(confidence), 1) if confidence else None,
            "approval_rate": (
                round(sum(audit.get("accepted") is True for audit in completed) / len(completed), 3)
                if completed
                else None
            ),
            "filters": {
                "since_hours": since_hours,
                "provider": provider_filter,
            },
        }

    @staticmethod
    def _text(value: Any, key: str, max_length: int) -> str:
        if not isinstance(value, str) or not value.strip() or len(value) > max_length:
            raise ValueError(f"{key} must be a non-empty string up to {max_length} characters.")
        return value.strip()

    @staticmethod
    def _limit(value: Any, default: int, maximum: int) -> int:
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError("limit must be an integer.")
        return max(1, min(value, maximum))

    @staticmethod
    def _now() -> str:
        return datetime.now(UTC).isoformat(timespec="seconds")