# J.A.R.V.I.S. Phase 1 — Platform Compatibility Matrix

| Capability | macOS (`arm64`, tested on Apple M4) | Windows 10 / 11 | Linux |
| --- | --- | --- | --- |
| Python runtime & imports | **PASS** (3.11.8, 0 unresolved) | **NOT RUN** (mocked tests pass) | **NOT RUN** (mocked tests pass) |
| Platform detection (`platform_utils.py`) | **PASS** | **PASS (unit mock)** | **PASS (unit mock)** |
| `pyttsx3` TTS driver & British male voice | **PASS** (`nsss` → `Daniel (English (UK))`) | **PASS (unit mock)** (`sapi5` → `George`/`Daniel`) | **NOT RUN** (default driver) |
| App launcher (`Chrome`, `VS Code`) | **PASS** (`open -a`) | **PASS (unit mock)** (`shutil.which` + env paths) | **PASS (unit mock)** (`shutil.which`) |
| Music playback (`pathlib`, no `os.startfile`) | **PASS (unit test)** | **PASS (unit mock)** (`getattr(os, "startfile")`) | **PASS (unit mock)** (`xdg-open`) |
| Microphone enumeration | **PASS** (real mic detected) | **NOT RUN** | **NOT RUN** |
| Desktop notifications | **IMPLEMENTED** (`osascript`, mocked in tests) | **IMPLEMENTED** (PowerShell toast, not run) | **IMPLEMENTED** (`notify-send`, not run) |
| FastAPI + SSE server & React HUD build | **PASS** | **NOT RUN** | **NOT RUN** |
| `openWakeWord` (ONNX) | **BLOCKED** (package not installed) | **NOT RUN** | **NOT RUN** |
| `faster-whisper` (offline CPU `int8`) | **NOT INSTALLED** (`openai-whisper` `medium.pt` cached) | **NOT RUN** | **NOT RUN** |

## Manual Windows 10 / 11 Verification Steps
1. Create venv, run `pip install -r backend\requirements.txt` (and optionally `backend\requirements-desktop.txt`).
2. Copy `.env.example` to `.env`, set `GEMINI_API_KEY` and `GEMINI_MODEL=gemini-3.5-flash-lite`.
3. Run `python -m pytest -v`.
4. Start backend: `python -m backend.main`.
5. Start frontend: `cd jarvis-ui; npm install; npm run dev`.
6. Verify microphone permission in Windows Settings, test `Speak`, `get_time`, `open youtube`, `open vs code`, Weather, News, Reminders, and TTS (`sapi5`).
