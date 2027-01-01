"""What a slice's scoped start records, and what holds until the scoped run is DONE.

INTENT: Discriminate that the carried tests are registered as the base commit holds them, whatever
    the shell did meanwhile, that a start that did not succeed records nothing, and that no code is
    built before the slice's own tests are DONE.
INPUTS: slice_runs (scratch repositories, the hook in this process); the completion audit's checks.
EXCLUDES: Whether the start is allowed; the registration at DONE (test_slice_start_done).
SOURCE_OF_TRUTH: cc-slicing/slice_run_start.md §5 SS-15 to SS-17, §7.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from code_commander_hook_harness import event, git, post_bash
from slice_runs import (
    CONTRACT,
    advance,
    approve,
    audit_findings,
    begin,
    begin_without_a_log,
    build_second_slice,
    commit,
    commit_as_base,
    committed_blobs,
    current_blob,
    denial,
    entry,
    fixed_by_the_last_slice,
    handoff_denial,
    hook,
    init,
    init_denial,
    latest,
    put,
    put_json,
    reach_blocked,
    reach_done,
    read,
    registered,
    reword_t1,
    rows,
    run_of,
    scoped_folder,
    source_of,
    start_records,
)

from tools.code_commander import slice_start
from tools.code_commander.run_state import ledger_rows
from tools.code_commander.skill_records import registered_contract

T1_FILE, T2_FILE = "tests/test_t1.py", "tests/test_t2.py"
CHANGED = "T1 holds, mostly"


def weaken_t1(root: Path) -> None:
    put(root, T1_FILE, source_of("T1", "True"))


def weaken_t1_and_its_entry(root: Path) -> None:
    weaken_t1(root)
    reword_t1(root)


def weaken_and_commit(root: Path) -> None:
    weaken_t1_and_its_entry(root)
    commit(root)


# --- SS-15, SS-17 -------------------------------------------------------------------------------


IN_ONE_FILE = (entry("T2", "T2 holds", "T2 holds twice", test_file=T1_FILE),
               entry("T1", "T1 holds for 5 €"))


@pytest.mark.parametrize("asked, tests, during, still", [
    ("new", (), weaken_t1_and_its_entry, [T2_FILE]), ("T1", (), weaken_t1_and_its_entry, [T2_FILE]),
    ("new", IN_ONE_FILE, weaken_and_commit, [])],
    ids=["new", "T1", "two-tests-in-one-file-and-a-commit"])
def test_the_start_registers_the_carried_tests_as_committed(
        second: Path, monkeypatch: pytest.MonkeyPatch, asked: str, tests: tuple[dict, ...],
        during: Callable[[Path], None], still: list[str]) -> None:
    """A carried test the start names is registered too, and all of them before the other rows;
    `still` lists the files `during` leaves as registered."""
    if tests:
        second = second.with_name("own")
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(second))
        build_second_slice(second, tests=tests)
    base, entries = git(second, "rev-parse", "HEAD"), read(second, CONTRACT)["tests"]
    assert [test["id"] for test in entries] == ["T2", "T1"]  # the contract's order is not sorted
    blobs = [committed_blobs(second, base, test["test_file"], CONTRACT)
             for test in entries]

    run = run_of(second, "p-S2")
    if asked == "T1":
        approve(second, "T1")
    begin_without_a_log(second, asked)  # the hook stops at its first expectation row
    assert start_records(second) == []

    begin(second, entries=asked, during=during)

    carried = slice_start.carried_tests(run, slice_start.finished_tests(run))
    assert type(carried) is list and {type(test) for test in carried} == {slice_start.CarriedTest}
    assert [(test.entry, test.blobs) for test in carried] == list(zip(entries, blobs))
    assert sorted((row["kind"], row["claim"], row["map_entry"], row["expected"], row["blobs"])
                  for row in registered(second)) == [
        ("claim", "T1", CONTRACT, tests[1]["then"][0] if tests else "T1 holds", blobs[1]),
        ("claim", "T2", CONTRACT, "T2 holds; T2 holds twice", blobs[0])]
    assert all(row["command"] for row in registered(second))  # the audit's, to run it again
    kinds = [row["kind"] for row in ledger_rows(run)]
    assert kinds[-2:] == ["scope-start", "step-open"] and "deploy-done" not in kinds
    assert json.loads(rows(second, "step-open")[-1]["evidence"]) == still


@pytest.mark.parametrize("path, text", [
    (T1_FILE, "was written by deploy-testing-forces"),
    (CONTRACT, "is in a testing skill's run folder")])
def test_a_carried_test_changed_before_done_is_denied_or_reported(
        second: Path, path: str, text: str) -> None:
    begin(second)

    edit = event("pre_write", second, file_path=str(second / path), content="{}\n")
    assert text in (denial(edit) or "")
    assert audit_findings(second) == []
    put(second, path, "{}\n")  # through the shell
    assert ("blob-mismatch", path) in audit_findings(second)


@pytest.mark.parametrize("shell_edit", [False, True])
def test_a_new_test_may_share_a_carried_tests_file(second: Path, shell_edit: bool) -> None:
    committed = committed_blobs(second, "HEAD", T1_FILE)
    begin(second, during=weaken_t1 if shell_edit else None)

    reach_done(second, entry("T3", test_file=T1_FILE))

    written = current_blob(second, T1_FILE)
    assert latest(second, "T3")["blobs"].split(";")[0] == written
    assert latest(second, "T1")["blobs"].split(";")[0] == (committed if shell_edit else written)
    assert audit_findings(second) == ([("blob-mismatch", T1_FILE)] if shell_edit else [])


# --- SS-15, SS-18, SS-20, SS-22: until the scoped run is DONE -----------------------------------


@pytest.mark.parametrize("phase", ["WRITE", "BLOCKED"])
def test_no_code_is_built_before_the_scoped_run_is_done(second: Path, phase: str) -> None:
    begin(second)
    if phase == "BLOCKED":
        reach_blocked(second)
    else:
        state = ".lean_tests/s/state.json"
        put_json(second, state, {**read(second, state), "phase": phase})
        advance(second, ".lean_tests/s")

    assert "no implementer starts before" in (handoff_denial(second, "T1") or "")
    assert registered_contract(run_of(second, "p-S2")) is None


@pytest.mark.parametrize("asked, fixed, claims", [
    ("new", False, ["T1", "T2"]), ("new,T1", False, ["T1", "T2"]),
    ("new", True, ["T1", "T1", "T2"])], ids=["new", "t1-named-by-the-blocked-run", "t1-fixed"])
def test_only_a_start_that_succeeds_and_a_run_that_is_done_register_tests(
        second: Path, asked: str, fixed: bool, claims: list[str]) -> None:
    """The first `init` exits 1, the next one's run, over `asked`, ends BLOCKED, the last one's is
    DONE; before it, T1 may get a fix in the finished slice's run, which p-S2 then starts from."""
    assert slice_start.finished_tests(run_of(second, "p-S2")) is not None
    assert init_denial(second) is None
    scoped_folder(second, "s", "new")
    hook(post_bash(second, init(), exit_code=1))
    assert start_records(second) == []

    if "T1" in asked:
        approve(second, "T1")
    begin(second, entries=asked)
    reach_blocked(second, "T3")
    if fixed:
        fixed_by_the_last_slice(second)
        commit_as_base(second)

    begin(second, run_id="s2")

    assert sorted(row["claim"] for row in registered(second)) == claims
    assert latest(second, "T1")["blobs"] == committed_blobs(second, "HEAD", T1_FILE, CONTRACT)
    assert [set(json.loads(row["evidence"])) for row in rows(second, "step-open")] == [
        {T1_FILE, T2_FILE}] * 2
    reach_done(second, entry("T4"), run_id="s2",
               merged=(entry("T1", CHANGED),) if "T1" in asked else ())
    assert CHANGED not in {row["expected"] for row in registered(second)}
    assert sorted(row["claim"] for row in rows(second, "unit-built")) == ["T1", "T2"]
    assert {row["claim"] for row in registered(second)} == {"T1", "T2", "T4"}
    assert [row["claim"] for row in rows(second, "scope-merged")] == [".lean_tests/s2"]
    assert registered_contract(run_of(second, "p-S2")) == second / CONTRACT
