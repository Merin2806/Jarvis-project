"""Centralized multi-subscriber SSE event manager for J.A.R.V.I.S."""

from __future__ import annotations

import asyncio
import datetime
import json
import logging
import threading
from enum import Enum
from typing import Any

logger = logging.getLogger("jarvis.events")


class EventType(str, Enum):
    """Standardized backend-to-frontend event types."""

    IDLE = "idle"
    WAKE_WORD_DETECTED = "wake_word_detected"
    LISTENING = "listening"
    TRANSCRIBING = "transcribing"
    PROCESSING = "processing"
    THINKING = "thinking"
    SPEAKING = "speaking"
    INTERRUPTED = "interrupted"
    STT_PROVIDER_CHANGED = "stt_provider_changed"
    OFFLINE_MODE_ACTIVE = "offline_mode_active"
    WEATHER_UPDATED = "weather_updated"
    NEWS_UPDATED = "news_updated"
    CALENDAR_UPDATED = "calendar_updated"
    REMINDER_CREATED = "reminder_created"
    REMINDER_DUE = "reminder_due"
    REMINDER_COMPLETED = "reminder_completed"
    NOTIFICATION = "notification"
    TOOL_EXECUTING = "tool_executing"
    CONFIRMATION_REQUIRED = "confirmation_required"
    TOOL_COMPLETED = "tool_completed"
    STREAM_CHUNK = "stream_chunk"
    MESSAGE = "message"
    WARNING = "warning"
    ERROR = "error"
    EXIT = "exit"


def build_event_payload(
    event_type: EventType | str,
    data: dict[str, Any] | None = None,
    *,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Create a standardized event payload dictionary.

    Format:
    ``{"type": "<event_type>", "timestamp": "<ISO-8601 UTC>", "data": {...}}``
    """
    raw_type = event_type.value if isinstance(event_type, EventType) else str(event_type)
    ts = timestamp or datetime.datetime.now(datetime.timezone.utc).isoformat()
    return {
        "type": raw_type,
        "timestamp": ts,
        "data": dict(data) if data else {},
    }


class EventManager:
    """Thread-safe fan-out publisher supporting multiple concurrent SSE clients."""

    def __init__(self, max_queue_size: int = 100) -> None:
        self._max_queue_size = max_queue_size
        self._lock = threading.Lock()
        self._subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]] = []
        self._last_state: str = EventType.IDLE.value
        self._last_event: dict[str, Any] = build_event_payload(
            EventType.IDLE, {"message": "Jarvis is ready..."}
        )

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    @property
    def last_state(self) -> str:
        with self._lock:
            return self._last_state

    @property
    def last_event(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._last_event)

    def subscribe(self) -> tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]:
        """Register an async SSE subscriber queue bound to the caller's event loop."""
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=self._max_queue_size)
        with self._lock:
            self._subscribers.append((loop, queue))
            initial = dict(self._last_event)
        queue.put_nowait(initial)
        return loop, queue

    def unsubscribe(
        self,
        subscription: tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]],
    ) -> None:
        """Remove a disconnected subscriber queue."""
        with self._lock:
            if subscription in self._subscribers:
                self._subscribers.remove(subscription)

    @staticmethod
    def _enqueue_safe(queue: asyncio.Queue[dict[str, Any]], event: dict[str, Any]) -> None:
        if queue.full():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            pass

    def publish(
        self,
        event_type: EventType | str,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Broadcast a standardized event to all active subscribers without blocking."""
        payload = build_event_payload(event_type, data)
        raw_type = payload["type"]

        # Track core assistant state without letting transient message/stream events overwrite it.
        stateful_types = {
            EventType.IDLE.value,
            EventType.WAKE_WORD_DETECTED.value,
            EventType.LISTENING.value,
            EventType.TRANSCRIBING.value,
            EventType.PROCESSING.value,
            EventType.THINKING.value,
            EventType.SPEAKING.value,
            EventType.INTERRUPTED.value,
            EventType.TOOL_EXECUTING.value,
            EventType.CONFIRMATION_REQUIRED.value,
            EventType.ERROR.value,
            EventType.EXIT.value,
        }

        with self._lock:
            if raw_type in stateful_types:
                self._last_state = raw_type
            self._last_event = payload
            subscribers = list(self._subscribers)

        for loop, queue in subscribers:
            if loop.is_closed():
                self.unsubscribe((loop, queue))
                continue
            try:
                loop.call_soon_threadsafe(self._enqueue_safe, queue, payload)
            except RuntimeError:
                self.unsubscribe((loop, queue))

        return payload

    @staticmethod
    def format_sse(payload: dict[str, Any]) -> str:
        """Serialize an event dictionary into the Server-Sent Events wire format."""
        return f"data: {json.dumps(payload)}\n\n"
