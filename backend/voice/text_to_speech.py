"""Cross-platform text-to-speech service powered by pyttsx3.

Notes on voice availability:
- Exact system voices differ across macOS (``nsss``), Windows (``sapi5``), and
  Linux (e.g., ``espeak`` / ``espeak-ng``).
- Automatic selection prefers a natural-sounding British male English voice
  (such as *Daniel* on macOS or *George* on Windows) when installed, then falls
  back to any British English voice, any English voice, or the first available
  system voice.
- Never imports Windows-only packages such as ``comtypes`` or ``win32com`` on
  non-Windows platforms.
"""

from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass
from typing import Any, Callable

from backend.core.exceptions import TTSError, TTSInitializationError
from backend.core.platform_utils import OSPlatform, get_platform, get_tts_driver

logger = logging.getLogger("jarvis.tts")

DEFAULT_TTS_RATE = 170
DEFAULT_TTS_VOLUME = 1.0

# Ordered voice matching hints (platform-aware).
_MACOS_PREFERRED_VOICES = ("daniel", "arthur", "oliver", "malcolm", "gordon")
_WINDOWS_PREFERRED_VOICES = ("george", "daniel", "david", "mark")
_GENERIC_BRITISH_HINTS = ("en-gb", "en_gb", "british", "united kingdom", "uk english", "great britain")
_GENERIC_ENGLISH_HINTS = ("en-us", "en_us", "en-in", "en_in", "en-au", "en_au", "english", "en_")


@dataclass(frozen=True)
class VoiceInfo:
    """Metadata describing an installed system TTS voice."""

    id: str
    name: str
    languages: tuple[str, ...] = ()
    gender: str | None = None


def _normalize_languages(raw_languages: Any) -> tuple[str, ...]:
    if not raw_languages:
        return ()
    result: list[str] = []
    for item in raw_languages:
        if isinstance(item, bytes):
            result.append(item.decode("utf-8", errors="ignore").lower())
        else:
            result.append(str(item).lower())
    return tuple(result)


def _select_best_voice(
    voices: list[VoiceInfo],
    *,
    preferred_voice: str | None = None,
    platform_target: OSPlatform | None = None,
) -> VoiceInfo | None:
    """Select the most suitable voice from ``voices``.

    Priority:
    1. Explicit ``preferred_voice`` matching ID or name (exact, then substring).
    2. Platform-preferred British male voice names.
    3. Any British English voice.
    4. Any English voice.
    5. First available voice.
    """
    if not voices:
        return None

    if preferred_voice:
        needle = preferred_voice.strip().lower()
        for v in voices:
            if v.id.lower() == needle or v.name.lower() == needle:
                return v
        for v in voices:
            if needle in v.id.lower() or needle in v.name.lower():
                return v
        logger.warning(
            "Configured TTS voice %r not found among %d system voices; using automatic selection.",
            preferred_voice,
            len(voices),
        )

    current = platform_target if platform_target is not None else get_platform()
    platform_names = (
        _MACOS_PREFERRED_VOICES
        if current == OSPlatform.MACOS
        else _WINDOWS_PREFERRED_VOICES
        if current == OSPlatform.WINDOWS
        else _MACOS_PREFERRED_VOICES + _WINDOWS_PREFERRED_VOICES
    )

    for candidate_name in platform_names:
        for v in voices:
            if candidate_name in v.name.lower() or candidate_name in v.id.lower():
                return v

    for v in voices:
        haystack = f"{v.name} {v.id} {' '.join(v.languages)}".lower()
        if any(hint in haystack for hint in _GENERIC_BRITISH_HINTS):
            return v

    for v in voices:
        haystack = f"{v.name} {v.id} {' '.join(v.languages)}".lower()
        if any(hint in haystack for hint in _GENERIC_ENGLISH_HINTS):
            return v

    return voices[0]


def _default_engine_factory(driver: str | None) -> Any:
    try:
        import pyttsx3
    except ImportError as exc:
        raise TTSInitializationError(
            "pyttsx3 is not installed. Install it with: pip install pyttsx3",
            cause=exc,
        ) from exc

    if driver:
        return pyttsx3.init(driver)
    return pyttsx3.init()


class TextToSpeechService:
    """Thread-safe, reusable cross-platform TTS service."""

    def __init__(
        self,
        *,
        rate: int = DEFAULT_TTS_RATE,
        volume: float = DEFAULT_TTS_VOLUME,
        voice: str | None = None,
        driver: str | None = None,
        platform_target: OSPlatform | None = None,
        engine_factory: Callable[[str | None], Any] | None = None,
    ) -> None:
        self._rate = int(rate)
        self._volume = max(0.0, min(1.0, float(volume)))
        self._preferred_voice = voice
        self._platform = platform_target if platform_target is not None else get_platform()
        self._driver = driver if driver else get_tts_driver(self._platform)
        self._engine_factory = engine_factory or _default_engine_factory

        self._engine: Any | None = None
        self._selected_voice: VoiceInfo | None = None
        self._lock = threading.RLock()
        self._stop_requested = False
        self._is_speaking = False
        self._speech_queue: queue.Queue[str | None] = queue.Queue()
        self._worker_thread: threading.Thread | None = None
        self._on_state_change: Callable[[bool, str], None] | None = None

    def set_state_callback(self, callback: Callable[[bool, str], None] | None) -> None:
        """Optional hook called with ``(speaking, text)`` when speech begins/ends."""
        self._on_state_change = callback

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking

    @property
    def rate(self) -> int:
        return self._rate

    @property
    def volume(self) -> float:
        return self._volume

    @property
    def driver(self) -> str | None:
        return self._driver

    @property
    def selected_voice(self) -> VoiceInfo | None:
        return self._selected_voice

    @property
    def is_initialized(self) -> bool:
        return self._engine is not None

    def initialize(self) -> None:
        """Lazily initialize and configure the underlying TTS engine once."""
        with self._lock:
            if self._engine is not None:
                return
            try:
                logger.info(
                    "Initializing TTS engine (platform=%s, driver=%s)",
                    self._platform.value,
                    self._driver or "default",
                )
                engine = self._engine_factory(self._driver)
            except TTSInitializationError:
                raise
            except Exception as exc:
                raise TTSInitializationError(
                    f"Failed to initialize TTS engine (driver={self._driver or 'default'}): {exc}",
                    cause=exc,
                ) from exc

            self._engine = engine
            self._apply_properties()

    def _read_voices(self) -> list[VoiceInfo]:
        if self._engine is None:
            return []
        try:
            raw_voices = self._engine.getProperty("voices") or []
        except Exception as exc:
            logger.warning("Unable to enumerate system TTS voices: %s", exc)
            return []

        parsed: list[VoiceInfo] = []
        for raw in raw_voices:
            parsed.append(
                VoiceInfo(
                    id=str(getattr(raw, "id", "")),
                    name=str(getattr(raw, "name", "")),
                    languages=_normalize_languages(getattr(raw, "languages", ())),
                    gender=getattr(raw, "gender", None),
                )
            )
        return parsed

    def _apply_properties(self) -> None:
        if self._engine is None:
            return
        try:
            voices = self._read_voices()
            chosen = _select_best_voice(
                voices,
                preferred_voice=self._preferred_voice,
                platform_target=self._platform,
            )
            if chosen is not None:
                self._engine.setProperty("voice", chosen.id)
                self._selected_voice = chosen
                logger.info("Selected TTS voice: %s (%s)", chosen.name, chosen.id)
            else:
                self._selected_voice = None
                logger.warning("No system TTS voices reported; using engine default.")

            self._engine.setProperty("rate", self._rate)
            self._engine.setProperty("volume", self._volume)
        except Exception as exc:
            logger.warning("Failed to apply one or more TTS properties: %s", exc)

    def list_voices(self) -> list[VoiceInfo]:
        """Return all available system TTS voices."""
        with self._lock:
            self.initialize()
            return self._read_voices()

    def update_settings(
        self,
        *,
        rate: int | None = None,
        volume: float | None = None,
        voice: str | None = None,
    ) -> None:
        """Update speech rate, volume, and/or preferred voice without recreating the engine."""
        with self._lock:
            if rate is not None:
                self._rate = int(rate)
            if volume is not None:
                self._volume = max(0.0, min(1.0, float(volume)))
            if voice is not None:
                self._preferred_voice = voice.strip() or None
            if self._engine is not None:
                self._apply_properties()

    def speak(self, text: str) -> None:
        """Speak ``text`` synchronously using the reusable engine."""
        cleaned = (text or "").strip()
        if not cleaned:
            return

        with self._lock:
            self.initialize()
            self._stop_requested = False
            self._is_speaking = True
            if self._on_state_change:
                self._on_state_change(True, cleaned)
            try:
                self._engine.say(cleaned)
                self._engine.runAndWait()
            except Exception as exc:
                raise TTSError(f"Error during speech synthesis: {exc}", cause=exc) from exc
            finally:
                self._is_speaking = False
                if self._on_state_change:
                    self._on_state_change(False, cleaned)

    def _ensure_worker(self) -> None:
        if self._worker_thread and self._worker_thread.is_alive():
            return
        self._worker_thread = threading.Thread(
            target=self._worker_loop,
            name="jarvis-tts-worker",
            daemon=True,
        )
        self._worker_thread.start()

    def _worker_loop(self) -> None:
        while True:
            item = self._speech_queue.get()
            if item is None:
                self._speech_queue.task_done()
                break
            try:
                if not self._stop_requested:
                    self.speak(item)
            except Exception as exc:
                logger.error("Queued TTS playback error: %s", exc)
            finally:
                self._speech_queue.task_done()

    def enqueue(self, text: str) -> None:
        """Queue speech so utterances play sequentially without overlapping."""
        cleaned = (text or "").strip()
        if not cleaned:
            return
        self._stop_requested = False
        self._ensure_worker()
        self._speech_queue.put(cleaned)

    def wait_until_done(self, timeout: float | None = None) -> None:
        """Wait for queued utterances to finish."""
        if timeout is None:
            self._speech_queue.join()
            return
        import time

        deadline = time.monotonic() + timeout
        while self._speech_queue.unfinished_tasks > 0 and time.monotonic() < deadline:
            time.sleep(0.05)

    def clear_queue(self) -> None:
        """Discard any pending queued utterances."""
        while True:
            try:
                self._speech_queue.get_nowait()
                self._speech_queue.task_done()
            except queue.Empty:
                break

    def interrupt(self) -> None:
        """Stop active speech and flush queued utterances (barge-in support)."""
        self._stop_requested = True
        self.clear_queue()
        self.stop()

    def stop(self) -> None:
        """Stop active speech output if the engine is currently running."""
        self._stop_requested = True
        engine = self._engine
        if engine is None:
            return
        try:
            engine.stop()
        except Exception as exc:
            logger.warning("Error stopping TTS engine: %s", exc)

    @property
    def stop_requested(self) -> bool:
        return self._stop_requested

    def shutdown(self) -> None:
        """Stop and release the underlying TTS engine cleanly."""
        self.interrupt()
        if self._worker_thread and self._worker_thread.is_alive():
            self._speech_queue.put(None)
            self._worker_thread.join(timeout=2.0)
            self._worker_thread = None
        with self._lock:
            if self._engine is not None:
                try:
                    self._engine.stop()
                except Exception:
                    pass
                self._engine = None
                self._selected_voice = None
