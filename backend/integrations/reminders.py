"""Persistent SQLite reminders with background scheduler, recurrence, snooze, and missed recovery."""

from __future__ import annotations

import datetime
import logging
import threading
from dataclasses import dataclass
from typing import Any, Callable

import pytz

from backend.core.exceptions import JarvisError
from backend.integrations.base import utc_now_iso
from backend.integrations.calendar import parse_natural_datetime, resolve_timezone
from backend.memory.database import JarvisDatabase

logger = logging.getLogger("jarvis.integrations.reminders")

VALID_RECURRENCES = frozenset({"daily", "weekly", "weekdays", "monthly"})


@dataclass(frozen=True)
class Reminder:
    id: int
    title: str
    description: str
    due_at: str
    timezone: str
    recurrence_rule: str | None
    status: str  # pending | completed | snoozed | missed
    notified_at: str | None
    created_at: str
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "due_at": self.due_at,
            "timezone": self.timezone,
            "recurrence_rule": self.recurrence_rule,
            "status": self.status,
            "notified_at": self.notified_at,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def _next_occurrence(due_utc: datetime.datetime, rule: str, tz_name: str) -> datetime.datetime:
    tz = pytz.timezone(tz_name)
    local_dt = due_utc.astimezone(tz)
    rule = rule.strip().lower()
    if rule == "daily":
        next_local = local_dt + datetime.timedelta(days=1)
    elif rule == "weekly":
        next_local = local_dt + datetime.timedelta(weeks=1)
    elif rule == "weekdays":
        next_local = local_dt + datetime.timedelta(days=1)
        while next_local.weekday() >= 5:
            next_local += datetime.timedelta(days=1)
    elif rule == "monthly":
        month = local_dt.month + 1
        year = local_dt.year + (1 if month > 12 else 0)
        month = 1 if month > 12 else month
        day = min(local_dt.day, 28)
        next_local = local_dt.replace(year=year, month=month, day=day)
    else:
        return due_utc
    # Normalize DST offset safely
    return tz.localize(next_local.replace(tzinfo=None)).astimezone(datetime.timezone.utc)


class ReminderService:
    """SQLite-backed reminder store with restart-safe background scheduler."""

    def __init__(
        self,
        db: JarvisDatabase,
        *,
        timezone: str = "Asia/Kolkata",
        enabled: bool = True,
        check_interval_seconds: float = 15.0,
        on_due: Callable[[Reminder, bool], None] | None = None,
    ) -> None:
        self._db = db
        self._timezone = timezone
        self.enabled = enabled
        self._check_interval = max(1.0, check_interval_seconds)
        self._on_due = on_due
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def set_due_callback(self, callback: Callable[[Reminder, bool], None]) -> None:
        self._on_due = callback

    def create_reminder(
        self,
        *,
        title: str,
        due_at: datetime.datetime | str,
        description: str = "",
        recurrence_rule: str | None = None,
    ) -> Reminder:
        clean_title = (title or "").strip()
        if not clean_title:
            raise JarvisError("Reminder title cannot be empty.")

        due_dt = (
            due_at
            if isinstance(due_at, datetime.datetime)
            else parse_natural_datetime(due_at, tz_name=self._timezone)
        )
        if due_dt is None:
            raise JarvisError(f"Could not understand reminder time: '{due_at}'.")

        norm_rule: str | None = None
        if recurrence_rule:
            candidate = recurrence_rule.strip().lower()
            if candidate not in VALID_RECURRENCES:
                raise JarvisError(
                    f"Unsupported recurrence rule '{recurrence_rule}'. Allowed: {', '.join(sorted(VALID_RECURRENCES))}."
                )
            norm_rule = candidate

        now = utc_now_iso()
        due_iso = due_dt.astimezone(datetime.timezone.utc).isoformat()
        with self._db.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO reminders
                    (title, description, due_at, timezone, recurrence_rule, status, notified_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'pending', NULL, ?, ?)
                """,
                (clean_title, description.strip(), due_iso, self._timezone, norm_rule, now, now),
            )
            rid = int(cursor.lastrowid)

        return Reminder(
            id=rid,
            title=clean_title,
            description=description.strip(),
            due_at=due_iso,
            timezone=self._timezone,
            recurrence_rule=norm_rule,
            status="pending",
            notified_at=None,
            created_at=now,
            updated_at=now,
        )

    def get_reminder(self, reminder_id: int) -> Reminder | None:
        with self._db.connection() as conn:
            row = conn.execute(
                """
                SELECT id, title, description, due_at, timezone, recurrence_rule,
                       status, notified_at, created_at, updated_at
                FROM reminders WHERE id = ?
                """,
                (reminder_id,),
            ).fetchone()
        return Reminder(**dict(row)) if row else None

    def list_reminders(self, *, status: str | None = None, limit: int = 100) -> list[Reminder]:
        with self._db.connection() as conn:
            if status:
                rows = conn.execute(
                    """
                    SELECT id, title, description, due_at, timezone, recurrence_rule,
                           status, notified_at, created_at, updated_at
                    FROM reminders
                    WHERE status = ?
                    ORDER BY due_at ASC
                    LIMIT ?
                    """,
                    (status.strip().lower(), max(1, min(500, limit))),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, title, description, due_at, timezone, recurrence_rule,
                           status, notified_at, created_at, updated_at
                    FROM reminders
                    ORDER BY due_at ASC
                    LIMIT ?
                    """,
                    (max(1, min(500, limit)),),
                ).fetchall()
        return [Reminder(**dict(r)) for r in rows]

    def list_pending(self) -> list[Reminder]:
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT id, title, description, due_at, timezone, recurrence_rule,
                       status, notified_at, created_at, updated_at
                FROM reminders
                WHERE status IN ('pending', 'snoozed', 'missed')
                ORDER BY due_at ASC
                """
            ).fetchall()
        return [Reminder(**dict(r)) for r in rows]

    def complete_reminder(self, reminder_id: int) -> Reminder | None:
        existing = self.get_reminder(reminder_id)
        if existing is None:
            return None
        now = utc_now_iso()
        with self._db.connection() as conn:
            conn.execute(
                "UPDATE reminders SET status = 'completed', updated_at = ? WHERE id = ?",
                (now, reminder_id),
            )
            # Schedule next occurrence automatically for recurring reminders.
            if existing.recurrence_rule:
                due_dt = datetime.datetime.fromisoformat(existing.due_at)
                next_due = _next_occurrence(due_dt, existing.recurrence_rule, existing.timezone)
                conn.execute(
                    """
                    INSERT INTO reminders
                        (title, description, due_at, timezone, recurrence_rule, status, notified_at, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 'pending', NULL, ?, ?)
                    """,
                    (
                        existing.title,
                        existing.description,
                        next_due.isoformat(),
                        existing.timezone,
                        existing.recurrence_rule,
                        now,
                        now,
                    ),
                )
        return self.get_reminder(reminder_id)

    def snooze_reminder(self, reminder_id: int, *, minutes: int = 15) -> Reminder | None:
        existing = self.get_reminder(reminder_id)
        if existing is None:
            return None
        new_due = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=max(1, minutes))
        now = utc_now_iso()
        with self._db.connection() as conn:
            conn.execute(
                """
                UPDATE reminders
                SET due_at = ?, status = 'snoozed', notified_at = NULL, updated_at = ?
                WHERE id = ?
                """,
                (new_due.isoformat(), now, reminder_id),
            )
        return self.get_reminder(reminder_id)

    def update_reminder(
        self,
        reminder_id: int,
        *,
        title: str | None = None,
        description: str | None = None,
        due_at: str | None = None,
        recurrence_rule: str | None = None,
    ) -> Reminder | None:
        existing = self.get_reminder(reminder_id)
        if existing is None:
            return None
        new_title = title.strip() if title else existing.title
        new_desc = description.strip() if description is not None else existing.description
        new_due = existing.due_at
        if due_at:
            parsed = parse_natural_datetime(due_at, tz_name=self._timezone)
            if parsed is None:
                raise JarvisError(f"Could not understand reminder time: '{due_at}'.")
            new_due = parsed.astimezone(datetime.timezone.utc).isoformat()
        new_rule = existing.recurrence_rule if recurrence_rule is None else (recurrence_rule.strip().lower() or None)
        if new_rule and new_rule not in VALID_RECURRENCES:
            raise JarvisError(f"Unsupported recurrence rule: '{new_rule}'.")
        with self._db.connection() as conn:
            conn.execute(
                """
                UPDATE reminders
                SET title = ?, description = ?, due_at = ?, recurrence_rule = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_title, new_desc, new_due, new_rule, utc_now_iso(), reminder_id),
            )
        return self.get_reminder(reminder_id)

    def delete_reminder(self, reminder_id: int) -> bool:
        with self._db.connection() as conn:
            cursor = conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
            return cursor.rowcount > 0

    def check_due_reminders(self, *, now: datetime.datetime | None = None) -> list[tuple[Reminder, bool]]:
        """Check for due and missed reminders once without duplicating notifications."""
        if not self.enabled:
            return []
        current = (now or datetime.datetime.now(datetime.timezone.utc)).astimezone(datetime.timezone.utc)
        triggered: list[tuple[Reminder, bool]] = []
        with self._db.connection() as conn:
            rows = conn.execute(
                """
                SELECT id, title, description, due_at, timezone, recurrence_rule,
                       status, notified_at, created_at, updated_at
                FROM reminders
                WHERE status IN ('pending', 'snoozed') AND notified_at IS NULL
                ORDER BY due_at ASC
                """
            ).fetchall()
            for row in rows:
                due_dt = datetime.datetime.fromisoformat(str(row["due_at"]))
                if due_dt.tzinfo is None:
                    due_dt = due_dt.replace(tzinfo=datetime.timezone.utc)
                if due_dt <= current:
                    is_missed = (current - due_dt) > datetime.timedelta(minutes=5)
                    new_status = "missed" if is_missed else str(row["status"])
                    ts = utc_now_iso()
                    conn.execute(
                        "UPDATE reminders SET notified_at = ?, status = ?, updated_at = ? WHERE id = ?",
                        (ts, new_status, ts, row["id"]),
                    )
                    rem = Reminder(
                        **{**dict(row), "notified_at": ts, "status": new_status, "updated_at": ts}
                    )
                    triggered.append((rem, is_missed))

        for rem, is_missed in triggered:
            if self._on_due:
                try:
                    self._on_due(rem, is_missed)
                except Exception as exc:
                    logger.error("Reminder due callback error: %s", exc)
        return triggered

    def start_scheduler(self) -> None:
        if not self.enabled:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="jarvis-reminders",
            daemon=True,
        )
        self._thread.start()

    def _run_loop(self) -> None:
        logger.info("Reminder scheduler started (interval=%.1fs).", self._check_interval)
        while not self._stop_event.is_set():
            try:
                self.check_due_reminders()
            except Exception as exc:
                logger.error("Reminder scheduler check failed: %s", exc)
            self._stop_event.wait(self._check_interval)

    def stop_scheduler(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None

    def format_due_local(self, reminder: Reminder) -> str:
        tz = resolve_timezone(reminder.timezone)
        dt = datetime.datetime.fromisoformat(reminder.due_at).astimezone(tz)
        return dt.strftime("%b %d, %I:%M %p")
