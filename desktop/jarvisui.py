"""Alternative Tkinter desktop GUI with live microphone amplitude visualization."""

from __future__ import annotations

import sys
import threading
import tkinter as tk
from pathlib import Path

# Allow running directly via `python desktop/jarvisui.py` from the project root.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import numpy as np
import sounddevice as sd

from backend.config import get_config
from backend.core.assistant import JarvisAssistant
from backend.core.logging_config import setup_logging

WIDTH = 500
HEIGHT = 600


def run_desktop_ui() -> None:
    cfg = get_config()
    setup_logging(level=cfg.log_level, log_file=cfg.log_file)
    assistant = JarvisAssistant(cfg)

    root = tk.Tk()
    root.title("J.A.R.V.I.S. AI")
    root.geometry(f"{WIDTH}x{HEIGHT}")
    root.configure(bg="black")

    canvas = tk.Canvas(root, width=WIDTH, height=400, bg="black", highlightthickness=0)
    canvas.pack()

    text_label = tk.Label(
        root,
        text="Initializing J.A.R.V.I.S...",
        font=("Arial", 16),
        fg="#ffaa00",
        bg="black",
        wraplength=420,
    )
    text_label.pack(pady=20)

    center_x = WIDTH / 2
    center_y = 200
    base_radius = 60
    core_radius = 25

    for i in range(3):
        outline_color = "#FF3333" if i % 2 == 0 else "#FFAA00"
        canvas.create_oval(
            center_x - 70 - i * 10,
            center_y - 70 - i * 10,
            center_x + 70 + i * 10,
            center_y + 70 + i * 10,
            outline=outline_color,
            width=2,
        )

    circle = canvas.create_oval(
        center_x - base_radius,
        center_y - base_radius,
        center_x + base_radius,
        center_y + base_radius,
        outline="#FFAA00",
        width=4,
    )

    core = canvas.create_oval(
        center_x - core_radius,
        center_y - core_radius,
        center_x + core_radius,
        center_y + core_radius,
        fill="#b31010",
        outline="#FF3333",
        width=2,
    )

    stop_event = threading.Event()
    stream: sd.InputStream | None = None

    def update_circle(volume: float) -> None:
        if stop_event.is_set():
            return
        clamped = min(volume, 0.8)
        radius = base_radius + clamped * 150
        canvas.coords(circle, center_x - radius, center_y - radius, center_x + radius, center_y + radius)
        core_rad = core_radius + clamped * 50
        canvas.coords(core, center_x - core_rad, center_y - core_rad, center_x + core_rad, center_y + core_rad)

    def audio_callback(indata: np.ndarray, _frames: int, _time: object, _status: object) -> None:
        if stop_event.is_set():
            return
        volume_norm = float(np.linalg.norm(indata)) * 10.0
        root.after(0, update_circle, volume_norm)

    def voice_loop() -> None:
        assistant.greet(speak_output=True)
        while not stop_event.is_set():
            root.after(0, lambda: text_label.config(text="Listening...", fg="#ffaa00"))
            transcript = assistant.listen_once()
            if not transcript.ok:
                continue
            root.after(0, lambda q=transcript.text: text_label.config(text=f"You: {q}", fg="#FF5533"))
            result = assistant.handle_text_message(
                transcript.text,
                speak_response=True,
                emit_processing=False,
            )
            root.after(0, lambda r=result.response: text_label.config(text=r, fg="#ffe6dd"))
            if result.should_exit:
                root.after(2000, on_close)
                break

    def on_close() -> None:
        if stop_event.is_set():
            return
        stop_event.set()
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        assistant.shutdown()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)

    threading.Thread(target=voice_loop, name="jarvis-desktop-voice", daemon=True).start()

    try:
        stream = sd.InputStream(callback=audio_callback)
        stream.start()
    except Exception as exc:
        text_label.config(text=f"Microphone visualizer unavailable: {exc}", fg="#ff5533")

    root.mainloop()


if __name__ == "__main__":
    run_desktop_ui()
