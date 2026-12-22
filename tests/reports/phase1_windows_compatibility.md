# J.A.R.V.I.S. — Phase 1 Windows Compatibility Report

**Status:** **NOT RUN on physical Windows 10/11 hardware** (macOS host only). Static audit & mocked unit tests **PASS**.

## Static Audit Summary
- **TTS driver (`backend/core/platform_utils.py`):** Returns `sapi5` on Windows, `nsss` on macOS, `None` (default) on Linux. No Windows-only imports (`comtypes`/`win32com`) on macOS.
- **App launcher (`backend/automation/applications.py`):** Uses `shutil.which()` + `%LOCALAPPDATA%` / `%PROGRAMFILES%` / `%PROGRAMFILES(X86)%` on Windows; `open -a` on macOS; `shutil.which()` on Linux. Zero hardcoded user paths.
- **Music playback (`backend/automation/music.py`):** Uses `pathlib.Path` and guards `getattr(os, "startfile", None)` strictly inside `OSPlatform.WINDOWS`.
- **Desktop notifications (`backend/integrations/notifications.py`):** Uses PowerShell Windows toast on Windows, `osascript` on macOS, `notify-send` on Linux.
- **Timezones:** Uses `pytz` (`Asia/Kolkata`) rather than assuming system IANA `zoneinfo` files exist on Windows.
- **Config & paths:** Uses `pathlib.Path`, `.env` via `python-dotenv`, and environment variables throughout.

## Windows 10 / 11 Manual Verification Checklist
1. Install Python 3.11+ and Node.js 18+.
2. `python -m venv .venv && .venv\Scripts\Activate.ps1`
3. `pip install -r backend\requirements.txt` (and optionally `pip install -r backend\requirements-desktop.txt openwakeword`).
4. `Copy-Item .env.example .env` → configure `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite`.
5. Run `python -m pytest -v` (confirm all 96 tests pass).
6. Run `python -m backend.main` and `cd jarvis-ui; npm install; npm run dev`.
7. Verify Windows Settings → Privacy & security → Microphone is enabled.
8. Test `sapi5` TTS voice selection (`George`/`Daniel`/`David`), `Speak`, `open youtube`, `open chrome`, `open vs code`, `play music`, Weather, News, Reminders, Toast Notification, and clean shutdown.
