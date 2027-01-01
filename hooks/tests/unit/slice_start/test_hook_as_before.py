"""What the hook decides and records as before CS-3, and a slice's start with a split.

INTENT: Discriminate the Architect's approval of a registered test's change after `deploy-done`,
    the open questions of a run without slicing, and the authority a split's start records.
INPUTS: slice_runs (scratch repositories, the hook in this process).
EXCLUDES: The start of a run no record names (test_slice_start_finding); a slice's start without a
    split (test_slice_start_authority); the split and its merge themselves (deploy skill).
SOURCE_OF_TRUTH: cc-slicing/slice_run_start.md §5 SS-16, §7; Code Commander
    contract v3.2 §3.6.1, §11.1, CC3-30.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from code_commander_hook_harness import bash, post_bash
from slice_runs import (
    CONTRACT,
    FINISHED,
    activate,
    approve,
    ask,
    denial,
    entry,
    file_of,
    finish_slice,
    handoff_denial,
    hook,
    init,
    init_denial,
    new_repository,
    put,
    put_json,
    reach_done,
    read,
    registered,
    rows,
    run_of,
    scoped_folder,
)

from tools.code_commander import slice_start

LETTER = "changing a registered entry needs the Architect's approving letter"


def test_after_deploy_done_a_registered_test_changes_only_with_its_approval(second: Path) -> None:
    """p-S1 has its `deploy-done` row, over T2 and T1; no record is left to name it."""
    shutil.rmtree(second / ".code_commander" / "slicing")
    activate(second, "p-S1")
    assert slice_start.finished_tests(run_of(second, "p-S1")) is None

    assert LETTER in (init_denial(second, entries="T1,T3") or "")
    approve(second, "T2", run_id="p-S1")
    assert LETTER in (init_denial(second, entries="T1,T3") or "")
    approval = approve(second, "T1", run_id="p-S1")
    assert init_denial(second, entries="T1,T3") is None
    scoped_folder(second, "s", "T1,T3")
    hook(post_bash(second, init(entries="T1,T3")))
    assert [(row["claim"], row["verdict"], row["evidence"]) for row in rows(
        second, "scope-start", "p-S1")] == [(".lean_tests/s", "T1,T3", approval)]

    reach_done(second, entry("T1", "T1 holds twice"), entry("T3"),
               merged=(entry("T2", "T2 holds, mostly"),))  # which no approval of this start covers
    assert [(row["claim"], row["expected"]) for row in registered(second, "p-S1")] == [
        ("T2", "T2 holds; T2 holds twice"), ("T1", "T1 holds"),
        ("T1", "T1 holds twice"), ("T3", "T3 holds")]


def test_open_questions_hold_every_handoff_back_until_all_are_answered(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "repo"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    new_repository(root)
    finish_slice(root, "p-S1", FINISHED, questions=("Q2", "Q1"))  # and no slicing record

    for answered in ((), ("Q2",)):
        if answered:
            ask(root, "p-S1", {"kind": "open-questions", "questions": list(answered)})
        for test_id in ("T1", "T2"):
            assert "lists open questions" in (handoff_denial(root, test_id) or "")
    ask(root, "p-S1", {"kind": "open-questions", "questions": ["Q2", "Q1"]})
    assert handoff_denial(root, "T1") is None
    assert handoff_denial(root, "T2") is None


def test_a_start_with_a_split_records_its_source_and_the_approval(second: Path) -> None:
    """The split makes T3 and T4 of the carried T1: they take over its file and its outcome."""
    approval = approve(second, "T1")
    command = f"{init(entries='T1')} --split split.json"
    assert denial(bash(second, command)) is None
    scoped_folder(second, "s", "T3,T4")
    state = read(second, ".lean_tests/s/state.json")
    put_json(second, ".lean_tests/s/state.json", {
        **state, "scope": {**state["scope"], "split": {"source": "T1"}}})
    hook(post_bash(second, command))

    assert [(row["claim"], row["verdict"], row["evidence"])
            for row in rows(second, "scope-start")] == [(".lean_tests/s", "T1", f"aa,{approval}")]

    contract = read(second, CONTRACT)  # the merge puts the new tests in the source's place
    put_json(second, CONTRACT, {
        **contract, "tests": [test for test in contract["tests"] if test["id"] != "T1"]})
    put(second, file_of("T1"), "")
    reach_done(second, *(entry(new, "T1 holds", test_file=file_of("T1")) for new in ("T3", "T4")))
    outcomes = {row["claim"]: row["expected"] for row in registered(second)}
    assert (outcomes.get("T3"), outcomes.get("T4")) == ("T1 holds", "T1 holds")
    assert "T1" not in {row["claim"] for row in rows(second, "unit-built")}
