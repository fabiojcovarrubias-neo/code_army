"""Makes the skill's scripts importable and shares the target projects of `scoped_project`.

Why this folder and not `tests/`: a deploy-testing-forces gate grades every conftest on a test
file's path, and the older suite's conftest imports Hypothesis whole, which that gate refuses.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[2]
for _skill in ("deploy-testing-forces", "testing-forces"):
    _folder = SKILLS / _skill / "scripts"
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

from scoped_project import Templates  # noqa: E402


@pytest.fixture(scope="session")
def templates(tmp_path_factory) -> Templates:
    return Templates(tmp_path_factory.mktemp("templates"))
