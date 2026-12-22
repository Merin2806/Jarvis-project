"""Provider-independent Speech-to-Text (STT) with ONLINE, OFFLINE, and AUTO modes.

Providers:
- ``GoogleSTTProvider`` — online (SpeechRecognition + Google Web Speech API).
- ``FasterWhisperSTTProvider`` — optional offline (``faster-whisper`` / CTranslate2 CPU/GPU).
- ``OpenAIWhisperSTTProvider`` — optional offline (uses already-installed ``openai-whisper``
  only when its model file is already cached locally — never downloads in OFFLINE mode).
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import tempfile
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Literal

import numpy as np

from backend.voice.audio_manager import AudioManager

logger = logging.getLogger("jarvis.voice.stt")

TranscriptStatus = Literal[
    "success",
    "silence",
    "unrecognized",
    "network_error",
    "device_error",
    "unavailable",
    "unsupported_language",
]


class STTMode(str, Enum):
    ONLINE = "online"
    OFFLINE = "offline"
    AUTO = "auto"


SUPPORTED_LANGUAGES: dict[str, str] = {
    "en-IN": "English (India)",
    "en-US": "English (US)",
    "en-GB": "English (UK)",
    "hi": "Hindi",
    "hi-IN": "Hindi (India)",
    "mr": "Marathi",
    "mr-IN": "Marathi (India)",
}

# Whisper supports ISO-639-1 2-letter codes for all target languages.
_WHISPER_LANG_CODES: dict[str, str] = {
    "en-in": "en",
    "en-us": "en",
    "en-gb": "en",
    "en": "en",
    "hi": "hi",
    "hi-in": "hi",
    "mr": "mr",
    "mr-in": "mr",
}

_GOOGLE_LANG_CODES: dict[str, str] = {
    "en-in": "en-IN",
    "en-us": "en-US",
    "en-gb": "en-GB",
    "en": "en-IN",
    "hi": "hi-IN",
    "hi-in": "hi-IN",
    "mr": "mr-IN",
    "mr-in": "mr-IN",
}


@dataclass(frozen=True)
class TranscriptResult:
    """Structured speech recognition outcome."""

    text: str
    status: TranscriptStatus
    language: str
    provider: str
    mode_used: str = "online"
    confidence: float | None = None
    error: str | None = None
    fallback_notice: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "success" and bool(self.text.strip())


def capture_microphone_audio(
    *,
    mic_index: int | None = None,
    pause_threshold: float = 2.0,
    timeout: float | None = 10.0,
    phrase_time_limit: float | None = 15.0,
    ambient_duration: float = 0.35,
    audio_manager: AudioManager | None = None,
) -> tuple[Any | None, TranscriptStatus | None, str | None]:
    """Capture a single utterance from the microphone while respecting the shared mic lock."""
    import speech_recognition as sr

    def _record() -> tuple[Any | None, TranscriptStatus | None, str | None]:
        recognizer = sr.Recognizer()
        recognizer.pause_threshold = pause_threshold
        recognizer.dynamic_energy_threshold = True
        try:
            with sr.Microphone(device_index=mic_index) as source:
                if ambient_duration > 0:
                    recognizer.adjust_for_ambient_noise(source, duration=ambient_duration)
                audio = recognizer.listen(
                    source,
                    timeout=timeout,
                    phrase_time_limit=phrase_time_limit,
                )
            return audio, None, None
        except sr.WaitTimeoutError:
            return None, "silence", "No speech detected before timeout."
        except Exception as exc:
            logger.error("Microphone capture failed: %s", exc)
            return None, "device_error", f"Microphone error: {exc}"

    if audio_manager is not None:
        with audio_manager.acquire_microphone("stt", blocking=True, timeout=6.0) as acquired:
            if not acquired:
                return None, "device_error", "Microphone is currently busy."
            return _record()
    return _record()


class BaseSTTProvider(ABC):
    """Abstract interface implemented by online and offline STT providers."""

    name: str
    is_offline: bool = False

    @abstractmethod
    def is_available(self) -> tuple[bool, str]:
        """Return whether the provider is ready for inference."""

    @abstractmethod
    def transcribe_audio(self, audio_data: Any, *, language: str = "en-IN") -> TranscriptResult:
        """Transcribe already-captured ``speech_recognition.AudioData``."""

    def listen_and_transcribe(
        self,
        *,
        language: str = "en-IN",
        mic_index: int | None = None,
        pause_threshold: float = 2.0,
        timeout: float | None = 10.0,
        phrase_time_limit: float | None = 15.0,
        ambient_duration: float = 0.35,
        audio_manager: AudioManager | None = None,
    ) -> TranscriptResult:
        available, reason = self.is_available()
        if not available:
            return TranscriptResult(
                text="",
                status="unavailable",
                language=language,
                provider=self.name,
                mode_used="offline" if self.is_offline else "online",
                error=reason,
            )

        audio, err_status, err_msg = capture_microphone_audio(
            mic_index=mic_index,
            pause_threshold=pause_threshold,
            timeout=timeout,
            phrase_time_limit=phrase_time_limit,
            ambient_duration=ambient_duration,
            audio_manager=audio_manager,
        )
        if err_status is not None or audio is None:
            return TranscriptResult(
                text="",
                status=err_status or "device_error",
                language=language,
                provider=self.name,
                mode_used="offline" if self.is_offline else "online",
                error=err_msg,
            )
        return self.transcribe_audio(audio, language=language)


class GoogleSTTProvider(BaseSTTProvider):
    """Online Google Web Speech provider."""

    name = "google"
    is_offline = False

    def is_available(self) -> tuple[bool, str]:
        if importlib.util.find_spec("speech_recognition") is None:
            return False, "SpeechRecognition package is not installed."
        return True, "Google Speech Recognition ready (requires internet)."

    def transcribe_audio(self, audio_data: Any, *, language: str = "en-IN") -> TranscriptResult:
        import speech_recognition as sr

        norm_lang = _GOOGLE_LANG_CODES.get(language.strip().lower())
        if not norm_lang:
            return TranscriptResult(
                text="",
                status="unsupported_language",
                language=language,
                provider=self.name,
                mode_used="online",
                error=f"Language '{language}' is not in the supported list: {', '.join(SUPPORTED_LANGUAGES)}.",
            )

        recognizer = sr.Recognizer()
        try:
            raw_result = recognizer.recognize_google(audio_data, language=norm_lang, show_all=True)
            if not raw_result or not isinstance(raw_result, dict):
                return TranscriptResult(
                    text="",
                    status="unrecognized",
                    language=norm_lang,
                    provider=self.name,
                    mode_used="online",
                    error="Speech could not be understood.",
                )
            alternatives = raw_result.get("alternative") or []
            if not alternatives:
                return TranscriptResult(
                    text="",
                    status="unrecognized",
                    language=norm_lang,
                    provider=self.name,
                    mode_used="online",
                    error="No transcript alternatives returned.",
                )
            best = alternatives[0]
            transcript = str(best.get("transcript", "")).strip()
            confidence = best.get("confidence")
            if not transcript:
                return TranscriptResult(
                    text="",
                    status="unrecognized",
                    language=norm_lang,
                    provider=self.name,
                    mode_used="online",
                    error="Empty transcript returned.",
                )
            return TranscriptResult(
                text=transcript,
                status="success",
                language=norm_lang,
                provider=self.name,
                mode_used="online",
                confidence=float(confidence) if confidence is not None else None,
            )
        except sr.UnknownValueError:
            return TranscriptResult(
                text="",
                status="unrecognized",
                language=norm_lang,
                provider=self.name,
                mode_used="online",
                error="Speech could not be understood.",
            )
        except sr.RequestError as exc:
            logger.error("Google STT network failure: %s", exc)
            return TranscriptResult(
                text="",
                status="network_error",
                language=norm_lang,
                provider=self.name,
                mode_used="online",
                error=f"Speech recognition network error: {exc}",
            )
        except Exception as exc:
            logger.error("Unexpected Google STT error: %s", exc)
            return TranscriptResult(
                text="",
                status="network_error",
                language=norm_lang,
                provider=self.name,
                mode_used="online",
                error=str(exc),
            )


class FasterWhisperSTTProvider(BaseSTTProvider):
    """Optional offline provider using ``faster-whisper`` (never auto-downloads when ``local_files_only=True``)."""

    name = "faster-whisper"
    is_offline = True

    def __init__(
        self,
        *,
        model_size: str = "base",
        model_dir: str | None = None,
        device: str = "cpu",
        compute_type: str = "int8",
        local_files_only: bool = True,
    ) -> None:
        self._model_size = model_size
        self._model_dir = (model_dir or "").strip() or None
        self._device = device
        self._compute_type = compute_type
        self._local_files_only = local_files_only
        self._model: Any = None

    def is_available(self) -> tuple[bool, str]:
        if importlib.util.find_spec("faster_whisper") is None:
            return (
                False,
                "Optional package 'faster-whisper' is not installed. "
                "Install it with: pip install -r backend/requirements-local-stt.txt",
            )
        if self._model_dir and not Path(self._model_dir).expanduser().exists():
            return False, f"Configured Whisper model directory does not exist: {self._model_dir}"
        return True, f"faster-whisper ({self._model_size}, {self._device}/{self._compute_type}) installed."

    def _ensure_model(self) -> None:
        if self._model is not None:
            return
        fw = importlib.import_module("faster_whisper")
        self._model = fw.WhisperModel(
            self._model_size,
            device=self._device,
            compute_type=self._compute_type,
            download_root=self._model_dir,
            local_files_only=self._local_files_only,
        )

    def transcribe_audio(self, audio_data: Any, *, language: str = "en-IN") -> TranscriptResult:
        available, reason = self.is_available()
        if not available:
            return TranscriptResult(
                text="",
                status="unavailable",
                language=language,
                provider=self.name,
                mode_used="offline",
                error=reason,
            )

        lang_code = _WHISPER_LANG_CODES.get(language.strip().lower())
        if not lang_code:
            return TranscriptResult(
                text="",
                status="unsupported_language",
                language=language,
                provider=self.name,
                mode_used="offline",
                error=f"Unsupported Whisper language code: '{language}'.",
            )

        temp_path: Path | None = None
        try:
            self._ensure_model()
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp.write(audio_data.get_wav_data())
                temp_path = Path(tmp.name)
            segments, info = self._model.transcribe(
                str(temp_path),
                language=lang_code,
                vad_filter=True,
            )
            text = " ".join(seg.text.strip() for seg in segments).strip()
            if not text:
                return TranscriptResult(
                    text="",
                    status="unrecognized",
                    language=language,
                    provider=self.name,
                    mode_used="offline",
                    error="No intelligible speech recognized by faster-whisper.",
                )
            prob = getattr(info, "language_probability", None)
            return TranscriptResult(
                text=text,
                status="success",
                language=language,
                provider=self.name,
                mode_used="offline",
                confidence=float(prob) if prob is not None else None,
            )
        except Exception as exc:
            logger.error("faster-whisper offline transcription failed: %s", exc)
            return TranscriptResult(
                text="",
                status="unavailable",
                language=language,
                provider=self.name,
                mode_used="offline",
                error=(
                    f"faster-whisper model '{self._model_size}' failed to load or run locally: {exc}. "
                    "Ensure model files are downloaded before using offline mode."
                ),
            )
        finally:
            if temp_path and temp_path.exists():
                try:
                    temp_path.unlink()
                except Exception:
                    pass


class OpenAIWhisperSTTProvider(BaseSTTProvider):
    """Optional offline provider using already-installed ``openai-whisper`` (local cache only)."""

    name = "openai-whisper"
    is_offline = True

    def __init__(self, *, model_size: str = "base", model_dir: str | None = None) -> None:
        self._model_size = model_size
        self._model_dir = (model_dir or "").strip() or None
        self._model: Any = None

    def _local_cache_dir(self) -> Path:
        if self._model_dir:
            return Path(self._model_dir).expanduser()
        return Path.home() / ".cache" / "whisper"

    def _find_cached_model(self) -> Path | None:
        cache_dir = self._local_cache_dir()
        if not cache_dir.exists():
            return None
        matches = sorted(cache_dir.glob(f"{self._model_size}*.pt"))
        return matches[0] if matches else None

    def is_available(self) -> tuple[bool, str]:
        if importlib.util.find_spec("whisper") is None:
            return False, "openai-whisper package is not installed."
        cached = self._find_cached_model()
        if cached is None:
            return (
                False,
                f"openai-whisper is installed, but local model '{self._model_size}.pt' "
                f"was not found in {self._local_cache_dir()}. Download it explicitly to enable offline inference.",
            )
        return True, f"openai-whisper cached locally ({cached.name})."

    def transcribe_audio(self, audio_data: Any, *, language: str = "en-IN") -> TranscriptResult:
        available, reason = self.is_available()
        if not available:
            return TranscriptResult(
                text="",
                status="unavailable",
                language=language,
                provider=self.name,
                mode_used="offline",
                error=reason,
            )

        lang_code = _WHISPER_LANG_CODES.get(language.strip().lower())
        if not lang_code:
            return TranscriptResult(
                text="",
                status="unsupported_language",
                language=language,
                provider=self.name,
                mode_used="offline",
                error=f"Unsupported Whisper language code: '{language}'.",
            )

        cached = self._find_cached_model()
        try:
            if self._model is None:
                whisper = importlib.import_module("whisper")
                self._model = whisper.load_model(str(cached), device="cpu")

            pcm = np.frombuffer(audio_data.get_raw_data(convert_rate=16000, convert_width=2), dtype=np.int16)
            samples = pcm.astype(np.float32) / 32768.0
            # Gate out pure silence / low-energy noise to prevent classic Whisper hallucinations (e.g. "you").
            from backend.voice.audio_manager import EnergyVAD

            if not EnergyVAD(energy_threshold=0.012).has_voice_activity(samples, sample_rate=16000):
                return TranscriptResult(
                    text="",
                    status="silence",
                    language=language,
                    provider=self.name,
                    mode_used="offline",
                    error="No voice activity detected above noise floor.",
                )
            result = self._model.transcribe(samples, language=lang_code, fp16=False)
            text = str(result.get("text", "")).strip()
            if not text:
                return TranscriptResult(
                    text="",
                    status="unrecognized",
                    language=language,
                    provider=self.name,
                    mode_used="offline",
                    error="No intelligible speech recognized by Whisper.",
                )
            return TranscriptResult(
                text=text,
                status="success",
                language=language,
                provider=self.name,
                mode_used="offline",
            )
        except Exception as exc:
            logger.error("openai-whisper transcription failed: %s", exc)
            return TranscriptResult(
                text="",
                status="device_error",
                language=language,
                provider=self.name,
                mode_used="offline",
                error=str(exc),
            )


class STTManager:
    """Orchestrates ONLINE, OFFLINE, and AUTO speech recognition with explicit fallback notices."""

    def __init__(
        self,
        *,
        mode: str = "auto",
        online_provider: BaseSTTProvider | None = None,
        offline_provider: BaseSTTProvider | None = None,
        audio_manager: AudioManager | None = None,
        on_provider_change: Callable[[str, str, str], None] | None = None,
    ) -> None:
        self._mode = self._parse_mode(mode)
        self.online_provider = online_provider or GoogleSTTProvider()
        self.offline_provider = offline_provider or FasterWhisperSTTProvider()
        self._audio_manager = audio_manager
        self._on_provider_change = on_provider_change
        self.name = f"{self._mode.value}:{self.online_provider.name}"

    @staticmethod
    def _parse_mode(mode: str) -> STTMode:
        raw = (mode or "auto").strip().lower()
        if raw == "online":
            return STTMode.ONLINE
        if raw == "offline":
            return STTMode.OFFLINE
        return STTMode.AUTO

    @property
    def mode(self) -> STTMode:
        return self._mode

    def set_mode(self, mode: str) -> STTMode:
        self._mode = self._parse_mode(mode)
        return self._mode

    def get_status(self) -> dict[str, Any]:
        online_ok, online_msg = self.online_provider.is_available()
        offline_ok, offline_msg = self.offline_provider.is_available()
        return {
            "mode": self._mode.value,
            "online": {"provider": self.online_provider.name, "available": online_ok, "message": online_msg},
            "offline": {"provider": self.offline_provider.name, "available": offline_ok, "message": offline_msg},
            "offline_ready": offline_ok,
        }

    def _notify_switch(self, provider: str, mode_used: str, reason: str) -> None:
        if self._on_provider_change:
            self._on_provider_change(provider, mode_used, reason)

    def listen_and_transcribe(
        self,
        *,
        language: str = "en-IN",
        mic_index: int | None = None,
        pause_threshold: float = 2.0,
        timeout: float | None = 10.0,
        phrase_time_limit: float | None = 15.0,
    ) -> TranscriptResult:
        # In OFFLINE mode, never call the online provider!
        if self._mode == STTMode.OFFLINE:
            self._notify_switch(self.offline_provider.name, "offline", "Offline mode selected.")
            return self.offline_provider.listen_and_transcribe(
                language=language,
                mic_index=mic_index,
                pause_threshold=pause_threshold,
                timeout=timeout,
                phrase_time_limit=phrase_time_limit,
                audio_manager=self._audio_manager,
            )

        if self._mode == STTMode.ONLINE:
            return self.online_provider.listen_and_transcribe(
                language=language,
                mic_index=mic_index,
                pause_threshold=pause_threshold,
                timeout=timeout,
                phrase_time_limit=phrase_time_limit,
                audio_manager=self._audio_manager,
            )

        # AUTO mode: capture audio ONCE, attempt online first, fall back to offline on network/provider failure.
        audio, err_status, err_msg = capture_microphone_audio(
            mic_index=mic_index,
            pause_threshold=pause_threshold,
            timeout=timeout,
            phrase_time_limit=phrase_time_limit,
            audio_manager=self._audio_manager,
        )
        if err_status is not None or audio is None:
            return TranscriptResult(
                text="",
                status=err_status or "device_error",
                language=language,
                provider=self.online_provider.name,
                mode_used="auto",
                error=err_msg,
            )

        online_res = self.online_provider.transcribe_audio(audio, language=language)
        if online_res.ok or online_res.status in {"unrecognized", "unsupported_language"}:
            return online_res

        # Network or provider failure -> try offline provider if available.
        offline_ok, offline_reason = self.offline_provider.is_available()
        if offline_ok:
            notice = f"Online STT ({self.online_provider.name}) unavailable; switched to offline ({self.offline_provider.name})."
            logger.warning(notice)
            self._notify_switch(self.offline_provider.name, "offline", notice)
            offline_res = self.offline_provider.transcribe_audio(audio, language=language)
            return TranscriptResult(
                text=offline_res.text,
                status=offline_res.status,
                language=offline_res.language,
                provider=offline_res.provider,
                mode_used="offline",
                confidence=offline_res.confidence,
                error=offline_res.error,
                fallback_notice=notice,
            )

        return TranscriptResult(
            text="",
            status=online_res.status,
            language=language,
            provider=self.online_provider.name,
            mode_used="auto",
            error=f"{online_res.error} Offline fallback unavailable: {offline_reason}",
        )


def create_offline_stt_provider(
    provider_name: str = "faster-whisper",
    *,
    model_size: str = "base",
    model_dir: str | None = None,
    device: str = "cpu",
    compute_type: str = "int8",
) -> BaseSTTProvider:
    normalized = (provider_name or "faster-whisper").strip().lower()
    if normalized == "openai-whisper":
        return OpenAIWhisperSTTProvider(model_size=model_size, model_dir=model_dir)
    return FasterWhisperSTTProvider(
        model_size=model_size,
        model_dir=model_dir,
        device=device,
        compute_type=compute_type,
        local_files_only=True,
    )


def create_stt_provider(provider_name: str = "google") -> BaseSTTProvider:
    """Backward-compatible single-provider factory."""
    normalized = (provider_name or "google").strip().lower()
    if normalized in {"faster-whisper", "openai-whisper"}:
        candidate = create_offline_stt_provider(normalized)
        ok, reason = candidate.is_available()
        if ok:
            return candidate
        logger.warning("%s Falling back to Google Speech Recognition.", reason)
    return GoogleSTTProvider()
