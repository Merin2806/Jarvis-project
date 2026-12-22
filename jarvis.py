"""Backward-compatible entry wrapper for the modular J.A.R.V.I.S. backend.

Preferred command:
    python -m backend.main
"""

from __future__ import annotations

from backend.integrations.wikipedia_service import clean_wikipedia_query
from backend.main import main

__all__ = ["clean_wikipedia_query", "main"]

if __name__ == "__main__":
    main()
