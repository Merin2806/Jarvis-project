"""Server-Sent Events (SSE) endpoint supporting multiple concurrent frontend clients."""

from __future__ import annotations

import asyncio
from typing import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from backend.core.event_manager import EventManager


def create_events_router(event_manager: EventManager) -> APIRouter:
    router = APIRouter()

    @router.get("/events")
    async def stream_events(request: Request) -> StreamingResponse:
        subscription = event_manager.subscribe()
        _loop, queue = subscription

        async def event_generator() -> AsyncIterator[str]:
            try:
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=15.0)
                        yield event_manager.format_sse(event)
                    except asyncio.TimeoutError:
                        yield ": keep-alive\n\n"
            finally:
                event_manager.unsubscribe(subscription)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    return router
