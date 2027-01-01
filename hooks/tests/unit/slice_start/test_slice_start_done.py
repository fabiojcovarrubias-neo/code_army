"""What the run records when a slice's scoped run is DONE, and what holds from then on.

INTENT: Discriminate that only the scope's tests get a new expected outcome, that the carried tests
    count as built and old repairs are not replayed, that `deploy-done` comes last and names the
    finished contract, and that only new open questions hold the code back.
INPUTS: slice_runs (scratch repositories, the hook in this process); the completion audit's checks.
EXCLUDES: The records of the start (test_slice_start_records); the merge itself (deploy skill).
SOURCE_OF_TRUTH: cc-slicing/slice_run_start.md §5 SS-18 to SS-23.
"""

from __future__ import annotations

import contextlib
from hashlib import sha256
from pathlib import Path

import pytest
from code_commander_hook_harness import LT_RUN, bash, git, post_bash
from slice_runs import (
    CONTRACT,
    FINISHED,
    OTHER_RECORD,
    RECORD,
    S1_DONE,
    activate,
    advance,
    approve,
    ask,
    audit_findings,
    begin,
    build_second_slice,
    commit,
    committed_blobs,
    current_blob,
    denial,
    entry,
    handoff_denial,
    hook,
    init,
    init_denial,
    latest,
    make_the_log_unwritable,
    put,
    put_json,
    reach_done,
    read,
    registered,
    rows,
    run_of,
    scoped_folder,
    set_run_file,
    source_of,
    write_record,
)

from tools.code_commander import slice_start
from tools.code_commander.run_state import ledger_rows
from tools.code_commander.stop_routes import open_questions_denial

T1_FILE = "tests/test_t1.py"
CHANGED = "T2 holds, mostly"


def digest(outcome: str) -> str:
    return sha256(outcome.encode("utf-8")).hexdigest()


def kinds_since(root: Path, before: int) -> list[str]:
    """The kinds of the rows this slice's run gained after its first `before` ones, in order."""
    return [row["kind"] for row in ledger_rows(run_of(root, "p-S2"))[before:]]


AFTER_THE_EXPECTATIONS = {"scope-merged", "unit-built", "repair-recorded", "deploy-done"}


def stop_at_the_first_expectation_row(root: Path, *written: dict) -> None:
    """The scoped run is DONE while the expectation log cannot be written; then it can."""
    log = run_of(root, "p-S2").expectations
    rows_before = log.read_bytes()
    make_the_log_unwritable(root)
    with contextlib.suppress(OSError):
        reach_done(root, *written)
    log.rmdir()
    log.write_bytes(rows_before)


# --- SS-18, SS-19 -------------------------------------------------------------------------------


@pytest.mark.parametrize("entries, written", [
    ("new", (entry("T3"), entry("T4"))), ("T1", (entry("T1", "T1 holds twice"),)),
    ("new,T1", (entry("T1", "T1 holds twice"), entry("T3"))),
    ("T5", (entry("T5", "T5 holds", "T5 holds twice"),))],
    ids=["new-tests", "a-named-test", "both", "a-named-new-test"])
def test_the_scopes_tests_are_registered_with_their_outcomes(
        second: Path, entries: str, written: tuple[dict, ...]) -> None:
    if "T1" in entries:
        approve(second, "T1")
    begin(second, entries=entries)

    if entries == "new":  # stopped at its first expectation row, DONE leaves none of the others
        before = len(ledger_rows(run_of(second, "p-S2")))
        stop_at_the_first_expectation_row(second, *written)
        assert not AFTER_THE_EXPECTATIONS & set(kinds_since(second, before))
        commit(second)  # HEAD's contract lists the new tests now, the base commit's does not
        advance(second, ".lean_tests/s")
    else:
        reach_done(second, *written)
    at_done = registered(second)
    advance(second, ".lean_tests/s")

    assert registered(second) == at_done  # recorded once
    outcomes = {test["id"]: "; ".join(test["then"]) for test in written}
    assert {test_id: latest(second, test_id)["expected"] for test_id in outcomes} == outcomes
    assert [latest(second, test["id"])["blobs"] for test in written] == [
        f"{current_blob(second, test['test_file'])};{current_blob(second, CONTRACT)}"
        for test in written]
    assert [(row["claim"], row["evidence"]) for row in rows(second, "scope-merged")] == [
        (".lean_tests/s", ",".join(f"{test_id}={digest(then)}"
                                   for test_id, then in outcomes.items()))]
    assert audit_findings(second) == []


@pytest.mark.parametrize("scope_entries, neither", [
    (("T3",), ()), (("T3", "T2"), ()), (("T3",), (entry("T6", test_file="tests/test_t3.py"),))],
    ids=["not-in-the-scope", "in-the-scopes-entries", "beside-a-test-neither-carried-nor-scoped"])
def test_a_carried_test_not_named_gets_no_new_outcome(
        second: Path, scope_entries: tuple[str, ...], neither: tuple[dict, ...]) -> None:
    begin(second)

    reach_done(second, entry("T3"), merged=(entry("T2", CHANGED), *neither),
               scope_entries=scope_entries)

    assert {row["claim"] for row in registered(second)} == {"T1", "T2", "T3"}
    assert sorted(row["claim"] for row in rows(second, "unit-built")) == ["T1", "T2"]
    assert CHANGED not in {row["expected"] for row in registered(second)}
    assert [row["evidence"] for row in rows(second, "scope-merged")] == [
        f"T3={digest('T3 holds')}"]
    assert ("blob-mismatch", CONTRACT) in audit_findings(second)


# --- SS-20, SS-21 -------------------------------------------------------------------------------


def test_only_the_carried_tests_not_named_count_as_built(second: Path) -> None:
    approve(second, "T1")
    begin(second, entries="new,T1")
    reach_done(second, entry("T1", "T1 holds twice"), entry("T3"))

    assert [row["claim"] for row in rows(second, "unit-built")] == ["T2"]
    assert handoff_denial(second, "T1") is None
    assert handoff_denial(second, "T3") is None
    assert rows(second, "repair") == []
    assert handoff_denial(second, "T2") is None
    assert [(row["claim"], row["round"]) for row in rows(second, "repair")] == [("T2", "1")]


REPAIRS = [
    {"round": 1, "test": "T1", "kind": "fix", "outcome": "accepted"},
    {"round": 2, "test": "T2", "kind": "improve", "outcome": "accepted"},
    {"round": 3, "test": "T1", "kind": "fix", "outcome": "refused"}]


def recorded_repairs(root: Path) -> list[tuple[str, str, str]]:
    return [(row["claim"], row["evidence"], row["verdict"])
            for row in rows(root, "repair-recorded")]


def test_the_finished_runs_repairs_are_recorded_and_never_replayed(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """T1's file and T2's outcome changed through the shell: a replayed repair would register it."""
    root = tmp_path / "repo"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    build_second_slice(root, repairs=REPAIRS)
    committed = committed_blobs(root, "HEAD", T1_FILE)
    begin(root, during=lambda repo: put(repo, T1_FILE, source_of("T1", "True")))

    started = len(ledger_rows(run_of(root, "p-S2")))
    reach_done(root, entry("T3"), merged=(entry("T2", CHANGED),))

    old = [(FINISHED, "1", "accepted"), (FINISHED, "2", "accepted"), (FINISHED, "3", "refused")]
    assert recorded_repairs(root) == old
    assert kinds_since(root, started) == [
        "scope-merged", "unit-built", "unit-built", *["repair-recorded"] * 3, "deploy-done"]
    assert latest(root, "T1")["blobs"].split(";")[0] == committed
    assert CHANGED not in {row["expected"] for row in registered(root)}
    assert rows(root, "test-fix-ok") == rows(root, "green") == []

    fix = f"python {LT_RUN} repair-test T1 --design fix.md"
    assert denial(bash(root, fix)) is None
    put(root, T1_FILE, source_of("T1", "None"))
    state = f"{FINISHED}/state.json"
    put_json(root, state, {**read(root, state), "repairs": [
        *REPAIRS, {"round": 4, "test": "T1", "kind": "fix", "outcome": "accepted"}]})
    before = len(registered(root))
    for _ in range(2):
        advance(root, FINISHED)
    assert recorded_repairs(root) == [*old, (FINISHED, "4", "accepted")]
    assert [row["claim"] for row in registered(root)[before:]] == ["T1"]
    assert latest(root, "T1")["blobs"].split(";")[0] == current_blob(root, T1_FILE)
    assert [row["claim"] for row in rows(root, "test-fix-ok")] == ["T1"]


# --- SS-22 --------------------------------------------------------------------------------------


@pytest.mark.parametrize("stopped", [False, True], ids=["at-once", "after-a-stop"])
def test_deploy_done_is_recorded_last_and_opens_the_handoffs(second: Path, stopped: bool) -> None:
    """Stopped at its first row, DONE leaves none, and the next `advance` records them all; a
    record damaged since the start is of no matter then."""
    finished_run = run_of(second, "p-S1")
    read_only = (second / RECORD, finished_run.ledger, finished_run.expectations)
    contents = [path.read_bytes() for path in read_only]
    assert slice_start.finished_tests(run_of(second, "p-S2")) is not None
    assert init_denial(second, scope=".lean_tests/z") is not None
    begin(second)
    before = len(ledger_rows(run_of(second, "p-S2")))

    if stopped:
        put(second, OTHER_RECORD, "{")
        stop_at_the_first_expectation_row(second, entry("T3"))
        assert not AFTER_THE_EXPECTATIONS & set(kinds_since(second, before))
        commit(second)  # HEAD's contract lists T3 now, the base commit's does not
    else:
        reach_done(second, entry("T3"))
    advance(second, ".lean_tests/s")

    assert kinds_since(second, before) == [
        "scope-merged", "unit-built", "unit-built", "deploy-done"]
    assert [row["evidence"] for row in rows(second, "deploy-done")] == [CONTRACT]
    assert [path.read_bytes() for path in read_only] == contents
    assert handoff_denial(second, "T3") is None


@pytest.mark.parametrize("since", ["records-whole", "a-record-damaged", "no-plan-nor-base-commit"])
def test_after_deploy_done_a_scoped_run_is_as_in_any_run(second: Path, since: str) -> None:
    begin(second)
    reach_done(second, entry("T3"))  # the merge changed the finished run's folder
    if since == "a-record-damaged":
        put(second, OTHER_RECORD, "{")
    elif since == "no-plan-nor-base-commit":  # and the slice that names the run is done
        write_record(second, S1_DONE, ("S2", "done", "p-S2"), digest=None)
        set_run_file(second, "p-S2", base_commit=None)
    before = len(ledger_rows(run_of(second, "p-S2")))

    for scope, entries, text in (
            (None, None, "the whole scope is deployed once"),
            (".lean_tests/z", "T5", "scopes the run's registered deploy run"),
            (FINISHED, "T1", "changing a registered entry needs the Architect's approving letter")):
        assert text in (init_denial(second, run_id="s2", scope=scope, entries=entries) or "")
    assert init_denial(second, run_id="s2", entries="T5") is None
    scoped_folder(second, "s2", "T5")
    hook(post_bash(second, init(run_id="s2", entries="T5")))
    reach_done(second, entry("T5"), run_id="s2", merged=(entry("T2", CHANGED),))

    assert kinds_since(second, before) == ["step-open", "scope-start", "scope-merged"]
    start, merge = rows(second, "scope-start")[-1], rows(second, "scope-merged")[-1]
    assert (start["claim"], start["verdict"], start["evidence"]) == (
        ".lean_tests/s2", "T5", "new entries only")
    assert (merge["claim"], merge["evidence"]) == (".lean_tests/s2", f"T5={digest('T5 holds')}")
    assert [row["claim"] for row in registered(second)].count("T5") == 1
    assert {(row["claim"], row["expected"]) for row in registered(second)} == {
        ("T1", "T1 holds"), ("T2", "T2 holds; T2 holds twice"), ("T3", "T3 holds"),
        ("T5", "T5 holds")}


# --- SS-23 --------------------------------------------------------------------------------------


def scope_after_deploy_done(root: Path, run_id: str, scoped: str) -> None:
    """The run, its deploy-done row recorded, starts the ordinary scoped run `scoped`."""
    activate(root, run_id)
    scoped_folder(root, scoped, "T5")
    hook(post_bash(root, init(run_id=scoped, entries="T5")))
    assert rows(root, "scope-start", run_id)[-1]["claim"] == f".lean_tests/{scoped}"


NOT_SORTED = ("Q6", "Q2", "Q5", "Q3", "Q7")  # an answer lists them as the contract does


@pytest.mark.parametrize("earlier, added, answers, committed", [
    (("Q1",), (), (), False), (("Q1",), ("Q2",), (("Q2",),), False),
    (("Q1",), NOT_SORTED, (NOT_SORTED[:1], NOT_SORTED), False),
    (("Q4", "Q1"), ("Q2",), (("Q4", "Q1"), ("Q4", "Q1", "Q2")), False),
    (("Is it 5 €?",), ("Q2",), (("Q2",),), True)],
    ids=["none-added", "the-new-one-answered", "several-new-ones-answered",
         "the-whole-list-answered", "the-merge-committed"])
def test_only_new_open_questions_hold_the_code_back(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, earlier: tuple[str, ...],
        added: tuple[str, ...], answers: tuple[tuple[str, ...], ...], committed: bool) -> None:
    root = tmp_path / "repo"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    build_second_slice(root, questions=earlier)
    begin(root)
    reach_done(root, entry("T3"), questions=added)
    if committed:
        commit(root)  # HEAD lists the new question now, the base commit does not

    run = run_of(root, "p-S2")
    assert slice_start.earlier_questions(run) == earlier
    assert slice_start.earlier_questions(run_of(root, "p-S1")) == ()
    for answer in answers:  # each one but the last is not enough
        assert "lists open questions" in (handoff_denial(root, "T3") or "")
        assert open_questions_denial(run) is not None
        ask(root, "p-S2", {"kind": "open-questions", "questions": list(answer)})
    assert open_questions_denial(run) is None
    assert handoff_denial(root, "T3") is None

    scope_after_deploy_done(root, "p-S2", "later")  # its scope-start row is not the first one
    assert slice_start.earlier_questions(run) == earlier
    assert open_questions_denial(run) is None

    first = git(root, "rev-list", "--max-parents=0", "HEAD")  # it holds no finished contract
    for unknown in ("0" * 40, first, None):  # git cannot tell: the whole list waits
        set_run_file(root, "p-S2", base_commit=unknown)
        assert slice_start.earlier_questions(run) == ()
        assert (open_questions_denial(run) is None) == ((*earlier, *added) in answers)

    set_run_file(root, "p-S1", base_commit=git(root, "rev-parse", "HEAD"))  # it holds the contract
    scope_after_deploy_done(root, "p-S1", "last")
    assert slice_start.earlier_questions(run_of(root, "p-S1")) == ()
