"""Structured exception hierarchy for J.A.R.V.I.S."""


class JarvisError(Exception):
    """Base exception for all J.A.R.V.I.S. errors."""

    def __init__(self, message: str, *, cause: Exception | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.cause = cause


class UnsupportedPlatformError(JarvisError):
    """Raised when an operation is not supported on the current operating system."""


class ConfigurationError(JarvisError):
    """Raised when application configuration is missing or invalid."""


class ApplicationNotFoundError(JarvisError):
    """Raised when a requested application executable cannot be located or launched."""


class TTSInitializationError(JarvisError):
    """Raised when the text-to-speech engine fails to initialize."""


class TTSError(JarvisError):
    """Raised when speaking or controlling the TTS engine fails."""


class AudioDeviceError(JarvisError):
    """Raised for general audio input/output device failures."""


class MicrophoneError(AudioDeviceError):
    """Raised when a microphone is missing, unavailable, or lacks permission."""


class SpeakerError(AudioDeviceError):
    """Raised when an audio output device is missing or unavailable."""


class MusicLibraryError(JarvisError):
    """Raised when the music directory is missing, empty, or contains no playable files."""


class NetworkError(JarvisError):
    """Raised when a required network service is unreachable or returns an error."""
