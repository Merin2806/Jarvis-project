"""Shared result types and thread-safe TTL caching for real-time integrations."""

from __future__ import annotations

import datetime
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

T = TypeVar("T")


def utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


@dataclass(frozen=True)
class IntegrationResult:
    """Common envelope returned by real-time information integrations."""

    success: bool
    source: str
    message: str
    updated_at: str = field(default_factory=utc_now_iso)
    cached: bool = False
    data: dict[str, Any] = field(default_factory=dict)


class TTLCache(Generic[T]):
    """Simple thread-safe in-memory TTL cache."""

    def __init__(self, ttl_seconds: int = 600) -> None:
        self._ttl_seconds = max(1, int(ttl_seconds))
        self._lock = threading.Lock()
        self._store: dict[str, tuple[float, T]] = {}

    def get(self, key: str) -> T | None:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if now >= expires_at:
                del self._store[key]
                return None
            return value

    def set(self, key: str, value: T, *, ttl_seconds: int | None = None) -> None:
        ttl = self._ttl_seconds if ttl_seconds is None else max(1, int(ttl_seconds))
        with self._lock:
            self._store[key] = (time.monotonic() + ttl, value)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
