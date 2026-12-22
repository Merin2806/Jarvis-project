# J.A.R.V.I.S. Phase 1 — Known Issues & Open Items

## Fixed During This QA Pass
1. **`CommandRouter` missed `"what time is it"`** (`P2`) — fixed regex in `backend/core/command_router.py`; retested and passing.
2. **Default Gemini model `gemini-2.5-flash` returned HTTP 404** (`P1`) — updated defaults to `gemini-3.5-flash-lite` in `backend/config.py`, `backend/intelligence/llm.py`, `.env.example`, and verified live (`HTTP 200`).
3. **Optional `faster_whisper` / `openwakeword` IDE import errors** (`P3`) — switched to `importlib.util.find_spec` / `importlib.import_module`; `0` unresolved imports in `backend/`.
4. **Streaming LLM error omitted from COMMS LOG** (`P2`) — fixed in `backend/core/assistant.py` to emit `EventType.MESSAGE` with `error: True`.

## Open Limitations / External Requirements
1. **Wake-word engine not installed (`P2`):** `openwakeword` is not installed yet, so hands-free `"hey_jarvis"` activation is honestly reported unavailable until installed and tested with real audio.
2. **Offline STT physical test pending (`P2`):** `openai-whisper` + `medium.pt` exist locally in `~/.cache/whisper/`, and automated tests verify zero online calls in `OFFLINE` mode, but a real Wi-Fi-off live mic transcription test has not been run yet. (`faster-whisper` is optional and not installed.)
3. **Google / Microsoft Calendar OAuth not wired (`P2`):** Local SQLite calendar works fully; external OAuth sync requires `google-api-python-client` / `msal` and OAuth credentials.
4. **Email / Weather alerts / Streaming TTS (`P3`):** `email.py` remains an unconfigured stub; TTS waits for full streamed text response before speaking.
5. **Physical Windows 10/11 test not run (`P2`):** Verify on real Windows hardware using steps in `platform_compatibility.md`.
6. **Frontend automated tests & `pytest-cov` not installed (`P3`):** Add `pytest-cov` for exact Python line coverage and Vitest/Playwright for automated browser UI verification.
7. **Acoustic barge-in limitation (`P3`):** Without hardware echo cancellation or headphones, speaker output may interfere with voice-triggered interruption.
8. **Deprecation warnings (`P3`):** `SpeechRecognition 3.18.0` triggers Python 3.11 warnings for stdlib `aifc` and `audioop` (scheduled for removal in Python 3.13).
