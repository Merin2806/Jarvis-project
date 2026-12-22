"""REST API endpoints connecting the React HUD to the J.A.R.V.I.S. backend."""

from __future__ import annotations

import threading
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.assistant import JarvisAssistant
from backend.core.event_manager import EventType
from backend.core.exceptions import JarvisError, TTSInitializationError
from backend.voice.speech_to_text import SUPPORTED_LANGUAGES


class MessageRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    speak: bool = False
    stream: bool = False


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)


class ConfirmationRequest(BaseModel):
    confirmation_id: str = Field(..., min_length=1)
    approve: bool
    speak: bool = False


class SettingsUpdateRequest(BaseModel):
    tts_rate: int | None = Field(default=None, ge=50, le=400)
    tts_volume: float | None = Field(default=None, ge=0.0, le=1.0)
    tts_voice: str | None = None
    stt_mode: str | None = None
    stt_provider: str | None = None
    offline_stt_provider: str | None = None
    whisper_model: str | None = None
    stt_language: str | None = None
    mic_index: int | None = Field(default=None, ge=0)
    wake_word_enabled: bool | None = None
    wake_word: str | None = None
    wake_word_threshold: float | None = Field(default=None, ge=0.05, le=0.99)
    wake_word_timeout: float | None = Field(default=None, ge=2.0, le=60.0)
    llm_provider: str | None = None
    memory_enabled: bool | None = None
    weather_default_city: str | None = None
    reminders_enabled: bool | None = None
    desktop_notifications_enabled: bool | None = None
    voice_notifications_enabled: bool | None = None


class ReminderCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    due_at: str = Field(..., min_length=1)
    description: str = Field(default="", max_length=1000)
    recurrence_rule: str | None = None


class ReminderUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    due_at: str | None = None
    recurrence_rule: str | None = None


class ReminderSnoozeRequest(BaseModel):
    minutes: int = Field(default=15, ge=1, le=1440)


class CalendarEventCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    start_at: str = Field(..., min_length=1)
    end_at: str | None = None
    description: str = Field(default="", max_length=1000)
    location: str = Field(default="", max_length=200)


class CalendarEventUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    start_at: str | None = None
    end_at: str | None = None
    description: str | None = None
    location: str | None = None


class MemoryCreateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=1000)
    memory_type: str = Field(default="fact", max_length=50)
    importance: int = Field(default=3, ge=1, le=5)


class MemoryUpdateRequest(BaseModel):
    content: str | None = Field(default=None, min_length=1, max_length=1000)
    memory_type: str | None = Field(default=None, max_length=50)
    importance: int | None = Field(default=None, ge=1, le=5)


class NewConversationRequest(BaseModel):
    title: str = "New Conversation"
    persist: bool | None = None


def create_api_router(assistant: JarvisAssistant) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["jarvis"])

    @router.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @router.get("/status")
    def status() -> dict[str, Any]:
        return assistant.get_status()

    @router.post("/message")
    def send_message(payload: MessageRequest) -> dict[str, Any]:
        result = assistant.handle_text_message(
            payload.text,
            speak_response=payload.speak,
            stream=payload.stream,
        )
        return result.to_dict()

    @router.post("/listen")
    def trigger_listen() -> dict[str, Any]:
        threading.Thread(
            target=assistant.listen_and_handle,
            kwargs={"speak_response": True},
            daemon=True,
        ).start()
        return {"accepted": True, "message": "Listening started."}

    @router.post("/speak")
    def speak(payload: SpeakRequest) -> dict[str, Any]:
        assistant.speak(payload.text, async_mode=True)
        return {"accepted": True}

    @router.post("/stop")
    def stop_speaking() -> dict[str, Any]:
        assistant.stop_speaking()
        return {"stopped": True}

    @router.post("/confirm")
    def resolve_confirmation(payload: ConfirmationRequest) -> dict[str, Any]:
        result = assistant.resolve_confirmation(
            payload.confirmation_id,
            approve=payload.approve,
            speak_response=payload.speak,
        )
        return result.to_dict()

    @router.get("/confirmations")
    def list_confirmations() -> dict[str, Any]:
        return {
            "pending": [
                item.to_public_dict()
                for item in assistant.tool_registry.confirmations.list_pending()
            ]
        }

    # --- Conversations ---
    @router.get("/conversations")
    def list_conversations() -> dict[str, Any]:
        return {
            "active_id": assistant.conversations.active_id,
            "conversations": assistant.conversations.list_recent(limit=25),
        }

    @router.get("/conversations/active")
    def get_active_conversation() -> dict[str, Any]:
        session = assistant.conversations.active_session
        return {
            "id": session.id,
            "title": session.title,
            "summary": session.summary,
            "persist": session.persist,
            "messages": [m.to_dict() for m in session.messages],
        }

    @router.post("/conversations/new")
    def new_conversation(payload: NewConversationRequest | None = None) -> dict[str, Any]:
        req = payload or NewConversationRequest()
        session = assistant.conversations.start_new_conversation(
            title=req.title,
            persist=req.persist,
        )
        return {"id": session.id, "title": session.title, "persist": session.persist, "messages": []}

    @router.post("/conversations/reset")
    def reset_conversation() -> dict[str, Any]:
        session = assistant.conversations.reset_active()
        return {"id": session.id, "title": session.title, "messages": []}

    @router.post("/conversations/{conversation_id}/switch")
    def switch_conversation(conversation_id: str) -> dict[str, Any]:
        session = assistant.conversations.switch_conversation(conversation_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return {
            "id": session.id,
            "title": session.title,
            "summary": session.summary,
            "messages": [m.to_dict() for m in session.messages],
        }

    # --- Persistent memories ---
    @router.get("/memories")
    def list_memories() -> dict[str, Any]:
        items = assistant.memory_repo.list_memories(limit=100)
        return {
            "enabled": assistant.context_manager.memory_enabled,
            "memories": [
                {
                    "id": m.id,
                    "memory_type": m.memory_type,
                    "memory_content": m.memory_content,
                    "source": m.source,
                    "importance": m.importance,
                    "created_at": m.created_at,
                    "updated_at": m.updated_at,
                }
                for m in items
            ],
        }

    @router.post("/memories")
    def create_memory(payload: MemoryCreateRequest) -> dict[str, Any]:
        try:
            record = assistant.memory_repo.save_memory(
                payload.content,
                memory_type=payload.memory_type,
                importance=payload.importance,
            )
            return {
                "id": record.id,
                "memory_type": record.memory_type,
                "memory_content": record.memory_content,
                "importance": record.importance,
            }
        except JarvisError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc

    @router.put("/memories/{memory_id}")
    def update_memory(memory_id: int, payload: MemoryUpdateRequest) -> dict[str, Any]:
        try:
            record = assistant.memory_repo.update_memory(
                memory_id,
                content=payload.content,
                memory_type=payload.memory_type,
                importance=payload.importance,
            )
        except JarvisError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        if record is None:
            raise HTTPException(status_code=404, detail="Memory not found.")
        return {
            "id": record.id,
            "memory_type": record.memory_type,
            "memory_content": record.memory_content,
            "importance": record.importance,
        }

    @router.delete("/memories/{memory_id}")
    def delete_memory(memory_id: int) -> dict[str, Any]:
        deleted = assistant.memory_repo.delete_memory(memory_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Memory not found.")
        return {"deleted": True, "id": memory_id}

    # --- Settings & device metadata ---
    @router.get("/settings")
    def get_settings() -> dict[str, Any]:
        return assistant.get_settings()

    @router.put("/settings")
    def update_settings(payload: SettingsUpdateRequest) -> dict[str, Any]:
        updates = {k: v for k, v in payload.model_dump(exclude_unset=True).items()}
        try:
            return assistant.update_settings(updates)
        except JarvisError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc

    @router.get("/voices")
    def list_voices() -> dict[str, Any]:
        try:
            voices = assistant.tts.list_voices()
        except TTSInitializationError as exc:
            return {"voices": [], "error": exc.message}
        return {
            "selected": assistant.tts.selected_voice.id if assistant.tts.selected_voice else None,
            "voices": [
                {
                    "id": v.id,
                    "name": v.name,
                    "languages": list(v.languages),
                    "gender": v.gender,
                }
                for v in voices
            ],
        }

    @router.get("/microphones")
    def list_microphones() -> dict[str, Any]:
        devices = assistant.audio_manager.list_input_devices()
        return {
            "microphones": [
                {
                    "index": d.index,
                    "name": d.name,
                    "default_sample_rate": d.default_sample_rate,
                }
                for d in devices
            ]
        }

    @router.get("/languages")
    def list_languages() -> dict[str, Any]:
        return {"languages": [{"code": k, "label": v} for k, v in SUPPORTED_LANGUAGES.items()]}

    @router.get("/tools")
    def list_tools() -> dict[str, Any]:
        return {"tools": assistant.tool_registry.list_tools()}

    @router.get("/llm/status")
    def llm_status() -> dict[str, Any]:
        st = assistant.llm.check_connection()
        return {
            "provider": st.provider,
            "model": st.model,
            "available": st.available,
            "message": st.message,
        }

    @router.get("/stt/status")
    def stt_status() -> dict[str, Any]:
        return assistant.stt_manager.get_status()

    # --- Real-time intelligence ---
    @router.get("/weather")
    def get_weather(city: str | None = None, refresh: bool = False) -> dict[str, Any]:
        report = assistant.weather.get_weather(city, use_cache=not refresh)
        data = report.to_dict()
        if report.success:
            assistant.events.publish(EventType.WEATHER_UPDATED, data)
        return data

    @router.get("/news")
    def get_news(category: str = "top", limit: int = 5, refresh: bool = False) -> dict[str, Any]:
        report = assistant.news.get_headlines(category, limit=limit, use_cache=not refresh)
        data = report.to_dict()
        data["categories"] = assistant.news.supported_categories
        if report.success:
            assistant.events.publish(EventType.NEWS_UPDATED, data)
        return data

    @router.get("/briefing")
    def get_briefing(city: str | None = None, news_category: str = "technology") -> dict[str, Any]:
        user_name = assistant.memory_repo.get_preference("user_name")
        return assistant.briefing.generate(
            city=city,
            news_category=news_category,
            user_name=user_name,
        ).to_dict()

    # --- Calendar ---
    @router.get("/calendar/status")
    def calendar_status() -> dict[str, Any]:
        return assistant.calendar.get_provider_status()

    @router.get("/calendar")
    def list_calendar(day_offset: int | None = None, search: str | None = None) -> dict[str, Any]:
        if day_offset is not None:
            events = assistant.calendar.list_events_for_day(day_offset)
        else:
            events = assistant.calendar.list_events(search=search, limit=50)
        return {
            "timezone": assistant.calendar.timezone,
            "events": [e.to_dict() for e in events],
        }

    @router.post("/calendar")
    def create_calendar_event(payload: CalendarEventCreateRequest) -> dict[str, Any]:
        try:
            event = assistant.calendar.create_event(
                title=payload.title,
                start_at=payload.start_at,
                end_at=payload.end_at,
                description=payload.description,
                location=payload.location,
            )
            data = event.to_dict()
            assistant.events.publish(EventType.CALENDAR_UPDATED, data)
            return data
        except JarvisError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc

    @router.put("/calendar/{event_id}")
    def update_calendar_event(event_id: int, payload: CalendarEventUpdateRequest) -> dict[str, Any]:
        try:
            updated = assistant.calendar.update_event(
                event_id,
                title=payload.title,
                start_at=payload.start_at,
                end_at=payload.end_at,
                description=payload.description,
                location=payload.location,
            )
        except JarvisError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        if updated is None:
            raise HTTPException(status_code=404, detail="Calendar event not found.")
        data = updated.to_dict()
        assistant.events.publish(EventType.CALENDAR_UPDATED, data)
        return data

    @router.delete("/calendar/{event_id}")
    def delete_calendar_event(event_id: int) -> dict[str, Any]:
        deleted = assistant.calendar.delete_event(event_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Calendar event not found.")
        assistant.events.publish(EventType.CALENDAR_UPDATED, {"deleted": True, "id": event_id})
        return {"deleted": True, "id": event_id}

    # --- Reminders ---
    @router.get("/reminders")
    def list_reminders(status: str | None = None) -> dict[str, Any]:
        items = assistant.reminders.list_reminders(status=status)
        return {
            "enabled": assistant.reminders.enabled,
            "reminders": [r.to_dict() for r in items],
        }

    @router.post("/reminders")
    def create_reminder(payload: ReminderCreateRequest) -> dict[str, Any]:
        try:
            rem = assistant.reminders.create_reminder(
                title=payload.title,
                due_at=payload.due_at,
                description=payload.description,
                recurrence_rule=payload.recurrence_rule,
            )
            data = rem.to_dict()
            assistant.events.publish(EventType.REMINDER_CREATED, data)
            return data
        except JarvisError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc

    @router.put("/reminders/{reminder_id}")
    def update_reminder(reminder_id: int, payload: ReminderUpdateRequest) -> dict[str, Any]:
        try:
            updated = assistant.reminders.update_reminder(
                reminder_id,
                title=payload.title,
                description=payload.description,
                due_at=payload.due_at,
                recurrence_rule=payload.recurrence_rule,
            )
        except JarvisError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        if updated is None:
            raise HTTPException(status_code=404, detail="Reminder not found.")
        return updated.to_dict()

    @router.post("/reminders/{reminder_id}/complete")
    def complete_reminder(reminder_id: int) -> dict[str, Any]:
        done = assistant.reminders.complete_reminder(reminder_id)
        if done is None:
            raise HTTPException(status_code=404, detail="Reminder not found.")
        data = done.to_dict()
        assistant.events.publish(EventType.REMINDER_COMPLETED, data)
        return data

    @router.post("/reminders/{reminder_id}/snooze")
    def snooze_reminder(reminder_id: int, payload: ReminderSnoozeRequest) -> dict[str, Any]:
        snoozed = assistant.reminders.snooze_reminder(reminder_id, minutes=payload.minutes)
        if snoozed is None:
            raise HTTPException(status_code=404, detail="Reminder not found.")
        return snoozed.to_dict()

    @router.delete("/reminders/{reminder_id}")
    def delete_reminder(reminder_id: int) -> dict[str, Any]:
        deleted = assistant.reminders.delete_reminder(reminder_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Reminder not found.")
        return {"deleted": True, "id": reminder_id}

    return router
