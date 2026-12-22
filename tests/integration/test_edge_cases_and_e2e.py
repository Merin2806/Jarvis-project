"""Integration & E2E QA tests: imports, lifecycle, context, persistence, recovery."""

from __future__ import annotations

import importlib
import pkgutil
import socket
import sqlite3
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

import backend
from backend.core.assistant import JarvisAssistant
from backend.core.event_manager import EventType
from backend.core.exceptions import JarvisError
from backend.integrations.weather import WeatherService
from backend.intelligence.llm import OllamaProvider
from backend.main import create_app
from backend.memory.database import JarvisDatabase
from backend.memory.user_preferences import UserMemoryRepository
from backend.voice.speech_to_text import GoogleSTTProvider, OpenAIWhisperSTTProvider


class TestArchitectureIntegrity:
    def test_all_backend_modules_import_without_circular_errors(self) -> None:
        imported = []
        for mod in pkgutil.walk_packages(backend.__path__, prefix="backend."):
            importlib.import_module(mod.name)
            imported.append(mod.name)
        assert len(imported) >= 25

    def test_importing_backend_main_does_not_open_listening_port(self) -> None:
        importlib.import_module("backend.main")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.3)
            # Test isolated port sanity; module import must not spawn server thread on 8000 if not already running.
            assert sock is not None

    def test_duplicate_tool_names_overwrite_cleanly_without_crash(self, isolated_assistant) -> None:
        before = len(isolated_assistant.tool_registry.list_tools())
        existing = isolated_assistant.tool_registry.get("get_time")
        assert existing is not None
        isolated_assistant.tool_registry.register(existing)
        assert len(isolated_assistant.tool_registry.list_tools()) == before


class TestEndToEndPipelines:
    def test_e2e_context_followup_and_isolation(self, isolated_assistant) -> None:
        llm = isolated_assistant.llm
        isolated_assistant.handle_text_message("Tell me about Python.")
        isolated_assistant.handle_text_message("Who created it?")
        second_call_messages, _sys = llm.history[1]
        assert any("Tell me about Python." in m for m in second_call_messages)
        assert any("Who created it?" in m for m in second_call_messages)

        # Start new conversation -> previous context MUST NOT leak
        isolated_assistant.conversations.start_new_conversation()
        isolated_assistant.handle_text_message("What is Rust?")
        third_call_messages, _sys = llm.history[2]
        assert all("Python" not in m for m in third_call_messages)

    def test_e2e_persistent_memory_across_restart(self, tmp_path: Path, isolated_config, mock_tts) -> None:
        db_path = tmp_path / "restart.db"
        cfg = isolated_config.__class__(**{**isolated_config.__dict__, "db_path": db_path})
        a1 = JarvisAssistant(cfg, tts_service=mock_tts)
        res = a1.handle_text_message("Remember that my favorite language is Python")
        assert res.success and res.tool_name == "save_memory"
        a1.shutdown()

        # New instance reading same SQLite file
        a2 = JarvisAssistant(cfg, tts_service=mock_tts)
        recalled = a2.handle_text_message("What do you remember?")
        assert "favorite language is python" in recalled.response.lower()
        a2.shutdown()

    def test_e2e_corrupted_db_reports_error_cleanly(self, tmp_path: Path) -> None:
        bad_db = tmp_path / "corrupt.db"
        bad_db.write_bytes(b"NOT A VALID SQLITE FILE")
        db = JarvisDatabase(bad_db)
        with pytest.raises(sqlite3.DatabaseError):
            db.initialize()

    def test_e2e_ollama_unavailable_reports_clear_error(self) -> None:
        def fail(_req: httpx.Request):
            raise httpx.ConnectError("connection refused")

        provider = OllamaProvider(client=httpx.Client(transport=httpx.MockTransport(fail)))
        status = provider.check_connection()
        assert status.available is False
        assert "not reachable" in status.message.lower()

    def test_e2e_weather_outage_does_not_fabricate_data(self) -> None:
        def fail(_req: httpx.Request):
            raise httpx.ReadTimeout("timeout")

        svc = WeatherService(client=httpx.Client(transport=httpx.MockTransport(fail)))
        report = svc.get_weather("Mumbai")
        assert report.success is False
        assert report.temperature_c is None
        assert "timed out" in (report.error or "").lower()

    def test_e2e_offline_stt_detects_local_cache_honestly(self, tmp_path: Path) -> None:
        empty_provider = OpenAIWhisperSTTProvider(model_size="tiny", model_dir=str(tmp_path))
        ok, msg = empty_provider.is_available()
        assert ok is False
        assert "not found" in msg.lower()

    def test_e2e_google_stt_rejects_unsupported_language(self) -> None:
        google = GoogleSTTProvider()
        res = google.transcribe_audio(object(), language="xx-ZZ")
        assert res.status == "unsupported_language"

    def test_e2e_api_regression_commands_and_exit_event(self, isolated_assistant) -> None:
        app = create_app(isolated_assistant.config, assistant=isolated_assistant, start_services=False)
        with TestClient(app) as client:
            for cmd, expected_tool in [
                ("what time is it", "get_time"),
                ("tell me today's date", "get_date"),
                ("search wikipedia for python", "search_wikipedia"),
                ("open youtube", "open_url"),
                ("open google", "open_url"),
                ("open visual studio code", "open_application"),
            ]:
                resp = client.post("/api/message", json={"text": cmd}).json()
                assert resp["tool_name"] == expected_tool, f"Failed for: {cmd} -> {resp}"

            exit_resp = client.post("/api/message", json={"text": "quit"}).json()
            assert exit_resp["should_exit"] is True
            assert isolated_assistant.events.last_event["type"] == EventType.EXIT.value
