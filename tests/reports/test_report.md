# J.A.R.V.I.S. Phase 1 — QA Test Report

**Date:** 2026-12-22
**Environment:** macOS-27.2.1-arm64 (`Apple M4`, `16.0 GB RAM`), Python `3.11.8`, Node `26.3.0`, npm `11.16.0`
**Baseline checkpoint:** `backup-pre-advanced` (`cdeb9dd`)

---

## 1. Executive Summary

- **Overall Result:** **READY WITH KNOWN LIMITATIONS**
- **Automated Backend Tests Executed:** `96` (`96 passed`, `0 failed`, `2 deprecation warnings` from `speech_recognition` stdlib `aifc`/`audioop`)
- **Frontend Static Checks:** `eslint .` → **PASS** (`0 errors, 0 warnings`); `vite build` → **PASS** (`401ms`, `dist/`)
- **Unresolved Backend Imports:** `0` (`[]`)
- **Real Bug Found & Fixed During QA:** `"what time is it"` failed to match `CommandRouter` (`KeyError: 'tool_name'`) → fixed regex in `backend/core/command_router.py`, re-ran all 96 tests → **PASS**.

| Category | Status | Notes |
| --- | --- | --- |
| Automated unit/integration/API/security/perf tests | **PASS** (96/96) | Ran in `0.90s` with isolated temp SQLite DBs |
| Live Gemini API (`gemini-3.5-flash-lite`) | **PASS** | Non-streaming `6830 ms` (`'Connected online.'`), streaming `2575 ms` (`'Stream verified.'`) |
| Live Open-Meteo Weather (Mumbai) | **PASS** | `1,221 ms` live (`25.2°C`, `Mainly clear`) |
| Live RSS News (AI) | **PASS** | `1,099 ms` live (`3` real articles) |
| Acoustic wake-word (`openWakeWord`) | **BLOCKED / NOT INSTALLED** | `openwakeword` not installed in environment; interface honestly reports unavailable |
| Offline STT real audio-disconnect test | **PARTIAL** | `openai-whisper` `medium.pt` detected in `~/.cache/whisper/`; zero-online-call guard verified via automated test; physical Wi-Fi-off live mic run **NOT RUN** |
| Real Google / Microsoft Calendar OAuth | **NOT IMPLEMENTED / BLOCKED** | Local SQLite calendar **PASS**; external OAuth requires credentials & `google-api-python-client` / `msal` |
| Physical Windows 10 / 11 execution | **NOT RUN** | Windows paths verified via mocked unit tests only |
| Vitest / Playwright browser E2E | **NOT RUN** | Not installed in `jarvis-ui/package.json` |

---

## 2. Milestone-by-Milestone Results

| Milestone | Status | Evidence |
| --- | --- | --- |
| 1.1 Cross-platform foundation | **PASS (macOS) / PARTIAL (Windows)** | `test_milestone_1_1.py` (37/37 PASS); live macOS `nsss` (`Daniel (English (UK))`), `open -a` Chrome/VS Code |
| 1.2 Modular backend architecture | **PASS** | All `backend.*` modules import cleanly with zero circular imports; single FastAPI entry point; no unintended port binding on import |
| 1.3 Advanced voice system | **PARTIAL** | `AudioStateMachine`, `EnergyVAD`, single-mic lock, TTS queue/interrupt, `STTManager` (`ONLINE`/`OFFLINE`/`AUTO`) **PASS**; live `openWakeWord` **BLOCKED** (not installed) |
| 1.4 AI brain (Gemini + Ollama) | **PASS** | Live Gemini `gemini-3.5-flash-lite` non-stream & stream **PASS**; missing key & Ollama-unavailable error handling **PASS** |
| 1.5 Context-aware conversations | **PASS** | Follow-up context forwarding, window trimming, rolling summary, and session isolation **PASS** |
| 1.6 Persistent SQLite memory | **PASS** | Restart persistence, CRUD, relevance ranking, secret rejection, corrupted DB error reporting **PASS** |
| 1.7 Intelligent command router | **PASS** | All legacy commands + natural-language variants + weather/news/calendar/reminders/briefing + confirmation expiry/single-use/unrelated-text rejection **PASS** |
| 1.8 React Arc Reactor HUD | **PASS (build/lint) / MANUAL (browser)** | Preserved red/orange/amber Arc Reactor; `eslint .` & `vite build` **PASS**; automated Playwright UI test **NOT RUN** |

---

## 3. Advanced Feature Results

| Feature | Status | Details |
| --- | --- | --- |
| Wake-word detection | **BLOCKED** | Architecture, threshold, pause/resume, mic lock **PASS**; live `openWakeWord` model **NOT INSTALLED** |
| Online STT (`google`) | **PASS (mocked/config)** | Unsupported language check, error classification, noise calibration **PASS**; live mic speech accuracy **NOT RUN** |
| Offline STT | **PARTIAL** | `OFFLINE` mode zero-online-call guard **PASS**; `medium.pt` cached locally; physical network-disabled live mic run **NOT RUN** |
| Automatic STT fallback | **PASS (mocked)** | Network error falls back cleanly and emits `stt_provider_changed` + `offline_mode_active` |
| Weather intelligence (Open-Meteo) | **PASS** | Live Mumbai query + forecast + TTL cache honesty + outage handling **PASS** |
| News intelligence (RSS) | **PASS** | Live RSS headlines + XML/Atom parsing + dedupe + unsafe-scheme stripping + malformed XML handling **PASS** |
| Calendar (Local SQLite) | **PASS** | CRUD, `Asia/Kolkata` timezone, natural-language date parsing, search **PASS** |
| Google / Microsoft Calendar OAuth | **NOT IMPLEMENTED** | Honest status reporting only; no live OAuth token sync |
| Persistent reminders | **PASS** | Restart persistence, missed-reminder detection, dedupe, snooze, recurring next occurrence **PASS** |
| Notifications | **PASS** | In-app SSE, voice callback, desktop sender mock, dedupe log, overnight quiet hours **PASS** |
| Daily briefing | **PASS** | Combines all sections and discloses unavailable providers without fabricating data |

---

## 4. Failures Found & Fixed

| Test ID | Expected | Actual (initial) | Root Cause | File | Retest |
| --- | --- | --- | --- | --- | --- |
| `test_e2e_api_regression_commands_and_exit_event` | `"what time is it"` routes to `get_time` | Fell through to LLM (`KeyError: 'tool_name'`) | Regex only matched `"what is the time"` / `"current time"`, missing `"what time is it"` | `backend/core/command_router.py` | **PASS** (96/96) |

---

## 5. Security Findings

No **P0** or **P1** vulnerabilities found in automated tests:
- `.env` is excluded from Git and not tracked (`test_dotenv_is_gitignored_and_not_tracked` **PASS**).
- `GEMINI_API_KEY` transmitted via `x-goog-api-key` header (never URL), excluded from `repr()`, logs (`SecretRedactionFilter`), `/api/status`, `/api/settings`, and `/api/health`.
- Parameterized SQL protects `memories`, `preferences`, `calendar_events`, and `reminders` against SQL injection.
- Unsafe URL schemes (`javascript:`, `file:`, `ftp:`) rejected in both `validate_url()` and RSS parsing; `<script>` / `<img>` tags stripped.
- Path traversal blocked by `resolve_safe_path(..., allowed_roots=...)`.
- No unrestricted shell/exec/eval tool is registered.
- Destructive actions (`delete_file`, `send_email`, `clear_all_memories`, `delete_calendar_event`) require expiring single-use confirmation IDs; unrelated text never triggers execution.
- Oversized API messages (`> 4000` chars) rejected with HTTP `422`.

---

## 6. Measured Performance (`Apple M4`, `16.0 GB RAM`)

| Benchmark | Measured Result |
| --- | --- |
| `EnergyVAD` (100× 1-second 16kHz audio) | `0.54 ms` total (`0.01 ms` per second of audio) |
| SQLite insert 200 memories | `94.9 ms` |
| SQLite memory relevance query (over 200 rows) | `1.00 ms` |
| SQLite insert 100 reminders | `59.6 ms` |
| `EventManager.publish()` (1,000 events) | `2.57 ms` |
| `GET /api/health` (20 sequential requests via `TestClient`) | `15.41 ms` total (`0.77 ms` avg) |
| Live Gemini `gemini-3.5-flash-lite` (non-streaming) | `6,830 ms` |
| Live Gemini `gemini-3.5-flash-lite` (streaming) | `2,575 ms` |
| Live Open-Meteo Weather (`Mumbai`) | `1,221 ms` (`25.2°C`, `Mainly clear`) |
| Live RSS News (`ai`, 3 articles) | `1,099 ms` |
| Offline Whisper (`medium.pt` cached check) | `(True, 'openai-whisper cached locally (medium.pt).')` |
| Full pytest suite (96 tests) | `0.90 s` |
| Frontend `vite build` | `401 ms` |

---

## 7. Exact Commands to Reproduce

```bash
# Full automated backend suite
python3 -m pytest -v

# Targeted suites
python3 -m pytest -v tests/security/
python3 -m pytest -v tests/integration/
python3 -m pytest -v tests/performance/ -s

# Frontend lint & build
cd jarvis-ui && npm run lint && npm run build
```

## 8. Final Verdict

**READY WITH KNOWN LIMITATIONS** — core Phase 1 architecture, Gemini LLM, live Weather/News, local Calendar, persistent Reminders, Notifications, Daily Briefing, security guardrails, and the preserved React Arc Reactor HUD are verified and healthy. Physical Windows testing, `openWakeWord` installation, offline Wi-Fi-off live mic STT test, and Google/Microsoft Calendar OAuth remain open for next steps.
