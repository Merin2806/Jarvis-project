# J.A.R.V.I.S. Phase 1 — Coverage Report

**Date:** 2026-12-22
**Note:** `pytest-cov` / `coverage.py` is not installed in this environment, so exact line-percentage coverage is marked **NOT MEASURED** rather than estimated or fabricated.

## Test File Coverage Map (96 Automated Tests)

| Area | Test File | Tests | Core Modules Exercised |
| --- | --- | --- | --- |
| Cross-platform foundation | `tests/test_milestone_1_1.py` | 37 | `platform_utils.py`, `config.py`, `logging_config.py`, `text_to_speech.py`, `applications.py`, `music.py`, `wikipedia_service.py` |
| Core, voice, LLM, memory, tools, API | `tests/test_backend_phase1.py` | 16 | `event_manager.py`, `audio_manager.py`, `text_to_speech.py`, `wake_word.py`, `speech_to_text.py`, `llm.py`, `database.py`, `conversation_memory.py`, `user_preferences.py`, `conversation.py`, `context_manager.py`, `command_router.py`, `assistant.py`, `api/routes.py` |
| Advanced features | `tests/test_advanced_features.py` | 13 | `EnergyVAD`, mic lock, `STTManager` (`ONLINE`/`OFFLINE`/`AUTO`), `WakeWordManager`, `weather.py`, `news.py`, `calendar.py`, `reminders.py`, `notifications.py`, `briefing.py`, new REST routes |
| Security suite | `tests/security/test_security_suite.py` | 15 | `.gitignore`/secrets, header auth, redaction, SQLi, RSS XSS, URL schemes, path traversal, no-shell rule, confirmation expiry/reuse/unrelated-text, API validation |
| Integration & E2E | `tests/integration/test_edge_cases_and_e2e.py` | 12 | All module imports, no side-effect port bind, context follow-up & isolation, restart persistence, corrupted DB, Ollama/weather outages, offline Whisper cache check, regression commands & `exit` event |
| Performance benchmarks | `tests/performance/test_performance_benchmarks.py` | 3 | `EnergyVAD` throughput, SQLite memory & reminder scale, `EventManager` & `GET /api/health` latency |

## Gaps / Untested Paths
- Exact line-by-line coverage percentage (install `pytest-cov` to measure: `pip install pytest-cov && python3 -m pytest --cov=backend --cov-report=term-missing`).
- Frontend unit/E2E tests (Vitest / React Testing Library / Playwright not installed in `jarvis-ui`).
- Live `pyaudio`/`sounddevice` microphone capture loop under real ambient noise.
- Live `openWakeWord` ONNX inference with real recorded `"hey jarvis"` audio.
- Real `openai-whisper` `medium.pt` transcription inference with network disabled.
