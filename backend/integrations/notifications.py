"""Cross-platform notifications service (in-app SSE, voice queue, desktop alerts)."""

from __future__ import annotations

import datetime
import logging
import subprocess
from dataclasses import dataclass
from typing import Callable

import pytz

from backend.core.event_manager import EventManager, EventType
from backend.core.platform_utils import OSPlatform, get_platform
from backend.integrations.base import utc_now_iso
from backend.memory.database import JarvisDatabase

logger = logging.getLogger("jarvis.integrations.notifications")


@dataclass(frozen=True)
class NotificationResult:
    delivered_in_app: bool
    delivered_voice: bool
    delivered_desktop: bool
    skipped_reason: str | None = None


def _in_quiet_hours(
    now_local: datetime.datetime,
    quiet_start: str | None,
    quiet_end: str | None,
) -> bool:
    if not quiet_start or not quiet_end:
        return False
    try:
        sh, sm = (int(x) for x in quiet_start.strip().split(":"))
        eh, em = (int(x) for x in quiet_end.strip().split(":"))
        start = datetime.time(sh, sm)
        end = datetime.time(eh, em)
        current = now_local.time()
        if start <= end:
            return start <= current <= end
        # Overnight window (e.g. 23:00 -> 07:00)
        return current >= start or current <= end
    except Exception:
        return False


def send_desktop_notification(title: str, message: str, *, target: OSPlatform | None = None) -> bool:
    """Send a native desktop notification without requiring brittle compiled packages."""
    current = target if target is not None else get_platform()
    safe_title = title.replace('"', "'")
    safe_msg = message.replace('"', "'")
    try:
        if current == OSPlatform.MACOS:
            subprocess.Popen(
                ["osascript", "-e", f'display notification "{safe_msg}" with title "{safe_title}"'],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        if current == OSPlatform.WINDOWS:
            ps_script = (
                f'[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null; '
                f'$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(0); '
                f'$t.GetElementsByTagName("text")[0].AppendChild($t.CreateTextNode("{safe_title}: {safe_msg}")) > $null; '
                f'[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("J.A.R.V.I.S.").Show($t)'
            )
            subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", ps_script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        if current == OSPlatform.LINUX:
            subprocess.Popen(
                ["notify-send", safe_title, safe_msg],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
    except Exception as exc:
        logger.debug("Desktop notification unavailable: %s", exc)
    return False


class NotificationService:
    """Coordinates deduplicated in-app, voice, and desktop notifications."""

    def __init__(
        self,
        *,
        event_manager: EventManager,
        db: JarvisDatabase | None = None,
        speak_callback: Callable[[str], None] | None = None,
        timezone: str = "Asia/Kolkata",
        desktop_enabled: bool = True,
        voice_enabled: bool = True,
        quiet_start: str | None = None,
        quiet_end: str | None = None,
        desktop_sender: Callable[[str, str], bool] | None = None,
    ) -> None:
        self._events = event_manager
        self._db = db
        self._speak = speak_callback
        self._timezone = timezone
        self.desktop_enabled = desktop_enabled
        self.voice_enabled = voice_enabled
        self.quiet_start = quiet_start
        self.quiet_end = quiet_end
        self._desktop_sender = desktop_sender or send_desktop_notification
        self._seen_keys: set[str] = set()

    def _already_sent(self, dedupe_key: str | None) -> bool:
        if not dedupe_key:
            return False
        if dedupe_key in self._seen_keys:
            return True
        if self._db is not None:
            with self._db.connection() as conn:
                row = conn.execute(
                    "SELECT id FROM notification_log WHERE dedupe_key = ? LIMIT 1",
                    (dedupe_key,),
                ).fetchone()
            if row is not None:
                self._seen_keys.add(dedupe_key)
                return True
        return False

    def _record(self, category: str, title: str, message: str, dedupe_key: str | None) -> None:
        if dedupe_key:
            self._seen_keys.add(dedupe_key)
        if self._db is not None:
            with self._db.connection() as conn:
                conn.execute(
                    """
                    INSERT INTO notification_log (category, title, message, dedupe_key, delivered_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (category, title, message, dedupe_key, utc_now_iso()),
                )

    def notify(
        self,
        *,
        category: str,
        title: str,
        message: str,
        dedupe_key: str | None = None,
        speak: bool = True,
        desktop: bool = True,
    ) -> NotificationResult:
        if self._already_sent(dedupe_key):
            return NotificationResult(False, False, False, skipped_reason="duplicate")

        tz = pytz.timezone(self._timezone)
        quiet = _in_quiet_hours(datetime.datetime.now(tz), self.quiet_start, self.quiet_end)

        self._events.publish(
            EventType.NOTIFICATION,
            {"category": category, "title": title, "message": message, "quiet_hours": quiet},
        )

        spoke = False
        if speak and self.voice_enabled and not quiet and self._speak is not None:
            try:
                self._speak(f"{title}: {message}")
                spoke = True
            except Exception as exc:
                logger.warning("Voice notification failed: %s", exc)

        sent_desktop = False
        if desktop and self.desktop_enabled and not quiet:
            sent_desktop = bool(self._desktop_sender(title, message))

        self._record(category, title, message, dedupe_key)
        return NotificationResult(True, spoke, sent_desktop)
