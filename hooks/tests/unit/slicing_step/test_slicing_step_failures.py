"""Cut-off calls, failing git commands and files that cannot be read.

INTENT: Show ST-29, ST-31 and ST-32: nothing is lost, doubled or done on an unknown state, and the
    next call ends where an unhindered one ends.
EXCLUDES: Commit hooks at a slice's commit (test_slicing_step_finishing.py); failed map updates
    (test_slicing_step_map.py).
SOURCE_OF_TRUTH: cc-slicing/slicing_step.md §7, §8.
"""

from __future__ import annotations

import itertools
import json
import zlib
from collections.abc import Callable
from pathlib import Path

import pytest
import stand_in_graphify as graphify
from interruptions import CutOff, cut_off_after, failing_git
from slicing_repo import (
    BUILD,
    CLOSED,
    CONTRACT,
    CONTRACT_COMMIT,
    MAP,
    RECORD,
    REFUSAL,
    REFUSED,
    RUNS,
    S1_COMMIT,
    S1_STARTED,
    STOPPED,
    Repo,
    phase,
    step,
)

from tools.code_commander.slicing_step import main, next_step

LEDGER, RUN_FILE = f"{RUNS}/r1-S1-1/ledger.tsv", f"{RUNS}/r1-S1-1/run.json"
BOTH = ("all", "docs")
WHOLE = [("all", "ACCEPTED", "accepted"), ("docs", "ACCEPTED", "accepted")]
S2_NEXT = step("start slice", {"S1": "done", "S2": "started"}, "S2")
NONE_STARTED = {"S1": "not started", "S2": "not started"}
S2_RECORDED = {"S1": ("done", "r1-S1-1"), "S2": ("started", "r1-S2-1")}


def _head_message(repo: Repo) -> str:
    """HEAD's message, read without starting a process."""
    commit = (repo.content(".git/refs/heads/main") or b"").decode("ascii").strip()
    stored = zlib.decompress(repo.content(f".git/objects/{commit[:2]}/{commit[2:]}") or b"")
    return stored.decode("utf-8").split("\n\n", 1)[1].strip()


@pytest.mark.parametrize("effect", [
    "slice commit", "slice done", "contract commit", "map file", "build contract",
    "slice started"])
def test_a_call_cut_off_after_an_effect_and_repeated_ends_like_a_whole_one(
        repo: Repo, effect: str) -> None:
    accepted = repo.accept_s1()
    repo.append(CONTRACT, "Later note.\n")
    with_contract, before, map_file = repo.tree(), repo.head(), repo.content(MAP)
    shows = {
        "slice commit": lambda: _head_message(repo) == S1_COMMIT,
        "slice done": lambda: repo.runs()["S1"][0] == "done",
        "contract commit": lambda: _head_message(repo) == CONTRACT_COMMIT,
        "map file": lambda: repo.content(MAP) != map_file,
        "build contract": lambda: len(repo.phases()) == 2,
        "slice started": lambda: "S2" in repo.runs(),
    }

    with cut_off_after(shows[effect]), pytest.raises(CutOff):
        next_step(repo.root, "r1", False)
    result = next_step(repo.root, "r1", False)

    assert result["step"] in ("start slice", "continue slice")
    assert {**result, "step": "start slice"} == S2_NEXT
    assert repo.commits(before) == [(S1_COMMIT, accepted), (CONTRACT_COMMIT, with_contract)]
    assert repo.runs() == S2_RECORDED
    assert repo.phases() == [phase("S1"), phase("S2")]
    assert repo.load(MAP)["built_at_commit"] == repo.head()


def test_each_git_command_that_fails_pauses_and_the_next_call_goes_on(
        repo: Repo, new_repo: Callable[..., Repo]) -> None:
    accepted = repo.accept_s1()
    repo.append(CONTRACT, "Later note.\n")
    commits, before = [(S1_COMMIT, accepted), (CONTRACT_COMMIT, repo.tree())], repo.head()
    map_commit = repo.load(MAP)["built_at_commit"]
    for number in itertools.count(1):
        hindered = new_repo(repo)
        with failing_git(number) as failed:
            result = next_step(hindered.root, "r1", False)
        if not failed:
            break
        if result["step"] == "paused":
            assert "Í.md" in result["pause_reason"], failed
            made = hindered.commits(before)
            assert made == commits[:len(made)], failed
            assert made or hindered.runs()["S1"][0] == "started", failed
            assert "S2" not in hindered.runs(), failed
            result = next_step(hindered.root, "r1", False)
        else:  # only the question whether git knows the map's commit may be answered by a failure
            assert any(map_commit in argument for argument in failed), failed
        assert result == S2_NEXT, failed
        assert hindered.commits(before) == commits, failed
        assert hindered.runs() == S2_RECORDED, failed
    assert number > 1


def test_a_failure_of_any_other_kind_pauses_too(
        repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str]) -> None:
    refused = next_step(repo.root, "r 1", False)  # CS-2 raises SlicingRecordError for this name
    assert "r 1" in refused["pause_reason"]
    assert {**refused, "pause_reason": ""} == step("paused", {})

    repo.hook("pre-commit", REFUSED)
    repo.append(CONTRACT, "Later note.\n")
    before = repo.head(), repo.files()
    uncommitted = next_step(repo.root, "r1", False)
    assert REFUSAL in uncommitted["pause_reason"]
    assert {**uncommitted, "pause_reason": ""} == step("paused", NONE_STARTED)
    assert (repo.head(), repo.files(), repo.runs()) == (*before, {})
    repo.remove(".git/hooks/pre-commit")

    repo.remove(MAP)
    (repo.root / MAP).mkdir()  # so no map file can be put here
    unwritable = next_step(repo.root, "r1", False)
    assert unwritable["pause_reason"] != ""
    assert {**unwritable, "pause_reason": ""} == step("paused", NONE_STARTED)
    assert repo.runs() == {}

    monkeypatch.chdir(tmp_path)  # no checkout around it
    capfd.readouterr()
    assert main(["r1"]) == 0
    outside = json.loads(capfd.readouterr().out)
    assert outside["pause_reason"] != ""
    assert {**outside, "pause_reason": ""} == step("paused", {})


@pytest.mark.parametrize("answered", [False, True])
@pytest.mark.parametrize(("damaged", "content", "partitions", "verdicts", "ends"), [
    (RECORD, b'{"slices": [', BOTH, WHOLE, [CLOSED]),
    (BUILD, b"{", BOTH, WHOLE, [CLOSED]),
    (LEDGER, b"\xff", BOTH, WHOLE, [CLOSED]),
    (RUN_FILE, b"{", BOTH, WHOLE, [CLOSED]),
    (RUN_FILE, b"\xff", BOTH, WHOLE, []),
    (RUN_FILE, b"{", BOTH, WHOLE, [STOPPED]),
    (None, b"", BOTH, [("all", "ACCEPTED", "accepted"), ("docs", "ACCEPTED", "earlier")], [CLOSED]),
    (None, b"", BOTH, [("all", "ACCEPTED", "earlier"), ("docs", "ACCEPTED", "accepted")], [CLOSED]),
    (None, b"", BOTH, [("all", "ACCEPTED", "accepted"), ("docs", "REJECTED", "accepted")],
     [CLOSED]),
    (None, b"", BOTH, [("all", "ACCEPTED", "accepted")], [CLOSED]),
    (None, b"", BOTH, [*WHOLE, ("docs", "REJECTED", "accepted")], [CLOSED]),
    (None, b"", (), WHOLE, [CLOSED]),
])
def test_nothing_is_done_when_what_it_rests_on_is_unknown(
        repo: Repo, damaged: str | None, content: bytes, partitions: tuple[str, ...],
        verdicts: list[tuple[str, str, str]], ends: list[tuple[str, ...]], answered: bool) -> None:
    trees = {"earlier": repo.tree("HEAD"), "accepted": repo.accept_s1()}
    rows = [("verdict", partition, verdict, trees[tree]) for partition, verdict, tree in verdicts]
    repo.cc_run("r1-S1-1", *rows, *ends, partitions=partitions, phase="COMPLETE")
    # With this plan a call that overlooks the unknown state adds a round, so the record shows it.
    repo.record(S1_STARTED, standing="rejected", rounds=3)
    record = repo.load(RECORD)
    if damaged is not None:
        (repo.root / damaged).write_bytes(content)
    recorded = repo.content(RECORD)
    before = repo.head(), repo.files(), repo.content(BUILD)

    result = next_step(repo.root, "r1", answered)

    known = damaged not in (RECORD, BUILD)
    assert result["pause_reason"] != ""
    assert {**result, "pause_reason": ""} == step(
        "paused", {"S1": "started", "S2": "not started"} if known else {})
    assert (repo.head(), repo.files(), repo.content(BUILD)) == before
    assert graphify.runs(repo) == []
    if known and answered:
        assert repo.load(RECORD) == {**record, "planning_rounds": 0}
    else:
        assert repo.content(RECORD) == recorded
