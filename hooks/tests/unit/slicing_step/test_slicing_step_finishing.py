"""The commit of a slice's accepted tree, and what keeps a slice from being finished.

INTENT: Show ST-3 to ST-8, ST-35 and ST-36: exactly the accepted tree is committed, nothing that
    differs from it is lost or mixed in, and only then the call goes on.
EXCLUDES: Choosing the slice to start (test_slicing_step_starting.py); cut-off calls and failing git
    commands (test_slicing_step_failures.py).
SOURCE_OF_TRUTH: cc-slicing/slicing_step.md §5 parts 2 and 3, §6, AC-1, AC-2.
"""

from __future__ import annotations

import os
from collections.abc import Callable

import pytest
import stand_in_graphify as graphify
from interruptions import slower_than_any_limit
from slicing_repo import (
    BUILD,
    CLOSED,
    CONTRACT,
    CONTRACT_COMMIT,
    DEFECTS,
    MAP,
    OLD_DIGEST,
    PLAN,
    RECORD,
    REFUSAL,
    REFUSED,
    RELEASED,
    S1_COMMIT,
    S1_DONE,
    S1_STARTED,
    S2_STARTED,
    SLICING,
    STOPPED,
    Repo,
    accepted_at,
    phase,
    step,
)

from tools.code_commander.run_state import RunStateError, _git
from tools.code_commander.slicing_step import next_step

S2_NEXT = step("start slice", {"S1": "done", "S2": "started"}, "S2")
S1_OPEN = {"S1": "started", "S2": "not started"}


@pytest.mark.parametrize(("spelled", "later", "finished"), [
    (CONTRACT, "", False),
    (CONTRACT, "Later note.\n", False),
    (f"docs{os.sep}c.md", "Later note.\n", False),
    (f"docs{os.sep}c.md", "Later note.\n", True),
    ("docs//c.md", "Later note.\n", True)])
def test_an_accepted_slice_is_committed_and_the_next_one_started(
        repo: Repo, spelled: str, later: str, finished: bool) -> None:
    repo.plan("S1", "S2", contract=spelled)
    accepted = "" if finished else repo.accept_s1()
    if finished:
        repo.finish_s1()
    repo.append(CONTRACT, later)
    with_contract, before = repo.tree(), repo.head()
    files, remote, folders = repo.files(), repo.remote_refs(), repo.run_folders()

    with slower_than_any_limit():
        result = next_step(repo.root, "r1", False)

    assert result == S2_NEXT
    assert repo.commits(before) == [
        *[(S1_COMMIT, accepted)] * (not finished),
        *[(CONTRACT_COMMIT, with_contract)] * bool(later)]
    assert not later or repo.committed_paths() == [CONTRACT]
    assert repo.runs() == {"S1": ("done", "r1-S1-1"), "S2": ("started", "r1-S2-1")}
    assert repo.phases() == [phase("S1"), phase("S2")]
    assert len(graphify.runs(repo)) == 1
    assert repo.load(MAP)["built_at_commit"] == repo.head()
    assert repo.changed() == {MAP}
    assert {**repo.files(), MAP: b""} == {**files, MAP: b""}
    assert repo.remote_refs() == remote
    assert repo.run_folders() == folders


@pytest.mark.parametrize("later", ["", "Later note.\n"])
@pytest.mark.parametrize(("kind", "path", "readable", "committed"), [
    ("untracked", "docs/c.md.bak", True, False), ("untracked", "x/docs/c.md", True, False),
    ("untracked", "docs/ñ a.md", True, False), ("changed", MAP, True, False),
    ("changed", "src/a.py", True, False), ("deleted", "src/b.py", True, False),
    ("renamed", "new dir/Í.md", True, False), ("contract renamed", "docs/d.md", True, False),
    ("changed", "src/a.py", True, True),  # HEAD has the accepted tree, as after a cut-off call
    ("changed", CONTRACT, False, False)])  # an unreadable plan has no contract
def test_a_tree_that_differs_from_the_accepted_one_pauses(
        repo: Repo, new_repo: Callable[..., Repo], kind: str, path: str, readable: bool,
        committed: bool, later: str) -> None:
    repo.accept_s1()
    if committed:
        repo.commit("by hand")
    repo.append(CONTRACT, later)
    undisturbed = new_repo(repo)
    paths = repo.disturb(kind, path)
    if not readable:
        repo.put(PLAN, "{")
    before = (repo.head(), repo.content(RECORD), repo.content(BUILD), repo.content(MAP))

    result = next_step(repo.root, "r1", False)

    assert result["step"] == "paused"
    assert [named for named in paths if named not in result["pause_reason"]] == []
    assert {**result, "pause_reason": ""} == step("paused", S1_OPEN if readable else {})
    assert (repo.head(), repo.content(RECORD), repo.content(BUILD), repo.content(MAP)) == before
    assert graphify.runs(repo) == []

    # Without that path at most the contract differs, which is no reason to pause.
    assert next_step(undisturbed.root, "r1", False) == S2_NEXT


@pytest.mark.parametrize("finished", [False, True])
def test_the_work_due_is_done_before_an_unreadable_plan_is_corrected(
        repo: Repo, finished: bool) -> None:
    accepted = "" if finished else repo.accept_s1()
    if finished:  # the contract of this plan is unknown, so its change is no contract change
        repo.finish_s1()
        repo.append("src/b.py", "\n")
        repo.append(CONTRACT, "Later note.\n")
    repo.put(PLAN, "{")
    before = repo.head()

    result = next_step(repo.root, "r1", False)

    assert repo.commits(before) == [(S1_COMMIT, accepted)] * (not finished)
    assert repo.runs() == {"S1": ("done", "r1-S1-1")}
    assert {**result, "defects": []} == step("correct plan", {})
    assert [(defect["kind"], defect["slice"], defect["item"]) for defect in result["defects"]] == [
        ("plan-unreadable", "", "slice_plan.json")]
    assert repo.rounds() == 1
    assert repo.changed() == {MAP, *([CONTRACT, "src/b.py"] if finished else [])}
    assert repo.load(MAP)["built_at_commit"] == repo.head()


@pytest.mark.parametrize((
    "slicing_run", "slices", "committed", "staged", "partitions", "verdicts", "ends", "then"), [
    ("r1", [S1_STARTED], True, False, ("all",), [("all", "accepted")], [CLOSED], S2_NEXT),
    ("r1", [S1_STARTED], False, True, ("all",), [("all", "accepted")], [CLOSED], S2_NEXT),
    ("r1", [S1_STARTED], False, False, ("all", "docs"), [
        ("all", "earlier"), ("docs", "earlier"), ("docs", "accepted"), ("all", "accepted"),
        ("dropped", "earlier")], [CLOSED], S2_NEXT),
    ("r1", [S1_STARTED], False, False, ("all",), [("all", "accepted")], [CLOSED, STOPPED],
     S2_NEXT),
    ("r1", [S1_STARTED], False, False, ("all",), [("all", "accepted")], [RELEASED, CLOSED],
     S2_NEXT),
    ("my-r1", [S1_DONE, ("S2", "started", "my-r1-S2-2")], False, False, ("all",),
     [("all", "accepted")], [CLOSED], step("finished", {"S1": "done", "S2": "done"})),
])
def test_the_tree_of_the_latest_verdicts_is_committed_once(
        repo: Repo, slicing_run: str, slices: list[tuple[str, str, str]], committed: bool,
        staged: bool, partitions: tuple[str, ...], verdicts: list[tuple[str, str]],
        ends: list[tuple[str, ...]], then: dict) -> None:
    slice_id, _, slice_run = slices[-1]
    trees = {"earlier": repo.tree("HEAD"), "accepted": repo.accept_s1()}
    accepted = trees["accepted"]
    rows = [accepted_at(trees[tree], partition) for partition, tree in verdicts]
    repo.record(*slices)
    repo.cc_run(slice_run, *rows, *ends, partitions=partitions, phase="COMPLETE")
    if committed:
        repo.commit("by hand")
    repo.append(CONTRACT, "Later note.\n")
    if staged:
        repo.git("add", CONTRACT)
    with_contract, before, files = repo.tree(), repo.head(), repo.files()
    r1, slicing_folder = repo.root / SLICING, (repo.root / SLICING).with_name(slicing_run)
    r1.rename(slicing_folder)

    result = next_step(repo.root, slicing_run, False)

    slicing_folder.rename(r1)  # where `repo` reads the record
    assert result == then
    assert repo.commits(before) == [
        *[(f"{slicing_run} {slice_id}: accepted in {slice_run}", accepted)] * (not committed),
        (f"{slicing_run}: contract changed", with_contract)]
    assert repo.tree("HEAD~1") == accepted
    assert repo.runs()["S1"] == ("done", "r1-S1-1")
    assert repo.runs()[slice_id] == ("done", slice_run)
    assert {**repo.files(), MAP: b""} == {**files, MAP: b""}


OTHER_CONTENT = ("blob=$(echo hooked | git hash-object -w --stdin)\n"
                 "git update-index --add --cacheinfo 100644,$blob,hooked.txt")
ONLY_THE_CONTRACT = f"grep -q 'contract changed' \"$1\" || exit 0\n{REFUSED}"


@pytest.mark.parametrize(("hook", "script", "later", "reason", "left", "state"), [
    ("pre-commit", REFUSED, "", REFUSAL, [], "started"),
    ("pre-commit", OTHER_CONTENT, "", "tree", ["other tree"], "started"),
    ("pre-commit", OTHER_CONTENT, "Later note.\n", "tree", ["other tree"], "started"),
    ("commit-msg", ONLY_THE_CONTRACT, "Later note.\n", REFUSAL, ["accepted tree"], "done"),
])
def test_a_commit_hook_that_refuses_or_changes_a_commit_pauses(
        repo: Repo, hook: str, script: str, later: str, reason: str, left: list[str], state: str
        ) -> None:
    accepted = repo.accept_s1()
    repo.append(CONTRACT, later)
    with_contract, before, files = repo.tree(), repo.head(), repo.files()
    repo.hook(hook, script)

    paused = next_step(repo.root, "r1", False)

    assert paused["step"] == "paused"
    assert reason in paused["pause_reason"]
    made = repo.commits(before)
    assert [(message, tree == accepted) for message, tree in made] == [
        (S1_COMMIT, content == "accepted tree") for content in left]
    assert repo.runs() == {"S1": (state, "r1-S1-1")}
    assert repo.files() == files

    repo.remove(f".git/hooks/{hook}")
    assert next_step(repo.root, "r1", False) == S2_NEXT
    others = [commit for commit in made if commit[1] != accepted]
    assert repo.commits(before) == [
        *others, (S1_COMMIT, accepted), *[(CONTRACT_COMMIT, with_contract)] * bool(later)]
    assert repo.runs() == {"S1": ("done", "r1-S1-1"), "S2": ("started", "r1-S2-1")}
    assert {**repo.files(), MAP: b""} == {**files, MAP: b""}

    # `run_state._git`, which `state_key` uses, reads what git prints in the same way.
    assert _git(repo.root, ["-c", r"alias.say=!printf '\303\215.md \377'", "say"]) == "Í.md \ufffd"
    with pytest.raises(RunStateError, match=REFUSAL):
        _git(repo.root, ["-c", f"alias.refuse=!{REFUSED}", "refuse"])


@pytest.mark.parametrize(("slices", "ends", "standing", "other", "settled", "expected"), [
    ([S1_DONE], [], "rejected", [], True, "correct plan"),
    ([S1_DONE], [], "rejected", ["src/b.py"], True, "correct plan"),
    ([S1_DONE], [], "new", [], True, "audit plan"),
    ([S1_DONE], [], "accepted", ["src/b.py"], True, "paused"),
    ([], [], "rejected", [], False, "correct plan"),
    ([S1_DONE, S2_STARTED], [], "rejected", [], False, "correct plan"),
    ([S1_DONE, S2_STARTED], [STOPPED], "rejected", [], False, "correct plan")])
def test_the_checkout_is_settled_only_between_two_slices(
        repo: Repo, slices: list[tuple[str, str, str]], ends: list[tuple[str, ...]], standing: str,
        other: list[str], settled: bool, expected: str) -> None:
    repo.finish_s1()
    repo.record(*slices, standing=standing)
    for end in ends:
        repo.cc_run("r1-S2-1", end)
    repo.append(CONTRACT, "Later note.\n")
    for path in other:
        repo.append(path, "\n")
    before, map_file = repo.head(), repo.content(MAP)

    result = next_step(repo.root, "r1", False)

    assert (result["step"], result["defects"]) == (
        expected, DEFECTS if standing == "rejected" else [])
    assert expected != "paused" or "src/b.py" in result["pause_reason"]
    assert [message for message, _ in repo.commits(before)] == [CONTRACT_COMMIT] * settled
    assert not settled or repo.committed_paths() == [CONTRACT]
    assert repo.changed() == {MAP if settled else CONTRACT, *other}
    assert repo.rounds() == (expected == "correct plan")
    assert len(graphify.runs(repo)) == settled
    assert (repo.content(MAP) != map_file) == settled
    assert not settled or repo.load(MAP)["built_at_commit"] == repo.head()


def _replanned_while_in_progress(repo: Repo) -> None:
    """A re-plan may change S1's work only while S1 is in progress: done, it is a defect."""
    repo.plan("S1", "S2", texts={"S1": "build S1 anew"}, reasons=("a new reason",))
    repo.update_record(accepted_plan_digest=OLD_DIGEST, audited_plan_digest=OLD_DIGEST, verdicts=[
        {"plan_digest": OLD_DIGEST, "verdict": "ACCEPTED", "defects": []}])


def _rejected_after_eight_rounds(repo: Repo) -> None:
    repo.record(S1_STARTED, standing="rejected", rounds=8)


@pytest.mark.parametrize(("arrange", "step_name", "reason", "defects", "rounds"), [
    (_replanned_while_in_progress, "correct plan", "", [("what-to-build-changed", "S1")], 1),
    (_rejected_after_eight_rounds, "paused", "8", [("slice-too-wide", "S2")], 8),
])
def test_the_plan_is_judged_after_the_slice_is_finished_and_the_map_updated(
        repo: Repo, arrange: Callable[[Repo], None], step_name: str, reason: str,
        defects: list[tuple[str, str]], rounds: int) -> None:
    accepted = repo.accept_s1()
    repo.append(CONTRACT, "Later note.\n")
    arrange(repo)
    before = repo.head()

    result = next_step(repo.root, "r1", False)

    assert [(defect["kind"], defect["slice"]) for defect in result["defects"]] == defects
    assert reason in result["pause_reason"]
    assert bool(result["pause_reason"]) == (step_name == "paused")
    assert {**result, "defects": [], "pause_reason": ""} == step(
        step_name, {"S1": "done", "S2": "not started"})
    assert repo.commits(before)[0] == (S1_COMMIT, accepted)
    assert [message for message, _ in repo.commits(before)] == [S1_COMMIT, CONTRACT_COMMIT]
    assert len(graphify.runs(repo)) == 1
    assert repo.load(MAP)["built_at_commit"] == repo.head()
    assert repo.runs() == {"S1": ("done", "r1-S1-1")}
    assert repo.rounds() == rounds
