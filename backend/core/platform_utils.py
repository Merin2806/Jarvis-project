"""Centralized cross-platform detection and OS-aware path helpers."""

from __future__ import annotations

import os
import platform
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from backend.core.exceptions import UnsupportedPlatformError


class OSPlatform(str, Enum):
    """Supported operating system families."""

    WINDOWS = "windows"
    MACOS = "macos"
    LINUX = "linux"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class PlatformInfo:
    """Snapshot of the current host platform."""

    platform: OSPlatform
    system_name: str
    release: str
    machine: str
    python_version: str


def detect_platform(system_name: str | None = None) -> OSPlatform:
    """Map a ``platform.system()`` string to an :class:`OSPlatform` value."""
    raw = (system_name if system_name is not None else platform.system()).strip().lower()
    if raw == "windows":
        return OSPlatform.WINDOWS
    if raw == "darwin":
        return OSPlatform.MACOS
    if raw == "linux":
        return OSPlatform.LINUX
    return OSPlatform.UNKNOWN


def get_platform() -> OSPlatform:
    """Return the normalized current operating system."""
    return detect_platform()


def get_platform_info() -> PlatformInfo:
    """Return detailed metadata about the current host platform."""
    sys_name = platform.system()
    return PlatformInfo(
        platform=detect_platform(sys_name),
        system_name=sys_name,
        release=platform.release(),
        machine=platform.machine(),
        python_version=platform.python_version(),
    )


def is_windows(target: OSPlatform | None = None) -> bool:
    return (target or get_platform()) == OSPlatform.WINDOWS


def is_macos(target: OSPlatform | None = None) -> bool:
    return (target or get_platform()) == OSPlatform.MACOS


def is_linux(target: OSPlatform | None = None) -> bool:
    return (target or get_platform()) == OSPlatform.LINUX


def get_tts_driver(target: OSPlatform | None = None) -> str | None:
    """Return the preferred ``pyttsx3`` driver name for the target platform.

    - Windows: ``sapi5``
    - macOS: ``nsss``
    - Linux / other: ``None`` (let ``pyttsx3`` choose its default supported driver)
    """
    current = target if target is not None else get_platform()
    if current == OSPlatform.WINDOWS:
        return "sapi5"
    if current == OSPlatform.MACOS:
        return "nsss"
    if current == OSPlatform.LINUX:
        return None
    return None


def get_home_dir() -> Path:
    """Return the current user's home directory safely."""
    return Path.home()


_XDG_DIR_VARS = {
    "music": "XDG_MUSIC_DIR",
    "documents": "XDG_DOCUMENTS_DIR",
    "downloads": "XDG_DOWNLOAD_DIR",
    "desktop": "XDG_DESKTOP_DIR",
}

_DEFAULT_SUBDIRS = {
    "music": "Music",
    "documents": "Documents",
    "downloads": "Downloads",
    "desktop": "Desktop",
}


def get_user_dir(
    name: str,
    *,
    target: OSPlatform | None = None,
    env: dict[str, str] | os._Environ[str] | None = None,
) -> Path:
    """Resolve a standard user directory without hardcoded OS paths.

    Supported names: ``home``, ``music``, ``documents``, ``downloads``, ``desktop``.
    """
    key = name.strip().lower()
    if key == "home":
        return Path.home()

    if key not in _DEFAULT_SUBDIRS:
        raise ValueError(f"Unsupported user directory name: {name!r}")

    environ = os.environ if env is None else env
    current = target if target is not None else get_platform()

    if current == OSPlatform.WINDOWS:
        user_profile = environ.get("USERPROFILE")
        base = Path(user_profile) if user_profile else Path.home()
        return base / _DEFAULT_SUBDIRS[key]

    if current == OSPlatform.LINUX:
        xdg_var = _XDG_DIR_VARS[key]
        raw = environ.get(xdg_var)
        if raw:
            return Path(os.path.expandvars(raw)).expanduser()

    return Path.home() / _DEFAULT_SUBDIRS[key]


def require_supported_platform(target: OSPlatform | None = None) -> OSPlatform:
    """Return the platform or raise :class:`UnsupportedPlatformError` if unknown."""
    current = target if target is not None else get_platform()
    if current == OSPlatform.UNKNOWN:
        raise UnsupportedPlatformError(
            f"Unsupported operating system: {platform.system() or 'unknown'}"
        )
    return current
