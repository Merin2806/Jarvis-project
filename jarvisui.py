"""Backward-compatible wrapper redirecting to ``desktop/jarvisui.py``.

Preferred command:
    python desktop/jarvisui.py
"""

from desktop.jarvisui import run_desktop_ui

if __name__ == "__main__":
    run_desktop_ui()
