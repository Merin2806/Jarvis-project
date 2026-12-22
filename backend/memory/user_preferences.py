"""Persistent user preferences and curated long-term memories with secret filtering."""

from __future__ import annotations

import datetime
import logging
import re
import sqlite3
from dataclasses import dataclass

from backend.core.exceptions import JarvisError
from backend.memory.database import JarvisDatabase

logger = logging.getLogger("jarvis.memory.preferences")

_SECRET_RE = re.compile(
    r"(password|passwd|api[\s_-]?key|secret[\s_-]?key|access[\s_-]?token|"
    r"auth[\s_-]?token|private[\s_-]?key|credit[\s_-]?card|cvv|ssn|"
    r"AIza[0-9A-Za-z\-_]{16,}|sk-[0-9A-Za-z\-_]{16,})",
    re.IGNORECASE,
)


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def contains_secret(text: str) -> bool:
    """Return True if ``text`` appears to contain credentials or sensitive secrets."""
    return bool(_SECRET_RE.search(text or ""))


@dataclass(frozen=True)
class MemoryRecord:
    id: int
    memory_type: str
    memory_content: str
    created_at: str
    updated_at: str
    source: str
    importance: int


class UserMemoryRepository:
    """Manages ``user_preferences`` and ``memories`` tables separately from chat history."""

    def __init__(self, db: JarvisDatabase) -> None:
        self._db = db

    # --- User preferences ---

    def set_preference(self, key: str, value: str) -> None:
        clean_key = (key or "").strip().lower()
        clean_value = str(value).strip()
        if not clean_key:
            raise JarvisError("Preference key cannot be empty.")
        if contains_secret(clean_key) or contains_secret(clean_value):
            raise JarvisError("Refusing to store sensitive credentials or secrets in preferences.")
        now = _utc_now_iso()
        try:
            with self._db.connection() as conn:
                conn.execute(
                    """
                    INSERT INTO user_preferences (preference_key, preference_value, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(preference_key) DO UPDATE SET
                        preference_value = excluded.preference_value,
                        updated_at = excluded.updated_at
                    """,
                    (clean_key, clean_value, now),
                )
        except sqlite3.Error as exc:
            logger.error("Failed to save preference %r: %s", clean_key, exc)
            raise JarvisError(f"Could not save preference '{clean_key}'.", cause=exc) from exc

    def get_preference(self, key: str, default: str | None = None) -> str | None:
        clean_key = (key or "").strip().lower()
        try:
            with self._db.connection() as conn:
                row = conn.execute(
                    "SELECT preference_value FROM user_preferences WHERE preference_key = ?",
                    (clean_key,),
                ).fetchone()
            return str(row["preference_value"]) if row else default
        except sqlite3.Error as exc:
            logger.error("Failed to read preference %r: %s", clean_key, exc)
            return default

    def get_all_preferences(self) -> dict[str, str]:
        try:
            with self._db.connection() as conn:
                rows = conn.execute(
                    "SELECT preference_key, preference_value FROM user_preferences ORDER BY preference_key ASC"
                ).fetchall()
            return {str(r["preference_key"]): str(r["preference_value"]) for r in rows}
        except sqlite3.Error as exc:
            logger.error("Failed to list preferences: %s", exc)
            return {}

    def delete_preference(self, key: str) -> bool:
        clean_key = (key or "").strip().lower()
        with self._db.connection() as conn:
            cursor = conn.execute(
                "DELETE FROM user_preferences WHERE preference_key = ?",
                (clean_key,),
            )
            return cursor.rowcount > 0

    # --- Curated memories ---

    def save_memory(
        self,
        content: str,
        *,
        memory_type: str = "fact",
        source: str = "user",
        importance: int = 3,
    ) -> MemoryRecord:
        clean_content = (content or "").strip()
        if not clean_content:
            raise JarvisError("Memory content cannot be empty.")
        if contains_secret(clean_content):
            raise JarvisError(
                "Refusing to save potential password, API key, or secret to persistent memory."
            )
        clamped_importance = max(1, min(5, int(importance)))
        clean_type = (memory_type or "fact").strip().lower()
        now = _utc_now_iso()
        try:
            with self._db.connection() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO memories (memory_type, memory_content, created_at, updated_at, source, importance)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (clean_type, clean_content, now, now, source.strip(), clamped_importance),
                )
                mem_id = int(cursor.lastrowid)
            return MemoryRecord(
                id=mem_id,
                memory_type=clean_type,
                memory_content=clean_content,
                created_at=now,
                updated_at=now,
                source=source.strip(),
                importance=clamped_importance,
            )
        except sqlite3.Error as exc:
            logger.error("Failed to save memory: %s", exc)
            raise JarvisError("Could not persist memory due to a database error.", cause=exc) from exc

    def list_memories(self, *, memory_type: str | None = None, limit: int = 100) -> list[MemoryRecord]:
        try:
            with self._db.connection() as conn:
                if memory_type:
                    rows = conn.execute(
                        """
                        SELECT id, memory_type, memory_content, created_at, updated_at, source, importance
                        FROM memories
                        WHERE memory_type = ?
                        ORDER BY importance DESC, updated_at DESC
                        LIMIT ?
                        """,
                        (memory_type.strip().lower(), max(1, min(500, limit))),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT id, memory_type, memory_content, created_at, updated_at, source, importance
                        FROM memories
                        ORDER BY importance DESC, updated_at DESC
                        LIMIT ?
                        """,
                        (max(1, min(500, limit)),),
                    ).fetchall()
            return [MemoryRecord(**dict(r)) for r in rows]
        except sqlite3.Error as exc:
            logger.error("Failed to list memories: %s", exc)
            return []

    def retrieve_relevant_memories(self, query: str, *, limit: int = 5) -> list[MemoryRecord]:
        """Select only the most relevant memories for a query (never dumps the whole database)."""
        all_memories = self.list_memories(limit=200)
        if not all_memories:
            return []
        keywords = {
            token
            for token in re.findall(r"[a-zA-Z0-9]+", (query or "").lower())
            if len(token) >= 3
        }
        scored: list[tuple[int, MemoryRecord]] = []
        for mem in all_memories:
            mem_lower = mem.memory_content.lower()
            overlap = sum(1 for kw in keywords if kw in mem_lower)
            score = overlap * 3 + (1 if mem.importance >= 4 else 0)
            if overlap > 0 or mem.importance >= 4:
                scored.append((score, mem))
        scored.sort(key=lambda pair: (pair[0], pair[1].importance, pair[1].updated_at), reverse=True)
        return [mem for _score, mem in scored[: max(1, limit)]]

    def update_memory(
        self,
        memory_id: int,
        *,
        content: str | None = None,
        memory_type: str | None = None,
        importance: int | None = None,
    ) -> MemoryRecord | None:
        if content is not None and contains_secret(content):
            raise JarvisError("Refusing to store secrets in memory.")
        now = _utc_now_iso()
        with self._db.connection() as conn:
            existing = conn.execute(
                """
                SELECT id, memory_type, memory_content, created_at, updated_at, source, importance
                FROM memories WHERE id = ?
                """,
                (memory_id,),
            ).fetchone()
            if existing is None:
                return None
            new_content = content.strip() if content is not None else str(existing["memory_content"])
            new_type = memory_type.strip().lower() if memory_type is not None else str(existing["memory_type"])
            new_importance = max(1, min(5, int(importance))) if importance is not None else int(existing["importance"])
            conn.execute(
                """
                UPDATE memories
                SET memory_type = ?, memory_content = ?, importance = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_type, new_content, new_importance, now, memory_id),
            )
            return MemoryRecord(
                id=memory_id,
                memory_type=new_type,
                memory_content=new_content,
                created_at=str(existing["created_at"]),
                updated_at=now,
                source=str(existing["source"]),
                importance=new_importance,
            )

    def delete_memory(self, memory_id: int) -> bool:
        with self._db.connection() as conn:
            cursor = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return cursor.rowcount > 0

    def delete_all_memories(self) -> int:
        with self._db.connection() as conn:
            cursor = conn.execute("DELETE FROM memories")
            return cursor.rowcount
