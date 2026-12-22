"""Cross-platform music discovery and playback."""

from __future__ import annotations

import logging
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from backend.core.exceptions import MusicLibraryError
from backend.core.platform_utils import OSPlatform, get_platform, get_user_dir

logger = logging.getLogger("jarvis.automation.music")

SUPPORTED_AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac", ".wma"}
)


@dataclass(frozen=True)
class MusicPlayResult:
    """Outcome of a music playback attempt."""

    success: bool
    track_path: Path
    track_name: str
    message: str


def _default_open_file(path: Path, platform_target: OSPlatform) -> None:
    if platform_target == OSPlatform.WINDOWS:
        startfile = getattr(os, "startfile", None)
        if startfile is None:
            raise MusicLibraryError("os.startfile is unavailable in this environment.")
        startfile(str(path))
    elif platform_target == OSPlatform.MACOS:
        subprocess.Popen(["open", str(path)])
    elif platform_target == OSPlatform.LINUX:
        subprocess.Popen(["xdg-open", str(path)])
    else:
        raise MusicLibraryError(
            f"Unsupported operating system for media playback: {platform_target.value}"
        )


class MusicPlayer:
    """Discover and play local audio files from a single configured directory."""

    def __init__(
        self,
        *,
        music_dir: Path | str | None = None,
        platform_target: OSPlatform | None = None,
        opener: Callable[[Path, OSPlatform], None] | None = None,
    ) -> None:
        self._platform = platform_target if platform_target is not None else get_platform()
        self._music_dir = (
            Path(music_dir).expanduser()
            if music_dir is not None
            else get_user_dir("music", target=self._platform)
        )
        self._opener = opener or _default_open_file

    @property
    def music_dir(self) -> Path:
        return self._music_dir

    def list_tracks(self, music_dir: Path | str | None = None) -> list[Path]:
        """Return playable audio files directly inside the configured music directory."""
        directory = Path(music_dir).expanduser() if music_dir is not None else self._music_dir
        if not directory.exists():
            raise MusicLibraryError(
                f"Music directory does not exist: {directory}. "
                "Set JARVIS_MUSIC_DIR in your .env file to a valid folder."
            )
        if not directory.is_dir():
            raise MusicLibraryError(f"Configured music path is not a directory: {directory}")

        tracks = [
            entry
            for entry in sorted(directory.iterdir(), key=lambda p: p.name.lower())
            if entry.is_file()
            and not entry.name.startswith(".")
            and entry.suffix.lower() in SUPPORTED_AUDIO_EXTENSIONS
        ]
        return tracks

    def play(
        self,
        track_name: str | None = None,
        *,
        music_dir: Path | str | None = None,
    ) -> MusicPlayResult:
        """Open the first playable track (or one matching ``track_name``)."""
        tracks = self.list_tracks(music_dir=music_dir)
        if not tracks:
            directory = Path(music_dir).expanduser() if music_dir is not None else self._music_dir
            supported = ", ".join(sorted(SUPPORTED_AUDIO_EXTENSIONS))
            raise MusicLibraryError(
                f"No playable audio files found in {directory}. Supported formats: {supported}"
            )

        selected: Path | None = None
        if track_name:
            needle = track_name.strip().lower()
            for track in tracks:
                if needle in track.stem.lower() or needle in track.name.lower():
                    selected = track
                    break
            if selected is None:
                raise MusicLibraryError(
                    f"No track matching '{track_name}' was found in your music directory."
                )
        else:
            selected = tracks[0]

        try:
            self._opener(selected, self._platform)
        except MusicLibraryError:
            raise
        except Exception as exc:
            raise MusicLibraryError(
                f"Failed to play '{selected.name}': {exc}",
                cause=exc,
            ) from exc

        logger.info("Playing track: %s", selected)
        return MusicPlayResult(
            success=True,
            track_path=selected,
            track_name=selected.stem,
            message=f"Playing {selected.stem}.",
        )
