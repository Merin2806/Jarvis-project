"""REST API endpoints connecting the React HUD to the J.A.R.V.I.S. backend."""

from __future__ import annotations

import threading
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.assistant import JarvisAssistant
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
    stt_provider: str | None = None
    stt_language: str | None = None
    mic_index: int | None = Field(default=None, ge=0)
    wake_word_enabled: bool | None = None
    wake_word: str | None = None
    llm_provider: str | None = None
    memory_enabled: bool | None = None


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

    return router
