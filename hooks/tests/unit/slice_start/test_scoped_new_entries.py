"""`--entries new` in the deploy script: a scoped run whose new tests its write rounds name.

INTENT: Discriminate what `--entries` accepts, that the scope follows the accepted write rounds,
    that a round holds the named tests and otherwise only new ids, and that a scoped run without
    `new` is as before.
INPUTS: deploy_runs (a DONE run made by the deploy scripts of this work tree, a small project).
EXCLUDES: Stubs in existing files (CS-1); the hooks (the test_slice_start files).
SOURCE_OF_TRUTH: cc-slicing/slice_run_start.md §5 SS-24 to SS-28, §6, §7;
    deploy-testing-forces references/schema.md "Scoped deploy run".
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from deploy_runs import (
    accept_evaluation,
    advance_audit,
    advance_write,
    done,
    item_handed_out,
    lt,
    row,
    scope_of,
    scoped_run,
    start,
    write_round,
)
from lt_run import Run
from lt_scope import open_scope, write_errors
from slice_runs import file_of, put, put_json, read
from tf_loop import GateError

NOT_AN_ID = "new: not a test id"


def contract_tests(finished: Path) -> dict[str, dict]:
    return {test["id"]: test for test in read(finished, "test_contract.json")["tests"]}


# --- SS-24, SS-25 -------------------------------------------------------------------------------


@pytest.mark.parametrize("entries, split, named, text", [
    ("new", None, [], ""),
    ("new,T1", None, ["T1"], ""),
    ("T4,new,T1", None, ["T4", "T1"], ""),
    ("new,new", None, None, "new"),
    ("new,T1,T1", None, None, "T1: named twice"),
    ("new,x1", None, None, "x1: not a test id"),
    ("new,T9", None, None, "T9: a cut id of the DONE run"),
    ("new", "split.json", None, NOT_AN_ID),
    ("T1,new", "split.json", None, NOT_AN_ID),
])
def test_init_accepts_new_once_alone_or_beside_ids(
        finished: Path, entries: str, split: str | None, named: list[str] | None,
        text: str) -> None:
    project = finished.parents[1]
    options = ("--split", split) if split else ()
    if named is None:
        with pytest.raises(GateError) as refusal:
            open_scope(str(finished), entries, project, "spec.md", split)
        assert text in str(refusal.value)
        code, printed = start(finished, entries, *options)
        assert code == 1 and text in printed
        assert not (finished.parent / "s").exists()
    else:
        scope = open_scope(str(finished), entries, project, "spec.md", split)
        assert type(scope) is dict
        as_today = open_scope(str(finished), ",".join(named or ["T5"]), project, "spec.md")
        assert scope == {**as_today, "entries": named, "named": named}
        code, printed = start(finished, entries)
        assert code == 0, printed
        state = scope_of(finished.parent / "s")
        assert (state["named"], state["entries"]) == (named, named)


# --- SS-26 --------------------------------------------------------------------------------------


@pytest.mark.parametrize("entries, doc, expected", [
    ("new", {"round": 1, "tests": [], "icaa_outcome": "VERIFIED_LOCAL", "icaa_open": [],
             "icaa_audits": 1, "evaluation_defects": []}, ["tests: none written"]),
    ("new,T1", write_round(), ["tests: none written"]),
    ("new,T1", write_round("T3"), ["T1: named in the scope, but not in the write round"]),
    ("new", write_round("T2", "T3"), ["T2: a test of the DONE run that the scope does not name"]),
    ("new", write_round("T3", "T9"), ["T9: a cut id of the DONE run"]),
    ("new,T1", write_round("T1", "T3"), []),
    ("new,T1", write_round("T1"), []),
    ("new,T1", write_round("T2", "T3", "T9"), [
        "T1: named in the scope, but not in the write round",
        "T2: a test of the DONE run that the scope does not name", "T9: a cut id of the DONE run"]),
    ("new", {**write_round(), "tests": [{**row("T3"), "rules": ["R9"]}]}, ["R9"]),
], ids=["empty", "empty-and-named-missing", "named-missing", "unnamed-carried", "cut-id",
        "named-and-new", "named-alone", "three-faults", "a-rule-not-evaluated"])
def test_a_write_round_holds_the_named_tests_and_new_ones(
        waiting_run: Callable[[str], Path], entries: str, doc: dict,
        expected: list[str]) -> None:
    run = Run(waiting_run(entries))

    errors = write_errors(run, doc, None, frozenset())

    assert type(errors) is list and {type(error) for error in errors} <= {str}
    if len(doc["tests"]) == 0 or not expected:
        assert errors == expected
    elif expected == ["R9"]:  # one of today's checks, whatever its text
        assert any("R9" in error for error in errors)
    else:
        assert set(expected) <= set(errors)


# --- SS-25, SS-27, SS-28 ------------------------------------------------------------------------


@pytest.mark.parametrize("entries, named", [("new", []), ("T2,new,T1", ["T2", "T1"])])
def test_the_scope_follows_the_write_rounds_and_a_left_out_id_is_cut(
        finished: Path, entries: str, named: list[str]) -> None:
    folder, carried = scoped_run(finished, entries), sorted(named)
    put(finished.parents[1], file_of("T3"), "def test_t3():\n    pass\n")
    put_json(folder, "write/r1.json", write_round(*carried, "T3"))
    code, printed = lt("--run", str(folder), "advance")
    assert code == 1  # the gate refuses a test that passes at its stub
    assert (scope_of(folder)["named"], scope_of(folder)["entries"]) == (named, named)

    code, printed = advance_write(folder, *carried, "T3", "T4")
    assert code == 0, printed
    assert (scope_of(folder)["named"], scope_of(folder)["entries"]) == (
        named, [*carried, "T3", "T4"])
    advance_audit(folder, holds=True)
    (finished.parents[1] / file_of("T4")).unlink()

    code, printed = advance_write(folder, *carried, "T3", "T5", round_no=2, answered="F1")
    assert code == 0, printed
    assert (scope_of(folder)["named"], scope_of(folder)["entries"]) == (
        named, [*carried, "T3", "T5"])
    advance_audit(folder, round_no=2, holds=True)

    code, printed = advance_write(folder, *carried, "T3", "T4", "T5", round_no=3, answered="F1")
    assert code == 1 and "T4: the id was cut in an earlier round" in printed
    assert scope_of(folder)["entries"] == [*carried, "T3", "T5"]
    (finished.parents[1] / file_of("T4")).unlink()
    code, printed = advance_write(folder, *carried, "T3", "T5", round_no=3, answered="F1")
    assert code == 0, printed
    advance_audit(folder, round_no=3)
    assert read(folder, "state.json")["phase"] == "DONE"
    assert list(contract_tests(finished)) == ["T1", "T2", "T3", "T5"]


def test_new_alone_adds_the_written_tests_and_leaves_the_others(finished: Path) -> None:
    before = contract_tests(finished)
    folder = scoped_run(finished, "new")

    code, printed = advance_write(folder, "T3", "T4")
    assert code == 0, printed
    advance_audit(folder)

    after = contract_tests(finished)
    assert list(after) == ["T1", "T2", "T3", "T4"]
    assert {test_id: after[test_id] for test_id in before} == before


@pytest.mark.parametrize("entries, item, named, refused, text, written", [
    ("new", "scoped new", [], ("T1", "T3"),
     "T1: a test of the DONE run that the scope does not name", ("T3", "T4")),
    ("T1,new", "scoped new,T1", ["T1"], ("T3",),
     "T1: named in the scope, but not in the write round", ("T1", "T3")),
    ("T1,new,T2", "scoped new,T1,T2", ["T1", "T2"], ("T2", "T3"),
     "T1: named in the scope, but not in the write round", ("T1", "T2", "T3"))])
def test_every_round_hands_out_new_and_the_named_ids(
        finished: Path, entries: str, item: str, named: list[str], refused: tuple[str, ...],
        text: str, written: tuple[str, ...]) -> None:
    folder = scoped_run(finished, entries)

    items = [item_handed_out(folder)]
    code, printed = advance_write(folder, *refused)
    assert code == 1 and text in printed
    items.append(item_handed_out(folder))
    code, printed = advance_write(folder, *written)
    assert code == 0, printed
    assert (scope_of(folder)["named"], scope_of(folder)["entries"]) == (named, list(written))
    items.append(item_handed_out(folder))
    advance_audit(folder, holds=True)
    items.append(item_handed_out(folder))
    code, printed = advance_write(folder, *written, round_no=2, answered="F1")
    assert code == 0, printed
    items.append(item_handed_out(folder))

    assert items == [item] * 5


# --- §7: a deploy run without `new` -------------------------------------------------------------


def test_a_scoped_run_without_new_is_as_before(finished: Path) -> None:
    before = contract_tests(finished)
    folder = scoped_run(finished, "T2,T5")
    scope = scope_of(folder)
    assert set(scope) == {"parent", "entries", "parent_sha256", "tree", "files"}
    assert scope["entries"] == ["T2", "T5"]
    assert item_handed_out(folder) == "scoped T2,T5"

    code, printed = advance_write(folder, "T5")
    assert code == 1
    assert "tests: the write round holds ['T5']; the scope names ['T2', 'T5']" in printed
    code, printed = advance_write(folder, "T2", "T5")
    assert code == 0, printed
    assert item_handed_out(folder) == "scoped T2,T5"
    advance_audit(folder)

    assert set(scope_of(folder)) == {*scope, "merged"}
    after = contract_tests(finished)
    assert list(after) == ["T1", "T2", "T5"]
    assert after["T1"] == before["T1"]
    code, printed = lt("--run", str(folder), "status")
    assert code == 0 and "DONE" in printed

    done("init", "w", "--spec", str(finished.parents[1] / "spec.md"), "--python", sys.executable)
    accept_evaluation(finished.parent / "w")
    assert item_handed_out(finished.parent / "w") == "tests"
