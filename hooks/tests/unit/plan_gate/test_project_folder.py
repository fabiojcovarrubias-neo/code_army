"""Which checkout's run the auditor's verdict is recorded for.

SOURCE_OF_TRUTH: cc-slicing/plan_gate.md PG-26.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from audit_reports import (
    ACCEPTED,
    MISSING,
    answer_to,
    changed,
    is_one_line,
    report_event,
    under_audit,
)
from plan_files import PLAN_FILE, RECORD_FILE, snapshot, verdict

RUN_IDS = {"main": "cc-main", "main/tree": "cc-tree"}
SLICING = ".code_commander/slicing"
RELATIVE = "tree/src"  # a cwd as seen from `main`, where the process runs


def _code_commander_run(root: Path, run_id: str, ended: bool) -> None:
    """The run that `.code_commander/current` names, with or without the row that closes it."""
    folder = root / ".code_commander" / "runs" / run_id
    folder.mkdir(parents=True)
    (root / ".code_commander" / "current").write_text(run_id, encoding="utf-8")
    (folder / "run.json").write_text(json.dumps({"run_id": run_id}), encoding="utf-8")
    header = "ts\tkind\tclaim\tstate_key\tverdict\tevidence\twriter\tladder\tround\tquestion\n"
    closed = "2026-12-30T10:00:00Z\tclosed\t\t\tACCEPTED\t\thook\t\t\t\n"
    (folder / "ledger.tsv").write_text(header + closed * ended, encoding="utf-8")


@pytest.fixture
def two_checkouts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """`main`, the project of `CLAUDE_PROJECT_DIR` and the folder the process runs in, and its
    linked worktree `main/tree`, both with the same plan of run r1 under audit; a checkout nested
    in the worktree that has only another run, r2; and `outside`, which has the run too but is no
    checkout, with a checkout without the run in it."""
    under_audit(tmp_path / "main")
    tree = tmp_path / "main" / "tree"
    tree.mkdir()
    (tree / ".git").write_text("gitdir: ../.git/worktrees/tree\n", encoding="utf-8")
    under_audit(tree)
    (tree / "src").mkdir()
    under_audit(tree / "nested", "r2")
    under_audit(tmp_path / "outside")
    (tmp_path / "outside" / ".git").rmdir()
    (tmp_path / "outside" / "clone" / ".git").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path / "main"))
    monkeypatch.chdir(tmp_path / "main")
    return tmp_path


def _files_outside(run_folder: Path, root: Path) -> dict[str, bytes | None]:
    inside = str(run_folder.relative_to(root))
    return {path: held for path, held in snapshot(root).items() if not path.startswith(inside)}


def _as_they_are(root: Path) -> None:
    """Leave the two checkouts as the fixture made them."""


def _put_a_file_in_the_nested_checkout(root: Path) -> None:
    (root / "main/tree/nested" / SLICING / "r1").write_bytes(b"no folder")


def _take_the_runs_from_the_worktree(root: Path) -> None:
    shutil.rmtree(root / "main/tree" / SLICING)


@pytest.mark.parametrize(("folder", "arrange", "checkout_with_the_run"), [
    pytest.param("main/tree", _as_they_are, "main/tree", id="worktree"),
    pytest.param("main/tree/src", _as_they_are, "main/tree", id="folder-in-the-worktree"),
    pytest.param("main/tree/nested", _as_they_are, "main/tree", id="nested-without-the-run"),
    pytest.param("main/tree/nested", _put_a_file_in_the_nested_checkout, "main/tree",
                 id="nested-with-a-file-of-the-runs-name"),
    pytest.param("main/tree/src", _take_the_runs_from_the_worktree, "main",
                 id="worktree-without-the-run"),
])
@pytest.mark.parametrize("runs", [
    pytest.param({}, id="no-run"),
    pytest.param({"main": "ended"}, id="ended-in-main"),
    pytest.param({"main": "live"}, id="live-in-main"),
    pytest.param({"main": "live", "main/tree": "live"}, id="two-live"),
])
def test_the_innermost_checkout_with_the_run_gets_the_verdict(
        two_checkouts: Path, folder: str, arrange: Callable[[Path], None],
        checkout_with_the_run: str, runs: dict[str, str]) -> None:
    arrange(two_checkouts)
    for checkout, state in runs.items():
        _code_commander_run(two_checkouts / checkout, RUN_IDS[checkout], state == "ended")
    run_folder = two_checkouts / checkout_with_the_run / SLICING / "r1"
    record = run_folder / RECORD_FILE
    digest = json.loads(record.read_text(encoding="utf-8"))["audited_plan_digest"]
    before = _files_outside(run_folder, two_checkouts)

    answer = answer_to(json.dumps(report_event("handback", ACCEPTED, two_checkouts / folder)
                                  ).encode("utf-8"))

    assert answer == (0, "", "")
    assert json.loads(record.read_text(encoding="utf-8"))["verdicts"] == [
        verdict(digest, "ACCEPTED")]
    assert _files_outside(run_folder, two_checkouts) == before


@pytest.mark.parametrize("hook", ["handback", "stop"])
@pytest.mark.parametrize(("folder", "tree_plan"), [
    pytest.param("outside", None, id="cwd-in-no-checkout"),
    pytest.param("outside/clone", None, id="cwd-in-a-checkout-without-the-run"),
    pytest.param(MISSING, None, id="cwd-missing"),
    pytest.param(RELATIVE, None, id="cwd-relative"),
    pytest.param("main/tree/src", "missing", id="nearer-run-has-no-plan"),
    pytest.param("main/tree/src", "no files", id="nearer-run-folder-is-empty"),
    pytest.param("main/tree/src", "changed", id="nearer-run-has-another-plan"),
])
def test_no_other_checkout_is_used(two_checkouts: Path, folder: str, tree_plan: str | None,
                                   hook: str) -> None:
    plan = two_checkouts / "main/tree" / SLICING / "r1" / PLAN_FILE
    if tree_plan == "missing":
        plan.unlink()
    if tree_plan == "no files":
        shutil.rmtree(plan.parent)
        plan.parent.mkdir()
    if tree_plan == "changed":
        plan.write_bytes(plan.read_bytes() + b"\n")
    before = snapshot(two_checkouts)
    cwd = folder if folder in (MISSING, RELATIVE) else str(two_checkouts / folder)
    event = changed(report_event(hook, ACCEPTED, cwd), "cwd", cwd)

    code, out, err = answer_to(json.dumps(event).encode("utf-8"))

    assert (code, out) == (0, "")
    assert is_one_line(err)
    assert snapshot(two_checkouts) == before
