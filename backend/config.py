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
    stt_provider: str = "google"
    stt_language: str = "en-IN"
    stt_pause_threshold: float = 2.0
    stt_timeout: float | None = 10.0
    stt_phrase_time_limit: float | None = 15.0
    mic_index: int | None = None

    # Wake word
    wake_word_enabled: bool = False
    wake_word: str = "hey jarvis"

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
            "frontend_url": self.frontend_url,
            "tts_rate": self.tts_rate,
            "tts_volume": self.tts_volume,
            "tts_voice": self.tts_voice,
            "stt_provider": self.stt_provider,
            "stt_language": self.stt_language,
            "stt_pause_threshold": self.stt_pause_threshold,
            "mic_index": self.mic_index,
            "wake_word_enabled": self.wake_word_enabled,
            "wake_word": self.wake_word,
            "llm_provider": self.llm_provider,
            "gemini_configured": bool(self.gemini_api_key),
            "gemini_model": self.gemini_model,
            "ollama_base_url": self.ollama_base_url,
            "ollama_model": self.ollama_model,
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
    if stt_provider not in {"google", "faster-whisper"}:
        raise ConfigurationError(
            f"JARVIS_STT_PROVIDER must be 'google' or 'faster-whisper', got {stt_provider!r}"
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
        frontend_url=(source.get("JARVIS_FRONTEND_URL") or "http://localhost:5173").strip(),
        cors_origins=_parse_list(
            source.get("JARVIS_CORS_ORIGINS"),
            ("http://localhost:5173", "http://127.0.0.1:5173"),
        ),
        tts_driver=(source.get("JARVIS_TTS_DRIVER") or "").strip() or None,
        tts_rate=_parse_int(source.get("JARVIS_TTS_RATE"), 170, name="JARVIS_TTS_RATE", min_value=50, max_value=400),
        tts_volume=_parse_float(source.get("JARVIS_TTS_VOLUME"), 1.0, name="JARVIS_TTS_VOLUME", min_value=0.0, max_value=1.0),
        tts_voice=(source.get("JARVIS_TTS_VOICE") or "").strip() or None,
        stt_provider=stt_provider,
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
        wake_word=(source.get("JARVIS_WAKE_WORD") or "hey jarvis").strip().lower(),
        music_dir=music_dir,
        app_paths=app_paths,
        db_path=db_path,
        llm_provider=llm_provider,
        gemini_api_key=(source.get("GEMINI_API_KEY") or "").strip() or None,
        gemini_model=(source.get("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip(),
        ollama_base_url=(source.get("OLLAMA_BASE_URL") or "http://localhost:11434").strip().rstrip("/"),
        ollama_model=(source.get("OLLAMA_MODEL") or "llama3.2").strip(),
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
