"""SQLite conversation repository; synchronous methods run on the API event loop."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone

from app.schemas import ChatMessage


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ChatRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def create_conversation(
        self, title: str = "New conversation", document_ids: list[str] | None = None
    ) -> str:
        key = uuid.uuid4().hex
        timestamp = now()
        with self._conn:
            self._conn.execute(
                "INSERT INTO conversations (conversation_id,title,created_at,updated_at,document_ids) "
                "VALUES (?,?,?,?,?)",
                (
                    key,
                    title,
                    timestamp,
                    timestamp,
                    json.dumps(list(dict.fromkeys(document_ids or []))),
                ),
            )
        return key

    def _row(self, row: sqlite3.Row) -> dict:
        data = dict(row)
        try:
            values = json.loads(data.get("document_ids") or "[]")
        except (TypeError, ValueError):
            values = []
        data["document_ids"] = [item for item in values if isinstance(item, str)]
        return data

    def get(self, key: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM conversations WHERE conversation_id = ?", (key,)
        ).fetchone()
        return self._row(row) if row else None

    def list_all(self) -> list[dict]:
        return [
            self._row(row)
            for row in self._conn.execute("SELECT * FROM conversations ORDER BY updated_at DESC")
        ]

    def document_ids(self, key: str) -> list[str]:
        row = self._conn.execute(
            "SELECT document_ids FROM conversations WHERE conversation_id = ?", (key,)
        ).fetchone()
        if not row:
            return []
        try:
            values = json.loads(row[0] or "[]")
        except (TypeError, ValueError):
            return []
        return [item for item in values if isinstance(item, str)]

    def set_documents(self, key: str, document_ids: list[str]) -> list[str]:
        unique = list(dict.fromkeys(document_ids))
        with self._conn:
            self._conn.execute(
                "UPDATE conversations SET document_ids=?, updated_at=? WHERE conversation_id=?",
                (json.dumps(unique), now(), key),
            )
        return unique

    def messages(self, key: str) -> list[dict]:
        result = []
        for row in self._conn.execute(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY id", (key,)
        ):
            data = dict(row)
            try:
                values = json.loads(data.get("image_ids") or "[]")
            except (TypeError, ValueError):
                values = []
            data["image_ids"] = [item for item in values if isinstance(item, str)]
            data["memory_ids"] = json.loads(row["memory_ids"] or "[]")
            data["citations"] = json.loads(row["citations"] or "[]")
            result.append(data)
        return result

    def delete(self, key: str) -> None:
        with self._conn:
            for row in self._conn.execute(
                "SELECT run_id FROM runs WHERE conversation_id=?", (key,)
            ):
                self._conn.execute("DELETE FROM run_events WHERE run_id=?", (row[0],))
            self._conn.execute("DELETE FROM runs WHERE conversation_id=?", (key,))
            self._conn.execute("DELETE FROM conversations WHERE conversation_id = ?", (key,))

    def start_turn(
        self, key: str, text: str, model: str, image_ids: list[str] | None = None
    ) -> int:
        timestamp = now()
        stored_images = json.dumps(list(dict.fromkeys(image_ids or [])))
        with self._conn:
            self._conn.execute(
                "INSERT INTO messages (conversation_id, role, content, created_at, status, model, image_ids) "
                "VALUES (?, 'user', ?, ?, 'complete', ?, ?)",
                (key, text, timestamp, model, stored_images),
            )
            cursor = self._conn.execute(
                "INSERT INTO messages (conversation_id, role, content, created_at, status, model) "
                "VALUES (?, 'assistant', '', ?, 'generating', ?)",
                (key, timestamp, model),
            )
            self._conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE conversation_id = ?",
                (timestamp, key),
            )
        return int(cursor.lastrowid)

    def finish(
        self,
        message_id: int,
        text: str,
        status: str,
        error: str | None = None,
        thinking: str | None = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
    ) -> None:
        with self._conn:
            if thinking is None and prompt_tokens is None and completion_tokens is None:
                self._conn.execute(
                    "UPDATE messages SET content = ?, status = ?, error = ? WHERE id = ?",
                    (text, status, error, message_id),
                )
            else:
                self._conn.execute(
                    "UPDATE messages SET content = ?, status = ?, error = ?, thinking = COALESCE(?, thinking), "
                    "prompt_tokens = COALESCE(?, prompt_tokens), completion_tokens = COALESCE(?, completion_tokens) "
                    "WHERE id = ?",
                    (text, status, error, thinking, prompt_tokens, completion_tokens, message_id),
                )

    def history(self, key: str) -> list[ChatMessage]:
        # Only completed user/assistant pairs enter future prompts. A failed or
        # cancelled assistant reply remains visible, but is not model context.
        rows = self.messages(key)
        result: list[ChatMessage] = []
        for i in range(0, len(rows) - 1, 2):
            user, assistant = rows[i : i + 2]
            if (
                user["role"] == "user"
                and assistant["role"] == "assistant"
                and assistant["status"] == "complete"
            ):
                result.extend(
                    [
                        ChatMessage(
                            role="user",
                            content=user["content"],
                            image_ids=user.get("image_ids") or None,
                        ),
                        ChatMessage(role="assistant", content=assistant["content"]),
                    ]
                )
        return result
