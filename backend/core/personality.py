"""J.A.R.V.I.S. personality helpers and greeting generation."""

from __future__ import annotations

import datetime

ASSISTANT_NAME = "J.A.R.V.I.S."
EXIT_MESSAGE = "Jarvis signing off. Love you 3000."


def get_greeting(
    *,
    now: datetime.datetime | None = None,
    user_name: str | None = None,
) -> str:
    """Build a polite, time-aware greeting."""
    hour = (now or datetime.datetime.now()).hour
    if 0 <= hour < 12:
        period = "Good morning"
    elif 12 <= hour < 18:
        period = "Good afternoon"
    else:
        period = "Good evening"

    address = f", {user_name}" if user_name else ""
    return f"{period}{address}. I am Jarvis, your personal assistant. How may I assist you today?"
