"""Which checkout a call works in, and the planning rounds while the plan is not accepted.

INTENT: Show ST-1, ST-2 and ST-9 to ST-12: no other checkout is touched, and planning pauses after
    8 rounds until the Architect answers or a plan is accepted.
EXCLUDES: What is done before the plan is judged (test_slicing_step_finishing.py).
SOURCE_OF_TRUTH: cc-slicing/slicing_step.md ST-1, ST-2, ST-9 to ST-12, AC-4.
"""

from __future__ import annotations

import json
from collections.abc import Callable

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from slicing_repo import (
    CONTRACT_COMMIT,
    DEFECTS,
    MAP,
    OLD_DIGEST,
    RECORD,
    S1_COMMIT,
    S1_DONE,
    S1_STARTED,
    STOPPED,
    Repo,
    step,
)

from tools.code_commander.slicing_step import main, next_step

S2_DONE = ("S2", "done", "r1-S2-1")
LOST = ("S3", "started", "r1-S3-1")  # a started slice that the plan S1, S2 lacks


def _checkout_inside(outer: Repo, linked: bool) -> Repo:
    """A checkout inside `outer`, a linked worktree (`.git` a file) or a repository of its own."""
    path = ".claude/worktrees/w" if linked else "nested"
    if linked:
        outer.git("worktree", "add", "-q", path)
    else:
        outer.git("clone", "-q", "-c", "user.name=t", "-c", "user.email=t@t", ".", path)
    inner = Repo(outer.root / path)
    inner.plan("S1", "S2")
    return inner


@pytest.mark.parametrize(("linked", "folder"), [
    (True, "src"), (False, "src"), (True, "src/deep"), (False, ".")])
def test_the_innermost_checkout_is_the_only_one_touched(
        repo: Repo, linked: bool, folder: str, monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str]) -> None:
    inner = _checkout_inside(repo, linked)
    accepted = inner.accept_s1()
    inner.append("docs/c.md", "Later note.\n")
    before = inner.head()
    outer = (repo.head(), repo.content(RECORD), repo.content(MAP), repo.run_folders())
    (inner.root / folder).mkdir(exist_ok=True)
    monkeypatch.chdir(inner.root / folder)

    assert main(["r1"]) == 0

    assert json.loads(capfd.readouterr().out)["step"] == "start slice"
    assert [message for message, _ in inner.commits(before)] == [S1_COMMIT, CONTRACT_COMMIT]
    assert inner.commits(before)[0][1] == accepted
    assert inner.runs() == {"S1": ("done", "r1-S1-1"), "S2": ("started", "r1-S2-1")}
    assert inner.load(MAP)["built_at_commit"] == inner.head()
    assert (repo.head(), repo.content(RECORD), repo.content(MAP), repo.run_folders()) == outer


@pytest.mark.parametrize((
    "slices", "ends", "standing", "audited", "rounds", "answered", "expected", "then", "asked"), [
    ([], [], "rejected", None, 6, False, "correct plan", 7, False),
    ([S1_STARTED], [], "rejected", None, 0, False, "correct plan", 1, False),
    ([S1_STARTED], [STOPPED], "rejected", None, 0, False, "correct plan", 1, False),
    ([], [], "rejected", None, 7, False, "paused", 8, False),
    ([S1_STARTED], [], "rejected", None, 7, True, "correct plan", 1, False),
    ([], [], "rejected", None, 8, False, "paused", 8, False),
    ([], [], "rejected", None, 8, True, "correct plan", 1, False),
    ([], [], "rejected", OLD_DIGEST, 6, False, "correct plan", 7, False),  # one round, not two
    ([], [], "new", None, 7, False, "audit plan", 7, True),
    ([S1_STARTED], [], "new", None, 0, False, "audit plan", 0, True),
    ([], [], "new", None, 8, False, "paused", 8, False),
    ([], [], "new", OLD_DIGEST, 6, False, "audit plan", 7, True),
    ([S1_STARTED], [], "new", OLD_DIGEST, 7, False, "paused", 8, False),
    ([], [], "new", OLD_DIGEST, 8, False, "paused", 8, False),
    ([S1_STARTED], [], "new", OLD_DIGEST, 8, True, "audit plan", 1, True),
    ([LOST], [], "rejected", None, 0, False, "correct plan", 1, False),
    ([LOST], [], "new", None, 0, False, "audit plan", 0, True),
    ([S1_DONE, S2_DONE], [], "rejected", None, 0, False, "correct plan", 1, False),
    ([S1_DONE, S2_DONE], [], "new", None, 0, False, "audit plan", 0, True),
    ([], [], "accepted", None, 8, False, "start slice", 8, False),
])
def test_only_a_plan_not_accepted_is_corrected_or_audited_for_eight_rounds(
        repo: Repo, slices: list[tuple[str, str, str]], ends: list[tuple[str, ...]],
        standing: str, audited: str | None, rounds: int, answered: bool, expected: str, then: int,
        asked: bool) -> None:
    repo.record(*slices, standing=standing, rounds=rounds, audited=audited)
    for _, state, run_name in slices:
        if state == "started":
            repo.cc_run(run_name, *ends)
    requested = repo.load(RECORD)["audited_plan_digest"]

    result = next_step(repo.root, "r1", answered)

    named = expected == "start slice"
    left = {slice_id: (state, run) for slice_id, state, run in [S1_STARTED] * named + slices}
    states = {planned: left.get(planned, ("not started", ""))[0] for planned in ("S1", "S2")}
    reason = result["pause_reason"]
    assert ("8" in reason) if expected == "paused" else (reason == "")
    assert {**result, "pause_reason": ""} == step(
        expected, states, "S1" if named else "",
        defects=DEFECTS if standing == "rejected" else [])
    assert repo.rounds() == then
    assert repo.load(RECORD)["audited_plan_digest"] == (repo.digest() if asked else requested)
    assert repo.runs() == left


class _Planning:
    """The rule for the rounds, and what the coordinator and the auditor do between two calls."""

    def __init__(self, repo: Repo) -> None:
        self.repo, self.version, self.rounds = repo, 0, 0
        self.verdict: str | None = None  # of the plan as it is now
        self.requested: str | None = None
        self.answered_audit = True  # the last audit asked for has a verdict, or none was asked for
        self.change()
        repo.record(S1_STARTED, standing="new")

    def change(self) -> None:
        self.version += 1
        self.repo.plan("S1", "S2", reasons=(f"reason {self.version}",))
        self.verdict = None

    def judge(self, verdict: str) -> None:
        """The auditor's verdict on the plan as it is now is recorded."""
        digest, record = self.repo.digest(), self.repo.load(RECORD)
        self.verdict, self.requested, self.answered_audit = verdict, digest, True
        accepted = {"accepted_plan_digest": digest, "planning_rounds": 0,
                    "accepted_replan_reasons": [f"reason {self.version}"]}
        self.repo.update_record(
            audited_plan_digest=digest, **(accepted if verdict == "ACCEPTED" else {}),
            verdicts=[*record["verdicts"], {"plan_digest": digest, "verdict": verdict,
                                            "defects": DEFECTS if verdict == "REJECTED" else []}])
        if verdict == "ACCEPTED":
            self.rounds = 0

    def due(self, answered: bool) -> str:
        """The step the rule gives; the rounds and the request are then as after the call."""
        self.rounds = 0 if answered else self.rounds
        if self.verdict == "ACCEPTED":
            return "continue slice"
        if self.rounds == 8:
            return "paused"
        self.rounds += self.verdict == "REJECTED" or not self.answered_audit
        if self.rounds == 8:
            return "paused"
        if self.verdict == "REJECTED":
            return "correct plan"
        self.requested, self.answered_audit = self.repo.digest(), False
        return "audit plan"


@given(st.lists(st.tuples(st.sampled_from(["nothing", "change", "REJECTED", "ACCEPTED"]),
                          st.booleans()), min_size=1, max_size=12))
@example([("REJECTED", False), *[("nothing", False)] * 7, ("change", False), ("REJECTED", False),
          ("nothing", True), ("nothing", False)])
@example([*[("nothing", False)] * 9, ("change", False), ("ACCEPTED", False), ("change", False),
          ("nothing", False)])
def test_rounds_are_counted_over_any_sequence_of_calls(
        new_repo: Callable[[], Repo], calls: list[tuple[str, bool]]) -> None:
    repo = new_repo()
    planning = _Planning(repo)
    for event, answered in calls:
        if event == "change":
            planning.change()
        elif event != "nothing":
            planning.judge(event)
        expected = planning.due(answered)

        result = next_step(repo.root, "r1", answered)

        assert result["step"] == expected
        assert repo.rounds() == planning.rounds
        assert repo.load(RECORD)["audited_plan_digest"] == planning.requested
        assert result["defects"] == (DEFECTS if planning.verdict == "REJECTED" else [])
        assert repo.runs() == {"S1": ("started", "r1-S1-1")}
