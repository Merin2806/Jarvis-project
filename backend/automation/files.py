"""Safe, scoped file operations for J.A.R.V.I.S."""

from __future__ import annotations

import logging
from pathlib import Path

from backend.core.exceptions import JarvisError

logger = logging.getLogger("jarvis.automation.files")


def resolve_safe_path(raw_path: str, *, allowed_roots: tuple[Path, ...] | None = None) -> Path:
    """Resolve ``raw_path`` and optionally ensure it resides inside ``allowed_roots``."""
    candidate = Path(raw_path).expanduser().resolve()
    if allowed_roots:
        resolved_roots = [root.expanduser().resolve() for root in allowed_roots]
        if not any(candidate == root or root in candidate.parents for root in resolved_roots):
            raise JarvisError(
                f"Access denied: '{candidate}' is outside allowed directories."
            )
    return candidate


def list_directory(raw_path: str, *, allowed_roots: tuple[Path, ...] | None = None) -> list[str]:
    """List non-hidden entries inside a validated directory."""
    target = resolve_safe_path(raw_path, allowed_roots=allowed_roots)
    if not target.exists():
        raise JarvisError(f"Directory does not exist: {target}")
    if not target.is_dir():
        raise JarvisError(f"Path is not a directory: {target}")
    return sorted(entry.name for entry in target.iterdir() if not entry.name.startswith("."))


def delete_file_safely(
    raw_path: str,
    *,
    allowed_roots: tuple[Path, ...] | None = None,
) -> str:
    """Delete a single regular file (must only be invoked after explicit user confirmation)."""
    target = resolve_safe_path(raw_path, allowed_roots=allowed_roots)
    if not target.exists():
        raise JarvisError(f"File does not exist: {target}")
    if not target.is_file():
        raise JarvisError(f"Refusing to delete non-file path: {target}")
    target.unlink()
    logger.info("Deleted confirmed file: %s", target)
    return f"Deleted file: {target.name}"
