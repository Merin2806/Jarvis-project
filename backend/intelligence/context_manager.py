"""Context window trimming, rolling summarization, and selective memory attachment."""

from __future__ import annotations

from dataclasses import dataclass

from backend.core.conversation import ConversationMessage, ConversationSession
from backend.intelligence.llm import LLMMessage
from backend.intelligence.prompts import build_system_prompt
from backend.memory.user_preferences import UserMemoryRepository


@dataclass(frozen=True)
class BuiltContext:
    system_prompt: str
    messages: list[LLMMessage]
    trimmed_count: int
    summary: str


def estimate_tokens(text: str) -> int:
    """Fast approximate token count (~4 chars/token)."""
    return max(1, (len(text or "") + 3) // 4)


def _summarize_dropped_messages(
    existing_summary: str,
    dropped: list[ConversationMessage],
    *,
    max_summary_chars: int = 800,
) -> str:
    snippets: list[str] = []
    if existing_summary:
        snippets.append(existing_summary.strip())
    for msg in dropped:
        if msg.role not in {"user", "assistant"}:
            continue
        short = " ".join(msg.content.split())[:140]
        label = "User" if msg.role == "user" else "Jarvis"
        snippets.append(f"{label}: {short}")
    combined = " | ".join(snippets)
    if len(combined) > max_summary_chars:
        combined = "..." + combined[-(max_summary_chars - 3) :]
    return combined


class ContextManager:
    """Builds bounded, context-aware LLM prompts without leaking unbounded history."""

    def __init__(
        self,
        *,
        max_messages: int = 16,
        max_tokens: int = 3000,
        memory_repo: UserMemoryRepository | None = None,
        memory_enabled: bool = True,
        max_memories: int = 5,
    ) -> None:
        self._max_messages = max(2, max_messages)
        self._max_tokens = max(200, max_tokens)
        self._memory_repo = memory_repo
        self._memory_enabled = memory_enabled
        self._max_memories = max(1, max_memories)

    def set_memory_enabled(self, enabled: bool) -> None:
        self._memory_enabled = bool(enabled)

    @property
    def memory_enabled(self) -> bool:
        return self._memory_enabled

    def build_context(
        self,
        session: ConversationSession,
        current_query: str,
        *,
        include_memory: bool | None = None,
    ) -> BuiltContext:
        eligible = [m for m in session.messages if m.role in {"user", "assistant"}]

        # Enforce max_messages window
        dropped: list[ConversationMessage] = []
        retained = list(eligible)
        if len(retained) > self._max_messages:
            cut = len(retained) - self._max_messages
            dropped.extend(retained[:cut])
            retained = retained[cut:]

        # Enforce approximate token budget (keep at least the newest message)
        while len(retained) > 1:
            total_tokens = sum(estimate_tokens(m.content) for m in retained)
            if total_tokens <= self._max_tokens:
                break
            dropped.append(retained.pop(0))

        summary = _summarize_dropped_messages(session.summary, dropped) if dropped else session.summary

        use_memory = (
            self._memory_enabled if include_memory is None else (self._memory_enabled and include_memory)
        )
        memories: list[str] = []
        preferences: dict[str, str] = {}
        if use_memory and self._memory_repo is not None and session.persist:
            preferences = self._memory_repo.get_all_preferences()
            relevant = self._memory_repo.retrieve_relevant_memories(
                current_query,
                limit=self._max_memories,
            )
            memories = [m.memory_content for m in relevant]

        system_prompt = build_system_prompt(
            memories=memories or None,
            preferences=preferences or None,
            conversation_summary=summary or None,
        )

        llm_messages = [LLMMessage(role=m.role, content=m.content) for m in retained]
        return BuiltContext(
            system_prompt=system_prompt,
            messages=llm_messages,
            trimmed_count=len(dropped),
            summary=summary,
        )
