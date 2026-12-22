"""Timezone-aware calendar service (local SQLite store + optional Google/Outlook status)."""

from __future__ import annotations

import datetime
import importlib.util
import logging
import re
from dataclasses import dataclass
from typing import Any

import pytz
from dateutil import parser as date_parser

from backend.core.exceptions import JarvisError
from backend.integrations.base import utc_now_iso
from backend.memory.database import JarvisDatabase

logger = logging.getLogger("jarvis.integrations.calendar")


def resolve_timezone(tz_name: str = "Asia/Kolkata") -> datetime.tzinfo:
    try:
        return pytz.timezone(tz_name)
    except Exception:
        return pytz.timezone("UTC")


def parse_natural_datetime(
    text: str,
    *,
    tz_name: str = "Asia/Kolkata",
    now: datetime.datetime | None = None,
) -> datetime.datetime | None:
    """Parse common natural-language dates/times (e.g., 'tomorrow at 10 AM', 'at 8 PM')."""
    tz = resolve_timezone(tz_name)
    ref = now.astimezone(tz) if now else datetime.datetime.now(tz)
    raw = (text or "").strip().lower()
    if not raw:
        return None

    # Relative "in N minutes/hours"
    rel_match = re.search(r"\bin\s+(\d+)\s*(minute|minutes|min|hour|hours|hr|hrs)\b", raw)
    if rel_match:
        amount = int(rel_match.group(1))
        unit = rel_match.group(2)
        delta = datetime.timedelta(minutes=amount) if unit.startswith("min") else datetime.timedelta(hours=amount)
        return ref + delta

    base_date = ref.date()
    date_explicit = False
    if "tomorrow" in raw:
        base_date = ref.date() + datetime.timedelta(days=1)
        raw = raw.replace("tomorrow", " ")
        date_explicit = True
    elif "today" in raw:
        raw = raw.replace("today", " ")
        date_explicit = True

    weekdays = {
        "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
        "friday": 4, "saturday": 5, "sunday": 6,
    }
    wd_match = re.search(r"\b(?:next\s+)?(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", raw)
    if wd_match and not date_explicit:
        target_wd = weekdays[wd_match.group(1)]
        days_ahead = (target_wd - ref.weekday()) % 7
        if days_ahead == 0 or "next " in wd_match.group(0):
            days_ahead = days_ahead or 7
        base_date = ref.date() + datetime.timedelta(days=days_ahead)
        raw = raw.replace(wd_match.group(0), " ")
        date_explicit = True

    cleaned = re.sub(r"\b(at|on|by|for)\b", " ", raw)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    try:
        default_dt = datetime.datetime.combine(base_date, datetime.time(9, 0))
        parsed = date_parser.parse(cleaned, fuzzy=True, default=default_dt)
        if not date_explicit and parsed.date() == ref.date() and parsed.time() <= ref.time():
            # Time already passed today -> assume tomorrow
            parsed = parsed + datetime.timedelta(days=1)
        localized = pytz.timezone(tz_name).localize(parsed.replace(tzinfo=None)) if hasattr(tz, "localize") else parsed.replace(tzinfo=tz)
        return localized
    except Exception:
        if date_explicit:
            default_dt = datetime.datetime.combine(base_date, datetime.time(9, 0))
            return pytz.timezone(tz_name).localize(default_dt) if hasattr(tz, "localize") else default_dt.replace(tzinfo=tz)
        return None


@dataclass(frozen=True)
class CalendarEvent:
    id: int
    title: str
    description: str
    location: str
    start_at: str
    end_at: str
    timezone: str
    source: str
    external_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "location": self.location,
            "start_at": self.start_at,
            "end_at": self.end_at,
            "timezone": self.timezone,
            "source": self.source,
            "external_id": self.external_id,
        }


@dataclass(frozen=True)
class CalendarResponse:
    configured: bool
    message: str
    events: list[CalendarEvent] | None = None


class CalendarService:
    """Persistent local SQLite calendar with honest Google/Outlook OAuth adapter status."""

    def __init__(
        self,
        db: JarvisDatabase | None = None,
        *,
        timezone: str = "Asia/Kolkata",
        google_enabled: bool = False,
        google_credentials_path: str | None = None,
        microsoft_enabled: bool = False,
    ) -> None:
        self._db = db
        self._timezone = timezone
        self._google_enabled = google_enabled
        self._google_credentials_path = google_credentials_path
        self._microsoft_enabled = microsoft_enabled

    @property
    def timezone(self) -> str:
        return self._timezone

    @property
    def is_configured(self) -> bool:
        return self._db is not None

    def get_provider_status(self) -> dict[str, Any]:
        google_libs = importlib.util.find_spec("googleapiclient") is not None
        google_ready = bool(self._google_enabled and self._google_credentials_path and google_libs)
        msal_ready = bool(self._microsoft_enabled and importlib.util.find_spec("msal") is not None)
        return {
            "local": {"enabled": self._db is not None, "message": "Local SQLite calendar active."},
            "google": {
                "enabled": self._google_enabled,
                "connected": google_ready,
                "message": (
                    "Google Calendar ready."
                    if google_ready
                    else "Google Calendar OAuth not connected (install google-api-python-client and supply credentials JSON)."
                ),
            },
            "microsoft": {
                "enabled": self._microsoft_enabled,
                "connected": msal_ready,
                "message": (
                    "Microsoft Outlook configured."
                    if msal_ready
                    else "Microsoft Outlook Calendar not connected."
                ),
            },
            "timezone": self._timezone,
        }

    def create_event(
        self,
        *,
        title: str,
        start_at: datetime.datetime | str,
        end_at: datetime.datetime | str | None = None,
        description: str = "",
        location: str = "",
    ) -> CalendarEvent:
        if self._db is None:
            raise JarvisError("Calendar database is not initialized.")
        clean_title = (title or "").strip()
        if not clean_title:
            raise JarvisError("Event title cannot be empty.")

        start_dt = (
            start_at
            if isinstance(start_at, datetime.datetime)
            else parse_natural_datetime(start_at, tz_name=self._timezone)
        )
        if start_dt is None:
            raise JarvisError(f"Could not understand event start time: '{start_at}'.")

        if end_at is None:
            end_dt = start_dt + datetime.timedelta(hours=1)
        elif isinstance(end_at, datetime.datetime):
            end_dt = end_at
        else:
            parsed_end = parse_natural_datetime(end_at, tz_name=self._timezone, now=start_dt)
            end_dt = parsed_end if parsed_end and parsed_end > start_dt else start_dt + datetime.timedelta(hours=1)

        now = utc_now_iso()
        start_iso = start_dt.astimezone(datetime.timezone.utc).isoformat()
        end_iso = end_dt.astimezone(datetime.timezone.utc).isoformat()

        with self._db.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO calendar_events
                    (title, description, location, start_at, end_at, timezone, source, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'local', ?, ?)
                """,
                (clean_title, description.strip(), location.strip(), start_iso, end_iso, self._timezone, now, now),
            )
            event_id = int(cursor.lastrowid)

        return CalendarEvent(
            id=event_id,
            title=clean_title,
            description=description.strip(),
            location=location.strip(),
            start_at=start_iso,
            end_at=end_iso,
            timezone=self._timezone,
            source="local",
        )

    def list_events(
        self,
        *,
        start_after: datetime.datetime | None = None,
        end_before: datetime.datetime | None = None,
        search: str | None = None,
        limit: int = 50,
    ) -> list[CalendarEvent]:
        if self._db is None:
            return []

        clauses: list[str] = []
        params: list[Any] = []
        if start_after is not None:
            clauses.append("end_at >= ?")
            params.append(start_after.astimezone(datetime.timezone.utc).isoformat())
        if end_before is not None:
            clauses.append("start_at <= ?")
            params.append(end_before.astimezone(datetime.timezone.utc).isoformat())
        if search:
            clauses.append("LOWER(title) LIKE ?")
            params.append(f"%{search.strip().lower()}%")

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(200, limit)))
        with self._db.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT id, external_id, title, description, location, start_at, end_at, timezone, source
                FROM calendar_events
                {where}
                ORDER BY start_at ASC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()
        return [CalendarEvent(**dict(r)) for r in rows]

    def list_events_for_day(self, day_offset: int = 0) -> list[CalendarEvent]:
        tz = resolve_timezone(self._timezone)
        target_date = datetime.datetime.now(tz).date() + datetime.timedelta(days=day_offset)
        day_start = tz.localize(datetime.datetime.combine(target_date, datetime.time.min)) if hasattr(tz, "localize") else datetime.datetime.combine(target_date, datetime.time.min, tzinfo=tz)
        day_end = tz.localize(datetime.datetime.combine(target_date, datetime.time.max)) if hasattr(tz, "localize") else datetime.datetime.combine(target_date, datetime.time.max, tzinfo=tz)
        return self.list_events(start_after=day_start, end_before=day_end)

    def list_upcoming_events(self, limit: int = 20) -> CalendarResponse:
        now = datetime.datetime.now(datetime.timezone.utc)
        events = self.list_events(start_after=now, limit=limit)
        if not events:
            return CalendarResponse(configured=True, message="No upcoming events scheduled.", events=[])
        return CalendarResponse(
            configured=True,
            message=f"You have {len(events)} upcoming event(s).",
            events=events,
        )

    def update_event(
        self,
        event_id: int,
        *,
        title: str | None = None,
        description: str | None = None,
        location: str | None = None,
        start_at: str | None = None,
        end_at: str | None = None,
    ) -> CalendarEvent | None:
        if self._db is None:
            return None
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT id, external_id, title, description, location, start_at, end_at, timezone, source FROM calendar_events WHERE id = ?",
                (event_id,),
            ).fetchone()
            if row is None:
                return None
            new_title = title.strip() if title else str(row["title"])
            new_desc = description.strip() if description is not None else str(row["description"])
            new_loc = location.strip() if location is not None else str(row["location"])
            new_start = str(row["start_at"])
            new_end = str(row["end_at"])
            if start_at:
                parsed_start = parse_natural_datetime(start_at, tz_name=self._timezone)
                if parsed_start is None:
                    raise JarvisError(f"Could not parse start time: '{start_at}'.")
                new_start = parsed_start.astimezone(datetime.timezone.utc).isoformat()
            if end_at:
                parsed_end = parse_natural_datetime(end_at, tz_name=self._timezone)
                if parsed_end is None:
                    raise JarvisError(f"Could not parse end time: '{end_at}'.")
                new_end = parsed_end.astimezone(datetime.timezone.utc).isoformat()

            conn.execute(
                """
                UPDATE calendar_events
                SET title = ?, description = ?, location = ?, start_at = ?, end_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_title, new_desc, new_loc, new_start, new_end, utc_now_iso(), event_id),
            )
            return CalendarEvent(
                id=event_id,
                external_id=row["external_id"],
                title=new_title,
                description=new_desc,
                location=new_loc,
                start_at=new_start,
                end_at=new_end,
                timezone=str(row["timezone"]),
                source=str(row["source"]),
            )

    def delete_event(self, event_id: int) -> bool:
        if self._db is None:
            return False
        with self._db.connection() as conn:
            cursor = conn.execute("DELETE FROM calendar_events WHERE id = ?", (event_id,))
            return cursor.rowcount > 0
