"""Configurable wake-word detection subsystem.

Uses ``openWakeWord`` when installed and compatible. If ``openWakeWord`` is not
installed, this module honestly reports ``available=False`` and provides a clean
interface/fallback rather than pretending text matching is acoustic wake-word
detection.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable

logger = logging.getLogger("jarvis.voice.wake_word")


@dataclass(frozen=True)
class WakeWordStatus:
    """Runtime status of the wake-word subsystem."""

    enabled: bool
    wake_word: str
    backend: str
    available: bool
    running: bool
    message: str


class BaseWakeWordDetector(ABC):
    """Abstract interface for acoustic wake-word detectors."""

    backend_name: str

    @abstractmethod
    def is_available(self) -> tuple[bool, str]:
        """Return whether the wake-word backend and model dependencies are installed."""

    @abstractmethod
    def start(self, on_detected: Callable[[str], None]) -> bool:
        """Start non-blocking background monitoring."""

    @abstractmethod
    def stop(self) -> None:
        """Stop background monitoring safely."""


class OpenWakeWordDetector(BaseWakeWordDetector):
    """Acoustic wake-word detector backed by ``openWakeWord``."""

    backend_name = "openwakeword"

    def __init__(
        self,
        wake_word: str = "hey jarvis",
        *,
        threshold: float = 0.5,
        cooldown_seconds: float = 3.0,
        sample_rate: int = 16000,
        chunk_samples: int = 1280,
    ) -> None:
        self._wake_word = wake_word.strip().lower()
        self._threshold = threshold
        self._cooldown_seconds = cooldown_seconds
        self._sample_rate = sample_rate
        self._chunk_samples = chunk_samples
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_trigger = 0.0

    def is_available(self) -> tuple[bool, str]:
        missing = [
            pkg
            for pkg in ("numpy", "openwakeword", "sounddevice")
            if importlib.util.find_spec(pkg) is None
        ]
        if missing:
            return (
                False,
                f"openWakeWord acoustic monitoring requires optional packages ({', '.join(missing)}). "
                "Text/push-to-talk input remains active.",
            )
        return True, f"openWakeWord ready for '{self._wake_word}'."

    def start(self, on_detected: Callable[[str], None]) -> bool:
        available, reason = self.is_available()
        if not available:
            logger.warning("Wake-word monitoring unavailable: %s", reason)
            return False

        if self._thread and self._thread.is_alive():
            return True

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            args=(on_detected,),
            name="jarvis-wake-word",
            daemon=True,
        )
        self._thread.start()
        return True

    def _run_loop(self, on_detected: Callable[[str], None]) -> None:
        np = importlib.import_module("numpy")
        sd = importlib.import_module("sounddevice")
        model_cls = importlib.import_module("openwakeword.model").Model

        model_key = self._wake_word.replace(" ", "_")
        try:
            model = model_cls(wakeword_models=[model_key], inference_framework="onnx")
        except Exception as exc:
            logger.error("Failed to load openWakeWord model '%s': %s", model_key, exc)
            return

        logger.info("Wake-word listener started for '%s'.", self._wake_word)
        try:
            with sd.InputStream(
                samplerate=self._sample_rate,
                channels=1,
                dtype="int16",
                blocksize=self._chunk_samples,
            ) as stream:
                while not self._stop_event.is_set():
                    data, _overflowed = stream.read(self._chunk_samples)
                    audio_chunk = np.squeeze(data)
                    scores = model.predict(audio_chunk)
                    best_score = max(scores.values(), default=0.0)
                    now = time.monotonic()
                    if best_score >= self._threshold and (now - self._last_trigger) >= self._cooldown_seconds:
                        self._last_trigger = now
                        logger.info("Wake word detected (score=%.2f).", best_score)
                        try:
                            on_detected(self._wake_word)
                        except Exception as cb_exc:
                            logger.error("Wake-word callback error: %s", cb_exc)
        except Exception as exc:
            logger.error("Wake-word microphone stream error: %s", exc)
        finally:
            logger.info("Wake-word listener stopped.")

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None


class WakeWordManager:
    """High-level controller for enabling, disabling, and reporting wake-word state."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        wake_word: str = "hey jarvis",
        detector: BaseWakeWordDetector | None = None,
    ) -> None:
        self._enabled = enabled
        self._wake_word = wake_word.strip().lower()
        self._detector = detector or OpenWakeWordDetector(wake_word=self._wake_word)
        self._running = False
        self._on_detected: Callable[[str], None] | None = None

    def set_callback(self, on_detected: Callable[[str], None]) -> None:
        self._on_detected = on_detected

    def start(self) -> WakeWordStatus:
        if not self._enabled:
            return self.status()
        available, reason = self._detector.is_available()
        if not available:
            self._running = False
            return WakeWordStatus(
                enabled=self._enabled,
                wake_word=self._wake_word,
                backend=self._detector.backend_name,
                available=False,
                running=False,
                message=reason,
            )
        callback = self._on_detected or (lambda _ww: None)
        started = self._detector.start(callback)
        self._running = started
        return self.status()

    def stop(self) -> WakeWordStatus:
        self._detector.stop()
        self._running = False
        return self.status()

    def configure(self, *, enabled: bool | None = None, wake_word: str | None = None) -> WakeWordStatus:
        was_running = self._running
        if was_running:
            self.stop()
        if wake_word is not None and wake_word.strip():
            self._wake_word = wake_word.strip().lower()
            self._detector = OpenWakeWordDetector(wake_word=self._wake_word)
        if enabled is not None:
            self._enabled = enabled
        if self._enabled:
            return self.start()
        return self.status()

    def status(self) -> WakeWordStatus:
        available, reason = self._detector.is_available()
        if not self._enabled:
            msg = "Wake-word monitoring is disabled."
        elif not available:
            msg = reason
        elif self._running:
            msg = f"Monitoring for '{self._wake_word}'."
        else:
            msg = "Wake-word enabled but not currently running."
        return WakeWordStatus(
            enabled=self._enabled,
            wake_word=self._wake_word,
            backend=self._detector.backend_name,
            available=available,
            running=self._running,
            message=msg,
        )
