# J.A.R.V.I.S. — Phase 1 Personal AI Assistant

A cross-platform (macOS & Windows, Linux-extensible) personal AI voice assistant inspired by Marvel's J.A.R.V.I.S., featuring:

- Modular **FastAPI** backend with multi-subscriber **Server-Sent Events (SSE)**
- Cross-platform **TTS** (`pyttsx3`: `nsss` on macOS, `sapi5` on Windows), **STT** (Google `en-IN` default + optional `faster-whisper`), and configurable **wake-word interface** (`openWakeWord` optional)
- **Gemini** cloud AI integration (via `x-goog-api-key` header) plus optional local **Ollama** support
- Context-aware conversation sessions with window trimming and rolling summaries
- Persistent **SQLite** memory (`data/jarvis.db`) with parameterized SQL and secret filtering
- Extensible **tool registry & command router** with argument validation and expiring confirmation workflows for sensitive actions
- Preserved red/orange/amber/gold **React Arc Reactor Command Center HUD** with conversation log, streaming output, voice/mic indicators, backend-persisted settings, and confirmation dialogs
- Preserved **Tkinter desktop visualizer** (`desktop/jarvisui.py`)

---

## Project Architecture

```text
Jarvis-project/
├── backend/
│   ├── main.py                      # Single entry point (FastAPI + uvicorn + optional CLI voice loop)
│   ├── config.py                    # Centralized validated config (.env + env vars)
│   ├── requirements.txt             # Core backend dependencies
│   ├── requirements-desktop.txt     # Optional Tkinter visualizer deps
│   ├── requirements-local-stt.txt   # Optional faster-whisper & openWakeWord deps
│   ├── core/
│   │   ├── assistant.py             # Main lifecycle orchestrator
│   │   ├── command_router.py        # Tool registry, validation, confirmations, intent routing
│   │   ├── conversation.py          # Isolated conversation sessions
│   │   ├── event_manager.py         # Multi-subscriber SSE fan-out & standardized event schema
│   │   ├── exceptions.py            # Structured exception hierarchy
│   │   ├── logging_config.py        # Logging setup with secret redaction
│   │   ├── personality.py           # Time-aware greetings & persona metadata
│   │   └── platform_utils.py        # Centralized OS detection & user directories
│   ├── voice/
│   │   ├── audio_manager.py         # Audio device discovery & validated state machine
│   │   ├── speech_to_text.py        # Google STT + optional faster-whisper provider
│   │   ├── text_to_speech.py        # Reusable queued/interruptible pyttsx3 service
│   │   └── wake_word.py             # openWakeWord interface with honest fallback reporting
│   ├── intelligence/
│   │   ├── llm.py                   # BaseLLMProvider, GeminiProvider, OllamaProvider, Disabled
│   │   ├── prompts.py               # J.A.R.V.I.S. British persona system prompt
│   │   └── context_manager.py       # History trimming, summarization & selective memory injection
│   ├── memory/
│   │   ├── database.py              # SQLite schema & thread-safe connection helper
│   │   ├── conversation_memory.py   # Conversation & message persistence
│   │   └── user_preferences.py      # Preferences & curated memories + secret filter
│   ├── automation/
│   │   ├── applications.py          # Cross-platform app launcher & URL validator
│   │   ├── music.py                 # Cross-platform music discovery & playback
│   │   ├── files.py                 # Scoped file helpers (delete gated by confirmation)
│   │   └── system_control.py        # Time/date/platform info (no arbitrary shell execution)
│   ├── integrations/
│   │   ├── wikipedia_service.py     # Wikipedia search with word-boundary query cleaning
│   │   ├── weather.py               # Unconfigured interface placeholder
│   │   ├── calendar.py              # Unconfigured interface placeholder
│   │   └── email.py                 # Unconfigured interface placeholder
│   └── api/
│       ├── events.py                # GET /events SSE stream
│       └── routes.py                # REST API (/api/*)
├── desktop/
│   └── jarvisui.py                  # Alternative Tkinter GUI with live mic amplitude visualizer
├── jarvis-ui/                       # React 19 + Vite 7 HUD frontend
│   ├── .env.example
│   └── src/
│       ├── services/jarvisApi.js
│       ├── hooks/{useJarvisEvents.js, useJarvisApi.js}
│       ├── components/{JarvisCircle.jsx, JarvisCircle.css, Waveform.jsx, StatusIndicator.jsx, MicrophoneIndicator.jsx, MessageBubble.jsx}
│       ├── panels/{ConversationPanel.jsx, SettingsPanel.jsx, ConfirmationPanel.jsx}
│       ├── App.jsx
│       └── App.css
├── data/                            # Local SQLite database (gitignored: data/jarvis.db)
├── tests/                           # Pytest suites (mocked — no mic or API key required)
├── jarvis.py                        # Backward-compatible wrapper -> backend.main
├── jarvisui.py                      # Backward-compatible wrapper -> desktop.jarvisui
├── .env.example
└── .gitignore
```

---

## Prerequisites

- **Python 3.10+** (tested on Python 3.11.8 on macOS arm64)
- **Node.js 18+ & npm**
- **Working microphone** (for voice input) and **internet connection** (for Google STT, Wikipedia, and Gemini)

---

## Installation

### macOS

```bash
# Optional: create a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install PortAudio (needed by PyAudio if installing from source)
brew install portaudio

# Core backend dependencies
pip install -r backend/requirements.txt

# Optional: Tkinter desktop visualizer dependencies
pip install -r backend/requirements-desktop.txt

# Optional: offline STT / wake word (heavy downloads)
# pip install -r backend/requirements-local-stt.txt

# Frontend dependencies
cd jarvis-ui && npm install && cd ..
```

### Windows 10 / 11 (PowerShell)

```powershell
# Optional: create a virtual environment
python -m venv .venv
.venv\Scripts\Activate.ps1

# Core backend dependencies
pip install -r backend\requirements.txt

# Optional: Tkinter desktop visualizer dependencies
pip install -r backend\requirements-desktop.txt

# Optional: offline STT / wake word (heavy downloads)
# pip install -r backend\requirements-local-stt.txt

# Frontend dependencies
cd jarvis-ui; npm install; cd ..
```

---

## Environment Configuration

Copy `.env.example` to `.env` and adjust as needed (never commit `.env`!):

### macOS
```bash
cp .env.example .env
```

### Windows (PowerShell)
```powershell
Copy-Item .env.example .env
```

### Key AI Provider Settings

- **Gemini (default):**
  ```env
  JARVIS_LLM_PROVIDER=gemini
  GEMINI_API_KEY=your-google-ai-studio-key
  GEMINI_MODEL=gemini-2.5-flash
  ```
- **Local Ollama (optional):**
  ```env
  JARVIS_LLM_PROVIDER=ollama
  OLLAMA_BASE_URL=http://localhost:11434
  OLLAMA_MODEL=llama3.2
  ```
- **Commands-only mode:**
  ```env
  JARVIS_LLM_PROVIDER=none
  ```

Optional frontend override (`jarvis-ui/.env`):
```env
VITE_API_BASE_URL=http://localhost:8000
```

---

## How to Run

### 1. Start the Backend (API + SSE Server)

```bash
# macOS
python3 -m backend.main

# Windows
python -m backend.main
```

Add `--voice-loop` if you also want continuous microphone listening in the terminal:
```bash
python3 -m backend.main --voice-loop
```

### 2. Start the React Arc Reactor HUD (second terminal)

```bash
cd jarvis-ui
npm run dev
```

Open the URL printed by Vite (typically `http://localhost:5173`).

### 3. Alternative: Tkinter Desktop Visualizer

```bash
# macOS
python3 desktop/jarvisui.py

# Windows
python desktop\jarvisui.py
```

---

## Supported Commands & Safety

- **Information:** current time, current date, Wikipedia search (word-boundary filler cleanup).
- **Browser & Apps:** open YouTube, open Google, open Google Chrome, open default browser, open Visual Studio Code, plus any custom apps configured via `JARVIS_APP_PATHS`.
- **Music:** play music (or play music `<track name>`) from `JARVIS_MUSIC_DIR` (defaults to `~/Music`).
- **Memory:** `"Remember that ..."`, `"What do you remember?"`, `"Forget everything"` (requires confirmation). Secrets (passwords, API keys, tokens) are rejected automatically.
- **Controls:** stop speaking, new/reset conversation, exit/quit.
- **Sensitive actions (always confirmation-gated):** `delete_file` and `send_email` never execute until explicitly confirmed with an expiring single-use confirmation ID. Unrestricted shell execution is intentionally not exposed.
- **Natural-language fallback:** anything not matched by a tool is routed to the configured LLM (Gemini or Ollama) with bounded conversation history and relevant memories.

---

## Running Tests & Builds

```bash
# Backend pytest suite (no mic or API keys required)
python3 -m pytest -v

# Frontend lint & production build
cd jarvis-ui && npm run lint && npm run build
```

---

## Microphone Permissions & Troubleshooting

- **macOS:** Grant microphone access under **System Settings → Privacy & Security → Microphone** for your terminal / IDE.
- **Windows:** Enable microphone access under **Settings → Privacy & security → Microphone**.
- **Voice differences:** Exact `pyttsx3` voice names differ across OSes (e.g., *Daniel (English (UK))* on macOS vs. *George* on Windows). Override with `JARVIS_TTS_VOICE` or in the HUD **Settings** panel.
- **Editor shows unresolved imports:** Point your editor's Python interpreter to the environment where `backend/requirements.txt` is installed (e.g., `/Library/Frameworks/Python.framework/Versions/3.11/bin/python3` on macOS).
- **Wake word unavailable:** Acoustic wake-word detection uses `openWakeWord` (optional). When not installed, the Settings panel explicitly reports it as unavailable while the **Speak** button and text input remain fully functional.
- **Gemini errors:** Verify `GEMINI_API_KEY` is set in `.env` and restart the backend. Keys are sent via the `x-goog-api-key` header and never exposed to the frontend or logs.

---

## Known Limitations

- Real Windows 10/11 hardware verification was not performed on this macOS development host (Windows code paths are verified with mocked unit tests).
- Acoustic barge-in depends on local hardware/echo cancellation; speaker output may interfere without headphones.
- Weather, Calendar, and Email integrations provide honest unconfigured interfaces until external API/SMTP credentials are wired in.
- Backup checkpoint before Phase 1 changes is tagged as `backup-pre-phase1` in Git.
