"""Provider-independent Speech-to-Text (STT) subsystem.

Supports:
- ``GoogleSTTProvider`` (default, ``en-IN``; also works for ``en-US``, ``hi-IN``, ``mr-IN``).
- ``FasterWhisperSTTProvider`` (optional offline provider when ``faster-whisper`` is installed).
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal

logger = logging.getLogger("jarvis.voice.stt")

TranscriptStatus = Literal[
    "success",
    "silence",
    "unrecognized",
    "network_error",
    "device_error",
    "unavailable",
]

SUPPORTED_LANGUAGES: dict[str, str] = {
    "en-IN": "English (India)",
    "en-GB": "English (UK)",
    "en-US": "English (US)",
    "hi-IN": "Hindi (India)",
    "mr-IN": "Marathi (India)",
}


@dataclass(frozen=True)
class TranscriptResult:
    """Structured speech recognition outcome."""

    text: str
    status: TranscriptStatus
    language: str
    provider: str
    confidence: float | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "success" and bool(self.text.strip())


class BaseSTTProvider(ABC):
    """Abstract interface for speech-to-text providers."""

    name: str

    @abstractmethod
    def listen_and_transcribe(
        self,
        *,
        language: str = "en-IN",
        mic_index: int | None = None,
        pause_threshold: float = 2.0,
        timeout: float | None = 10.0,
        phrase_time_limit: float | None = 15.0,
    ) -> TranscriptResult:
        """Capture audio from the microphone and return a :class:`TranscriptResult`."""

    @abstractmethod
    def is_available(self) -> tuple[bool, str]:
        """Return whether the provider's runtime dependencies are ready."""


class GoogleSTTProvider(BaseSTTProvider):
    """Google Web Speech recognition via SpeechRecognition."""

    name = "google"

    def is_available(self) -> tuple[bool, str]:
        try:
            import speech_recognition  # noqa: F401
        except ImportError:
            return False, "SpeechRecognition is not installed."
        return True, "Google Speech Recognition ready (requires internet)."

    def listen_and_transcribe(
        self,
        *,
        language: str = "en-IN",
        mic_index: int | None = None,
        pause_threshold: float = 2.0,
        timeout: float | None = 10.0,
        phrase_time_limit: float | None = 15.0,
    ) -> TranscriptResult:
        try:
            import speech_recognition as sr
        except ImportError as exc:
            return TranscriptResult(
                text="",
                status="unavailable",
                language=language,
                provider=self.name,
                error=f"SpeechRecognition unavailable: {exc}",
            )

        recognizer = sr.Recognizer()
        recognizer.pause_threshold = pause_threshold
        recognizer.dynamic_energy_threshold = True

        try:
            with sr.Microphone(device_index=mic_index) as source:
                # Short calibration for ambient background noise.
                recognizer.adjust_for_ambient_noise(source, duration=0.35)
                audio = recognizer.listen(
                    source,
                    timeout=timeout,
                    phrase_time_limit=phrase_time_limit,
                )
        except sr.WaitTimeoutError:
            return TranscriptResult(
                text="",
                status="silence",
                language=language,
                provider=self.name,
                error="No speech detected before timeout.",
            )
        except Exception as exc:
            logger.error("Microphone capture failed: %s", exc)
            return TranscriptResult(
                text="",
                status="device_error",
                language=language,
                provider=self.name,
                error=f"Microphone error: {exc}",
            )

        try:
            raw_result = recognizer.recognize_google(audio, language=language, show_all=True)
            if not raw_result or not isinstance(raw_result, dict):
                return TranscriptResult(
                    text="",
                    status="unrecognized",
                    language=language,
                    provider=self.name,
                    error="Speech could not be understood.",
                )
            alternatives = raw_result.get("alternative") or []
            if not alternatives:
                return TranscriptResult(
                    text="",
                    status="unrecognized",
                    language=language,
                    provider=self.name,
                    error="No transcript alternatives returned.",
                )
            best = alternatives[0]
            transcript = str(best.get("transcript", "")).strip()
            confidence = best.get("confidence")
            if not transcript:
                return TranscriptResult(
                    text="",
                    status="unrecognized",
                    language=language,
                    provider=self.name,
                    error="Empty transcript returned.",
                )
            return TranscriptResult(
                text=transcript,
                status="success",
                language=language,
                provider=self.name,
                confidence=float(confidence) if confidence is not None else None,
            )
        except sr.UnknownValueError:
            return TranscriptResult(
                text="",
                status="unrecognized",
                language=language,
                provider=self.name,
                error="Speech could not be understood.",
            )
        except sr.RequestError as exc:
            logger.error("Google STT network failure: %s", exc)
            return TranscriptResult(
                text="",
                status="network_error",
                language=language,
                provider=self.name,
                error=f"Speech recognition network error: {exc}",
            )
        except Exception as exc:
            logger.error("Unexpected Google STT error: %s", exc)
            return TranscriptResult(
                text="",
                status="network_error",
                language=language,
                provider=self.name,
                error=str(exc),
            )


class FasterWhisperSTTProvider(BaseSTTProvider):
    """Optional offline speech-to-text using ``faster-whisper``."""

    name = "faster-whisper"

    def __init__(self, model_size: str = "base") -> None:
        self._model_size = model_size
        self._model = None

    def is_available(self) -> tuple[bool, str]:
        if importlib.util.find_spec("faster_whisper") is None:
            return (
                False,
                "Optional package 'faster-whisper' is not installed. "
                "Install it with: pip install -r backend/requirements-local-stt.txt",
            )
        return True, f"faster-whisper ({self._model_size}) available."

    def _ensure_model(self) -> None:
        if self._model is None:
            fw = importlib.import_module("faster_whisper")
            self._model = fw.WhisperModel(self._model_size, device="cpu", compute_type="int8")

    def listen_and_transcribe(
        self,
        *,
        language: str = "en-IN",
        mic_index: int | None = None,
        pause_threshold: float = 2.0,
        timeout: float | None = 10.0,
        phrase_time_limit: float | None = 15.0,
    ) -> TranscriptResult:
        available, reason = self.is_available()
        if not available:
            return TranscriptResult(
                text="",
                status="unavailable",
                language=language,
                provider=self.name,
                error=reason,
            )

        import tempfile
        from pathlib import Path
        import speech_recognition as sr

        recognizer = sr.Recognizer()
        recognizer.pause_threshold = pause_threshold
        try:
            with sr.Microphone(device_index=mic_index) as source:
                recognizer.adjust_for_ambient_noise(source, duration=0.35)
                audio = recognizer.listen(
                    source,
                    timeout=timeout,
                    phrase_time_limit=phrase_time_limit,
                )
        except sr.WaitTimeoutError:
            return TranscriptResult(
                text="",
                status="silence",
                language=language,
                provider=self.name,
                error="No speech detected before timeout.",
            )
        except Exception as exc:
            return TranscriptResult(
                text="",
                status="device_error",
                language=language,
                provider=self.name,
                error=f"Microphone error: {exc}",
            )

        lang_code = language.split("-")[0].lower() if language else None
        temp_path: Path | None = None
        try:
            self._ensure_model()
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp.write(audio.get_wav_data())
                temp_path = Path(tmp.name)
            segments, info = self._model.transcribe(str(temp_path), language=lang_code)
            text = " ".join(seg.text.strip() for seg in segments).strip()
            if not text:
                return TranscriptResult(
                    text="",
                    status="unrecognized",
                    language=language,
                    provider=self.name,
                    error="Empty transcript from faster-whisper.",
                )
            prob = getattr(info, "language_probability", None)
            return TranscriptResult(
                text=text,
                status="success",
                language=language,
                provider=self.name,
                confidence=float(prob) if prob is not None else None,
            )
        except Exception as exc:
            logger.error("faster-whisper transcription failed: %s", exc)
            return TranscriptResult(
                text="",
                status="device_error",
                language=language,
                provider=self.name,
                error=str(exc),
            )
        finally:
            if temp_path and temp_path.exists():
                try:
                    temp_path.unlink()
                except Exception:
                    pass


def create_stt_provider(provider_name: str = "google") -> BaseSTTProvider:
    """Instantiate the configured STT provider, falling back to Google if unavailable."""
    normalized = (provider_name or "google").strip().lower()
    if normalized == "faster-whisper":
        candidate = FasterWhisperSTTProvider()
        ok, reason = candidate.is_available()
        if ok:
            return candidate
        logger.warning("%s Falling back to Google Speech Recognition.", reason)
    return GoogleSTTProvider()
