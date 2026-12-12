"""Shares test_tf_run's run fixtures (`project`, `run_folder`) with the other test modules."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_tf_run import project, run_folder  # noqa: E402,F401
