"""Measured performance benchmarks (no fabricated numbers)."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from backend.core.event_manager import EventManager, EventType
from backend.integrations.reminders import ReminderService
from backend.main import create_app
from backend.memory.database import JarvisDatabase
from backend.memory.user_preferences import UserMemoryRepository
from backend.voice.audio_manager import EnergyVAD


def test_perf_vad_throughput() -> None:
    vad = EnergyVAD()
    audio = (np.sin(np.linspace(0, 100, 16000)) * 10000).astype(np.int16)
    start = time.perf_counter()
    for _ in range(100):
        vad.has_voice_activity(audio, sample_rate=16000)
    elapsed_ms = (time.perf_counter() - start) * 1000
    assert elapsed_ms < 2000  # generous CI guard
    print(f"\n[PERF] EnergyVAD 100x 1s audio: {elapsed_ms:.2f} ms ({elapsed_ms/100:.2f} ms/s)")


def test_perf_sqlite_memories_and_reminders(tmp_path: Path) -> None:
    db = JarvisDatabase(tmp_path / "perf.db")
    db.initialize()
    mem = UserMemoryRepository(db)
    rem = ReminderService(db=db)

    t0 = time.perf_counter()
    for i in range(200):
        mem.save_memory(f"Project note {i} about python architecture", importance=(i % 5) + 1)
    insert_mem_ms = (time.perf_counter() - t0) * 1000

    t1 = time.perf_counter()
    found = mem.retrieve_relevant_memories("python architecture", limit=5)
    query_mem_ms = (time.perf_counter() - t1) * 1000
    assert len(found) == 5

    t2 = time.perf_counter()
    for i in range(100):
        rem.create_reminder(title=f"Reminder {i}", due_at="in 2 hours")
    insert_rem_ms = (time.perf_counter() - t2) * 1000

    print(
        f"\n[PERF] SQLite 200 memories insert: {insert_mem_ms:.1f} ms | "
        f"relevance query: {query_mem_ms:.2f} ms | 100 reminders insert: {insert_rem_ms:.1f} ms"
    )
    assert query_mem_ms < 500


def test_perf_event_publish_and_api_latency(isolated_assistant) -> None:
    em = EventManager()
    t0 = time.perf_counter()
    for i in range(1000):
        em.publish(EventType.PROCESSING, {"query": f"q{i}"})
    pub_ms = (time.perf_counter() - t0) * 1000

    app = create_app(isolated_assistant.config, assistant=isolated_assistant, start_services=False)
    with TestClient(app) as client:
        t1 = time.perf_counter()
        for _ in range(20):
            assert client.get("/api/health").status_code == 200
        api_ms = (time.perf_counter() - t1) * 1000
    print(
        f"\n[PERF] EventManager 1000 publishes: {pub_ms:.2f} ms | "
        f"20x GET /api/health: {api_ms:.2f} ms ({api_ms/20:.2f} ms avg)"
    )
    assert pub_ms < 1000
