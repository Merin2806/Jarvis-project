"""Comprehensive automated tests for Milestones 1.2 through 1.7."""

from __future__ import annotations

import asyncio
import datetime
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.automation.applications import ApplicationLauncher, LaunchResult
from backend.automation.music import MusicPlayer
from backend.config import load_config
from backend.core.assistant import JarvisAssistant
from backend.core.command_router import CommandRouter, PendingConfirmation, ToolRegistry, ToolSpec, build_default_registry
from backend.core.conversation import ConversationManager
from backend.core.event_manager import EventManager, EventType, build_event_payload
from backend.core.exceptions import JarvisError
from backend.integrations.wikipedia_service import WikipediaResult, WikipediaService, clean_wikipedia_query
from backend.intelligence.context_manager import ContextManager
from backend.intelligence.llm import (
    DisabledLLMProvider,
    GeminiProvider,
    LLMMessage,
    LLMResponse,
    OllamaProvider,
    ProviderStatus,
    BaseLLMProvider,
)
from backend.main import create_app
from backend.memory.conversation_memory import ConversationMemoryRepository
from backend.memory.database import JarvisDatabase
from backend.memory.user_preferences import UserMemoryRepository, contains_secret
from backend.voice.audio_manager import AudioState, AudioStateMachine
from backend.voice.speech_to_text import BaseSTTProvider, TranscriptResult, create_stt_provider
from backend.voice.text_to_speech import TextToSpeechService
from backend.voice.wake_word import BaseWakeWordDetector, WakeWordManager


class FakeLLM(BaseLLMProvider):
    name = "fake"
    model = "fake-1"

    def __init__(self, reply: str = "Certainly, sir.") -> None:
        self.reply = reply
        self.calls: list[tuple[list[LLMMessage], str | None]] = []

    def generate_response(self, messages, *, system_prompt=None, temperature=0.6, max_tokens=512):
        self.calls.append((list(messages), system_prompt))
        return LLMResponse(text=self.reply, provider=self.name, model=self.model, success=True)

    def check_connection(self):
        return ProviderStatus(self.name, self.model, True, "Fake LLM ready.")


class FakeSTT(BaseSTTProvider):
    name = "fake-stt"

    def __init__(self, result: TranscriptResult) -> None:
        self._result = result

    def transcribe_audio(self, audio_data, *, language="en-IN"):
        return self._result

    def listen_and_transcribe(self, **kwargs):
        return self._result

    def is_available(self):
        return True, "Ready"


class UnavailableWakeWord(BaseWakeWordDetector):
    backend_name = "openwakeword"

    def initialize(self):
        return False, "openWakeWord not installed"

    def is_available(self):
        return False, "openWakeWord not installed"

    def start(self, on_detected):
        return False

    def stop(self):
        return None

    def detect(self, audio_chunk):
        return 0.0

    def reset(self):
        return None

    def get_status(self):
        return {"backend": "openwakeword", "model": "hey_jarvis", "initialized": False, "last_error": None}


def _make_mock_tts() -> TextToSpeechService:
    engine = MagicMock()
    engine.getProperty.return_value = [SimpleNamespace(id="v1", name="Daniel", languages=["en-GB"])]
    return TextToSpeechService(engine_factory=lambda _d: engine)


def _make_test_assistant(tmp_path: Path, *, llm: BaseLLMProvider | None = None, stt: BaseSTTProvider | None = None):
    cfg = load_config(
        {
            "JARVIS_DB_PATH": str(tmp_path / "jarvis.db"),
            "JARVIS_MUSIC_DIR": str(tmp_path / "music"),
            "JARVIS_LLM_PROVIDER": "gemini",
        },
        load_dotenv_file=False,
    )
    launcher = ApplicationLauncher(
        runner=MagicMock(),
        url_opener=lambda _u: True,
        macos_bundle_check=lambda _n: True,
    )
    wiki = MagicMock(spec=WikipediaService)
    wiki.search.return_value = WikipediaResult(
        success=True,
        query="python",
        title="Python",
        summary="Python is a high-level programming language.",
    )
    return JarvisAssistant(
        cfg,
        tts_service=_make_mock_tts(),
        stt_provider=stt or FakeSTT(TranscriptResult("hello", "success", "en-IN", "fake")),
        wake_word_manager=WakeWordManager(enabled=False, detector=UnavailableWakeWord()),
        llm_provider=llm or FakeLLM(),
        app_launcher=launcher,
        music_player=MusicPlayer(music_dir=tmp_path / "music", opener=lambda _p, _pl: None),
        wikipedia_service=wiki,
    )


class TestEventManager:
    def test_standardized_payload_format(self) -> None:
        payload = build_event_payload(EventType.SPEAKING, {"response": "Hello."})
        assert payload["type"] == "speaking"
        assert "timestamp" in payload
        assert payload["data"] == {"response": "Hello."}

    def test_fan_out_to_multiple_subscribers(self) -> None:
        async def run() -> None:
            manager = EventManager()
            sub1 = manager.subscribe()
            sub2 = manager.subscribe()
            assert manager.subscriber_count == 2
            # Drain initial idle events
            sub1[1].get_nowait()
            sub2[1].get_nowait()

            manager.publish(EventType.LISTENING, {"message": "Listening"})
            await asyncio.sleep(0)
            ev1 = sub1[1].get_nowait()
            ev2 = sub2[1].get_nowait()
            assert ev1["type"] == "listening"
            assert ev2["type"] == "listening"
            manager.unsubscribe(sub1)
            manager.unsubscribe(sub2)
            assert manager.subscriber_count == 0

        asyncio.run(run())


class TestVoiceSystem:
    def test_audio_state_machine_valid_and_invalid_transitions(self) -> None:
        sm = AudioStateMachine()
        assert sm.state == AudioState.IDLE
        assert sm.transition(AudioState.LISTENING) == AudioState.LISTENING
        assert sm.transition(AudioState.PROCESSING) == AudioState.PROCESSING
        # Invalid direct jump back to wake_word_detected should be ignored
        assert sm.transition(AudioState.WAKE_WORD_DETECTED) == AudioState.PROCESSING
        assert sm.transition(AudioState.THINKING) == AudioState.THINKING
        assert sm.transition(AudioState.SPEAKING) == AudioState.SPEAKING
        assert sm.transition(AudioState.INTERRUPTED) == AudioState.INTERRUPTED
        assert sm.transition(AudioState.IDLE) == AudioState.IDLE

    def test_tts_queue_and_interrupt(self) -> None:
        tts = _make_test_assistant_tts()
        tts.enqueue("First sentence.")
        tts.enqueue("Second sentence.")
        tts.wait_until_done(timeout=2.0)
        assert tts.is_speaking is False
        tts.interrupt()
        assert tts.stop_requested is True
        tts.shutdown()

    def test_wake_word_honestly_reports_unavailable(self) -> None:
        mgr = WakeWordManager(enabled=True, wake_word="hey jarvis", detector=UnavailableWakeWord())
        status = mgr.start()
        assert status.available is False
        assert status.running is False
        assert "not installed" in status.message

    def test_stt_factory_falls_back_to_google(self) -> None:
        provider = create_stt_provider("faster-whisper")
        assert provider.name in {"faster-whisper", "google"}


def _make_test_assistant_tts() -> TextToSpeechService:
    engine = MagicMock()
    engine.getProperty.return_value = [SimpleNamespace(id="v1", name="Daniel", languages=["en-GB"])]
    return TextToSpeechService(engine_factory=lambda _d: engine)


class TestLLMProviders:
    def test_gemini_uses_header_not_url_and_parses_response(self) -> None:
        captured: dict[str, object] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["api_key_header"] = request.headers.get("x-goog-api-key")
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"text": "Certainly. Machine learning learns patterns from data."}]}}
                    ]
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        provider = GeminiProvider(api_key="test-secret-key", model="gemini-2.5-flash", client=client)
        res = provider.generate_response([LLMMessage("user", "What is ML?")], system_prompt="Be concise.")
        assert res.success is True
        assert "Machine learning" in res.text
        assert "test-secret-key" not in str(captured["url"])
        assert captured["api_key_header"] == "test-secret-key"

    def test_gemini_missing_key_returns_clear_error(self) -> None:
        provider = GeminiProvider(api_key=None)
        res = provider.generate_response([LLMMessage("user", "Hi")])
        assert res.success is False
        assert "GEMINI_API_KEY" in (res.error or "")

    def test_ollama_provider_generate_and_health(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/tags":
                return httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})
            return httpx.Response(200, json={"message": {"content": "Hello from local Ollama."}})

        client = httpx.Client(transport=httpx.MockTransport(handler))
        provider = OllamaProvider(model="llama3.2", client=client)
        assert provider.check_connection().available is True
        res = provider.generate_response([LLMMessage("user", "Hello")])
        assert res.success is True
        assert "Ollama" in res.text

    def test_disabled_provider(self) -> None:
        provider = DisabledLLMProvider()
        assert provider.check_connection().available is False
        assert provider.generate_response([LLMMessage("user", "Hi")]).success is False


class TestContextAndMemory:
    def test_sqlite_memory_crud_and_secret_rejection(self, tmp_path: Path) -> None:
        db = JarvisDatabase(tmp_path / "mem.db")
        db.initialize()
        repo = UserMemoryRepository(db)

        saved = repo.save_memory("User prefers concise British answers", memory_type="preference", importance=5)
        assert saved.id > 0

        with pytest.raises(JarvisError):
            repo.save_memory("My API key is AIzaSyFakeKey1234567890123456")
        assert contains_secret("password: hunter2") is True

        updated = repo.update_memory(saved.id, content="User prefers concise Python examples")
        assert updated is not None and "Python" in updated.memory_content

        relevant = repo.retrieve_relevant_memories("help with python code")
        assert any(m.id == saved.id for m in relevant)

        # Preferences persist independently across fresh repository instances
        repo.set_preference("user_name", "Riya")
        reopened = UserMemoryRepository(JarvisDatabase(tmp_path / "mem.db"))
        assert reopened.get_preference("user_name") == "Riya"
        assert reopened.delete_memory(saved.id) is True

    def test_conversation_isolation_and_context_trimming(self, tmp_path: Path) -> None:
        db = JarvisDatabase(tmp_path / "conv.db")
        db.initialize()
        conv_repo = ConversationMemoryRepository(db)
        mem_repo = UserMemoryRepository(db)
        mem_repo.save_memory("Working on Jarvis voice assistant project", importance=4)

        mgr = ConversationManager(conv_repo)
        sess_a = mgr.active_session
        for i in range(10):
            mgr.add_message("user", f"Question {i} about Python")
            mgr.add_message("assistant", f"Answer {i} about Python")

        sess_b = mgr.start_new_conversation(title="Fresh session")
        mgr.add_message("user", "Completely unrelated question")
        assert len(sess_b.messages) == 1
        assert sess_a.id != sess_b.id

        ctx_mgr = ContextManager(max_messages=6, memory_repo=mem_repo, memory_enabled=True)
        built = ctx_mgr.build_context(sess_a, "Tell me more about Python")
        assert len(built.messages) == 6
        assert built.trimmed_count == 14
        assert "Question 0" in built.summary
        assert "Jarvis voice assistant" in built.system_prompt


class TestToolRegistryAndRouter:
    def test_natural_language_routing_and_wikipedia_clean(self, tmp_path: Path) -> None:
        assistant = _make_test_assistant(tmp_path)
        assert assistant.router.route("Can you take me to YouTube?").tool_name == "open_url"
        assert assistant.router.route("Jarvis, launch VS Code").tool_name == "open_application"
        assert assistant.router.route("What is the time?").tool_name == "get_time"
        assert assistant.router.route("Tell me today's date").tool_name == "get_date"
        assert assistant.router.route("Explain quantum computing").matched is False
        assert clean_wikipedia_query("tell me about machine learning on wikipedia") == "machine learning"

    def test_argument_validation_rejects_unexpected_params(self) -> None:
        registry = ToolRegistry()
        registry.register(
            ToolSpec(
                name="echo",
                description="Echo",
                category="info",
                handler=lambda args: None,  # type: ignore[return-value]
            )
        )
        res = registry.request_or_execute("echo", {"sneaky": "value"})
        assert not isinstance(res, PendingConfirmation)
        assert res.success is False
        assert "Unexpected argument" in res.message

    def test_sensitive_action_requires_confirmation_and_cancel_leaves_file(self, tmp_path: Path) -> None:
        target = tmp_path / "important.txt"
        target.write_text("keep me")
        assistant = _make_test_assistant(tmp_path)

        pending = assistant.handle_text_message(f"delete file {target}", speak_response=False)
        assert pending.source == "confirmation"
        assert pending.confirmation is not None
        assert target.exists()  # Must NOT delete before confirmation!

        # Cancel leaves file untouched
        cancelled = assistant.resolve_confirmation(pending.confirmation["confirmation_id"], approve=False)
        assert cancelled.success is True
        assert target.exists()

        # Re-request and approve actually deletes
        pending2 = assistant.handle_text_message(f"delete file {target}", speak_response=False)
        assert pending2.confirmation is not None
        confirmed = assistant.resolve_confirmation(pending2.confirmation["confirmation_id"], approve=True)
        assert confirmed.success is True
        assert not target.exists()

        # Reusing the same confirmation ID fails safely
        reused = assistant.resolve_confirmation(pending2.confirmation["confirmation_id"], approve=True)
        assert reused.success is False


class TestFastAPIEndpoints:
    def test_rest_api_flow(self, tmp_path: Path) -> None:
        fake_llm = FakeLLM("Certainly. Python was created by Guido van Rossum.")
        assistant = _make_test_assistant(tmp_path, llm=fake_llm)
        app = create_app(assistant.config, assistant=assistant, start_services=False)

        with TestClient(app) as client:
            assert client.get("/api/health").json() == {"status": "ok"}

            # Deterministic tool command
            time_resp = client.post("/api/message", json={"text": "what is the time"}).json()
            assert time_resp["source"] == "tool"
            assert time_resp["tool_name"] == "get_time"

            # Conversational LLM turn + follow-up context
            ai_resp = client.post("/api/message", json={"text": "Who created Python?"}).json()
            assert ai_resp["source"] == "llm"
            assert "Guido" in ai_resp["response"]

            # Settings persist to SQLite
            put_settings = client.put("/api/settings", json={"tts_rate": 190, "memory_enabled": True}).json()
            assert put_settings["tts_rate"] == 190

            # Memory CRUD API
            mem = client.post("/api/memories", json={"content": "Likes dark red HUD", "importance": 4}).json()
            assert mem["id"] > 0
            assert len(client.get("/api/memories").json()["memories"]) == 1
            assert client.delete(f"/api/memories/{mem['id']}").json()["deleted"] is True

            # Secret rejected via API with 400
            bad_mem = client.post("/api/memories", json={"content": "api_key=AIzaSyFakeSecret123456789012"})
            assert bad_mem.status_code == 400

            # Tools list
            tools = client.get("/api/tools").json()["tools"]
            assert any(t["name"] == "delete_file" and t["requires_confirmation"] for t in tools)

            # Exit returns should_exit=True and publishes exit event
            exit_resp = client.post("/api/message", json={"text": "exit"}).json()
            assert exit_resp["should_exit"] is True
            assert assistant.events.last_event["type"] == "exit"

            # Conversation reset
            reset = client.post("/api/conversations/reset").json()
            assert reset["messages"] == []
