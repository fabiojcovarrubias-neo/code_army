"""Which finished tests a run may start over, as the slicing records say (SS-1 to SS-6).

INTENT: Discriminate that every deploy `init` before `deploy-done` looks the run up in every
    slicing record, is denied by a damaged or ambiguous one, starts over the last done slice's
    tests alone, and is as today for a run without slicing.
INPUTS: slice_runs (scratch repositories, the hook in this process).
EXCLUDES: What authorises a start (test_slice_start_authority) and whether the finished tests are
    unchanged (test_slice_start_unchanged).
SOURCE_OF_TRUTH: cc-slicing/slice_run_start.md §5 SS-1 to SS-6, §6, §7.
"""

from __future__ import annotations

import ast
import json
import shutil
from pathlib import Path

import pytest
from code_commander_hook_harness import REPO_ROOT, post_bash
from slice_runs import (
    CONTRACT,
    FINISHED,
    OTHER_RECORD,
    RECORD,
    S1_DONE,
    S2_STARTED,
    advance,
    deploy_run,
    entry,
    git,
    hook,
    init,
    init_denial,
    put,
    put_json,
    read,
    registered,
    rows,
    run_of,
    scoped_folder,
    stand_in,
    start_records,
    start_run,
    write_record,
)

from tools.code_commander import slice_start
from tools.code_commander.run_state import append_ledger, ledger_rows

LAST_RECORD = ".code_commander/slicing/r/slicing_record.json"
OTHER_RUNS = (("S1", "done", "q-S1"), ("S2", "started", "q-S2"))


# --- SS-1 ---------------------------------------------------------------------------------------


def test_a_run_finds_the_last_done_slices_registered_tests(third: Path) -> None:
    """The last done slice stands after the run's own, and neither its id nor its run sorts last."""
    write_record(third, ("S2", "done", "p-S2"), ("S3", "started", "p-S3"), S1_DONE)
    record = read(third, RECORD)
    del record["planning_rounds"]  # a field the start does not look at
    put_json(third, OTHER_RECORD, record)
    write_record(third, *OTHER_RUNS, digest="bb")
    write_record(third, ("S1", "started", "r-S1"), digest="cc", path=LAST_RECORD)
    earlier = run_of(third, "p-S1")
    append_ledger(earlier, "deploy-done", evidence=".lean_tests/z/test_contract.json")

    finished = slice_start.finished_tests(run_of(third, "p-S3"))

    assert type(finished) is slice_start.FinishedTests
    assert finished.finished_run == earlier
    assert finished.contract.is_absolute()
    assert finished.contract == third / ".lean_tests/z/test_contract.json"
    assert finished.plan_digest == "aa"
    put_json(third, OTHER_RECORD, {**record, "accepted_plan_digest": None})
    assert slice_start.finished_tests(run_of(third, "p-S3")) == finished._replace(plan_digest=None)
    module = ast.parse((REPO_ROOT / "tools/code_commander/slice_start.py").read_text(
        encoding="utf-8"))
    imports = " ".join(ast.unparse(node) for node in ast.walk(module)
                       if isinstance(node, ast.Import | ast.ImportFrom))
    assert "skill_records" not in imports and "testing_run" not in imports


# --- SS-2, SS-3 ---------------------------------------------------------------------------------


OTHER_SLICE = {"slice_id": "S1", "state": "done", "run_name": "q-S1"}


def other_record(*slices: object, **fields: object) -> bytes:
    return json.dumps({"accepted_plan_digest": "bb", "slices": slices, **fields}).encode("utf-8")


@pytest.mark.parametrize("damaged", [
    b"\xff",
    b'{"slices": [',
    b'{"slices": []}',
    b'{"accepted_plan_digest": "bb", "slices": [{"slice_id": "S1", "state": "paused", '
    b'"run_name": "q-S1"}]}',
    b'{"accepted_plan_digest": "bb", "slices": [{"slice_id": "S1", "state": "done"}]}',
    b"[]",
    b'{"accepted_plan_digest": "bb"}',
    other_record(accepted_plan_digest=5),
    other_record(slices={}),
    other_record("S1"),
    other_record({"state": "done", "run_name": "q-S1"}),
    other_record({**OTHER_SLICE, "slice_id": 1}),
    other_record({"slice_id": "S1", "run_name": "q-S1"}),
    other_record({**OTHER_SLICE, "run_name": None}),
    other_record(OTHER_SLICE, {**OTHER_SLICE, "run_name": "q-S2"}),
    other_record(OTHER_SLICE, {"slice_id": "S2", "state": "paused", "run_name": "q-S2"}),
    other_record(OTHER_SLICE).decode("utf-8").encode("utf-16"),
], ids=["not-utf-8", "not-json", "no-digest", "state-paused", "no-run-name", "no-object",
        "no-slices", "digest-no-text", "slices-no-list", "slice-no-object", "no-slice-id",
        "slice-id-no-text", "no-state", "run-name-no-text", "slice-id-twice",
        "second-slice-paused", "utf-16"])
def test_a_damaged_record_of_another_slicing_run_denies_every_start(
        second: Path, damaged: bytes) -> None:
    (second / OTHER_RECORD).parent.mkdir(parents=True)
    (second / OTHER_RECORD).write_bytes(damaged)
    text = f"the slicing record {OTHER_RECORD} is damaged"

    with pytest.raises(slice_start.SliceStartError) as fault:
        slice_start.finished_tests(run_of(second, "p-S2"))
    assert text in str(fault.value)
    assert text in (init_denial(second) or "")
    assert text in (init_denial(second, scope=None) or "")

    (second / RECORD).unlink()  # now no record names the run
    for scope, entries in ((None, None), (None, "new"), (FINISHED, "new")):
        assert text in (init_denial(second, scope=scope, entries=entries) or "")

    for whole in (other_record(OTHER_SLICE, verdicts=5, planning_rounds="x"),  # not looked at
                  other_record(accepted_plan_digest=None)):  # before that run's first slice starts
        (second / OTHER_RECORD).write_bytes(whole)
        assert slice_start.finished_tests(run_of(second, "p-S2")) is None


TWICE = "name this run for more than one slice"


@pytest.mark.parametrize("slices, other, text", [
    ((S1_DONE, S2_STARTED), (("S1", "done", "q-S1"), S2_STARTED), TWICE),
    ((("S1", "started", "p-S2"),), (("S1", "started", "p-S2"),), TWICE),
    ((S1_DONE, S2_STARTED, ("S3", "started", "p-S2")), OTHER_RUNS, TWICE),
    ((S1_DONE, ("S2", "done", "p-S2"), ("S3", "started", "p-S2")), OTHER_RUNS, TWICE),
    ((S1_DONE, ("S2", "done", "p-S2")), OTHER_RUNS, "name this run for a slice that is done"),
], ids=["two-records", "two-records-none-done", "two-slices-of-one-record",
        "two-slices-one-done", "a-done-slice"])
def test_a_run_not_named_for_one_started_slice_is_denied(
        second: Path, slices: tuple, other: tuple, text: str) -> None:
    write_record(second, *slices)
    write_record(second, *other, path=OTHER_RECORD)

    with pytest.raises(slice_start.SliceStartError) as fault:
        slice_start.finished_tests(run_of(second, "p-S2"))
    assert text in str(fault.value)
    for scope, entries in ((FINISHED, "new"), (None, None), (None, "new")):
        assert text in (init_denial(second, scope=scope, entries=entries) or "")


# --- SS-4 ---------------------------------------------------------------------------------------

BEFORE = "scopes the run's own whole-scope deploy"
ONCE = "the whole scope is deployed once"
NEW_OUTSIDE = "--entries new belongs to a slice's scoped start"
NOT_OWN = "scopes the run's registered deploy run"
LETTER = "changing a registered entry needs the Architect's approving letter"
# Per deploy `init` (its scope, its entries): today's denial text, or None, and the rows it adds.
TODAY_BEFORE_DONE = [
    (None, None, None, ["probe", "deploy-init"]),
    (None, "T3", None, ["probe", "deploy-init"]),
    (FINISHED, None, BEFORE, ["probe"]),
    (FINISHED, "T1", BEFORE, ["probe"]),
]
TODAY_AFTER_DONE = [
    (None, None, ONCE, ["probe"]),
    (None, "T3", ONCE, ["probe"]),
    (FINISHED, "T3", None, ["probe", "step-open", "scope-start"]),
    (FINISHED, "T1", LETTER, ["probe"]),
    (".lean_tests/z", "T3", NOT_OWN, ["probe"]),
]


@pytest.mark.parametrize("records", ["no-slicing-folder", "of-other-runs"])
@pytest.mark.parametrize("run_id, scope, entries, text, added", [
    *(("p-X", *case) for case in TODAY_BEFORE_DONE),
    *(("p-S1", *case) for case in TODAY_AFTER_DONE)])
def test_a_run_no_record_names_is_decided_and_recorded_as_today(
        second: Path, records: str, run_id: str, scope: str | None, entries: str | None,
        text: str | None, added: list[str]) -> None:
    """p-X has no `deploy-done` row; p-S1 has one, over `.lean_tests/a`."""
    shutil.rmtree(second / ".code_commander" / "slicing")
    if records == "of-other-runs":
        write_record(second, *OTHER_RUNS)
        write_record(second, ("S1", "started", "r-S1"), path=OTHER_RECORD)
    if run_id == "p-X":
        start_run(second, "p-X", git(second, "rev-parse", "HEAD"))
    else:
        put(second, ".code_commander/current", run_id)
    run, before = run_of(second, run_id), len(ledger_rows(run_of(second, run_id)))
    expected_rows = registered(second, run_id)

    assert slice_start.finished_tests(run) is None
    reason = init_denial(second, scope=scope, entries=entries)
    if text is None:
        assert reason is None
        if scope is not None:
            scoped_folder(second, "s", entries or "")
        hook(post_bash(second, init(scope=scope, entries=entries)))
    else:
        assert text in (reason or "")

    new = [row for row in ledger_rows(run)[before:]
           if row["kind"] not in ("start", "idle")]  # `idle`: the template is minutes old
    assert [row["kind"] for row in new] == added
    assert registered(second, run_id) == expected_rows
    if added[-1] == "scope-start":
        assert (new[-1]["claim"], new[-1]["verdict"], new[-1]["evidence"]) == (
            ".lean_tests/s", "T3", "new entries only")


@pytest.mark.parametrize("other", [(), (("S1", "done", "p-S1"), ("S2", "started", "q-S2"))],
                         ids=["one-record", "another-record-has-a-done-slice"])
def test_the_first_slice_starts_with_the_whole_scope_deploy(
        second: Path, other: tuple) -> None:
    write_record(second, ("S1", "started", "p-X"))
    if other:
        write_record(second, *other, path=OTHER_RECORD)
        put(second, ".code_commander/slicing/r/build_contract.json", "{}\n")  # no record yet
    start_run(second, "p-X", git(second, "rev-parse", "HEAD"))
    stand_in(second)  # the skills lack what only a slice's scoped start needs

    assert slice_start.finished_tests(run_of(second, "p-X")) is None
    assert BEFORE in (init_denial(second, entries="T3") or "")
    assert NEW_OUTSIDE in (init_denial(second, scope=None) or "")
    assert init_denial(second, run_id="c", scope=None, entries=None) is None
    hook(post_bash(second, init(run_id="c", scope=None, entries=None)))
    deploy_run(second, ".lean_tests/c", [entry("T1"), entry("T2")])
    advance(second, ".lean_tests/c")

    assert start_records(second, "p-X") == ["T1", "T2", "deploy-done"]
    assert [row["evidence"] for row in rows(second, "deploy-done", "p-X")] == [
        ".lean_tests/c/test_contract.json"]
    assert rows(second, "deploy-done", "p-S1")[-1]["evidence"] == CONTRACT


# --- SS-5, SS-6 ---------------------------------------------------------------------------------


def test_a_last_done_slice_without_deploy_done_denies_every_start(third: Path) -> None:
    ledger = run_of(third, "p-S2").ledger
    lines = ledger.read_text(encoding="utf-8").splitlines(keepends=True)
    ledger.write_text("".join(line for line in lines if "\tdeploy-done\t" not in line),
                      encoding="utf-8")
    text = "the last done slice's run p-S2 has no deploy-done row"

    with pytest.raises(slice_start.SliceStartError) as fault:
        slice_start.finished_tests(run_of(third, "p-S3"))
    assert text in str(fault.value)
    for scope, entries in ((FINISHED, "new"), (".lean_tests/b", "new"), (None, None),
                           (None, "new")):
        assert text in (init_denial(third, scope=scope, entries=entries) or "")


@pytest.mark.parametrize("scope, allowed", [
    (".lean_tests/b", True), ("{root}/.lean_tests/b", True), (".lean_tests/a", False),
    (".lean_tests/z", False), (None, False)],
    ids=["the-last-slices", "its-absolute-path", "an-earlier-slices", "another-done-run",
         "no-scope"])
def test_a_slices_run_starts_only_over_the_last_done_slices_tests(
        third: Path, scope: str | None, allowed: bool) -> None:
    finished = slice_start.finished_tests(run_of(third, "p-S3"))
    assert finished is not None and finished.contract.parent == third / ".lean_tests/b"

    folder = scope.format(root=third.as_posix()) if scope else None
    reason = init_denial(third, scope=folder)

    if allowed:
        assert reason is None
    else:
        text = "this slice's run starts with a scoped deploy run over .lean_tests/b"
        assert text in (reason or "")
        assert text in (init_denial(third, scope=folder, entries=None) or "")
