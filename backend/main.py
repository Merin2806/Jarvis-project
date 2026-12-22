"""Single application entry point for the J.A.R.V.I.S. backend."""

from __future__ import annotations

import argparse
import threading
from contextlib import asynccontextmanager
from typing import AsyncIterator

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.events import create_events_router
from backend.api.routes import create_api_router
from backend.config import JarvisConfig, get_config
from backend.core.assistant import JarvisAssistant
from backend.core.logging_config import setup_logging


def create_app(
    config: JarvisConfig | None = None,
    *,
    assistant: JarvisAssistant | None = None,
    start_services: bool = True,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = config or get_config()
    logger = setup_logging(level=cfg.log_level, log_file=cfg.log_file)
    instance = assistant or JarvisAssistant(cfg)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        logger.info("J.A.R.V.I.S. backend starting on http://%s:%d", cfg.host, cfg.port)
        if start_services:
            instance.start_background_services()
        yield
        logger.info("J.A.R.V.I.S. backend shutting down.")
        if start_services:
            instance.shutdown()

    app = FastAPI(
        title="J.A.R.V.I.S. Backend API",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.assistant = instance

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(create_events_router(instance.events))
    app.include_router(create_api_router(instance))
    return app


def _run_cli_voice_loop(assistant: JarvisAssistant) -> None:
    assistant.greet(speak_output=True)
    while True:
        result = assistant.listen_and_handle(speak_response=True)
        if result and result.should_exit:
            break


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the J.A.R.V.I.S. backend server.")
    parser.add_argument("--voice-loop", action="store_true", help="Also run continuous CLI microphone loop.")
    parser.add_argument("--host", default=None, help="Override JARVIS_HOST.")
    parser.add_argument("--port", type=int, default=None, help="Override JARVIS_PORT.")
    args = parser.parse_args()

    cfg = get_config()
    host = args.host or cfg.host
    port = args.port or cfg.port
    assistant = JarvisAssistant(cfg)
    app = create_app(cfg, assistant=assistant, start_services=True)

    if args.voice_loop:
        threading.Thread(
            target=_run_cli_voice_loop,
            args=(assistant,),
            name="jarvis-voice-loop",
            daemon=True,
        ).start()

    uvicorn.run(app, host=host, port=port, log_level=cfg.log_level.lower())


if __name__ == "__main__":
    main()
