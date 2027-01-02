"""Shares test_intent's `project` fixture with the other test module."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_intent import project  # noqa: E402,F401
