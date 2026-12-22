"""Centralized logging configuration with secret redaction."""

from __future__ import annotations

import logging
import re
from pathlib import Path

_SECRET_PATTERNS = [
    re.compile(r"(GEMINI_API_KEY|API_KEY|TOKEN|SECRET|PASSWORD)\s*[:=]\s*['\"]?([^\s'\"]+)", re.IGNORECASE),
    re.compile(r"(AIza[0-9A-Za-z\-_]{20,})"),
    re.compile(r"(sk-[0-9A-Za-z\-_]{20,})"),
]


class SecretRedactionFilter(logging.Filter):
    """Mask accidental API keys or tokens before log records are emitted."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
            redacted = redact_secrets(message)
            if redacted != message:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True


def redact_secrets(text: str) -> str:
    """Replace sensitive credential patterns in ``text`` with ``[REDACTED]``."""
    result = text
    for pattern in _SECRET_PATTERNS:
        if pattern.groups == 2:
            result = pattern.sub(lambda m: f"{m.group(1)}=[REDACTED]", result)
        else:
            result = pattern.sub("[REDACTED]", result)
    return result


def setup_logging(
    level: str = "INFO",
    log_file: str | Path | None = None,
) -> logging.Logger:
    """Configure root logging for J.A.R.V.I.S. and return the ``jarvis`` logger."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    redactor = SecretRedactionFilter()

    # Avoid duplicating handlers if setup_logging is called more than once.
    if not any(getattr(h, "_jarvis_console", False) for h in root_logger.handlers):
        console = logging.StreamHandler()
        console.setLevel(numeric_level)
        console.setFormatter(formatter)
        console.addFilter(redactor)
        console._jarvis_console = True  # type: ignore[attr-defined]
        root_logger.addHandler(console)
    else:
        for handler in root_logger.handlers:
            handler.setLevel(numeric_level)

    if log_file:
        path = Path(log_file).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        resolved = str(path.resolve())
        if not any(getattr(h, "_jarvis_file", None) == resolved for h in root_logger.handlers):
            file_handler = logging.FileHandler(path, encoding="utf-8")
            file_handler.setLevel(numeric_level)
            file_handler.setFormatter(formatter)
            file_handler.addFilter(redactor)
            file_handler._jarvis_file = resolved  # type: ignore[attr-defined]
            root_logger.addHandler(file_handler)

    return logging.getLogger("jarvis")
