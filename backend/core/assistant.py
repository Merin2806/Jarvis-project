"""Main J.A.R.V.I.S. assistant lifecycle orchestrator."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any

from backend.automation.applications import ApplicationLauncher
from backend.automation.music import MusicPlayer
from backend.config import JarvisConfig
from backend.core.command_router import (
    CommandRouter,
    PendingConfirmation,
    ToolExecutionResult,
    build_default_registry,
)
from backend.core.conversation import ConversationManager
from backend.core.event_manager import EventManager, EventType
from backend.core.exceptions import TTSError, TTSInitializationError
from backend.core.personality import EXIT_MESSAGE, get_greeting
from backend.integrations.email import EmailService
from backend.integrations.wikipedia_service import WikipediaService
from backend.intelligence.context_manager import ContextManager
from backend.intelligence.llm import BaseLLMProvider, create_llm_provider
from backend.memory.conversation_memory import ConversationMemoryRepository
from backend.memory.database import JarvisDatabase
from backend.memory.user_preferences import UserMemoryRepository
from backend.voice.audio_manager import AudioManager, AudioState, AudioStateMachine
from backend.voice.speech_to_text import BaseSTTProvider, TranscriptResult, create_stt_provider
from backend.voice.text_to_speech import TextToSpeechService
from backend.voice.wake_word import WakeWordManager

logger = logging.getLogger("jarvis.core.assistant")


@dataclass
class AssistantResponse:
    """Structured result of handling one user message or voice command."""

    success: bool
    query: str
    response: str
    source: str  # "tool" | "llm" | "confirmation" | "error"
    conversation_id: str
    tool_name: str | None = None
    confirmation: dict[str, Any] | None = None
    should_exit: bool = False
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "success": self.success,
            "query": self.query,
            "response": self.response,
            "source": self.source,
            "conversation_id": self.conversation_id,
            "should_exit": self.should_exit,
        }
        if self.tool_name:
            payload["tool_name"] = self.tool_name
        if self.confirmation:
            payload["confirmation"] = self.confirmation
        if self.data:
            payload["data"] = self.data
        return payload


class JarvisAssistant:
    """Coordinates voice I/O, events, context, memory, tool execution, and LLM calls."""

    def __init__(
        self,
        config: JarvisConfig,
        *,
        event_manager: EventManager | None = None,
        tts_service: TextToSpeechService | None = None,
        stt_provider: BaseSTTProvider | None = None,
        wake_word_manager: WakeWordManager | None = None,
        audio_manager: AudioManager | None = None,
        llm_provider: BaseLLMProvider | None = None,
        database: JarvisDatabase | None = None,
        app_launcher: ApplicationLauncher | None = None,
        music_player: MusicPlayer | None = None,
        wikipedia_service: WikipediaService | None = None,
        email_service: EmailService | None = None,
    ) -> None:
        self.config = config
        self.events = event_manager or EventManager()
        self.state_machine = AudioStateMachine()

        # Memory & persistence
        self.db = database or JarvisDatabase(config.db_path)
        self.db.initialize()
        self.conversation_repo = ConversationMemoryRepository(self.db)
        self.memory_repo = UserMemoryRepository(self.db)

        # Runtime settings (hydrated from persisted preferences where supported)
        self._settings_lock = threading.Lock()
        self._settings: dict[str, Any] = self._load_initial_settings(config)

        # Voice subsystem
        self.audio_manager = audio_manager or AudioManager()
        self.tts = tts_service or TextToSpeechService(
            rate=int(self._settings["tts_rate"]),
            volume=float(self._settings["tts_volume"]),
            voice=self._settings["tts_voice"],
            driver=config.tts_driver,
        )
        self.tts.set_state_callback(self._on_tts_state_change)

        self.stt = stt_provider or create_stt_provider(str(self._settings["stt_provider"]))
        self.wake_word = wake_word_manager or WakeWordManager(
            enabled=bool(self._settings["wake_word_enabled"]),
            wake_word=str(self._settings["wake_word"]),
        )
        self.wake_word.set_callback(self._on_wake_word_detected)

        # Intelligence & context
        self.llm = llm_provider or create_llm_provider(
            config,
            provider_override=str(self._settings["llm_provider"]),
        )
        self.conversations = ConversationManager(
            repository=self.conversation_repo,
            persist_by_default=bool(self._settings["memory_enabled"]),
        )
        self.context_manager = ContextManager(
            memory_repo=self.memory_repo,
            memory_enabled=bool(self._settings["memory_enabled"]),
        )

        # Automation, integrations & tools
        self.app_launcher = app_launcher or ApplicationLauncher(app_paths=config.app_paths)
        self.music_player = music_player or MusicPlayer(music_dir=config.music_dir)
        self.wikipedia = wikipedia_service or WikipediaService()
        self.email_service = email_service or EmailService()
        self.tool_registry = build_default_registry(
            app_launcher=self.app_launcher,
            music_player=self.music_player,
            wikipedia_service=self.wikipedia,
            email_service=self.email_service,
            memory_repo=self.memory_repo,
            on_clear_conversations=self.conversation_repo.clear_all_conversations,
        )
        self.router = CommandRouter(self.tool_registry)

        self._stop_event = threading.Event()
        self._listening_lock = threading.Lock()
        self._is_listening = False

    def _load_initial_settings(self, config: JarvisConfig) -> dict[str, Any]:
        prefs = self.memory_repo.get_all_preferences()

        def _pref_bool(key: str, default: bool) -> bool:
            raw = prefs.get(key)
            if raw is None:
                return default
            return raw.strip().lower() in {"1", "true", "yes", "on"}

        def _pref_int(key: str, default: int) -> int:
            raw = prefs.get(key)
            if raw is None:
                return default
            try:
                return int(raw)
            except ValueError:
                return default

        def _pref_float(key: str, default: float) -> float:
            raw = prefs.get(key)
            if raw is None:
                return default
            try:
                return float(raw)
            except ValueError:
                return default

        raw_mic = prefs.get("mic_index")
        mic_index: int | None = config.mic_index
        if raw_mic is not None:
            mic_index = None if raw_mic == "" else _pref_int("mic_index", 0)

        return {
            "tts_rate": _pref_int("tts_rate", config.tts_rate),
            "tts_volume": _pref_float("tts_volume", config.tts_volume),
            "tts_voice": prefs.get("tts_voice", config.tts_voice) or None,
            "stt_provider": prefs.get("stt_provider", config.stt_provider),
            "stt_language": prefs.get("stt_language", config.stt_language),
            "mic_index": mic_index,
            "wake_word_enabled": _pref_bool("wake_word_enabled", config.wake_word_enabled),
            "wake_word": prefs.get("wake_word", config.wake_word),
            "llm_provider": prefs.get("llm_provider", config.llm_provider),
            "memory_enabled": _pref_bool("memory_enabled", config.memory_enabled),
        }

    def get_settings(self) -> dict[str, Any]:
        with self._settings_lock:
            result = dict(self._settings)
        result["gemini_configured"] = bool(self.config.gemini_api_key)
        result["gemini_model"] = self.config.gemini_model
        result["ollama_base_url"] = self.config.ollama_base_url
        result["ollama_model"] = self.config.ollama_model
        return result

    def update_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        allowed_keys = {
            "tts_rate",
            "tts_volume",
            "tts_voice",
            "stt_provider",
            "stt_language",
            "mic_index",
            "wake_word_enabled",
            "wake_word",
            "llm_provider",
            "memory_enabled",
        }
        with self._settings_lock:
            for key, value in updates.items():
                if key not in allowed_keys:
                    continue
                if key == "tts_rate":
                    val = max(50, min(400, int(value)))
                    self._settings[key] = val
                    self.memory_repo.set_preference(key, str(val))
                elif key == "tts_volume":
                    val = max(0.0, min(1.0, float(value)))
                    self._settings[key] = val
                    self.memory_repo.set_preference(key, str(val))
                elif key == "tts_voice":
                    val = str(value).strip() if value else None
                    self._settings[key] = val
                    self.memory_repo.set_preference(key, val or "")
                elif key == "stt_provider":
                    val = str(value).strip().lower()
                    if val in {"google", "faster-whisper"}:
                        self._settings[key] = val
                        self.memory_repo.set_preference(key, val)
                        self.stt = create_stt_provider(val)
                elif key == "stt_language":
                    val = str(value).strip()
                    if val:
                        self._settings[key] = val
                        self.memory_repo.set_preference(key, val)
                elif key == "mic_index":
                    if value is None or value == "":
                        self._settings[key] = None
                        self.memory_repo.set_preference(key, "")
                    else:
                        val = max(0, int(value))
                        self._settings[key] = val
                        self.memory_repo.set_preference(key, str(val))
                elif key == "wake_word_enabled":
                    val = bool(value)
                    self._settings[key] = val
                    self.memory_repo.set_preference(key, str(val).lower())
                elif key == "wake_word":
                    val = str(value).strip().lower()
                    if val:
                        self._settings[key] = val
                        self.memory_repo.set_preference(key, val)
                elif key == "llm_provider":
                    val = str(value).strip().lower()
                    if val in {"gemini", "ollama", "none"}:
                        self._settings[key] = val
                        self.memory_repo.set_preference(key, val)
                        self.llm = create_llm_provider(self.config, provider_override=val)
                elif key == "memory_enabled":
                    val = bool(value)
                    self._settings[key] = val
                    self.memory_repo.set_preference(key, str(val).lower())
                    self.context_manager.set_memory_enabled(val)

            self.tts.update_settings(
                rate=self._settings["tts_rate"],
                volume=self._settings["tts_volume"],
                voice=self._settings["tts_voice"] or "",
            )
            self.wake_word.configure(
                enabled=bool(self._settings["wake_word_enabled"]),
                wake_word=str(self._settings["wake_word"]),
            )
        return self.get_settings()

    def _set_state(self, state: AudioState, data: dict[str, Any] | None = None) -> None:
        self.state_machine.transition(state)
        self.events.publish(state.value, data)

    def _on_tts_state_change(self, speaking: bool, text: str) -> None:
        if speaking:
            self._set_state(AudioState.SPEAKING, {"response": text})
        else:
            if self.state_machine.state == AudioState.SPEAKING:
                self._set_state(AudioState.IDLE, {"message": "Jarvis is ready..."})

    def _on_wake_word_detected(self, wake_word: str) -> None:
        if self.tts.is_speaking:
            self.stop_speaking()
        self._set_state(
            AudioState.WAKE_WORD_DETECTED,
            {"message": f"Wake word '{wake_word}' detected."},
        )
        threading.Thread(target=self.listen_and_handle, kwargs={"speak_response": True}, daemon=True).start()

    def get_status(self) -> dict[str, Any]:
        mic_ok, mic_msg = self.audio_manager.check_microphone_available(self._settings.get("mic_index"))
        ww_status = self.wake_word.status()
        llm_info = self.llm.get_model_info()
        return {
            "state": self.state_machine.state.value,
            "is_listening": self._is_listening,
            "is_speaking": self.tts.is_speaking,
            "conversation_id": self.conversations.active_id,
            "microphone": {"available": mic_ok, "message": mic_msg},
            "wake_word": {
                "enabled": ww_status.enabled,
                "wake_word": ww_status.wake_word,
                "backend": ww_status.backend,
                "available": ww_status.available,
                "running": ww_status.running,
                "message": ww_status.message,
            },
            "llm": {
                "provider": llm_info["provider"],
                "model": llm_info["model"],
                "gemini_configured": bool(self.config.gemini_api_key),
            },
            "pending_confirmations": [
                p.to_public_dict() for p in self.tool_registry.confirmations.list_pending()
            ],
            "memory_enabled": self.context_manager.memory_enabled,
        }

    def speak(self, text: str, *, async_mode: bool = False) -> None:
        cleaned = (text or "").strip()
        if not cleaned:
            return
        try:
            if async_mode:
                self.tts.enqueue(cleaned)
            else:
                self.tts.speak(cleaned)
        except (TTSInitializationError, TTSError) as exc:
            logger.error("TTS playback failed: %s", exc)
            self.events.publish(EventType.WARNING, {"message": f"Speech output unavailable: {exc.message}"})
            self._set_state(AudioState.IDLE, {"message": cleaned})

    def stop_speaking(self) -> None:
        self.tts.interrupt()
        self.state_machine.force(AudioState.INTERRUPTED)
        self.events.publish(EventType.INTERRUPTED, {"message": "Speech interrupted."})
        self.state_machine.transition(AudioState.IDLE)
        self.events.publish(EventType.IDLE, {"message": "Jarvis is ready..."})

    def greet(self, *, speak_output: bool = True) -> str:
        user_name = self.memory_repo.get_preference("user_name")
        message = get_greeting(user_name=user_name)
        if speak_output:
            self.speak(message, async_mode=True)
        return message

    def listen_once(self) -> TranscriptResult:
        if not self._listening_lock.acquire(blocking=False):
            return TranscriptResult(
                text="",
                status="device_error",
                language=str(self._settings["stt_language"]),
                provider=self.stt.name,
                error="Already listening for a command.",
            )
        self._is_listening = True
        try:
            if self.tts.is_speaking:
                self.stop_speaking()
            self._set_state(AudioState.LISTENING, {"message": "Listening for your command..."})
            result = self.stt.listen_and_transcribe(
                language=str(self._settings["stt_language"]),
                mic_index=self._settings["mic_index"],
                pause_threshold=self.config.stt_pause_threshold,
                timeout=self.config.stt_timeout,
                phrase_time_limit=self.config.stt_phrase_time_limit,
            )
            if result.ok:
                self._set_state(
                    AudioState.PROCESSING,
                    {"query": result.text, "confidence": result.confidence},
                )
            elif result.status == "silence":
                self._set_state(AudioState.IDLE, {"message": "No speech detected."})
            elif result.status in {"network_error", "device_error", "unavailable"}:
                self._set_state(AudioState.ERROR, {"message": result.error or "Audio error."})
                self._set_state(AudioState.IDLE, {"message": "Jarvis is ready..."})
            else:
                self._set_state(AudioState.IDLE, {"message": result.error or "Could not understand speech."})
            return result
        finally:
            self._is_listening = False
            self._listening_lock.release()

    def listen_and_handle(self, *, speak_response: bool = True) -> AssistantResponse | None:
        transcript = self.listen_once()
        if not transcript.ok:
            return None
        return self.handle_text_message(transcript.text, speak_response=speak_response, emit_processing=False)

    def handle_text_message(
        self,
        text: str,
        *,
        speak_response: bool = False,
        emit_processing: bool = True,
        stream: bool = False,
    ) -> AssistantResponse:
        cleaned = (text or "").strip()
        if not cleaned:
            return AssistantResponse(
                success=False,
                query="",
                response="Please provide a command or message.",
                source="error",
                conversation_id=self.conversations.active_id,
            )

        if emit_processing:
            self._set_state(AudioState.PROCESSING, {"query": cleaned})

        self.conversations.add_message("user", cleaned)
        self.events.publish(
            EventType.MESSAGE,
            {
                "role": "user",
                "content": cleaned,
                "conversation_id": self.conversations.active_id,
            },
        )

        decision = self.router.route(cleaned)
        if decision.matched and decision.tool_name:
            return self._execute_tool_decision(cleaned, decision.tool_name, decision.arguments, speak_response=speak_response)

        # No deterministic tool matched -> send to configured LLM provider with context
        return self._handle_llm_turn(cleaned, speak_response=speak_response, stream=stream)

    def _execute_tool_decision(
        self,
        query: str,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        speak_response: bool,
    ) -> AssistantResponse:
        self.events.publish(
            EventType.TOOL_EXECUTING,
            {"tool_name": tool_name, "arguments": arguments},
        )
        outcome = self.tool_registry.request_or_execute(tool_name, arguments)

        if isinstance(outcome, PendingConfirmation):
            pub = outcome.to_public_dict()
            self.events.publish(EventType.CONFIRMATION_REQUIRED, pub)
            self.conversations.add_message("assistant", outcome.description)
            if speak_response:
                self.speak(outcome.description, async_mode=True)
            return AssistantResponse(
                success=True,
                query=query,
                response=outcome.description,
                source="confirmation",
                conversation_id=self.conversations.active_id,
                tool_name=tool_name,
                confirmation=pub,
            )

        return self._finalize_tool_result(query, outcome, speak_response=speak_response)

    def _finalize_tool_result(
        self,
        query: str,
        result: ToolExecutionResult,
        *,
        speak_response: bool,
    ) -> AssistantResponse:
        self.events.publish(
            EventType.TOOL_COMPLETED,
            {
                "tool_name": result.tool_name,
                "success": result.success,
                "message": result.message,
                "data": result.data,
            },
        )

        if result.should_stop_speaking:
            self.stop_speaking()

        if result.should_reset_conversation:
            self.conversations.reset_active()

        self.conversations.add_message("assistant", result.message)
        self.events.publish(
            EventType.MESSAGE,
            {
                "role": "assistant",
                "content": result.message,
                "conversation_id": self.conversations.active_id,
                "tool_name": result.tool_name,
            },
        )

        if result.should_exit:
            if speak_response:
                self.speak(EXIT_MESSAGE, async_mode=False)
            self.events.publish(EventType.EXIT, {"response": EXIT_MESSAGE})
            self.state_machine.force(AudioState.IDLE)
        elif speak_response:
            self.speak(result.message, async_mode=True)
        else:
            self._set_state(AudioState.IDLE, {"response": result.message})

        return AssistantResponse(
            success=result.success,
            query=query,
            response=result.message,
            source="tool",
            conversation_id=self.conversations.active_id,
            tool_name=result.tool_name,
            should_exit=result.should_exit,
            data=result.data,
        )

    def resolve_confirmation(
        self,
        confirmation_id: str,
        *,
        approve: bool,
        speak_response: bool = False,
    ) -> AssistantResponse:
        result = self.tool_registry.resolve_confirmation(confirmation_id, approve=approve)
        return self._finalize_tool_result(
            f"{'confirm' if approve else 'cancel'}:{confirmation_id}",
            result,
            speak_response=speak_response,
        )

    def _handle_llm_turn(
        self,
        query: str,
        *,
        speak_response: bool,
        stream: bool,
    ) -> AssistantResponse:
        self._set_state(AudioState.THINKING, {"message": "Thinking...", "query": query})
        ctx = self.context_manager.build_context(self.conversations.active_session, query)
        if ctx.trimmed_count > 0:
            self.conversations.set_summary(ctx.summary)

        if stream:
            chunks: list[str] = []
            try:
                for chunk in self.llm.stream_response(
                    ctx.messages,
                    system_prompt=ctx.system_prompt,
                ):
                    chunks.append(chunk)
                    self.events.publish(
                        EventType.STREAM_CHUNK,
                        {
                            "chunk": chunk,
                            "conversation_id": self.conversations.active_id,
                        },
                    )
                reply = "".join(chunks).strip()
                if not reply:
                    raise RuntimeError("Empty streamed response from AI provider.")
            except Exception as exc:
                msg = str(exc) or "Unable to generate an AI response."
                self._set_state(AudioState.ERROR, {"message": msg})
                self.conversations.add_message("assistant", msg)
                self.events.publish(
                    EventType.MESSAGE,
                    {
                        "role": "assistant",
                        "content": msg,
                        "conversation_id": self.conversations.active_id,
                        "error": True,
                    },
                )
                self._set_state(AudioState.IDLE, {"response": msg})
                return AssistantResponse(
                    success=False,
                    query=query,
                    response=msg,
                    source="error",
                    conversation_id=self.conversations.active_id,
                )
        else:
            llm_response = self.llm.generate_response(
                ctx.messages,
                system_prompt=ctx.system_prompt,
            )
            if not llm_response.success:
                err_msg = llm_response.error or "Unable to generate an AI response."
                self.events.publish(EventType.ERROR, {"message": err_msg})
                self.conversations.add_message("assistant", err_msg)
                self.events.publish(
                    EventType.MESSAGE,
                    {
                        "role": "assistant",
                        "content": err_msg,
                        "conversation_id": self.conversations.active_id,
                        "error": True,
                    },
                )
                self._set_state(AudioState.IDLE, {"response": err_msg})
                return AssistantResponse(
                    success=False,
                    query=query,
                    response=err_msg,
                    source="error",
                    conversation_id=self.conversations.active_id,
                )
            reply = llm_response.text

        self.conversations.add_message("assistant", reply)
        self.events.publish(
            EventType.MESSAGE,
            {
                "role": "assistant",
                "content": reply,
                "conversation_id": self.conversations.active_id,
                "provider": self.llm.name,
                "model": self.llm.model,
            },
        )
        if speak_response:
            self.speak(reply, async_mode=True)
        else:
            self._set_state(AudioState.IDLE, {"response": reply})

        return AssistantResponse(
            success=True,
            query=query,
            response=reply,
            source="llm",
            conversation_id=self.conversations.active_id,
            data={"provider": self.llm.name, "model": self.llm.model},
        )

    def start_background_services(self) -> None:
        if self._settings.get("wake_word_enabled"):
            self.wake_word.start()

    def shutdown(self) -> None:
        self._stop_event.set()
        self.wake_word.stop()
        self.tts.shutdown()
        self.events.publish(EventType.EXIT, {"response": EXIT_MESSAGE})
