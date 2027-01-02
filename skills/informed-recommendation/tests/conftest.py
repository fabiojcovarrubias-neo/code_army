"""The project folder every informed-recommendation test runs in."""

from __future__ import annotations

import pytest
from ir_harness import SESSION


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    return tmp_path
