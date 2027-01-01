"""What the command prints and returns.

INTENT: Show ST-28, ST-34 and the fields of §6: one JSON object in UTF-8 for every step, each field
    filled only where it applies, and exit code 2 or 1 with nothing on standard output.
EXCLUDES: How a step is chosen (the other files).
SOURCE_OF_TRUTH: cc-slicing/slicing_step.md §6, ST-28, ST-34.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from slicing_repo import (
    BUILD,
    CONTRACT,
    DEFECTS,
    PLAN,
    RECORD,
    REFUSAL,
    REFUSED,
    S1_DONE,
    S1_STARTED,
    S2_STARTED,
    Repo,
)

from tools.code_commander import slicing_step
from tools.code_commander.slicing_step import main, next_step

REPO_ROOT = Path(__file__).resolve().parents[3]
UNREADABLE = [{"kind": "plan-unreadable", "slice": "", "item": "slice_plan.json"}]
NONE_STARTED = {"S1": "not started", "S2": "not started"}


@contextmanager
def _windows_console(capfdbinary: pytest.CaptureFixture[bytes]) -> Iterator[Callable[[], bytes]]:
    """Standard output in a Windows code page; yield a reader of the bytes that reached it, also
    those of the processes that inherit it. The test's body opens it: pytest sets `sys.stdout`
    anew after the fixtures."""
    stream = io.TextIOWrapper(os.fdopen(os.dup(1), "wb"), encoding="cp1252")

    def written() -> bytes:
        stream.flush()
        return capfdbinary.readouterr().out

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "stdout", stream)
        yield written
    stream.close()


def _plan_rejected_over_a_changed_contract(repo: Repo) -> None:
    """The call commits the contract, updates the map and lets git and graphify print."""
    repo.finish_s1()
    repo.record(S1_DONE, standing="rejected")
    repo.append(CONTRACT, "Later note.\n")
    repo.hook("pre-commit", "echo the hook writes to standard output")


def _plan_not_audited(repo: Repo) -> None:
    repo.record(standing="new")


def _first_call(repo: Repo) -> None:
    repo.remove(RECORD)
    repo.remove(BUILD)


def _slice_accepted(repo: Repo) -> None:
    repo.accept_s1()


def _slice_running(repo: Repo) -> None:
    repo.record(S1_STARTED)


def _other_file_changed(repo: Repo) -> None:
    repo.record(S1_DONE)
    repo.append("src/b.py", "\n")


def _all_done(repo: Repo) -> None:
    repo.finish_s1()
    repo.record(S1_DONE, ("S2", "done", "r1-S2-1"))


def _commit_refused_after_seven_rounds(repo: Repo) -> None:
    """The call pauses long before the plan is judged."""
    repo.accept_s1()
    repo.update_record(planning_rounds=7)
    repo.hook("pre-commit", REFUSED)


def _eight_rounds(repo: Repo) -> None:
    repo.record(standing="rejected", rounds=8)


def _seven_rounds(repo: Repo) -> None:
    repo.record(standing="rejected", rounds=7)


def _started_slice_left_the_plan(repo: Repo) -> None:
    repo.plan("S1", "S3")
    repo.record(S1_DONE, S2_STARTED)


def _plan_unreadable(repo: Repo) -> None:
    repo.put(PLAN, "{")


@pytest.mark.parametrize((
    "arrange", "arguments", "answered", "step", "slice_id", "defects", "reason", "states"), [
    (_plan_rejected_over_a_changed_contract, ["r1"], False, "correct plan", "", DEFECTS, "",
     {"S1": "done", "S2": "not started"}),
    (_plan_not_audited, ["r1"], False, "audit plan", "", [], "", NONE_STARTED),
    (_first_call, ["r1"], False, "audit plan", "", [], "", NONE_STARTED),
    (_slice_accepted, ["r1"], False, "start slice", "S2", [], "", {"S1": "done", "S2": "started"}),
    (_slice_running, ["r1"], False, "continue slice", "S1", [], "",
     {"S1": "started", "S2": "not started"}),
    (_commit_refused_after_seven_rounds, ["r1", "--architect-answered"], True, "paused", "", [],
     REFUSAL, {"S1": "started", "S2": "not started"}),
    (_other_file_changed, ["r1"], False, "paused", "", [], "src/b.py",
     {"S1": "done", "S2": "not started"}),
    (_all_done, ["r1"], False, "finished", "", [], "", {"S1": "done", "S2": "done"}),
    (_eight_rounds, ["r1"], False, "paused", "", DEFECTS, "8", NONE_STARTED),
    (_seven_rounds, ["r1", "--architect-answered"], True, "correct plan", "", DEFECTS, "",
     NONE_STARTED),
    (_started_slice_left_the_plan, ["r1"], False, "paused", "", [], "r1-S2-1",
     {"S1": "done", "S3": "not started"}),
    (_plan_unreadable, ["r1"], False, "correct plan", "", UNREADABLE, "", {}),
])
def test_each_step_is_one_json_object_with_only_its_own_fields_filled(
        new_repo: Callable[[], Repo], arrange: Callable[[Repo], None], arguments: list[str],
        answered: bool, step: str, slice_id: str, defects: list[dict[str, str]], reason: str,
        states: dict[str, str], capfdbinary: pytest.CaptureFixture[bytes],
        monkeypatch: pytest.MonkeyPatch) -> None:
    commanded, called = new_repo(), new_repo()
    arrange(commanded)
    arrange(called)
    monkeypatch.chdir(commanded.root)

    with _windows_console(capfdbinary) as written:
        exit_code = main(arguments)
        printed = json.loads(written().decode("utf-8"))

    assert type(exit_code) is int and exit_code == 0
    for answer in (printed, next_step(called.root, "r1", answered)):
        assert set(answer) == {"step", "slice", "defects", "pause_reason", "slice_states"}
        assert (answer["step"], answer["slice"]) == (step, slice_id)
        assert type(answer["defects"]) is list
        assert [{key: found[key] for key in expected} for found, expected in zip(
            answer["defects"], defects, strict=True)] == defects
        assert type(answer["pause_reason"]) is str and reason in answer["pause_reason"]
        assert bool(answer["pause_reason"]) == (step == "paused")
        assert answer["slice_states"] == states
    assert commanded.load(RECORD) == called.load(RECORD)
    assert not answered or commanded.rounds() == (1 if step == "correct plan" else 0)


@pytest.mark.parametrize("arguments", [[], ["r1", "--unknown"], ["--help"], ["r1", "--help"]])
def test_wrong_arguments_and_faults_print_nothing_on_standard_output(
        repo: Repo, arguments: list[str], monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str]) -> None:
    monkeypatch.chdir(repo.root)

    assert main(arguments) == 2

    output = capfd.readouterr()
    assert output.out == "" and output.err.strip() != ""

    command = [sys.executable, "-m", "tools.code_commander.slicing_step", *arguments]
    ended = subprocess.run(command, cwd=repo.root, capture_output=True, check=False,
                           env={**os.environ, "PYTHONPATH": str(REPO_ROOT)})
    assert (ended.returncode, ended.stdout) == (2, b"") and ended.stderr.strip() != b""

    def fault(*_: object) -> None:
        raise RuntimeError("not foreseen")  # the base of SlicingRecordError, which is foreseen

    monkeypatch.setattr(slicing_step, "next_step", fault)
    assert main(["r1"]) == 1
    output = capfd.readouterr()
    assert output.out == "" and output.err.strip() != ""
