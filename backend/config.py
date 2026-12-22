"""Centralized configuration loader for J.A.R.V.I.S."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from backend.core.exceptions import ConfigurationError
from backend.core.platform_utils import get_user_dir

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - python-dotenv is in requirements.txt
    load_dotenv = None

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    lowered = value.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    raise ConfigurationError(f"Invalid boolean configuration value: {value!r}")


def _parse_int(
    value: str | None,
    default: int,
    *,
    name: str,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    if value is None or value.strip() == "":
        return default
    try:
        parsed = int(value.strip())
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer, got {value!r}") from exc
    if min_value is not None and parsed < min_value:
        raise ConfigurationError(f"{name} must be >= {min_value}, got {parsed}")
    if max_value is not None and parsed > max_value:
        raise ConfigurationError(f"{name} must be <= {max_value}, got {parsed}")
    return parsed


def _parse_optional_int(
    value: str | None,
    *,
    name: str,
    min_value: int | None = None,
) -> int | None:
    if value is None or value.strip() == "":
        return None
    return _parse_int(value, 0, name=name, min_value=min_value)


def _parse_float(
    value: str | None,
    default: float,
    *,
    name: str,
    min_value: float | None = None,
    max_value: float | None = None,
) -> float:
    if value is None or value.strip() == "":
        return default
    try:
        parsed = float(value.strip())
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a number, got {value!r}") from exc
    if min_value is not None and parsed < min_value:
        raise ConfigurationError(f"{name} must be >= {min_value}, got {parsed}")
    if max_value is not None and parsed > max_value:
        raise ConfigurationError(f"{name} must be <= {max_value}, got {parsed}")
    return parsed


def _parse_optional_float(
    value: str | None,
    default: float | None,
    *,
    name: str,
    min_value: float | None = None,
) -> float | None:
    if value is None or value.strip() == "":
        return default
    return _parse_float(value, default or 0.0, name=name, min_value=min_value)


def _parse_list(value: str | None, default: tuple[str, ...]) -> tuple[str, ...]:
    if value is None or value.strip() == "":
        return default
    items = tuple(item.strip() for item in value.split(",") if item.strip())
    return items or default


def _parse_app_paths(value: str | None) -> dict[str, str]:
    if value is None or value.strip() == "":
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(f"JARVIS_APP_PATHS must be valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ConfigurationError("JARVIS_APP_PATHS must be a JSON object mapping app names to paths.")
    return {str(k).strip().lower(): str(v).strip() for k, v in parsed.items() if str(v).strip()}


@dataclass(frozen=True)
class JarvisConfig:
    """Validated runtime configuration for the J.A.R.V.I.S. assistant."""

    # Server & frontend
    host: str = "localhost"
    port: int = 8000
    timezone: str = "Asia/Kolkata"
    frontend_url: str = "http://localhost:5173"
    cors_origins: tuple[str, ...] = (
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    )

    # TTS
    tts_driver: str | None = None
    tts_rate: int = 170
    tts_volume: float = 1.0
    tts_voice: str | None = None

    # STT
    stt_mode: str = "auto"  # online | offline | auto
    stt_provider: str = "google"
    offline_stt_provider: str = "faster-whisper"  # faster-whisper | openai-whisper
    whisper_model: str = "base"
    whisper_model_dir: str | None = None
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    stt_language: str = "en-IN"
    stt_pause_threshold: float = 2.0
    stt_timeout: float | None = 10.0
    stt_phrase_time_limit: float | None = 15.0
    mic_index: int | None = None

    # Wake word
    wake_word_enabled: bool = False
    wake_word: str = "hey_jarvis"
    wake_word_threshold: float = 0.5
    wake_word_timeout: float = 8.0
    wake_word_model_path: str | None = None

    # Paths & apps
    music_dir: Path = field(default_factory=lambda: get_user_dir("music"))
    app_paths: dict[str, str] = field(default_factory=dict)
    db_path: Path = field(default_factory=lambda: PROJECT_ROOT / "data" / "jarvis.db")

    # LLM settings (secrets excluded from repr)
    llm_provider: str = "gemini"
    gemini_api_key: str | None = field(default=None, repr=False)
    gemini_model: str = "gemini-3.5-flash-lite"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"

    # Real-time integrations (secrets excluded from repr)
    weather_provider: str = "open_meteo"
    weather_default_city: str = "Mumbai"
    weather_cache_ttl: int = 600

    news_provider: str = "rss"
    news_api_key: str | None = field(default=None, repr=False)
    gnews_api_key: str | None = field(default=None, repr=False)
    news_cache_ttl: int = 600

    google_calendar_enabled: bool = False
    google_calendar_credentials_path: str | None = None
    microsoft_calendar_enabled: bool = False

    reminders_enabled: bool = True
    desktop_notifications_enabled: bool = True
    voice_notifications_enabled: bool = True
    notification_quiet_start: str | None = None  # e.g. "23:00"
    notification_quiet_end: str | None = None  # e.g. "07:00"

    # Memory
    memory_enabled: bool = True

    # Logging
    log_level: str = "INFO"
    log_file: str | None = None

    def to_public_dict(self) -> dict[str, object]:
        """Return non-secret configuration safe to expose to the frontend."""
        return {
            "host": self.host,
            "port": self.port,
            "timezone": self.timezone,
            "frontend_url": self.frontend_url,
            "tts_rate": self.tts_rate,
            "tts_volume": self.tts_volume,
            "tts_voice": self.tts_voice,
            "stt_mode": self.stt_mode,
            "stt_provider": self.stt_provider,
            "offline_stt_provider": self.offline_stt_provider,
            "whisper_model": self.whisper_model,
            "whisper_device": self.whisper_device,
            "whisper_compute_type": self.whisper_compute_type,
            "stt_language": self.stt_language,
            "stt_pause_threshold": self.stt_pause_threshold,
            "mic_index": self.mic_index,
            "wake_word_enabled": self.wake_word_enabled,
            "wake_word": self.wake_word,
            "wake_word_threshold": self.wake_word_threshold,
            "wake_word_timeout": self.wake_word_timeout,
            "llm_provider": self.llm_provider,
            "gemini_configured": bool(self.gemini_api_key),
            "gemini_model": self.gemini_model,
            "ollama_base_url": self.ollama_base_url,
            "ollama_model": self.ollama_model,
            "weather_provider": self.weather_provider,
            "weather_default_city": self.weather_default_city,
            "news_provider": self.news_provider,
            "news_api_configured": bool(self.news_api_key or self.gnews_api_key),
            "google_calendar_enabled": self.google_calendar_enabled,
            "microsoft_calendar_enabled": self.microsoft_calendar_enabled,
            "reminders_enabled": self.reminders_enabled,
            "desktop_notifications_enabled": self.desktop_notifications_enabled,
            "voice_notifications_enabled": self.voice_notifications_enabled,
            "memory_enabled": self.memory_enabled,
            "log_level": self.log_level,
        }


def load_config(
    env: Mapping[str, str] | None = None,
    *,
    env_file: Path | str | None = None,
    load_dotenv_file: bool = True,
) -> JarvisConfig:
    """Load and validate :class:`JarvisConfig` from ``.env`` and environment variables."""
    if env is None and load_dotenv_file and load_dotenv is not None:
        target = Path(env_file) if env_file else PROJECT_ROOT / ".env"
        if target.exists():
            load_dotenv(dotenv_path=target, override=False)

    source = os.environ if env is None else env

    raw_music = (source.get("JARVIS_MUSIC_DIR") or "").strip()
    music_dir = Path(raw_music).expanduser() if raw_music else get_user_dir("music")

    raw_db = (source.get("JARVIS_DB_PATH") or "").strip()
    if raw_db:
        db_path = Path(raw_db).expanduser()
        if not db_path.is_absolute():
            db_path = PROJECT_ROOT / db_path
    else:
        db_path = PROJECT_ROOT / "data" / "jarvis.db"

    stt_provider = (source.get("JARVIS_STT_PROVIDER") or "google").strip().lower()
    if stt_provider not in {"google", "faster-whisper", "openai-whisper"}:
        raise ConfigurationError(
            f"JARVIS_STT_PROVIDER must be 'google', 'faster-whisper', or 'openai-whisper', got {stt_provider!r}"
        )

    stt_mode = (source.get("JARVIS_STT_MODE") or "auto").strip().lower()
    if stt_mode not in {"online", "offline", "auto"}:
        raise ConfigurationError(f"JARVIS_STT_MODE must be 'online', 'offline', or 'auto', got {stt_mode!r}")

    offline_stt_provider = (source.get("JARVIS_OFFLINE_STT_PROVIDER") or "faster-whisper").strip().lower()
    if offline_stt_provider not in {"faster-whisper", "openai-whisper"}:
        raise ConfigurationError(
            f"JARVIS_OFFLINE_STT_PROVIDER must be 'faster-whisper' or 'openai-whisper', got {offline_stt_provider!r}"
        )

    whisper_model = (source.get("JARVIS_WHISPER_MODEL") or "base").strip().lower()
    if whisper_model not in {"tiny", "base", "small", "medium"}:
        raise ConfigurationError(
            f"JARVIS_WHISPER_MODEL must be tiny, base, small, or medium, got {whisper_model!r}"
        )

    llm_provider = (source.get("JARVIS_LLM_PROVIDER") or "gemini").strip().lower()
    if llm_provider not in {"gemini", "ollama", "none"}:
        raise ConfigurationError(
            f"JARVIS_LLM_PROVIDER must be 'gemini', 'ollama', or 'none', got {llm_provider!r}"
        )

    log_level = (source.get("JARVIS_LOG_LEVEL") or "INFO").strip().upper()
    if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        raise ConfigurationError(f"Invalid JARVIS_LOG_LEVEL: {log_level!r}")

    app_paths = _parse_app_paths(source.get("JARVIS_APP_PATHS"))
    # Convenience individual overrides
    if chrome_path := (source.get("JARVIS_CHROME_PATH") or "").strip():
        app_paths.setdefault("google chrome", chrome_path)
    if vscode_path := (source.get("JARVIS_VSCODE_PATH") or "").strip():
        app_paths.setdefault("visual studio code", vscode_path)

    return JarvisConfig(
        host=(source.get("JARVIS_HOST") or "localhost").strip(),
        port=_parse_int(source.get("JARVIS_PORT"), 8000, name="JARVIS_PORT", min_value=1, max_value=65535),
        timezone=(source.get("JARVIS_TIMEZONE") or "Asia/Kolkata").strip(),
        frontend_url=(source.get("JARVIS_FRONTEND_URL") or "http://localhost:5173").strip(),
        cors_origins=_parse_list(
            source.get("JARVIS_CORS_ORIGINS"),
            ("http://localhost:5173", "http://127.0.0.1:5173"),
        ),
        tts_driver=(source.get("JARVIS_TTS_DRIVER") or "").strip() or None,
        tts_rate=_parse_int(source.get("JARVIS_TTS_RATE"), 170, name="JARVIS_TTS_RATE", min_value=50, max_value=400),
        tts_volume=_parse_float(source.get("JARVIS_TTS_VOLUME"), 1.0, name="JARVIS_TTS_VOLUME", min_value=0.0, max_value=1.0),
        tts_voice=(source.get("JARVIS_TTS_VOICE") or "").strip() or None,
        stt_mode=stt_mode,
        stt_provider=stt_provider,
        offline_stt_provider=offline_stt_provider,
        whisper_model=whisper_model,
        whisper_model_dir=(source.get("JARVIS_WHISPER_MODEL_DIR") or "").strip() or None,
        whisper_device=(source.get("JARVIS_WHISPER_DEVICE") or "cpu").strip().lower(),
        whisper_compute_type=(source.get("JARVIS_WHISPER_COMPUTE_TYPE") or "int8").strip().lower(),
        stt_language=(source.get("JARVIS_STT_LANGUAGE") or "en-IN").strip(),
        stt_pause_threshold=_parse_float(
            source.get("JARVIS_STT_PAUSE_THRESHOLD"),
            2.0,
            name="JARVIS_STT_PAUSE_THRESHOLD",
            min_value=0.1,
            max_value=10.0,
        ),
        stt_timeout=_parse_optional_float(
            source.get("JARVIS_STT_TIMEOUT"),
            10.0,
            name="JARVIS_STT_TIMEOUT",
            min_value=0.5,
        ),
        stt_phrase_time_limit=_parse_optional_float(
            source.get("JARVIS_STT_PHRASE_TIME_LIMIT"),
            15.0,
            name="JARVIS_STT_PHRASE_TIME_LIMIT",
            min_value=1.0,
        ),
        mic_index=_parse_optional_int(source.get("JARVIS_MIC_INDEX"), name="JARVIS_MIC_INDEX", min_value=0),
        wake_word_enabled=_parse_bool(source.get("JARVIS_WAKE_WORD_ENABLED"), False),
        wake_word=(source.get("JARVIS_WAKE_WORD") or "hey_jarvis").strip().lower(),
        wake_word_threshold=_parse_float(
            source.get("JARVIS_WAKE_WORD_THRESHOLD"),
            0.5,
            name="JARVIS_WAKE_WORD_THRESHOLD",
            min_value=0.05,
            max_value=0.99,
        ),
        wake_word_timeout=_parse_float(
            source.get("JARVIS_WAKE_WORD_TIMEOUT"),
            8.0,
            name="JARVIS_WAKE_WORD_TIMEOUT",
            min_value=2.0,
            max_value=60.0,
        ),
        wake_word_model_path=(source.get("JARVIS_WAKE_WORD_MODEL_PATH") or "").strip() or None,
        music_dir=music_dir,
        app_paths=app_paths,
        db_path=db_path,
        llm_provider=llm_provider,
        gemini_api_key=(source.get("GEMINI_API_KEY") or "").strip() or None,
        gemini_model=(source.get("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip(),
        ollama_base_url=(source.get("OLLAMA_BASE_URL") or "http://localhost:11434").strip().rstrip("/"),
        ollama_model=(source.get("OLLAMA_MODEL") or "llama3.2").strip(),
        weather_provider=(source.get("WEATHER_PROVIDER") or "open_meteo").strip().lower(),
        weather_default_city=(source.get("WEATHER_DEFAULT_CITY") or "Mumbai").strip(),
        weather_cache_ttl=_parse_int(source.get("WEATHER_CACHE_TTL"), 600, name="WEATHER_CACHE_TTL", min_value=30, max_value=3600),
        news_provider=(source.get("NEWS_PROVIDER") or "rss").strip().lower(),
        news_api_key=(source.get("NEWS_API_KEY") or "").strip() or None,
        gnews_api_key=(source.get("GNEWS_API_KEY") or "").strip() or None,
        news_cache_ttl=_parse_int(source.get("NEWS_CACHE_TTL"), 600, name="NEWS_CACHE_TTL", min_value=60, max_value=3600),
        google_calendar_enabled=_parse_bool(source.get("GOOGLE_CALENDAR_ENABLED"), False),
        google_calendar_credentials_path=(source.get("GOOGLE_CALENDAR_CREDENTIALS_PATH") or "").strip() or None,
        microsoft_calendar_enabled=_parse_bool(source.get("MICROSOFT_CALENDAR_ENABLED"), False),
        reminders_enabled=_parse_bool(source.get("REMINDERS_ENABLED"), True),
        desktop_notifications_enabled=_parse_bool(source.get("DESKTOP_NOTIFICATIONS_ENABLED"), True),
        voice_notifications_enabled=_parse_bool(source.get("VOICE_NOTIFICATIONS_ENABLED"), True),
        notification_quiet_start=(source.get("NOTIFICATION_QUIET_START") or "").strip() or None,
        notification_quiet_end=(source.get("NOTIFICATION_QUIET_END") or "").strip() or None,
        memory_enabled=_parse_bool(source.get("JARVIS_MEMORY_ENABLED"), True),
        log_level=log_level,
        log_file=(source.get("JARVIS_LOG_FILE") or "").strip() or None,
    )


_default_config: JarvisConfig | None = None


def get_config() -> JarvisConfig:
    """Return the cached default :class:`JarvisConfig` instance."""
    global _default_config
    if _default_config is None:
        _default_config = load_config()
    return _default_config


def reset_config_cache() -> None:
    """Clear the cached configuration (useful for tests)."""
    global _default_config
    _default_config = None
