"""Cross-platform application launcher and safe URL opener."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping
from urllib.parse import urlparse

from backend.core.exceptions import ApplicationNotFoundError
from backend.core.platform_utils import OSPlatform, get_platform

logger = logging.getLogger("jarvis.automation.apps")


@dataclass(frozen=True)
class LaunchResult:
    """Outcome of an application launch or URL open operation."""

    success: bool
    app_name: str
    message: str
    target: str | None = None


# Canonical application aliases mapped to platform-specific lookup hints.
_CANONICAL_ALIASES: dict[str, str] = {
    "chrome": "google chrome",
    "google chrome": "google chrome",
    "browser": "default browser",
    "default browser": "default browser",
    "vscode": "visual studio code",
    "vs code": "visual studio code",
    "v s code": "visual studio code",
    "code": "visual studio code",
    "visual studio code": "visual studio code",
}

_MACOS_APP_NAMES: dict[str, str] = {
    "google chrome": "Google Chrome",
    "visual studio code": "Visual Studio Code",
}

_LINUX_EXECUTABLES: dict[str, tuple[str, ...]] = {
    "google chrome": ("google-chrome", "chromium", "chromium-browser"),
    "visual studio code": ("code",),
}

_WINDOWS_EXECUTABLES: dict[str, tuple[str, ...]] = {
    "google chrome": ("chrome.exe", "chrome"),
    "visual studio code": ("Code.exe", "code.cmd", "code"),
}


def _windows_candidate_paths(canonical: str, env: Mapping[str, str]) -> list[Path]:
    local_app_data = env.get("LOCALAPPDATA")
    program_files = env.get("PROGRAMFILES")
    program_files_x86 = env.get("PROGRAMFILES(X86)")
    candidates: list[Path] = []

    if canonical == "visual studio code":
        if local_app_data:
            candidates.append(Path(local_app_data) / "Programs" / "Microsoft VS Code" / "Code.exe")
        if program_files:
            candidates.append(Path(program_files) / "Microsoft VS Code" / "Code.exe")
    elif canonical == "google chrome":
        if program_files:
            candidates.append(Path(program_files) / "Google" / "Chrome" / "Application" / "chrome.exe")
        if program_files_x86:
            candidates.append(Path(program_files_x86) / "Google" / "Chrome" / "Application" / "chrome.exe")
        if local_app_data:
            candidates.append(Path(local_app_data) / "Google" / "Chrome" / "Application" / "chrome.exe")

    return candidates


def _macos_app_bundle_exists(app_name: str, home: Path | None = None) -> bool:
    user_home = home or Path.home()
    bundle = f"{app_name}.app"
    search_dirs = (
        Path("/Applications"),
        Path("/System/Applications"),
        user_home / "Applications",
    )
    return any((directory / bundle).exists() for directory in search_dirs)


def validate_url(url: str) -> str:
    """Ensure ``url`` is an absolute ``http`` or ``https`` URL."""
    cleaned = (url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Only valid http:// or https:// URLs are allowed, got {url!r}")
    return cleaned


class ApplicationLauncher:
    """Launch desktop applications and web URLs safely across macOS, Windows, and Linux."""

    def __init__(
        self,
        *,
        app_paths: Mapping[str, str] | None = None,
        platform_target: OSPlatform | None = None,
        env: Mapping[str, str] | None = None,
        runner: Callable[[list[str]], object] | None = None,
        which: Callable[[str], str | None] | None = None,
        url_opener: Callable[[str], bool] | None = None,
        exists: Callable[[Path], bool] | None = None,
        macos_bundle_check: Callable[[str], bool] | None = None,
    ) -> None:
        self._platform = platform_target if platform_target is not None else get_platform()
        self._env = os.environ if env is None else env
        self._runner = runner or (lambda cmd: subprocess.Popen(cmd))
        self._which = which or shutil.which
        self._url_opener = url_opener or webbrowser.open
        self._exists = exists or (lambda p: p.exists())
        self._macos_bundle_check = macos_bundle_check or _macos_app_bundle_exists

        self._app_paths: dict[str, str] = {}
        if app_paths:
            for key, value in app_paths.items():
                canonical = self.normalize_name(key)
                if value.strip():
                    self._app_paths[canonical] = value.strip()

    @staticmethod
    def normalize_name(name: str) -> str:
        cleaned = " ".join((name or "").strip().lower().split())
        return _CANONICAL_ALIASES.get(cleaned, cleaned)

    def list_supported_apps(self) -> list[str]:
        """Return canonical names of built-in and configured applications."""
        built_in = {"google chrome", "default browser", "visual studio code"}
        return sorted(built_in | set(self._app_paths.keys()))

    def resolve_app_command(self, app_name: str) -> list[str]:
        """Resolve ``app_name`` to an OS command list without executing it."""
        canonical = self.normalize_name(app_name)
        if not canonical:
            raise ApplicationNotFoundError("Application name cannot be empty.")

        # 1. Explicit user-configured path takes priority.
        if canonical in self._app_paths:
            configured = Path(self._app_paths[canonical]).expanduser()
            if not self._exists(configured):
                raise ApplicationNotFoundError(
                    f"Configured path for '{app_name}' does not exist: {configured}"
                )
            if self._platform == OSPlatform.MACOS and configured.suffix == ".app":
                return ["open", "-a", str(configured)]
            return [str(configured)]

        # 2. Platform-specific resolution.
        if self._platform == OSPlatform.MACOS:
            mac_name = _MACOS_APP_NAMES.get(canonical, app_name.strip())
            if self._macos_bundle_check(mac_name):
                return ["open", "-a", mac_name]
            found = self._which(canonical) or self._which(app_name.strip())
            if found:
                return [found]
            raise ApplicationNotFoundError(
                f"Application '{mac_name}' was not found in /Applications or PATH."
            )

        if self._platform == OSPlatform.WINDOWS:
            for exe_name in _WINDOWS_EXECUTABLES.get(canonical, (app_name.strip(),)):
                found = self._which(exe_name)
                if found:
                    return [found]
            for candidate in _windows_candidate_paths(canonical, self._env):
                if self._exists(candidate):
                    return [str(candidate)]
            raise ApplicationNotFoundError(
                f"Application '{canonical}' was not found on Windows. "
                "You can set its path in JARVIS_APP_PATHS."
            )

        if self._platform == OSPlatform.LINUX:
            for exe_name in _LINUX_EXECUTABLES.get(canonical, (canonical,)):
                found = self._which(exe_name)
                if found:
                    return [found]
            raise ApplicationNotFoundError(
                f"Application '{canonical}' was not found in PATH on Linux."
            )

        raise ApplicationNotFoundError(
            f"Cannot resolve '{canonical}' on unsupported platform '{self._platform.value}'."
        )

    def open_url(self, url: str) -> LaunchResult:
        """Validate and open a web URL in the system default browser."""
        safe_url = validate_url(url)
        try:
            self._url_opener(safe_url)
        except Exception as exc:
            raise ApplicationNotFoundError(
                f"Failed to open URL '{safe_url}': {exc}",
                cause=exc,
            ) from exc
        logger.info("Opened URL: %s", safe_url)
        return LaunchResult(
            success=True,
            app_name="default browser",
            message=f"Opened {safe_url}",
            target=safe_url,
        )

    def launch(self, app_name: str) -> LaunchResult:
        """Launch a desktop application or default browser."""
        canonical = self.normalize_name(app_name)
        if canonical == "default browser":
            return self.open_url("https://www.google.com")

        command = self.resolve_app_command(canonical)
        try:
            self._runner(command)
        except Exception as exc:
            raise ApplicationNotFoundError(
                f"Failed to launch '{canonical}': {exc}",
                cause=exc,
            ) from exc

        logger.info("Launched '%s' via command: %s", canonical, command)
        return LaunchResult(
            success=True,
            app_name=canonical,
            message=f"Opening {canonical.title() if canonical != 'visual studio code' else 'Visual Studio Code'}.",
            target=" ".join(command),
        )
