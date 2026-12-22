"""Audio device discovery and validated voice state machine."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from enum import Enum

logger = logging.getLogger("jarvis.voice.audio")


class AudioState(str, Enum):
    """Canonical audio/voice pipeline states synchronized with the frontend."""

    IDLE = "idle"
    WAKE_WORD_DETECTED = "wake_word_detected"
    LISTENING = "listening"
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
            AudioState.PROCESSING,
            AudioState.THINKING,
            AudioState.SPEAKING,
            AudioState.ERROR,
        }
    ),
    AudioState.WAKE_WORD_DETECTED: frozenset(
        {AudioState.LISTENING, AudioState.IDLE, AudioState.ERROR}
    ),
    AudioState.LISTENING: frozenset(
        {
            AudioState.PROCESSING,
            AudioState.IDLE,
            AudioState.INTERRUPTED,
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
        """Transition to ``target`` if valid; otherwise log warning and return current state."""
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
        """Force a state transition (used during hard reset or shutdown)."""
        with self._lock:
            self._state = target
            return self._state


@dataclass(frozen=True)
class AudioDevice:
    """Describes a local audio input or output device."""

    index: int
    name: str
    is_input: bool
    is_output: bool
    default_sample_rate: int | None = None


class AudioManager:
    """Cross-platform audio device enumeration and availability checks."""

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

        # Optional fallback via sounddevice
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
