"""Audio device discovery, single-stream mic lock, pure-NumPy VAD, and voice state machine."""

from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from typing import Iterator

import numpy as np

logger = logging.getLogger("jarvis.voice.audio")


class AudioState(str, Enum):
    """Canonical audio/voice pipeline states synchronized with the frontend."""

    IDLE = "idle"
    WAKE_WORD_DETECTED = "wake_word_detected"
    LISTENING = "listening"
    TRANSCRIBING = "transcribing"
    PROCESSING = "processing"
    THINKING = "thinking"
    SPEAKING = "speaking"
    INTERRUPTED = "interrupted"
    ERROR = "error"


VALID_AUDIO_TRANSITIONS: dict[AudioState, frozenset[AudioState]] = {
    AudioState.IDLE: frozenset(
        {
            AudioState.IDLE,
            AudioState.WAKE_WORD_DETECTED,
            AudioState.LISTENING,
            AudioState.TRANSCRIBING,
            AudioState.PROCESSING,
            AudioState.THINKING,
            AudioState.SPEAKING,
            AudioState.ERROR,
        }
    ),
    AudioState.WAKE_WORD_DETECTED: frozenset(
        {AudioState.LISTENING, AudioState.SPEAKING, AudioState.IDLE, AudioState.ERROR}
    ),
    AudioState.LISTENING: frozenset(
        {
            AudioState.TRANSCRIBING,
            AudioState.PROCESSING,
            AudioState.IDLE,
            AudioState.INTERRUPTED,
            AudioState.ERROR,
        }
    ),
    AudioState.TRANSCRIBING: frozenset(
        {
            AudioState.PROCESSING,
            AudioState.IDLE,
            AudioState.ERROR,
        }
    ),
    AudioState.PROCESSING: frozenset(
        {
            AudioState.THINKING,
            AudioState.SPEAKING,
            AudioState.IDLE,
            AudioState.ERROR,
        }
    ),
    AudioState.THINKING: frozenset(
        {
            AudioState.SPEAKING,
            AudioState.INTERRUPTED,
            AudioState.IDLE,
            AudioState.ERROR,
        }
    ),
    AudioState.SPEAKING: frozenset(
        {
            AudioState.IDLE,
            AudioState.INTERRUPTED,
            AudioState.LISTENING,
            AudioState.ERROR,
        }
    ),
    AudioState.INTERRUPTED: frozenset(
        {AudioState.LISTENING, AudioState.IDLE, AudioState.ERROR}
    ),
    AudioState.ERROR: frozenset({AudioState.IDLE, AudioState.LISTENING}),
}


class AudioStateMachine:
    """Thread-safe voice state tracker enforcing valid state transitions."""

    def __init__(self, initial: AudioState = AudioState.IDLE) -> None:
        self._state = initial
        self._lock = threading.Lock()

    @property
    def state(self) -> AudioState:
        with self._lock:
            return self._state

    def can_transition(self, target: AudioState) -> bool:
        with self._lock:
            return target in VALID_AUDIO_TRANSITIONS[self._state]

    def transition(self, target: AudioState) -> AudioState:
        with self._lock:
            allowed = VALID_AUDIO_TRANSITIONS[self._state]
            if target not in allowed:
                logger.warning(
                    "Invalid audio state transition requested: %s -> %s (allowed: %s)",
                    self._state.value,
                    target.value,
                    sorted(s.value for s in allowed),
                )
                return self._state
            self._state = target
            return self._state

    def force(self, target: AudioState) -> AudioState:
        with self._lock:
            self._state = target
            return self._state


class EnergyVAD:
    """Cross-platform pure-NumPy RMS voice activity detector (no C compilation required)."""

    def __init__(self, energy_threshold: float = 0.015, frame_ms: int = 30) -> None:
        self.energy_threshold = max(0.001, float(energy_threshold))
        self.frame_ms = max(10, int(frame_ms))

    @staticmethod
    def compute_rms(samples: np.ndarray) -> float:
        if samples.size == 0:
            return 0.0
        arr = samples.astype(np.float32)
        if np.issubdtype(samples.dtype, np.integer):
            peak = float(np.iinfo(samples.dtype).max)
            arr = arr / peak
        return float(np.sqrt(np.mean(np.square(arr))))

    def is_speech(self, samples: np.ndarray) -> bool:
        return self.compute_rms(samples) >= self.energy_threshold

    def normalize(self, samples: np.ndarray, target_peak: float = 0.9) -> np.ndarray:
        if samples.size == 0:
            return samples
        arr = samples.astype(np.float32)
        if np.issubdtype(samples.dtype, np.integer):
            arr = arr / float(np.iinfo(samples.dtype).max)
        peak = float(np.max(np.abs(arr)))
        if peak < 1e-5:
            return arr
        return np.clip(arr * (target_peak / peak), -1.0, 1.0)

    def has_voice_activity(self, samples: np.ndarray, sample_rate: int = 16000) -> bool:
        frame_size = max(1, int(sample_rate * self.frame_ms / 1000))
        if samples.size < frame_size:
            return self.is_speech(samples)
        for offset in range(0, samples.size - frame_size + 1, frame_size):
            if self.is_speech(samples[offset : offset + frame_size]):
                return True
        return False


@dataclass(frozen=True)
class AudioDevice:
    """Describes a local audio input or output device."""

    index: int
    name: str
    is_input: bool
    is_output: bool
    default_sample_rate: int | None = None


class AudioManager:
    """Cross-platform audio device enumeration and single-stream microphone coordinator."""

    def __init__(self, *, vad: EnergyVAD | None = None) -> None:
        self._mic_lock = threading.Lock()
        self._active_owner: str | None = None
        self.vad = vad or EnergyVAD()

    @property
    def active_mic_owner(self) -> str | None:
        return self._active_owner

    @contextmanager
    def acquire_microphone(
        self,
        owner: str,
        *,
        blocking: bool = True,
        timeout: float = 5.0,
    ) -> Iterator[bool]:
        """Serialize microphone access so wake-word monitoring and STT never collide."""
        acquired = (
            self._mic_lock.acquire(timeout=timeout)
            if blocking
            else self._mic_lock.acquire(blocking=False)
        )
        if acquired:
            self._active_owner = owner
        try:
            yield acquired
        finally:
            if acquired:
                self._active_owner = None
                self._mic_lock.release()

    def list_input_devices(self) -> list[AudioDevice]:
        devices: list[AudioDevice] = []
        try:
            import pyaudio

            pa = pyaudio.PyAudio()
            try:
                for idx in range(pa.get_device_count()):
                    info = pa.get_device_info_by_index(idx)
                    if int(info.get("maxInputChannels", 0)) > 0:
                        devices.append(
                            AudioDevice(
                                index=idx,
                                name=str(info.get("name", f"Input {idx}")),
                                is_input=True,
                                is_output=int(info.get("maxOutputChannels", 0)) > 0,
                                default_sample_rate=int(info.get("defaultSampleRate", 0)) or None,
                            )
                        )
            finally:
                pa.terminate()
            return devices
        except Exception as exc:
            logger.warning("PyAudio input device listing failed: %s", exc)

        try:
            import sounddevice as sd

            for idx, info in enumerate(sd.query_devices()):
                if int(info.get("max_input_channels", 0)) > 0:
                    devices.append(
                        AudioDevice(
                            index=idx,
                            name=str(info.get("name", f"Input {idx}")),
                            is_input=True,
                            is_output=int(info.get("max_output_channels", 0)) > 0,
                            default_sample_rate=int(info.get("default_samplerate", 0)) or None,
                        )
                    )
        except Exception as exc:
            logger.warning("sounddevice input listing unavailable: %s", exc)

        return devices

    def check_microphone_available(self, mic_index: int | None = None) -> tuple[bool, str]:
        devices = self.list_input_devices()
        if not devices:
            return False, "No microphone input device detected."
        if mic_index is not None:
            if any(d.index == mic_index for d in devices):
                return True, f"Microphone index {mic_index} available."
            return False, f"Configured microphone index {mic_index} was not found."
        return True, f"{len(devices)} microphone device(s) available."
