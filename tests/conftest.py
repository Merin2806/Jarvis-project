"""Shared isolated pytest fixtures for J.A.R.V.I.S. QA suite."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from backend.automation.applications import ApplicationLauncher
from backend.automation.music import MusicPlayer
from backend.config import load_config
from backend.core.assistant import JarvisAssistant
from backend.integrations.wikipedia_service import WikipediaResult, WikipediaService
from backend.intelligence.llm import BaseLLMProvider, LLMResponse, ProviderStatus
from backend.voice.text_to_speech import TextToSpeechService
from backend.voice.wake_word import BaseWakeWordDetector, WakeWordManager


class MockLLM(BaseLLMProvider):
    name = "mock-llm"
    model = "mock-1"

    def __init__(self, reply: str = "Certainly.") -> None:
        self.reply = reply
        self.history: list[tuple[list[str], str | None]] = []

    def generate_response(self, messages, *, system_prompt=None, temperature=0.6, max_tokens=512):
        self.history.append(([f"{m.role}:{m.content}" for m in messages], system_prompt))
        return LLMResponse(text=self.reply, provider=self.name, model=self.model, success=True)

    def check_connection(self):
        return ProviderStatus(self.name, self.model, True, "Mock LLM OK")


class DisabledWakeWord(BaseWakeWordDetector):
    backend_name = "mock-ww"

    def initialize(self):
        return False, "Mock unavailable"

    def is_available(self):
        return False, "Mock unavailable"

    def start(self, on_detected):
        return False

    def stop(self):
        return None

    def detect(self, audio_chunk):
        return 0.0

    def reset(self):
        return None

    def get_status(self):
        return {"backend": "mock-ww", "model": "hey_jarvis", "initialized": False, "last_error": None}


@pytest.fixture()
def isolated_config(tmp_path: Path):
    return load_config(
        {
            "JARVIS_DB_PATH": str(tmp_path / "test_jarvis.db"),
            "JARVIS_MUSIC_DIR": str(tmp_path / "music"),
            "JARVIS_LLM_PROVIDER": "gemini",
            "GEMINI_API_KEY": "AIzaSyMockTestKeyOnlyNeverReal0000000",
        },
        load_dotenv_file=False,
    )


@pytest.fixture()
def mock_tts() -> TextToSpeechService:
    engine = MagicMock()
    engine.getProperty.return_value = [SimpleNamespace(id="v1", name="Daniel", languages=["en-GB"])]
    return TextToSpeechService(engine_factory=lambda _d: engine)


@pytest.fixture()
def isolated_assistant(tmp_path: Path, isolated_config, mock_tts) -> JarvisAssistant:
    wiki = MagicMock(spec=WikipediaService)
    wiki.search.return_value = WikipediaResult(
        success=True,
        query="python",
        title="Python",
        summary="Python is a high-level programming language.",
    )
    return JarvisAssistant(
        isolated_config,
        tts_service=mock_tts,
        wake_word_manager=WakeWordManager(enabled=False, detector=DisabledWakeWord()),
        llm_provider=MockLLM(),
        app_launcher=ApplicationLauncher(
            runner=MagicMock(),
            url_opener=lambda _u: True,
            macos_bundle_check=lambda _n: True,
        ),
        music_player=MusicPlayer(music_dir=tmp_path / "music", opener=lambda _p, _pl: None),
        wikipedia_service=wiki,
    )
