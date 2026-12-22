"""Calendar integration interface (requires external OAuth configuration)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CalendarResponse:
    configured: bool
    message: str


class CalendarService:
    """Placeholder interface for future calendar integration."""

    def __init__(self, credentials_configured: bool = False) -> None:
        self._credentials_configured = credentials_configured

    @property
    def is_configured(self) -> bool:
        return self._credentials_configured

    def list_upcoming_events(self) -> CalendarResponse:
        return CalendarResponse(
            configured=False,
            message="Calendar integration is not configured yet. No events were accessed.",
        )
