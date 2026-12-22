# J.A.R.V.I.S. Voice Assistant

A Python-based voice assistant featuring a real-time **React Arc Reactor web HUD** (via Server-Sent Events) and an alternative **Tkinter desktop GUI** with a live microphone-reactive visualizer.

## Project Structure

```text
Jarvis-project/
├── jarvis.py                    # Core voice assistant backend & SSE server (port 8000)
├── jarvisui.py                  # Alternative Tkinter desktop GUI with live audio visualizer
└── jarvis-ui/                   # React + Vite web frontend
    ├── index.html
    ├── package.json
    ├── vite.config.js
    └── src/
        ├── App.jsx              # Renders JarvisCircle
        ├── main.jsx             # React entry point
        ├── index.css            # Global styles
        ├── ArcReactor.jsx       # Unused cyan 2D Arc Reactor prototype (Framer Motion)
        ├── Sphere.jsx           # Unused 3D energy core prototype (Three.js / R3F)
        └── components/
            ├── JarvisCircle.jsx # Active SVG Arc Reactor HUD with SSE client & waveforms
            └── JarvisCircle.css # HUD animations, state styles & nebula/starfield backdrop
```

## What Has Been Implemented

### 1. Voice Assistant Backend (`jarvis.py`)
- **Greeting (`greetMessage`)**: Greets the user with *Good Morning*, *Good Afternoon*, or *Good Evening* based on the local time.
- **Text-to-Speech (`speak`)**: Uses `pyttsx3` (`sapi5` engine, first system voice, rate `180`).
- **Speech Recognition (`takeCommand`)**: Listens via `SpeechRecognition` (`sr.Microphone`, `pause_threshold = 2`) and transcribes using Google Speech Recognition (`en-in` locale).
- **Real-Time SSE Event Server**: Runs an HTTP server in a background daemon thread at `http://localhost:8000/events` with CORS enabled (`Access-Control-Allow-Origin: *`), keep-alive heartbeats, and a bounded queue (`maxsize=10`, dropping the oldest event when full). Emits JSON state updates:
  - `idle`
  - `listening`
  - `processing` (includes recognized `query`)
  - `speaking` (includes spoken `response`)

#### Supported Voice Commands
| Command Keyword | Action |
| --- | --- |
| `wikipedia` | Strips wake words and filler phrases (e.g., *jarvis*, *tell me about*, *what is*, *who is*, *search for*, *define*, *explain*), fetches a 2-sentence Wikipedia summary, cleans punctuation, and reads it out sentence by sentence. Handles disambiguation (uses the first option), missing pages, and connection errors. |
| `open youtube` | Opens `https://www.youtube.com` in the default web browser. |
| `open google` | Opens `https://www.google.com` in the default web browser. |
| `time` | Speaks the current time (`HH:MM AM/PM`). |
| `date` | Speaks the current date (`Month DD, YYYY`). |
| `play music` | Lists files in the configured music directory and plays the first song via `os.startfile`. |
| `open v s code` | Launches Visual Studio Code via `os.startfile`. |
| `exit` or `quit` | Says `"Jarvis signing off. love you 3000"` and stops the assistant. |
| *(anything else)* | Responds with `"Sorry, I did not understand that. Please try again."` |

> **Note:** Email sending (`sendEmail` / `send jessy email`) is currently commented out in `jarvis.py` as a placeholder and is not yet implemented.

### 2. React Web HUD (`jarvis-ui/`)
- Built with **React 19** and **Vite 7**.
- **Active Component (`JarvisCircle.jsx` & `JarvisCircle.css`)**:
  - Connects to `http://localhost:8000/events` via `EventSource` to sync with the Python backend in real time.
  - Multi-layered SVG Arc Reactor HUD with rotating/counter-rotating rings, segmented shields, glowing honeycomb core, concentric audio ripples, nebula glow, and starfield background.
  - Dual horizontal SVG audio waveforms animated via `requestAnimationFrame`, adjusting amplitude and frequency across `idle`, `listening`, `processing`, and `speaking` states.
  - Displays the user's transcribed command (`You: "..."`) and Jarvis's current status/response using `Orbitron` and `Share Tech Mono` fonts.
  - Includes a handler for an `exit` state (though `jarvis.py` currently emits `speaking` and then `idle` on exit rather than `exit`).
- **Additional UI Prototypes (not mounted in `App.jsx`)**:
  - `ArcReactor.jsx`: Cyan 2D Arc Reactor using `framer-motion`.
  - `Sphere.jsx`: 3D glowing sphere with counter-rotating torus rings using `three`, `@react-three/fiber`, and `@react-three/drei`.

### 3. Desktop GUI (`jarvisui.py`)
- Built with **Tkinter**, **NumPy**, and **sounddevice**.
- Renders a 500×600 black window with concentric gold/red glow rings and a red inner core.
- Streams live microphone amplitude via `sd.InputStream` to scale the outer circle and inner core in real time.
- Imports and runs the voice loop from `jarvis.py` in a background thread, updates the on-screen status label (`Listening...`, `You: ...`, `Signing off...`), and closes the window 2 seconds after exiting.
- Because it imports `jarvis.py`, the SSE server on port `8000` also starts automatically.

## Prerequisites

- **Python 3.8+**
- **Node.js 18+ & npm** (for the React web HUD)
- **Working microphone** and **internet connection** (required for Google Speech Recognition and Wikipedia queries)
- **Windows** (recommended out of the box — see platform notes below)

## Configuration & Platform Notes

Before running, check the following in `jarvis.py`:

1. **Text-to-Speech Engine (`sapi5`)**:
   - Line 82 initializes `pyttsx3.init('sapi5')`, which is Windows-only.
   - On **macOS**, change it to `pyttsx3.init('nsss')` (or `pyttsx3.init()`).
   - On **Linux**, change it to `pyttsx3.init('espeak')` (or `pyttsx3.init()`).
2. **Hardcoded Windows Paths & `os.startfile`**:
   - The `play music` command uses `C:\Users\Merin Joys\Music` and `os.startfile(...)`.
   - The `open v s code` command uses `C:\Users\Merin Joys\AppData\Local\Programs\Microsoft VS Code\Code.exe` and `os.startfile(...)`.
   - Update these paths to match your machine (and replace `os.startfile` if running on macOS/Linux).
3. **Wikipedia User Agent**:
   - Replace `contact@example.com` in `wikipedia.set_user_agent(...)` with your own contact info if desired.

## Setup & Installation

### 1. Install Python Dependencies

From the project root:

```bash
pip install pyttsx3 SpeechRecognition wikipedia pyaudio numpy sounddevice
```

> **Tip:** `numpy` and `sounddevice` are only required for `jarvisui.py`. `pyaudio` is required for microphone capture via `SpeechRecognition`. On Windows, if `pip install pyaudio` fails, try `pip install pipwin && pipwin install pyaudio` or use a compatible Python wheel.

### 2. Install Frontend Dependencies (for the React Web HUD)

```bash
cd jarvis-ui
npm install
```

## How to Run

### Option A: Voice Assistant + React Web HUD (Recommended)

1. **Start the Python backend** (from the project root):
   ```bash
   python jarvis.py
   ```
   This starts the voice assistant loop and the SSE server at `http://localhost:8000/events`.

2. **Start the React frontend** (in a second terminal):
   ```bash
   cd jarvis-ui
   npm run dev
   ```

3. Open the local URL printed by Vite (typically `http://localhost:5173`) in your browser. The Arc Reactor HUD will automatically connect to `http://localhost:8000/events`.

### Option B: Tkinter Desktop GUI

Run from the project root:

```bash
python jarvisui.py
```

This launches the Tkinter window with the live microphone volume visualizer and runs the voice assistant loop in the background. You can also optionally run `npm run dev` inside `jarvis-ui/` at the same time to view the React web HUD alongside it.

### Option C: CLI Voice Assistant Only

```bash
python jarvis.py
```

### Frontend Scripts (`jarvis-ui/`)

- `npm run dev` — Start the Vite development server
- `npm run build` — Build the production bundle
- `npm run preview` — Preview the production build locally
- `npm run lint` — Run ESLint
