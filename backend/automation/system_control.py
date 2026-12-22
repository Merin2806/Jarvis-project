"""Safe system information helpers (no unrestricted shell execution)."""

from __future__ import annotations

import datetime

from backend.core.platform_utils import get_platform_info


def get_current_time_text(now: datetime.datetime | None = None) -> str:
    current = now or datetime.datetime.now()
    return f"The time is {current.strftime('%I:%M %p')}."


def get_current_date_text(now: datetime.datetime | None = None) -> str:
    current = now or datetime.datetime.now()
    return f"The date is {current.strftime('%B %d, %Y')}."


def get_system_summary() -> dict[str, str]:
    info = get_platform_info()
    return {
        "platform": info.platform.value,
        "system": info.system_name,
        "release": info.release,
        "architecture": info.machine,
        "python": info.python_version,
    }
