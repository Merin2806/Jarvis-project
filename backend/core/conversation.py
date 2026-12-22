"""Context-aware conversation session manager with optional SQLite persistence."""

from __future__ import annotations

import datetime
import uuid
from dataclasses import dataclass, field

from backend.memory.conversation_memory import ConversationMemoryRepository


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


@dataclass
class ConversationMessage:
    role: str
    content: str
    timestamp: str = field(default_factory=_utc_now_iso)
    conversation_id: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "role": self.role,
            "content": self.content,
            "timestamp": self.timestamp,
            "conversation_id": self.conversation_id,
        }


@dataclass
class ConversationSession:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    title: str = "New Conversation"
    summary: str = ""
    messages: list[ConversationMessage] = field(default_factory=list)
    created_at: str = field(default_factory=_utc_now_iso)
    updated_at: str = field(default_factory=_utc_now_iso)
    persist: bool = True

    def add(self, role: str, content: str) -> ConversationMessage:
        msg = ConversationMessage(
            role=role,
            content=content,
            conversation_id=self.id,
        )
        self.messages.append(msg)
        self.updated_at = msg.timestamp
        if self.title == "New Conversation" and role == "user" and content.strip():
            self.title = content.strip()[:60]
        return msg


class ConversationManager:
    """Manages isolated conversation sessions and bridges them to optional persistence."""

    def __init__(
        self,
        repository: ConversationMemoryRepository | None = None,
        *,
        persist_by_default: bool = True,
    ) -> None:
        self._repo = repository
        self._persist_by_default = persist_by_default
        self._sessions: dict[str, ConversationSession] = {}
        self._active_id: str = self.start_new_conversation(persist=persist_by_default).id

    @property
    def active_session(self) -> ConversationSession:
        return self._sessions[self._active_id]

    @property
    def active_id(self) -> str:
        return self._active_id

    def start_new_conversation(
        self,
        *,
        title: str = "New Conversation",
        persist: bool | None = None,
    ) -> ConversationSession:
        should_persist = self._persist_by_default if persist is None else persist
        session = ConversationSession(title=title, persist=should_persist)
        self._sessions[session.id] = session
        self._active_id = session.id
        if should_persist and self._repo is not None:
            self._repo.ensure_conversation(session.id, title=session.title)
        return session

    def switch_conversation(self, conversation_id: str) -> ConversationSession | None:
        """Load an existing session from memory or SQLite without mixing contexts."""
        if conversation_id in self._sessions:
            self._active_id = conversation_id
            return self._sessions[conversation_id]

        if self._repo is not None:
            stored = self._repo.get_conversation(conversation_id)
            if stored is None:
                return None
            stored_messages = self._repo.get_messages(conversation_id)
            session = ConversationSession(
                id=stored.id,
                title=stored.title,
                summary=stored.summary,
                created_at=stored.created_at,
                updated_at=stored.updated_at,
                persist=True,
                messages=[
                    ConversationMessage(
                        role=m.role,
                        content=m.content,
                        timestamp=m.timestamp,
                        conversation_id=m.conversation_id,
                    )
                    for m in stored_messages
                ],
            )
            self._sessions[session.id] = session
            self._active_id = session.id
            return session
        return None

    def reset_active(self) -> ConversationSession:
        """Start a fresh isolated session."""
        return self.start_new_conversation(persist=self.active_session.persist)

    def add_message(self, role: str, content: str, *, conversation_id: str | None = None) -> ConversationMessage:
        session = self._sessions.get(conversation_id) if conversation_id else self.active_session
        if session is None:
            session = self.start_new_conversation(persist=self._persist_by_default)
        previous_title = session.title
        msg = session.add(role, content)
        if session.persist and self._repo is not None:
            self._repo.ensure_conversation(session.id, title=session.title)
            if session.title != previous_title:
                self._repo.update_title(session.id, session.title)
            self._repo.add_message(session.id, role, content, timestamp=msg.timestamp)
        return msg

    def set_summary(self, summary: str, *, conversation_id: str | None = None) -> None:
        session = self._sessions.get(conversation_id) if conversation_id else self.active_session
        if session is None:
            return
        session.summary = summary.strip()
        if session.persist and self._repo is not None:
            self._repo.update_summary(session.id, session.summary)

    def get_history(self, conversation_id: str | None = None) -> list[ConversationMessage]:
        target_id = conversation_id or self._active_id
        session = self._sessions.get(target_id)
        if session is None:
            return []
        return list(session.messages)

    def list_recent(self, limit: int = 20) -> list[dict[str, object]]:
        items: dict[str, dict[str, object]] = {}
        if self._repo is not None:
            for stored in self._repo.list_conversations(limit=limit):
                items[stored.id] = {
                    "id": stored.id,
                    "title": stored.title,
                    "created_at": stored.created_at,
                    "updated_at": stored.updated_at,
                    "summary": stored.summary,
                    "active": stored.id == self._active_id,
                }
        for sess in self._sessions.values():
            items[sess.id] = {
                "id": sess.id,
                "title": sess.title,
                "created_at": sess.created_at,
                "updated_at": sess.updated_at,
                "summary": sess.summary,
                "active": sess.id == self._active_id,
                "message_count": len(sess.messages),
            }
        ordered = sorted(items.values(), key=lambda x: str(x["updated_at"]), reverse=True)
        return ordered[:limit]
