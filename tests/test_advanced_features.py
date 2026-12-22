"""Automated tests for Wake-Word, Online/Offline STT, VAD, Weather, News, Calendar, Reminders, Notifications, and Briefing."""

from __future__ import annotations

import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.automation.applications import ApplicationLauncher
from backend.automation.music import MusicPlayer
from backend.config import load_config
from backend.core.assistant import JarvisAssistant
from backend.core.event_manager import EventManager
from backend.integrations.briefing import DailyBriefingService
from backend.integrations.calendar import CalendarService, parse_natural_datetime
from backend.integrations.news import NewsService, parse_rss_xml
from backend.integrations.notifications import NotificationService, _in_quiet_hours
from backend.integrations.reminders import ReminderService
from backend.integrations.weather import WeatherService, weather_code_to_text
from backend.integrations.wikipedia_service import WikipediaService
from backend.intelligence.llm import DisabledLLMProvider
from backend.main import create_app
from backend.memory.database import JarvisDatabase
from backend.voice.audio_manager import AudioManager, AudioState, AudioStateMachine, EnergyVAD
from backend.voice.speech_to_text import BaseSTTProvider, STTManager, TranscriptResult
from backend.voice.text_to_speech import TextToSpeechService
from backend.voice.wake_word import BaseWakeWordDetector, WakeWordManager


class StubSTTProvider(BaseSTTProvider):
    def __init__(self, name: str, result: TranscriptResult, *, offline: bool = False, available: bool = True) -> None:
        self.name = name
        self._result = result
        self.is_offline = offline
        self._available = available
        self.calls = 0

    def is_available(self):
        return (self._available, "Ready" if self._available else "Not installed")

    def transcribe_audio(self, audio_data, *, language="en-IN"):
        self.calls += 1
        return self._result


class StubWakeWordDetector(BaseWakeWordDetector):
    backend_name = "stub"

    def __init__(self, available: bool = False) -> None:
        self._available = available
        self._initialized = False
        self.paused = False

    def initialize(self):
        self._initialized = self._available
        return (self._available, "OK" if self._available else "Missing openwakeword")

    def is_available(self):
        return (self._available, "OK" if self._available else "Missing openwakeword")

    def start(self, on_detected):
        return self._available

    def stop(self):
        return None

    def detect(self, audio_chunk):
        return 0.0

    def reset(self):
        return None

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def get_status(self):
        return {"backend": "stub", "model": "hey_jarvis", "initialized": self._initialized, "last_error": None}


class TestAudioAndVAD:
    def test_energy_vad_detects_silence_and_speech(self) -> None:
        vad = EnergyVAD(energy_threshold=0.02)
        silence = np.zeros(1600, dtype=np.int16)
        speech = (np.sin(np.linspace(0, 50, 1600)) * 15000).astype(np.int16)
        assert vad.is_speech(silence) is False
        assert vad.is_speech(speech) is True
        norm = vad.normalize(speech)
        assert float(np.max(np.abs(norm))) <= 0.91

    def test_audio_manager_serializes_mic_access(self) -> None:
        mgr = AudioManager()
        with mgr.acquire_microphone("stt", blocking=False) as got1:
            assert got1 is True
            assert mgr.active_mic_owner == "stt"
            with mgr.acquire_microphone("wake_word", blocking=False) as got2:
                assert got2 is False
        assert mgr.active_mic_owner is None

    def test_state_machine_supports_transcribing(self) -> None:
        sm = AudioStateMachine()
        assert sm.transition(AudioState.LISTENING) == AudioState.LISTENING
        assert sm.transition(AudioState.TRANSCRIBING) == AudioState.TRANSCRIBING
        assert sm.transition(AudioState.PROCESSING) == AudioState.PROCESSING


class TestSTTModes:
    def test_offline_mode_never_calls_online_provider(self) -> None:
        online = StubSTTProvider("google", TranscriptResult("online", "success", "en-IN", "google"))
        offline = StubSTTProvider("faster-whisper", TranscriptResult("offline hello", "success", "en-IN", "faster-whisper", mode_used="offline"), offline=True)
        switches: list[tuple[str, str, str]] = []
        mgr = STTManager(
            mode="offline",
            online_provider=online,
            offline_provider=offline,
            on_provider_change=lambda p, m, r: switches.append((p, m, r)),
        )
        with patch("backend.voice.speech_to_text.capture_microphone_audio", return_value=(object(), None, None)):
            res = mgr.listen_and_transcribe(language="en-IN")
        assert online.calls == 0
        assert offline.calls == 1
        assert res.ok and res.mode_used == "offline"
        assert switches and switches[0][1] == "offline"

    def test_auto_mode_falls_back_on_network_error(self) -> None:
        online = StubSTTProvider("google", TranscriptResult("", "network_error", "en-IN", "google", error="offline"))
        offline = StubSTTProvider("faster-whisper", TranscriptResult("fallback ok", "success", "en-IN", "faster-whisper", mode_used="offline"), offline=True)
        switches: list[tuple[str, str, str]] = []
        mgr = STTManager(
            mode="auto",
            online_provider=online,
            offline_provider=offline,
            on_provider_change=lambda p, m, r: switches.append((p, m, r)),
        )
        with patch("backend.voice.speech_to_text.capture_microphone_audio", return_value=(object(), None, None)):
            res = mgr.listen_and_transcribe(language="en-IN")
        assert res.ok is True
        assert res.text == "fallback ok"
        assert res.mode_used == "offline"
        assert res.fallback_notice is not None
        assert switches[0][0] == "faster-whisper"


class TestWakeWordManager:
    def test_pause_resume_and_honest_unavailable(self) -> None:
        det = StubWakeWordDetector(available=True)
        mgr = WakeWordManager(enabled=True, wake_word="hey_jarvis", threshold=0.6, detector=det)
        st = mgr.start()
        assert st.running is True
        mgr.pause()
        assert det.paused is True
        mgr.resume()
        assert det.paused is False
        mgr.stop()

        unavail = WakeWordManager(enabled=True, detector=StubWakeWordDetector(available=False))
        st2 = unavail.start()
        assert st2.available is False and st2.running is False


class TestWeatherAndNews:
    def test_weather_open_meteo_parse_and_cache(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            if "geocoding-api" in str(request.url):
                return httpx.Response(200, json={"results": [{"name": "Pune", "country": "India", "latitude": 18.52, "longitude": 73.85, "timezone": "Asia/Kolkata"}]})
            return httpx.Response(
                200,
                json={
                    "current": {"temperature_2m": 27.5, "apparent_temperature": 28.0, "relative_humidity_2m": 55, "weather_code": 2, "wind_speed_10m": 12.0},
                    "daily": {"time": ["2026-12-22", "2026-12-23"], "weather_code": [2, 61], "temperature_2m_max": [30, 26], "temperature_2m_min": [18, 17], "precipitation_probability_max": [10, 70], "sunrise": ["07:00", "07:01"], "sunset": ["18:05", "18:06"]},
                    "hourly": {"time": ["2026-12-22T10:00"], "temperature_2m": [27.5], "precipitation_probability": [10], "weather_code": [2]},
                },
            )

        svc = WeatherService(client=httpx.Client(transport=httpx.MockTransport(handler)), cache_ttl_seconds=300)
        r1 = svc.get_weather("Pune")
        assert r1.success and r1.city == "Pune" and r1.cached is False
        assert weather_code_to_text(2) == "Partly cloudy"
        assert "Tomorrow in Pune" in r1.to_speech_summary(day_offset=1)

        r2 = svc.get_weather("Pune")
        assert r2.success and r2.cached is True
        assert calls["count"] == 2  # served from cache on second call

    def test_news_rss_parse_dedupe_and_malformed(self) -> None:
        rss_xml = """<?xml version="1.0"?>
        <rss><channel>
          <item><title>AI Breakthrough Announced</title><link>https://example.com/1</link><pubDate>Mon, 22 Dec 2026</pubDate><description>&lt;b&gt;Big news&lt;/b&gt;</description><source>Example</source></item>
          <item><title>AI Breakthrough Announced</title><link>https://example.com/dup</link><pubDate>Mon, 22 Dec 2026</pubDate></item>
          <item><title>Unsafe link</title><link>javascript:alert(1)</link></item>
        </channel></rss>"""
        parsed = parse_rss_xml(rss_xml, fallback_source="Feed", category="ai")
        assert len(parsed) == 3
        assert parsed[0].summary == "Big news"
        assert parsed[2].url == ""  # unsafe scheme stripped
        assert parse_rss_xml("<broken", fallback_source="Feed", category="ai") == []

        client = httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(200, text=rss_xml)))
        svc = NewsService(client=client)
        report = svc.get_headlines("ai", limit=5)
        assert report.success
        assert len(report.articles) == 2  # duplicate title removed


class TestCalendarRemindersNotificationsBriefing:
    def test_calendar_crud_and_natural_date_parsing(self, tmp_path: Path) -> None:
        db = JarvisDatabase(tmp_path / "cal.db")
        db.initialize()
        cal = CalendarService(db=db, timezone="Asia/Kolkata")
        now = datetime.datetime(2026, 12, 22, 9, 0, tzinfo=datetime.timezone.utc)
        parsed = parse_natural_datetime("tomorrow at 10 AM", tz_name="Asia/Kolkata", now=now)
        assert parsed is not None and parsed.day == 23 and parsed.hour == 10

        ev = cal.create_event(title="Project Sync", start_at="tomorrow at 10 AM")
        assert ev.id > 0
        assert len(cal.list_events(search="project")) == 1
        updated = cal.update_event(ev.id, title="Updated Sync")
        assert updated is not None and updated.title == "Updated Sync"
        assert cal.delete_event(ev.id) is True

    def test_reminders_persist_missed_recovery_snooze_and_recurrence(self, tmp_path: Path) -> None:
        db = JarvisDatabase(tmp_path / "rem.db")
        db.initialize()
        triggered: list[tuple[str, bool]] = []
        svc = ReminderService(
            db=db,
            timezone="Asia/Kolkata",
            on_due=lambda rem, missed: triggered.append((rem.title, missed)),
        )
        past = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=30)
        rem = svc.create_reminder(title="Submit assignment", due_at=past, recurrence_rule="daily")

        # Simulate restart with fresh service instance
        restarted = ReminderService(
            db=JarvisDatabase(tmp_path / "rem.db"),
            timezone="Asia/Kolkata",
            on_due=lambda r, missed: triggered.append((r.title, missed)),
        )
        due = restarted.check_due_reminders()
        assert len(due) == 1 and due[0][1] is True  # flagged as missed
        # Second check must not duplicate alert
        assert restarted.check_due_reminders() == []

        # Completing recurring reminder creates the next pending occurrence
        restarted.complete_reminder(rem.id)
        pending_after = restarted.list_pending()
        assert len(pending_after) == 1 and pending_after[0].title == "Submit assignment"

        snoozed = restarted.snooze_reminder(pending_after[0].id, minutes=10)
        assert snoozed is not None and snoozed.status == "snoozed"

    def test_notifications_dedupe_and_quiet_hours(self, tmp_path: Path) -> None:
        db = JarvisDatabase(tmp_path / "notif.db")
        db.initialize()
        spoke: list[str] = []
        desktop: list[tuple[str, str]] = []
        svc = NotificationService(
            event_manager=EventManager(),
            db=db,
            speak_callback=spoke.append,
            desktop_sender=lambda t, m: desktop.append((t, m)) or True,
        )
        r1 = svc.notify(category="reminder", title="Reminder", message="Study", dedupe_key="k1")
        r2 = svc.notify(category="reminder", title="Reminder", message="Study", dedupe_key="k1")
        assert r1.delivered_in_app and r1.delivered_voice and r1.delivered_desktop
        assert r2.skipped_reason == "duplicate"

        late = datetime.datetime(2026, 12, 22, 23, 30)
        assert _in_quiet_hours(late, "23:00", "07:00") is True
        assert _in_quiet_hours(datetime.datetime(2026, 12, 22, 12, 0), "23:00", "07:00") is False

    def test_briefing_handles_partial_failures(self, tmp_path: Path) -> None:
        db = JarvisDatabase(tmp_path / "brief.db")
        db.initialize()
        broken_weather = WeatherService(client=httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(500))))
        broken_news = NewsService(client=httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(500))))
        brief = DailyBriefingService(
            weather_service=broken_weather,
            news_service=broken_news,
            calendar_service=CalendarService(db=db),
            reminder_service=ReminderService(db=db),
        ).generate()
        assert "weather" in brief.unavailable_sections
        assert "news" in brief.unavailable_sections
        assert "could not be retrieved" in brief.summary_text


class TestRoutingAndAPIEndpoints:
    def test_advanced_routing_and_rest_api(self, tmp_path: Path) -> None:
        cfg = load_config(
            {"JARVIS_DB_PATH": str(tmp_path / "api.db"), "JARVIS_LLM_PROVIDER": "none"},
            load_dotenv_file=False,
        )
        engine = MagicMock()
        engine.getProperty.return_value = [SimpleNamespace(id="v1", name="Daniel", languages=["en-GB"])]
        mock_weather = MagicMock(spec=WeatherService)
        mock_weather.get_weather.return_value = SimpleNamespace(
            success=True,
            city="Pune",
            to_dict=lambda: {"success": True, "city": "Pune", "temperature_c": 26},
            to_speech_summary=lambda day_offset=0: "In Pune it is 26°C.",
        )
        mock_news = MagicMock(spec=NewsService)
        mock_news.supported_categories = ["top", "ai"]
        mock_news.get_headlines.return_value = SimpleNamespace(
            success=True,
            articles=[],
            to_dict=lambda: {"success": True, "category": "ai", "articles": []},
            to_speech_summary=lambda max_items=4: "No AI headlines.",
        )

        assistant = JarvisAssistant(
            cfg,
            tts_service=TextToSpeechService(engine_factory=lambda _d: engine),
            wake_word_manager=WakeWordManager(enabled=False, detector=StubWakeWordDetector(False)),
            llm_provider=DisabledLLMProvider(),
            app_launcher=ApplicationLauncher(runner=MagicMock(), url_opener=lambda _u: True),
            music_player=MusicPlayer(music_dir=tmp_path / "music"),
            wikipedia_service=MagicMock(spec=WikipediaService),
            weather_service=mock_weather,
            news_service=mock_news,
        )

        assert assistant.router.route("What's the weather in Pune tomorrow?").tool_name == "get_weather"
        assert assistant.router.route("Give me the latest AI news").arguments == {"category": "ai"}
        assert assistant.router.route("Remind me to study at 8 PM").tool_name == "create_reminder"
        assert assistant.router.route("What meetings do I have tomorrow?").arguments == {"day_offset": 1}
        assert assistant.router.route("Give me my daily briefing").tool_name == "daily_briefing"

        app = create_app(cfg, assistant=assistant, start_services=False)
        with TestClient(app) as client:
            assert client.get("/api/weather?city=Pune").json()["city"] == "Pune"
            assert client.get("/api/news?category=ai").json()["category"] == "ai"
            assert "offline_ready" in client.get("/api/stt/status").json()

            rem = client.post("/api/reminders", json={"title": "Review PR", "due_at": "in 30 minutes"}).json()
            assert rem["id"] > 0
            assert len(client.get("/api/reminders").json()["reminders"]) == 1
            assert client.post(f"/api/reminders/{rem['id']}/complete").json()["status"] == "completed"

            ev = client.post("/api/calendar", json={"title": "Standup", "start_at": "tomorrow at 10 AM"}).json()
            assert ev["id"] > 0
            assert len(client.get("/api/calendar").json()["events"]) == 1
            assert client.delete(f"/api/calendar/{ev['id']}").json()["deleted"] is True

            brief = client.get("/api/briefing").json()
            assert "summary_text" in brief
