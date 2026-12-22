"""Tests for Milestone 1.1 — Cross-Platform Foundation."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from backend.automation.applications import ApplicationLauncher, validate_url
from backend.automation.music import MusicPlayer
from backend.config import load_config
from backend.core.exceptions import (
    ApplicationNotFoundError,
    ConfigurationError,
    MusicLibraryError,
    TTSInitializationError,
    UnsupportedPlatformError,
)
from backend.core.logging_config import redact_secrets
from backend.core.platform_utils import (
    OSPlatform,
    detect_platform,
    get_tts_driver,
    get_user_dir,
    require_supported_platform,
)
from backend.voice.text_to_speech import TextToSpeechService, VoiceInfo, _select_best_voice


class TestPlatformDetection:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Windows", OSPlatform.WINDOWS),
            ("windows", OSPlatform.WINDOWS),
            ("Darwin", OSPlatform.MACOS),
            ("Linux", OSPlatform.LINUX),
            ("FreeBSD", OSPlatform.UNKNOWN),
            ("", OSPlatform.UNKNOWN),
        ],
    )
    def test_detect_platform(self, raw: str, expected: OSPlatform) -> None:
        assert detect_platform(raw) == expected

    def test_get_tts_driver(self) -> None:
        assert get_tts_driver(OSPlatform.WINDOWS) == "sapi5"
        assert get_tts_driver(OSPlatform.MACOS) == "nsss"
        assert get_tts_driver(OSPlatform.LINUX) is None

    def test_get_user_dir_windows_uses_userprofile(self) -> None:
        music = get_user_dir(
            "music",
            target=OSPlatform.WINDOWS,
            env={"USERPROFILE": r"C:\Users\DemoUser"},
        )
        assert music.parts[-1] == "Music"
        assert "DemoUser" in str(music)

    def test_get_user_dir_linux_uses_xdg(self) -> None:
        docs = get_user_dir(
            "documents",
            target=OSPlatform.LINUX,
            env={"XDG_DOCUMENTS_DIR": "/tmp/custom-docs"},
        )
        assert docs == Path("/tmp/custom-docs")

    def test_get_user_dir_invalid_name_raises(self) -> None:
        with pytest.raises(ValueError):
            get_user_dir("nonexistent")

    def test_require_supported_platform_raises_for_unknown(self) -> None:
        with pytest.raises(UnsupportedPlatformError):
            require_supported_platform(OSPlatform.UNKNOWN)


class TestConfiguration:
    def test_defaults_load_cleanly(self) -> None:
        cfg = load_config({}, load_dotenv_file=False)
        assert cfg.host == "localhost"
        assert cfg.port == 8000
        assert cfg.tts_rate == 170
        assert cfg.tts_volume == 1.0
        assert cfg.stt_language == "en-IN"
        assert cfg.llm_provider == "gemini"
        assert cfg.gemini_api_key is None

    def test_env_overrides_and_secret_safety(self) -> None:
        secret = "AIzaSyFakeSecretValueForTesting123456"
        cfg = load_config(
            {
                "JARVIS_PORT": "9001",
                "JARVIS_TTS_RATE": "185",
                "JARVIS_TTS_VOLUME": "0.8",
                "JARVIS_APP_PATHS": '{"Visual Studio Code": "/custom/code"}',
                "GEMINI_API_KEY": secret,
                "JARVIS_WAKE_WORD_ENABLED": "true",
            },
            load_dotenv_file=False,
        )
        assert cfg.port == 9001
        assert cfg.tts_rate == 185
        assert cfg.tts_volume == 0.8
        assert cfg.app_paths == {"visual studio code": "/custom/code"}
        assert cfg.wake_word_enabled is True
        assert secret not in repr(cfg)
        public = cfg.to_public_dict()
        assert public["gemini_configured"] is True
        assert secret not in str(public)

    @pytest.mark.parametrize(
        "bad_env",
        [
            {"JARVIS_PORT": "99999"},
            {"JARVIS_PORT": "abc"},
            {"JARVIS_TTS_RATE": "10"},
            {"JARVIS_TTS_VOLUME": "2.5"},
            {"JARVIS_STT_PROVIDER": "unknown-stt"},
            {"JARVIS_LLM_PROVIDER": "invalid-llm"},
            {"JARVIS_APP_PATHS": "{not json}"},
            {"JARVIS_WAKE_WORD_ENABLED": "maybe"},
        ],
    )
    def test_invalid_config_raises(self, bad_env: dict[str, str]) -> None:
        with pytest.raises(ConfigurationError):
            load_config(bad_env, load_dotenv_file=False)

    def test_secret_redaction_filter(self) -> None:
        leaked = "GEMINI_API_KEY=AIzaSyFakeSecretValueForTesting123456"
        redacted = redact_secrets(leaked)
        assert "AIzaSyFakeSecretValueForTesting123456" not in redacted
        assert "[REDACTED]" in redacted


class TestTTSService:
    def _make_mock_engine(self, voices: list[SimpleNamespace]) -> MagicMock:
        engine = MagicMock()
        engine.getProperty.side_effect = lambda key: voices if key == "voices" else None
        return engine

    def test_selects_driver_and_reuses_single_engine(self) -> None:
        voices = [
            SimpleNamespace(id="com.apple.voice.Samantha", name="Samantha", languages=[b"en-US"]),
            SimpleNamespace(id="com.apple.voice.Daniel", name="Daniel", languages=[b"en-GB"]),
        ]
        mock_engine = self._make_mock_engine(voices)
        factory = MagicMock(return_value=mock_engine)

        tts = TextToSpeechService(
            rate=170,
            volume=1.0,
            platform_target=OSPlatform.MACOS,
            engine_factory=factory,
        )
        tts.speak("Hello sir.")
        tts.speak("How may I assist you?")

        factory.assert_called_once_with("nsss")
        assert mock_engine.say.call_count == 2
        assert mock_engine.runAndWait.call_count == 2
        assert tts.selected_voice is not None
        assert tts.selected_voice.name == "Daniel"

    def test_windows_driver_and_british_male_preference(self) -> None:
        voices = [
            SimpleNamespace(id="win-zira", name="Microsoft Zira Desktop", languages=["en-US"]),
            SimpleNamespace(id="win-george", name="Microsoft George Desktop", languages=["en-GB"]),
        ]
        factory = MagicMock(return_value=self._make_mock_engine(voices))
        tts = TextToSpeechService(platform_target=OSPlatform.WINDOWS, engine_factory=factory)
        tts.initialize()

        factory.assert_called_once_with("sapi5")
        assert tts.selected_voice is not None
        assert tts.selected_voice.name == "Microsoft George Desktop"

    def test_manual_voice_override_and_fallback(self) -> None:
        voices = [
            VoiceInfo(id="v1", name="Samantha", languages=("en-us",)),
            VoiceInfo(id="v2", name="Rishi", languages=("en-in",)),
        ]
        assert _select_best_voice(voices, preferred_voice="rishi", platform_target=OSPlatform.MACOS) == voices[1]
        # Missing preferred voice falls back gracefully to English voice
        assert _select_best_voice(voices, preferred_voice="missing", platform_target=OSPlatform.MACOS) == voices[0]
        assert _select_best_voice([], preferred_voice="anything") is None

    def test_init_error_wrapped(self) -> None:
        def broken_factory(driver: str | None) -> None:
            raise RuntimeError("audio driver unavailable")

        tts = TextToSpeechService(platform_target=OSPlatform.MACOS, engine_factory=broken_factory)
        with pytest.raises(TTSInitializationError):
            tts.speak("test")

    def test_list_voices_and_stop(self) -> None:
        voices = [SimpleNamespace(id="v1", name="Daniel", languages=["en-GB"])]
        mock_engine = self._make_mock_engine(voices)
        tts = TextToSpeechService(
            platform_target=OSPlatform.MACOS,
            engine_factory=lambda _d: mock_engine,
        )
        listed = tts.list_voices()
        assert len(listed) == 1
        assert listed[0].id == "v1"
        tts.stop()
        mock_engine.stop.assert_called_once()


class TestApplicationLauncher:
    def test_macos_launch_chrome_and_vscode(self) -> None:
        runner = MagicMock()
        launcher = ApplicationLauncher(
            platform_target=OSPlatform.MACOS,
            runner=runner,
            macos_bundle_check=lambda name: name in {"Google Chrome", "Visual Studio Code"},
            which=lambda _cmd: None,
        )
        res = launcher.launch("v s code")
        assert res.success is True
        runner.assert_called_once_with(["open", "-a", "Visual Studio Code"])

    def test_windows_launch_via_which_and_env_fallback(self) -> None:
        runner = MagicMock()
        expected_exe = Path("/fake/localappdata/Programs/Microsoft VS Code/Code.exe")
        launcher = ApplicationLauncher(
            platform_target=OSPlatform.WINDOWS,
            env={"LOCALAPPDATA": "/fake/localappdata"},
            runner=runner,
            which=lambda _cmd: None,
            exists=lambda p: p == expected_exe,
        )
        res = launcher.launch("vscode")
        assert res.success is True
        runner.assert_called_once_with([str(expected_exe)])

    def test_linux_launch_via_which(self) -> None:
        runner = MagicMock()
        launcher = ApplicationLauncher(
            platform_target=OSPlatform.LINUX,
            runner=runner,
            which=lambda cmd: "/usr/bin/code" if cmd == "code" else None,
        )
        res = launcher.launch("visual studio code")
        assert res.success is True
        runner.assert_called_once_with(["/usr/bin/code"])

    def test_configured_custom_app_path(self, tmp_path: Path) -> None:
        fake_app = tmp_path / "MyApp.app"
        fake_app.mkdir()
        runner = MagicMock()
        launcher = ApplicationLauncher(
            platform_target=OSPlatform.MACOS,
            app_paths={"my app": str(fake_app)},
            runner=runner,
        )
        res = launcher.launch("my app")
        assert res.success is True
        runner.assert_called_once_with(["open", "-a", str(fake_app)])

    def test_missing_app_raises_meaningful_error(self) -> None:
        launcher = ApplicationLauncher(
            platform_target=OSPlatform.MACOS,
            macos_bundle_check=lambda _name: False,
            which=lambda _cmd: None,
        )
        with pytest.raises(ApplicationNotFoundError):
            launcher.launch("nonexistent app")

    def test_url_validation(self) -> None:
        assert validate_url("https://www.google.com") == "https://www.google.com"
        with pytest.raises(ValueError):
            validate_url("file:///etc/passwd")
        with pytest.raises(ValueError):
            validate_url("javascript:alert(1)")


class TestMusicPlayer:
    def test_missing_directory_raises(self, tmp_path: Path) -> None:
        player = MusicPlayer(music_dir=tmp_path / "does-not-exist", platform_target=OSPlatform.MACOS)
        with pytest.raises(MusicLibraryError, match="does not exist"):
            player.play()

    def test_empty_or_non_audio_directory_raises(self, tmp_path: Path) -> None:
        (tmp_path / "notes.txt").write_text("hello")
        (tmp_path / ".hidden.mp3").write_bytes(b"")
        player = MusicPlayer(music_dir=tmp_path, platform_target=OSPlatform.MACOS)
        with pytest.raises(MusicLibraryError, match="No playable audio files"):
            player.play()

    def test_discovers_and_plays_matching_track(self, tmp_path: Path) -> None:
        (tmp_path / "alpha.mp3").write_bytes(b"fake")
        (tmp_path / "beta.flac").write_bytes(b"fake")
        (tmp_path / "readme.txt").write_text("ignore")
        opened: list[tuple[Path, OSPlatform]] = []

        player = MusicPlayer(
            music_dir=tmp_path,
            platform_target=OSPlatform.MACOS,
            opener=lambda p, plat: opened.append((p, plat)),
        )
        tracks = player.list_tracks()
        assert [t.name for t in tracks] == ["alpha.mp3", "beta.flac"]

        result = player.play("beta")
        assert result.success is True
        assert result.track_name == "beta"
        assert opened == [(tmp_path / "beta.flac", OSPlatform.MACOS)]


class TestWikipediaCleaner:
    def test_preserves_words_containing_filler_substrings(self) -> None:
        from jarvis import clean_wikipedia_query

        assert clean_wikipedia_query("jarvis tell me about machine learning on wikipedia") == "machine learning"
        assert clean_wikipedia_query("hi jarvis what is python according to wikipedia") == "python"
