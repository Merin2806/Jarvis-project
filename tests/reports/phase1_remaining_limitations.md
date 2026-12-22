# J.A.R.V.I.S. — Phase 1 Remaining Limitations & External Requirements

1. **Physical Windows 10/11 Verification (`NOT RUN`):** Windows paths (`sapi5`, `os.startfile`, PowerShell toast, `%LOCALAPPDATA%` app lookup) pass mocked tests and static audit, but have not been run on physical Windows hardware.
2. **Browser Visual E2E & Screenshots (`BLOCKED`):** Chrome DevTools remote debugging was disabled (`DevToolsActivePort` not found) and Playwright is not installed. Enable `chrome://inspect/#remote-debugging` in Chrome or install Playwright to capture automated UI state screenshots.
3. **Google & Microsoft Calendar OAuth (`BLOCKED / NOT IMPLEMENTED`):** No `GOOGLE_*` or `MICROSOFT_*` OAuth credentials exist in `.env`, and `google-api-python-client` / `msal` are not installed. Setup required:
   - Google: Create OAuth 2.0 Desktop Client in Google Cloud Console, enable Google Calendar API, download credentials JSON, set `GOOGLE_CALENDAR_ENABLED=true` and `GOOGLE_CALENDAR_CREDENTIALS_PATH`.
   - Microsoft: Register app in Entra ID, install `msal`, set `MICROSOFT_CALENDAR_ENABLED=true`.
   - Local SQLite calendar works completely offline right now.
4. **Default Offline STT Setting (`PARTIAL`):** `JARVIS_OFFLINE_STT_PROVIDER` defaults to `faster-whisper` (not installed), so `/api/status` reports `offline_ready: false` until switched to `openai-whisper` (which **is** installed with `medium.pt` cached locally) in `.env` or Settings.
5. **Whisper `medium.pt` Memory Footprint:** Local `medium.pt` uses ~4.5 GB RSS on Apple M4 (`5.1s` cold load, `1.6s` warm reuse). Use `tiny` or `base` on lower-RAM machines.
6. **Wake-Word Live Room Acoustics (`PARTIAL`):** `openWakeWord 0.6.0` (`hey_jarvis_v0.1.onnx`) passed real synthesized audio tests (`0.9976` for `"Hey Jarvis"`, `0.0000` for unrelated speech/silence), but paused `"Hey, Jarvis!"` scored `0.4693` (below default `0.50`). Tune `JARVIS_WAKE_WORD_THRESHOLD` (e.g., `0.40–0.45`) during live room-mic testing.
7. **Acoustic Full-Duplex Barge-In & Streaming TTS:** Without hardware echo cancellation/headphones, speaker output may interfere with voice-triggered interruption. TTS currently waits for the full streamed Gemini text before speaking.
8. **Python 3.11 Deprecation Warnings:** `SpeechRecognition 3.18.0` emits warnings for stdlib `aifc` and `audioop` (removed in Python 3.13).
9. **Email Integration:** `backend/integrations/email.py` remains an unconfigured SMTP placeholder.
10. **Exact Line Coverage (`NOT MEASURED`):** `pytest-cov` is not installed (`pip install pytest-cov` to collect exact percentages).
