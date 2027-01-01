"""What authorises a slice's scoped start: the plan, the approvals, the probe and `new`.

INTENT: Discriminate that the accepted plan alone lets a slice's run start, that a carried test it
    names needs the Architect's approval in this run, that the skills are probed for what the start
    needs, that `new` belongs to such a start alone, and that the rules answer in their order.
INPUTS: slice_runs (scratch repositories, the hook in this process); the real `lt_run.py`.
EXCLUDES: Which tests may be started over (test_slice_start_finding).
SOURCE_OF_TRUTH: cc-slicing/slice_run_start.md §5 SS-7, SS-8, SS-13, SS-14,
    SS-16, §6.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from code_commander_hook_harness import (
    CAPABILITIES,
    LT_RUN,
    PTM_RUN,
    REPO_ROOT,
    bash,
    git,
    stand_in_cli,
)
from slice_runs import (
    CONTRACT,
    FINISHED,
    OTHER_RECORD,
    RECORD,
    S1_DONE,
    S2_STARTED,
    activate,
    approve,
    begin,
    begin_without_a_log,
    commit,
    denial,
    drop_deploy_done,
    entry,
    file_of,
    gives,
    init,
    init_denial,
    put,
    put_json,
    reach_blocked,
    reach_done,
    read,
    rows,
    run_of,
    set_run_file,
    source_of,
    stand_in,
    start_records,
    start_run,
    write_record,
)

from tools.code_commander import slice_start
from tools.code_commander.run_state import append_ledger
from tools.code_commander.skill_probe import answer, missing_capabilities

LETTER = "changing a registered entry needs the Architect's approving letter"
NEW_OUTSIDE = "--entries new belongs to a slice's scoped start"


# --- SS-7, SS-8, SS-16 --------------------------------------------------------------------------


@pytest.mark.parametrize("entries, verdict", [("new", "new"), ("T5,new,T10", "T10,T5,new"),
                                              ("T5", "T5")])
def test_a_start_that_names_no_carried_test_needs_the_plan_alone(
        second: Path, entries: str, verdict: str) -> None:
    begin_without_a_log(second, entries)  # no scope-start row before the carried tests' rows
    assert start_records(second) == []

    begin(second, entries=entries)

    assert rows(second, "answer") == rows(second, "entry-approval") == []
    assert [(row["claim"], row["verdict"], row["evidence"])
            for row in rows(second, "scope-start")] == [(".lean_tests/s", verdict, "aa")]
    assert start_records(second) == ["T1", "T2", "scope-start", "step-open"]


def test_the_accepted_plan_alone_decides_the_start(second: Path) -> None:
    write_record(second, S1_DONE, S2_STARTED, digest=None)

    finished = slice_start.finished_tests(run_of(second, "p-S2"))

    assert finished is not None and finished.plan_digest is None
    assert "the slicing record holds no accepted plan" in (init_denial(second) or "")

    write_record(second, S1_DONE, S2_STARTED, digest=None, audited="bb")  # audited, not accepted
    finished = slice_start.finished_tests(run_of(second, "p-S2"))
    assert finished is not None and finished.plan_digest is None
    assert "the slicing record holds no accepted plan" in (init_denial(second) or "")

    write_record(second, S1_DONE, S2_STARTED)
    assert init_denial(second) is None
    assert rows(second, "answer") == rows(second, "entry-approval") == []
    assert LETTER in (init_denial(second, entries='"new, T1"') or "")  # not for a carried test


@pytest.mark.parametrize("entries, verdict, carried, too_few", [
    ("T1", "T1", ("T1",), ("T2", "T2")), ("new,T1", "T1,new", ("T1",), ("T2", "T2")),
    ("T5,T1", "T1,T5", ("T1",), ("T2", "T2")),
    ("T1,T2", "T1,T2", ("T1", "T2"), ("T2", "T1"))])
def test_a_named_carried_test_needs_its_approval_in_this_run(
        second: Path, entries: str, verdict: str, carried: tuple[str, ...],
        too_few: tuple[str, str]) -> None:
    """`too_few` holds the tests approved in vain: one before each of the first two allowed starts,
    the second again after the last approval; T5 is a new id, which needs no approval."""
    assert slice_start.finished_tests(run_of(second, "p-S2")) is not None

    def assert_denied() -> None:
        reason = init_denial(second, entries=entries) or ""
        assert LETTER in reason
        assert f"naming {', '.join(carried)} since the last scoped run" in reason

    assert_denied()
    append_ledger(run_of(second, "p-S1"), "entry-approval", writer="human",
                  question="entry-change", claim=",".join(carried))
    assert_denied()
    approve(second, too_few[0])
    assert_denied()

    approval = approve(second, *carried)
    begin(second, entries=entries)
    assert [(row["verdict"], row["evidence"]) for row in rows(second, "scope-start")] == [
        (verdict, f"aa,{approval}")]

    reach_blocked(second)  # that start used the approval up
    assert_denied()
    approve(second, too_few[1])
    assert_denied()
    approval = approve(second, *carried)
    begin(second, entries=entries, run_id="s2")
    assert [(row["claim"], row["evidence"]) for row in rows(second, "scope-start")][1:] == [
        (".lean_tests/s2", f"aa,{approval}")]

    reach_blocked(second, run_id="s2")
    approve(second, *carried)
    begin(second, run_id="s3")  # it names no carried test, and uses the approval up too
    assert [(row["verdict"], row["evidence"]) for row in rows(second, "scope-start")][2:] == [
        ("new", "aa")]  # its row claims no approval, though an unused one stood in the ledger
    assert_denied()
    approval = approve(second, "T1", "T2")  # it may cover more than the start names
    append_ledger(run_of(second, "p-S2"), "entry-approval", writer="human",
                  question="entry-change", claim=too_few[1], ts="2099-01-01T00:00:00Z")
    begin(second, entries=entries, run_id="s4")
    assert rows(second, "scope-start")[-1]["evidence"] == f"aa,{approval}"


# --- SS-13 --------------------------------------------------------------------------------------


@pytest.mark.parametrize("run_id, scope, entries, text", [
    ("p-X", None, "new", NEW_OUTSIDE), ("p-S1", FINISHED, "new", NEW_OUTSIDE),
    ("p-S2", FINISHED, "new", NEW_OUTSIDE), ("p-S1", FINISHED, "T5,new", NEW_OUTSIDE),
    ("p-X", FINISHED, "new", "scopes the run's own whole-scope deploy"),
    ("p-S1", None, "new", "the whole scope is deployed once"),
    ("p-S1", FINISHED, "new,T1", LETTER),
    ("p-S1", ".lean_tests/z", "new", "scopes the run's registered deploy run"),
], ids=["no-slice-before-done", "no-slice-after-done", "slice-after-done", "beside-an-id",
        "today-denies-the-scope", "today-denies-a-second-deploy",
        "today-asks-for-the-letter", "today-denies-another-scope"])
def test_new_outside_a_slices_scoped_start_is_denied(
        second: Path, run_id: str, scope: str | None, entries: str, text: str) -> None:
    if run_id == "p-S2":
        assert slice_start.finished_tests(run_of(second, run_id)) is not None
        assert init_denial(second, entries="T5,new") is None
        begin(second)
        reach_done(second, entry("T3"))
    else:
        (second / RECORD).unlink()
        start_run(second, "p-X", git(second, "rev-parse", "HEAD"))
        put(second, ".code_commander/current", run_id)
        assert slice_start.finished_tests(run_of(second, run_id)) is None

    before = start_records(second, run_id)
    assert text in (init_denial(second, run_id="s2", scope=scope, entries=entries) or "")
    assert start_records(second, run_id) == before


# --- SS-14 --------------------------------------------------------------------------------------

REPORTED = {"command": "init", "options": ["--scope", "--entries"]}
BOTH = ["new-entries", "stubs-in-existing-files"]
REAL_ANSWER = {**CAPABILITIES["lt_run"], "scoped_deploy": {
    **REPORTED, "new_entries": "new", "stubs_in_existing_files": True,
    "split": "--split <ruling.json>: an approved split of the one entry --entries names",
    "usage": "init <run_id> --spec <spec> --scope <DONE run folder> --entries <T<k>,...>",
    "writes": "the named entries of the DONE run's test_contract.json and their tests"}}


@pytest.mark.parametrize("reported, asked, missing", [
    ({}, True, BOTH),
    ({}, False, []),
    ({"new_entries": "new"}, True, ["stubs-in-existing-files"]),
    ({"stubs_in_existing_files": True}, True, ["new-entries"]),
    ({"new_entries": True, "stubs_in_existing_files": "true"}, True, BOTH),
    ({"options": ["--scope"]}, True, [BOTH[0], "scoped-deploy-run", BOTH[1]]),  # one of today's too
    ("the real script", True, []),
    ("the real script", False, []),
])
def test_the_probe_names_what_a_slices_start_lacks(
        tmp_path: Path, reported: dict | str, asked: bool, missing: list[str]) -> None:
    script = REPO_ROOT.parent / LT_RUN.removeprefix(".claude/")
    if isinstance(reported, dict):
        script = tmp_path / LT_RUN
        stand_in_cli(tmp_path, LT_RUN, {**CAPABILITIES["lt_run"],
                                        "scoped_deploy": {**REPORTED, **reported}})
        stand_in_cli(tmp_path, PTM_RUN, CAPABILITIES["ptm_run"])

    names = missing_capabilities(script, slice_start=asked)

    assert type(names) is list and names == missing
    if not asked:
        assert missing_capabilities(script) == missing  # the default
    if not isinstance(reported, dict):
        assert answer(script) == REAL_ANSWER


@pytest.mark.parametrize("reported, lacks", [
    ({"stubs_in_existing_files": True}, "new-entries"),
    ({"new_entries": "new"}, "stubs-in-existing-files")])
def test_every_slices_start_is_probed_for_what_it_needs(
        second: Path, reported: dict, lacks: str) -> None:
    assert slice_start.finished_tests(run_of(second, "p-S2")) is not None
    ledger = run_of(second, "p-S2").ledger
    stand_in(second, **reported)
    for entries in (None, "new"):  # no scoped start without a scope: probed as today
        assert "this slice's run starts with a scoped deploy run over" in (
            init_denial(second, scope=None, entries=entries) or "")
    assert [row["verdict"] for row in rows(second, "probe")] == ["PASS"]

    stand_in(second, new_entries="new", stubs_in_existing_files=True)
    assert init_denial(second) is None
    stand_in(second, **reported)
    assert lacks in (init_denial(second) or "")
    assert [row["verdict"] for row in rows(second, "probe")] == ["PASS", "PASS", "FAIL"]
    assert rows(second, "probe")[-1]["evidence"] == lacks
    write_record(second, S1_DONE, S2_STARTED, digest=None)  # SS-5 to SS-7 fail too, later
    whole_ledger = drop_deploy_done(second, "p-S1")
    assert lacks in (init_denial(second, scope=".lean_tests/z") or "")
    write_record(second, S1_DONE, S2_STARTED)
    run_of(second, "p-S1").ledger.write_bytes(whole_ledger)
    before_the_fallback, probes = ledger.read_bytes(), rows(second, "probe")
    append_ledger(run_of(second, "p-S2"), "fallback-approval", writer="human")
    assert init_denial(second) is None  # after an approved fallback no init is probed
    put(second, file_of("T1"), source_of("T1", "True"))  # the other rules still hold
    assert gives(init_denial(second), f"changed since the base commit: {file_of('T1')}")
    assert rows(second, "probe") == probes

    start_run(second, "p-X", git(second, "rev-parse", "HEAD"))  # no record names it
    assert init_denial(second, scope=None, entries=None) is None
    assert [row["verdict"] for row in rows(second, "probe", "p-X")] == ["PASS"]
    assert "scopes the run's own whole-scope deploy" in (init_denial(second, entries="T3") or "")
    assert NEW_OUTSIDE in (init_denial(second, scope=None) or "")
    assert {row["verdict"] for row in rows(second, "probe", "p-X")} == {"PASS"}

    activate(second, "p-S2")
    ledger.write_bytes(before_the_fallback)
    put(second, file_of("T1"), source_of("T1"))
    stand_in(second, new_entries="new", stubs_in_existing_files=True)
    begin(second)
    reach_done(second, entry("T3"))
    stand_in(second, **reported)
    probes = rows(second, "probe")
    assert init_denial(second, run_id="s2", entries="T5") is None  # no scoped start any more
    assert rows(second, "probe") == probes


# --- The order of the rules (§6), §7 ------------------------------------------------------------

LACKS = "the testing skills lack changes this run relies on"
OPTIONS = "once each and in full"
REASONS = (  # each denial gives one of them
    LACKS, OPTIONS, "is damaged", "name this run for more than one slice",
    "name this run for a slice that is done", "has no deploy-done row",
    "this slice's run starts with a scoped deploy run over",
    "the slicing record holds no accepted plan", LETTER,
    "the run file names no base commit that git knows", "not in the base commit: ",
    "cannot be read in the base commit: ", "changed since the base commit: ",
    "not as the last done slice left them: ", NEW_OUTSIDE)


# Each way to ask (`--scope`, `--entries`), by what its scope names.
WITHOUT_SCOPE = ((None, None), (None, "new"), (None, "new,T1"))
OVER_ANOTHER = ((".lean_tests/z", None), (".lean_tests/z", "new,T1"))
NAMING_NONE = ((FINISHED, None), (FINISHED, "new"))
NAMING_T1 = ((FINISHED, "T1"), (FINISHED, "new,T1"))
NAMING_T2 = ((FINISHED, "new,T2"),)
SCOPED = (*NAMING_NONE, *NAMING_T1)
EVERY_WAY = (*WITHOUT_SCOPE, *OVER_ANOTHER, *SCOPED)


def assert_reason(root: Path, text: str, ways: tuple[tuple[str | None, str | None], ...]) -> None:
    """Asked in each of these ways, the start is denied for `text` and for no other rule."""
    for scope, entries in ways:
        reason = init_denial(root, scope=scope, entries=entries) or ""
        assert text in reason, (scope, entries)
        assert [known for known in REASONS if known in reason] == [
            known for known in REASONS if known in text], (scope, entries)


def commit_without_the_state(root: Path) -> str:
    """A commit that holds the finished contract and tests, but not the run's state.json."""
    git(root, "rm", "-q", "--cached", f"{FINISHED}/state.json")
    git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "without the state")
    return git(root, "rev-parse", "HEAD")


def test_the_first_rule_that_fails_gives_the_reason(second: Path) -> None:
    """Each step repairs the rule whose text was given, while later ones still fail. SS-8 is asked
    with a known base commit: without one, no test is known to be carried."""
    head, before = git(second, "rev-parse", "HEAD"), git(second, "rev-parse", "HEAD~1")
    without_state, contract = commit_without_the_state(second), read(second, CONTRACT)
    put_json(second, CONTRACT, {**contract, "tests": [
        test for test in contract["tests"] if test["id"] != "T1"]})
    put(second, file_of("T1"), source_of("T1", "True"))
    commit(second)  # only the older commits hold T1's entry
    whole_ledger = drop_deploy_done(second, "p-S1")
    write_record(second, S1_DONE, S2_STARTED, ("S3", "started", "p-S2"), digest=None)
    put(second, OTHER_RECORD, "{")
    set_run_file(second, "p-S2", base_commit=None)
    stand_in_cli(second, LT_RUN, None)

    with pytest.raises(slice_start.SliceStartError, match="is damaged"):
        slice_start.finished_tests(run_of(second, "p-S2"))

    assert_reason(second, LACKS, EVERY_WAY)
    stand_in(second, new_entries="new", stubs_in_existing_files=True)
    for misspelt in (init(entries="new,T1").replace("--entries", "--entr"),
                     f"{init(scope=None)} --entries T1"):
        reason = denial(bash(second, misspelt)) or ""
        assert [known for known in REASONS if known in reason] == [OPTIONS]
    assert_reason(second, "is damaged", EVERY_WAY)
    (second / OTHER_RECORD).unlink()
    assert_reason(second, "name this run for more than one slice", EVERY_WAY)
    write_record(second, S1_DONE, S2_STARTED, digest=None)
    assert_reason(second, "has no deploy-done row", EVERY_WAY)
    run_of(second, "p-S1").ledger.write_bytes(whole_ledger)
    assert_reason(second, "this slice's run starts with a scoped deploy run over",
                  (*WITHOUT_SCOPE, *OVER_ANOTHER))
    assert_reason(second, "the slicing record holds no accepted plan", SCOPED)
    write_record(second, S1_DONE, S2_STARTED)
    set_run_file(second, "p-S2", base_commit=without_state)
    assert_reason(second, LETTER, NAMING_T1)
    assert_reason(second, "not in the base commit: ", NAMING_NONE)
    set_run_file(second, "p-S2", base_commit=head)
    assert_reason(second, LETTER, NAMING_T1)
    assert_reason(second, "changed since the base commit: ", NAMING_NONE)
    approve(second, "T1")
    set_run_file(second, "p-S2", base_commit=None)
    assert_reason(second, "the run file names no base commit that git knows", SCOPED)
    set_run_file(second, "p-S2", base_commit=before)
    assert_reason(second, "not in the base commit: ", SCOPED)
    set_run_file(second, "p-S2", base_commit=head)
    assert_reason(second, "changed since the base commit: ", SCOPED)
    put_json(second, CONTRACT, contract)
    set_run_file(second, "p-S2", base_commit=commit(second))  # T1 is committed weakened
    assert_reason(second, LETTER, NAMING_T2)
    assert_reason(second, "not as the last done slice left them: T1", SCOPED)
    assert start_records(second) == []
    put(second, file_of("T1"), source_of("T1"))
    set_run_file(second, "p-S2", base_commit=commit(second))
    assert init_denial(second, entries="new,T1") is None
