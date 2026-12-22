"""Persistent storage for conversations and messages."""

from __future__ import annotations

import datetime
import logging
import sqlite3
from dataclasses import dataclass

from backend.memory.database import JarvisDatabase

logger = logging.getLogger("jarvis.memory.conversations")


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


@dataclass(frozen=True)
class StoredConversation:
    id: str
    title: str
    created_at: str
    updated_at: str
    summary: str = ""


@dataclass(frozen=True)
class StoredMessage:
    id: int
    conversation_id: str
    role: str
    content: str
    timestamp: str


class ConversationMemoryRepository:
    """Parameterized SQLite repository for conversations and message history."""

    def __init__(self, db: JarvisDatabase) -> None:
        self._db = db

    def create_conversation(self, conversation_id: str, title: str = "New Conversation") -> StoredConversation:
        now = _utc_now_iso()
        clean_title = (title or "New Conversation").strip()[:120]
        with self._db.connection() as conn:
            conn.execute(
                """
                INSERT INTO conversations (id, title, created_at, updated_at, summary)
                VALUES (?, ?, ?, ?, ?)
                """,
                (conversation_id, clean_title, now, now, ""),
            )
        return StoredConversation(
            id=conversation_id,
            title=clean_title,
            created_at=now,
            updated_at=now,
            summary="",
        )

    def get_conversation(self, conversation_id: str) -> StoredConversation | None:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT id, title, created_at, updated_at, summary FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
        if row is None:
            return None
        return StoredConversation(**dict(row))

    def list_conversations(self, limit: int = 20) -> list[StoredConversation]:
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT id, title, created_at, updated_at, summary
                FROM conversations
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (max(1, min(100, limit)),),
            ).fetchall()
        return [StoredConversation(**dict(r)) for r in rows]

    def ensure_conversation(self, conversation_id: str, title: str = "New Conversation") -> StoredConversation:
        existing = self.get_conversation(conversation_id)
        if existing is not None:
            return existing
        return self.create_conversation(conversation_id, title=title)

    def update_summary(self, conversation_id: str, summary: str) -> None:
        now = _utc_now_iso()
        with self._db.connection() as conn:
            conn.execute(
                "UPDATE conversations SET summary = ?, updated_at = ? WHERE id = ?",
                (summary.strip(), now, conversation_id),
            )

    def update_title(self, conversation_id: str, title: str) -> None:
        now = _utc_now_iso()
        with self._db.connection() as conn:
            conn.execute(
                "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
                (title.strip()[:120], now, conversation_id),
            )

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        *,
        timestamp: str | None = None,
    ) -> StoredMessage | None:
        if role not in {"user", "assistant", "system", "tool"}:
            raise ValueError(f"Unsupported message role: {role!r}")
        ts = timestamp or _utc_now_iso()
        try:
            with self._db.connection() as conn:
                exists = conn.execute(
                    "SELECT id FROM conversations WHERE id = ?",
                    (conversation_id,),
                ).fetchone()
                if exists is None:
                    title = content.strip()[:60] if role == "user" else "New Conversation"
                    conn.execute(
                        """
                        INSERT INTO conversations (id, title, created_at, updated_at, summary)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (conversation_id, title or "New Conversation", ts, ts, ""),
                    )
                cursor = conn.execute(
                    """
                    INSERT INTO messages (conversation_id, role, content, timestamp)
                    VALUES (?, ?, ?, ?)
                    """,
                    (conversation_id, role, content, ts),
                )
                conn.execute(
                    "UPDATE conversations SET updated_at = ? WHERE id = ?",
                    (ts, conversation_id),
                )
                msg_id = int(cursor.lastrowid)
            return StoredMessage(
                id=msg_id,
                conversation_id=conversation_id,
                role=role,
                content=content,
                timestamp=ts,
            )
        except sqlite3.Error as exc:
            logger.error("Failed to store conversation message: %s", exc)
            return None

    def get_messages(self, conversation_id: str, limit: int = 100) -> list[StoredMessage]:
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT id, conversation_id, role, content, timestamp
                FROM messages
                WHERE conversation_id = ?
                ORDER BY id ASC
                LIMIT ?
                """,
                (conversation_id, max(1, min(1000, limit))),
            ).fetchall()
        return [StoredMessage(**dict(r)) for r in rows]

    def delete_conversation(self, conversation_id: str) -> bool:
        with self._db.connection() as conn:
            cursor = conn.execute(
                "DELETE FROM conversations WHERE id = ?",
                (conversation_id,),
            )
            return cursor.rowcount > 0

    def clear_all_conversations(self) -> int:
        with self._db.connection() as conn:
            cursor = conn.execute("DELETE FROM conversations")
            return cursor.rowcount
