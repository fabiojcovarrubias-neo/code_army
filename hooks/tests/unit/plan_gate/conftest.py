"""The Hypothesis profile of the plan gate's tests, and the watch on reads of the plan.

INTENT: Give every plan gate test the lean profile, and let a test count how often a call opens
    the plan file.
OWNS: The profile; the audit hook behind `plan_reads`.
EXCLUDES: Building projects, plans and records (plan_files.py); events (audit_reports.py).
SOURCE_OF_TRUTH: cc-slicing/plan_gate.md §10; PG-2 for the single read.
"""

from __future__ import annotations

import sys

import pytest
from hypothesis import Phase, settings

settings.register_profile("lean", derandomize=True, database=None, deadline=None,
                          phases=[Phase.explicit, Phase.reuse, Phase.generate, Phase.target,
                                  Phase.shrink])
settings.load_profile("lean")


@pytest.fixture(scope="session")
def plan_reads() -> list[str]:
    """Every opening of a `slice_plan.json` in this process, in order; a test clears it."""
    opened: list[str] = []

    def watch(event: str, arguments: tuple) -> None:
        if event == "open" and str(arguments[0]).endswith("slice_plan.json"):
            opened.append(str(arguments[0]))

    sys.addaudithook(watch)
    return opened
