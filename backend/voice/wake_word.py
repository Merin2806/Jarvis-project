"""Configurable, provider-independent wake-word detection subsystem.

Uses ``openWakeWord`` with ONNX Runtime (``inference_framework='onnx'``) when
installed so it works on Apple Silicon macOS (where ``tflite-runtime`` is not
available) as well as Windows 10/11 and Linux.

If ``openwakeword`` or the requested model is unavailable, this module honestly
reports ``available=False`` and never pretends text matching is acoustic wake-word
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
from pathlib import Path
from typing import Any, Callable

from backend.voice.audio_manager import AudioManager

logger = logging.getLogger("jarvis.voice.wake_word")

# Known pretrained model keys published by openWakeWord.
KNOWN_PRETRAINED_MODELS: tuple[str, ...] = (
    "hey_jarvis",
    "alexa",
    "hey_mycroft",
    "hey_rhasspy",
)


@dataclass(frozen=True)
class WakeWordStatus:
    """Runtime status snapshot of the wake-word subsystem."""

    enabled: bool
    wake_word: str
    backend: str
    model: str
    threshold: float
    mic_index: int | None
    available: bool
    initialized: bool
    running: bool
    paused: bool
    message: str


class BaseWakeWordDetector(ABC):
    """Abstract interface for acoustic wake-word detectors."""

    backend_name: str

    @abstractmethod
    def initialize(self) -> tuple[bool, str]:
        """Load model/resources and report readiness."""

    @abstractmethod
    def is_available(self) -> tuple[bool, str]:
        """Return whether runtime dependencies are installed."""

    @abstractmethod
    def start(self, on_detected: Callable[[str, float], None]) -> bool:
        """Start non-blocking background monitoring."""

    @abstractmethod
    def stop(self) -> None:
        """Stop monitoring and release audio stream cleanly."""

    @abstractmethod
    def detect(self, audio_chunk: Any) -> float:
        """Score a single PCM16 audio chunk; return confidence in [0.0, 1.0]."""

    @abstractmethod
    def reset(self) -> None:
        """Clear internal detector buffers/history to prevent duplicate triggers."""

    @abstractmethod
    def get_status(self) -> dict[str, Any]:
        """Return provider-specific diagnostics."""


class OpenWakeWordDetector(BaseWakeWordDetector):
    """Acoustic wake-word detector backed by ``openWakeWord`` (ONNX Runtime)."""

    backend_name = "openwakeword"

    def __init__(
        self,
        wake_word: str = "hey_jarvis",
        *,
        model_path: str | None = None,
        threshold: float = 0.5,
        cooldown_seconds: float = 3.0,
        sample_rate: int = 16000,
        chunk_samples: int = 1280,
        mic_index: int | None = None,
        audio_manager: AudioManager | None = None,
    ) -> None:
        self._wake_word = wake_word.strip().lower().replace(" ", "_")
        self._model_path = (model_path or "").strip() or None
        self._threshold = max(0.05, min(0.99, float(threshold)))
        self._cooldown_seconds = max(0.5, float(cooldown_seconds))
        self._sample_rate = sample_rate
        self._chunk_samples = chunk_samples
        self._mic_index = mic_index
        self._audio_manager = audio_manager

        self._model: Any = None
        self._initialized = False
        self._last_error: str | None = None
        self._stop_event = threading.Event()
        self._paused_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_trigger = 0.0

    @property
    def model_label(self) -> str:
        return self._model_path or self._wake_word

    def is_available(self) -> tuple[bool, str]:
        missing = [
            pkg
            for pkg in ("numpy", "openwakeword", "sounddevice", "onnxruntime")
            if importlib.util.find_spec(pkg) is None
        ]
        if missing:
            return (
                False,
                f"openWakeWord acoustic monitoring requires optional package(s): {', '.join(missing)}. "
                "Install with: pip install openwakeword (and restart). Push-to-talk & text remain active.",
            )
        if self._model_path and not Path(self._model_path).expanduser().exists():
            return False, f"Custom wake-word model file not found: {self._model_path}"
        return True, f"openWakeWord dependencies ready (model='{self.model_label}', onnx)."

    def initialize(self) -> tuple[bool, str]:
        available, reason = self.is_available()
        if not available:
            self._initialized = False
            self._last_error = reason
            return False, reason

        try:
            model_cls = importlib.import_module("openwakeword.model").Model
            target = (
                [str(Path(self._model_path).expanduser())]
                if self._model_path
                else [self._wake_word]
            )
            self._model = model_cls(
                wakeword_models=target,
                inference_framework="onnx",
            )
            self._initialized = True
            self._last_error = None
            logger.info("Initialized openWakeWord model '%s' (threshold=%.2f).", self.model_label, self._threshold)
            return True, f"Model '{self.model_label}' loaded successfully."
        except Exception as exc:
            self._initialized = False
            self._last_error = f"Failed to initialize openWakeWord model '{self.model_label}': {exc}"
            logger.error(self._last_error)
            return False, self._last_error

    def detect(self, audio_chunk: Any) -> float:
        if not self._initialized or self._model is None:
            return 0.0
        scores = self._model.predict(audio_chunk)
        return float(max(scores.values(), default=0.0))

    def reset(self) -> None:
        if self._model is not None and hasattr(self._model, "reset"):
            try:
                self._model.reset()
            except Exception:
                pass
        self._last_trigger = 0.0

    def pause(self) -> None:
        self._paused_event.set()

    def resume(self) -> None:
        self.reset()
        self._paused_event.clear()

    def start(self, on_detected: Callable[[str, float], None]) -> bool:
        if not self._initialized:
            ok, _reason = self.initialize()
            if not ok:
                return False

        if self._thread and self._thread.is_alive():
            return True

        self._stop_event.clear()
        self._paused_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            args=(on_detected,),
            name="jarvis-wake-word",
            daemon=True,
        )
        self._thread.start()
        return True

    def _run_loop(self, on_detected: Callable[[str, float], None]) -> None:
        np = importlib.import_module("numpy")
        sd = importlib.import_module("sounddevice")

        logger.info("Wake-word listener started for '%s'.", self.model_label)
        try:
            while not self._stop_event.is_set():
                if self._paused_event.is_set():
                    time.sleep(0.08)
                    continue

                if self._audio_manager is not None:
                    with self._audio_manager.acquire_microphone("wake_word", blocking=False) as got_mic:
                        if not got_mic:
                            time.sleep(0.1)
                            continue
                        self._stream_until_paused_or_stopped(np, sd, on_detected)
                else:
                    self._stream_until_paused_or_stopped(np, sd, on_detected)
        except Exception as exc:
            self._last_error = f"Wake-word microphone stream error: {exc}"
            logger.error(self._last_error)
        finally:
            logger.info("Wake-word listener stopped.")

    def _stream_until_paused_or_stopped(
        self,
        np: Any,
        sd: Any,
        on_detected: Callable[[str, float], None],
    ) -> None:
        stream_kwargs: dict[str, Any] = {
            "samplerate": self._sample_rate,
            "channels": 1,
            "dtype": "int16",
            "blocksize": self._chunk_samples,
        }
        if self._mic_index is not None:
            stream_kwargs["device"] = self._mic_index

        with sd.InputStream(**stream_kwargs) as stream:
            while not self._stop_event.is_set() and not self._paused_event.is_set():
                data, _overflowed = stream.read(self._chunk_samples)
                audio_chunk = np.squeeze(data)
                score = self.detect(audio_chunk)
                now = time.monotonic()
                if score >= self._threshold and (now - self._last_trigger) >= self._cooldown_seconds:
                    self._last_trigger = now
                    logger.info("Wake word '%s' detected (score=%.2f).", self._wake_word, score)
                    # Release mic before invoking callback so STT can capture immediately.
                    self.reset()
                    self._paused_event.set()
                    threading.Thread(
                        target=self._safe_callback,
                        args=(on_detected, score),
                        daemon=True,
                    ).start()
                    break

    def _safe_callback(self, on_detected: Callable[[str, float], None], score: float) -> None:
        try:
            on_detected(self._wake_word.replace("_", " "), score)
        except Exception as exc:
            logger.error("Wake-word callback error: %s", exc)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.5)
        self._thread = None

    def get_status(self) -> dict[str, Any]:
        return {
            "backend": self.backend_name,
            "model": self.model_label,
            "threshold": self._threshold,
            "initialized": self._initialized,
            "paused": self._paused_event.is_set(),
            "last_error": self._last_error,
        }


class WakeWordManager:
    """High-level controller for enabling, pausing, resuming, and reporting wake-word state."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        wake_word: str = "hey_jarvis",
        model_path: str | None = None,
        threshold: float = 0.5,
        activation_timeout: float = 8.0,
        mic_index: int | None = None,
        audio_manager: AudioManager | None = None,
        detector: BaseWakeWordDetector | None = None,
    ) -> None:
        self._enabled = enabled
        self._wake_word = wake_word.strip().lower().replace(" ", "_")
        self._model_path = model_path
        self._threshold = max(0.05, min(0.99, float(threshold)))
        self._activation_timeout = max(2.0, float(activation_timeout))
        self._mic_index = mic_index
        self._audio_manager = audio_manager
        self._detector = detector or self._build_default_detector()
        self._running = False
        self._paused = False
        self._on_detected: Callable[[str], None] | None = None

    def _build_default_detector(self) -> OpenWakeWordDetector:
        return OpenWakeWordDetector(
            wake_word=self._wake_word,
            model_path=self._model_path,
            threshold=self._threshold,
            mic_index=self._mic_index,
            audio_manager=self._audio_manager,
        )

    @property
    def activation_timeout(self) -> float:
        return self._activation_timeout

    def set_callback(self, on_detected: Callable[[str], None]) -> None:
        self._on_detected = on_detected

    def start(self) -> WakeWordStatus:
        if not self._enabled:
            return self.status()
        available, _reason = self._detector.is_available()
        if not available:
            self._running = False
            return self.status()

        def _wrapped(phrase: str, _score: float) -> None:
            if self._on_detected:
                self._on_detected(phrase)

        self._running = self._detector.start(_wrapped)
        self._paused = False
        return self.status()

    def pause(self) -> None:
        if self._running and hasattr(self._detector, "pause"):
            self._detector.pause()
            self._paused = True

    def resume(self) -> None:
        if self._enabled and self._running and hasattr(self._detector, "resume"):
            self._detector.resume()
            self._paused = False

    def stop(self) -> WakeWordStatus:
        self._detector.stop()
        self._running = False
        self._paused = False
        return self.status()

    def configure(
        self,
        *,
        enabled: bool | None = None,
        wake_word: str | None = None,
        threshold: float | None = None,
        model_path: str | None = None,
        mic_index: int | None = None,
        activation_timeout: float | None = None,
    ) -> WakeWordStatus:
        needs_rebuild = False
        if wake_word is not None and wake_word.strip():
            normalized = wake_word.strip().lower().replace(" ", "_")
            if normalized != self._wake_word:
                self._wake_word = normalized
                needs_rebuild = True
        if threshold is not None:
            self._threshold = max(0.05, min(0.99, float(threshold)))
            needs_rebuild = True
        if model_path is not None and model_path != self._model_path:
            self._model_path = model_path.strip() or None
            needs_rebuild = True
        if mic_index != self._mic_index:
            self._mic_index = mic_index
            needs_rebuild = True
        if activation_timeout is not None:
            self._activation_timeout = max(2.0, float(activation_timeout))
        if enabled is not None:
            self._enabled = bool(enabled)

        if self._running and (needs_rebuild or not self._enabled):
            self.stop()
        if needs_rebuild and isinstance(self._detector, OpenWakeWordDetector):
            self._detector = self._build_default_detector()
        if self._enabled and not self._running:
            return self.start()
        return self.status()

    def status(self) -> WakeWordStatus:
        available, reason = self._detector.is_available()
        details = self._detector.get_status()
        initialized = bool(details.get("initialized", False))
        last_error = details.get("last_error")

        if not self._enabled:
            msg = "Wake-word monitoring is disabled."
        elif not available:
            msg = reason
        elif last_error:
            msg = str(last_error)
        elif self._running and self._paused:
            msg = "Wake-word monitoring paused during active command."
        elif self._running:
            msg = f"Monitoring for '{self._wake_word.replace('_', ' ')}' (threshold {self._threshold:.2f})."
        else:
            msg = "Wake-word enabled but not currently running."

        return WakeWordStatus(
            enabled=self._enabled,
            wake_word=self._wake_word.replace("_", " "),
            backend=self._detector.backend_name,
            model=str(details.get("model", self._wake_word)),
            threshold=self._threshold,
            mic_index=self._mic_index,
            available=available,
            initialized=initialized,
            running=self._running,
            paused=self._paused,
            message=msg,
        )
