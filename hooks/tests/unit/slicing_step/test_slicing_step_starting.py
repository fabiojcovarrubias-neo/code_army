"""Which slice an accepted plan starts or continues, and the checkout it needs for that.

INTENT: Show ST-13 to ST-21: a running slice is left alone, a stopped one starts again under a new
    run name, and nothing starts or finishes over uncommitted work.
EXCLUDES: Finishing a slice (test_slicing_step_finishing.py); the code map
    (test_slicing_step_map.py).
SOURCE_OF_TRUTH: cc-slicing/slicing_step.md §5 parts 5 and 6, AC-3.
"""

from __future__ import annotations

import pytest
import stand_in_graphify as graphify
from slicing_repo import (
    BUILD,
    CONTRACT,
    CONTRACT_COMMIT,
    DEFECTS,
    MAP,
    RECORD,
    RELEASED,
    RULES,
    S1_DONE,
    S2_STARTED,
    SLICING,
    STOPPED,
    Repo,
    accepted_at,
    as_json,
    phase,
    step,
)

from tools.code_commander.slicing_step import next_step

S2_DONE, S3_DONE = ("S2", "done", "r1-S2-1"), ("S3", "done", "r1-S3-1")
BOTH_DONE = {"S1": "done", "S2": "done"}


@pytest.mark.parametrize(("has_files", "later"), [
    (True, ""), (False, ""), (True, "Later note.\n")])
def test_a_started_slice_the_plan_lost_must_be_stopped_first(
        repo: Repo, has_files: bool, later: str) -> None:
    repo.plan("S1", "S3")
    repo.record(S1_DONE, S2_STARTED)
    if has_files:
        repo.cc_run("r1-S2-1")
    repo.append(CONTRACT, later)
    slicing_files = repo.content(RECORD), repo.content(BUILD)
    checkout = repo.head(), repo.files()

    result = next_step(repo.root, "r1", False)

    assert "r1-S2-1" in result["pause_reason"]
    assert "S2" in result["pause_reason"].replace("r1-S2-1", "")
    assert {**result, "pause_reason": ""} == step("paused", {"S1": "done", "S3": "not started"})
    assert (repo.content(RECORD), repo.content(BUILD)) == slicing_files
    assert (repo.head(), repo.files()) == checkout
    assert graphify.runs(repo) == []


@pytest.mark.parametrize(("recorded", "other", "then", "runs"), [
    (S2_STARTED, "", step("start slice", {"S1": "done", "S3": "started"}, "S3"),
     {"S1": ("done", "r1-S1-1"), "S3": ("started", "r1-S3-1")}),
    (S2_STARTED, "src/b.py", step("paused", {"S1": "done", "S3": "not started"}),
     {"S1": ("done", "r1-S1-1")}),
    (S2_STARTED, "src/b.py", step("paused", {"S1": "done", "S2": "started"}),
     {"S1": ("done", "r1-S1-1"), "S2": ("started", "r1-S2-1")}),
    (S3_DONE, "", step("finished", {"S1": "done", "S3": "done"}),
     {"S1": ("done", "r1-S1-1"), "S3": ("done", "r1-S3-1")}),
    (S3_DONE, "src/b.py", step("paused", {"S1": "done", "S3": "done", "S2": "not started"}),
     {"S1": ("done", "r1-S1-1"), "S3": ("done", "r1-S3-1")}),
])
def test_what_the_plan_lost_leaves_both_files(
        repo: Repo, recorded: tuple[str, str, str], other: str, then: dict,
        runs: dict[str, tuple[str, str]]) -> None:
    """The plan lost the stopped slice S2, or a requirement that S2 or the done slice S3 had."""
    texts = {"S2": "build S2 better"}
    repo.plan(*then["slice_states"], texts=texts)
    repo.record(S1_DONE, recorded)
    first, last = repo.phases()
    lost = {"requirement_id": "FR-9", "text": "Rule 9."}
    repo.put(BUILD, as_json({"phases": [
        first, {**last, "requirements": [*last["requirements"], lost]}]}))
    repo.cc_run("r1-S2-1", STOPPED)
    if other:
        repo.append(other, "\n")

    result = next_step(repo.root, "r1", False)

    assert other in result["pause_reason"] and bool(other) == bool(result["pause_reason"])
    assert {**result, "pause_reason": ""} == then
    assert repo.runs() == runs
    assert repo.phases() == [phase(slice_id, texts.get(slice_id)) for slice_id in runs]

    # S2 is planned again once S3 is done: the stopped run's name is not taken over.
    repo.git("checkout", "-q", ".")
    repo.plan("S1", "S3", "S2")
    repo.record(S1_DONE, S3_DONE)
    assert next_step(repo.root, "r1", False)["slice"] == "S2"
    assert repo.runs()["S2"] == ("started", "r1-S2-2")


@pytest.mark.parametrize(("run", "planned", "standing", "expected"), [
    ("no files", ["S1", "S2"], "accepted", "continue slice"),
    ("open", ["S1", "S2"], "accepted", "continue slice"),
    ("open", ["S1", "S4", "S2"], "accepted", "continue slice"),
    ("verdict without a closed row", ["S1", "S2"], "accepted", "continue slice"),
    ("open", ["S1", "S2"], "new", "audit plan"),
    ("open", ["S1", "S2"], "rejected", "correct plan")])
def test_a_slice_whose_run_goes_on_is_left_alone_and_takes_only_an_accepted_text(
        repo: Repo, run: str, planned: list[str], standing: str, expected: str) -> None:
    repo.finish_s1()
    repo.plan(*planned, texts={"S2": "build S2 better"})
    repo.record(S1_DONE, S2_STARTED, standing=standing)
    repo.append(CONTRACT, "Later note.\n")
    repo.put("src/new.py", "NEW = 1\n")
    if run == "open":
        repo.cc_run("r1-S2-1")
    if run == "verdict without a closed row":
        repo.cc_run("r1-S2-1", accepted_at(repo.tree()), phase="COMPLETE")
    before = repo.head(), repo.files()

    result = next_step(repo.root, "r1", False)

    states = {**dict.fromkeys(planned, "not started"), "S1": "done", "S2": "started"}
    accepted = standing == "accepted"
    assert result == step(expected, states, "S2" if accepted else "",
                          DEFECTS if standing == "rejected" else [])
    assert repo.runs() == {"S1": ("done", "r1-S1-1"), "S2": ("started", "r1-S2-1")}
    assert repo.phases() == [phase("S1"), phase("S2", "build S2 better" if accepted else None)]
    assert (repo.head(), repo.files()) == before
    assert graphify.runs(repo) == []


@pytest.mark.parametrize((
    "slicing_run", "planned", "recorded", "end", "standing", "later", "then"), [
    ("r1", ["S1", "S2"], "r1-S2-1", STOPPED, [], "", "r1-S2-2"),
    ("r1", ["S1", "S4", "S2"], "r1-S2-1", STOPPED, ["r1-S2-2", "r1-S2-3"], "", "r1-S2-4"),
    ("r1", ["S1", "S2"], "r1-S2-2", RELEASED, [], "", "r1-S2-3"),
    ("r1", ["S1", "S2"], "r1-S2-1", STOPPED, ["r1-S2-2", "r1-S2-4"], "", "r1-S2-3"),
    ("r1", ["S1", "S2"], "r1-S2-1", STOPPED, [], "Later note.\n", "r1-S2-2"),
    ("r1", ["S1", "S2"], "r1-S2-10000", STOPPED, [], "", "r1-S2-10001"),
    ("my-r1", ["S1", "S2"], "my-r1-S2-1", STOPPED, [], "Later note.\n", "my-r1-S2-2"),
])
def test_a_stopped_slice_starts_again_under_the_next_free_name(
        repo: Repo, slicing_run: str, planned: list[str], recorded: str, end: tuple[str, ...],
        standing: list[str], later: str, then: str) -> None:
    repo.plan(*planned)
    repo.record(S1_DONE, ("S2", "started", recorded))
    repo.cc_run(recorded, end)
    for name in standing:
        repo.cc_run(name)
    repo.append(CONTRACT, later)
    before, files = repo.head(), repo.files()
    r1, slicing_folder = repo.root / SLICING, (repo.root / SLICING).with_name(slicing_run)
    r1.rename(slicing_folder)

    result = next_step(repo.root, slicing_run, False)

    slicing_folder.rename(r1)  # where `repo` reads the record and the build contract
    states = {**dict.fromkeys(planned, "not started"), "S1": "done", "S2": "started"}
    assert result == step("start slice", states, "S2")
    assert repo.runs() == {"S1": ("done", "r1-S1-1"), "S2": ("started", then)}
    assert repo.phases() == [phase("S1"), phase("S2")]
    assert (repo.head() == before) == (later == "")
    assert [message for message, _ in repo.commits(before)] == [
        f"{slicing_run}: contract changed"] * bool(later)
    assert len(graphify.runs(repo)) == bool(later)
    assert not later or repo.load(MAP)["built_at_commit"] == repo.head()
    assert repo.files() == ({**files, MAP: repo.content(MAP)} if later else files)


@pytest.mark.parametrize(("planned", "done", "standing", "slice_id", "run_name"), [
    (["S1", "S4", "S2"], ["S1"], [], "S4", "r1-S4-1"),
    (["S1", "S4", "S2"], ["S1", "S2"], [], "S4", "r1-S4-1"),
    (["S1", "S2"], ["S1"], ["r1-S2-1"], "S2", "r1-S2-2"),
    (["S1", "S2"], ["S1"], ["r1-S2-1", "r1-S2-2"], "S2", "r1-S2-3"),
    (["S1", "S2"], ["S1"], ["r1-S2-2"], "S2", "r1-S2-1"),
])
def test_the_first_slice_not_done_in_the_plans_order_is_started(
        repo: Repo, planned: list[str], done: list[str], standing: list[str], slice_id: str,
        run_name: str) -> None:
    repo.plan(*planned)
    repo.record(*[(finished, "done", f"r1-{finished}-1") for finished in done])
    for name in standing:
        repo.cc_run(name)

    result = next_step(repo.root, "r1", False)

    states = {**dict.fromkeys(planned, "not started"), **dict.fromkeys(done, "done"),
              slice_id: "started"}
    assert result == step("start slice", states, slice_id)
    assert repo.runs() == {**{finished: ("done", f"r1-{finished}-1") for finished in done},
                           slice_id: ("started", run_name)}
    assert repo.phases() == [phase(recorded) for recorded in [*done, slice_id]]


def test_finished_is_named_again_without_doing_anything(repo: Repo) -> None:
    repo.finish_s1()
    repo.record(S1_DONE, S2_DONE)
    repo.append(CONTRACT, "Later note.\n")
    before = repo.head()

    assert next_step(repo.root, "r1", False) == step("finished", BOTH_DONE)

    assert [message for message, _ in repo.commits(before)] == [CONTRACT_COMMIT]
    assert repo.load(MAP)["built_at_commit"] == repo.head()
    after = repo.head(), repo.files(), repo.content(RECORD), repo.content(BUILD)

    assert next_step(repo.root, "r1", False) == step("finished", BOTH_DONE)

    assert (repo.head(), repo.files(), repo.content(RECORD), repo.content(BUILD)) == after
    assert len(graphify.runs(repo)) == 1


@pytest.mark.parametrize(("slices", "ends", "later", "states"), [
    ([], [], "Later note.\n", {"S1": "not started", "S2": "not started"}),
    ([S1_DONE, S2_STARTED], [STOPPED], "", {"S1": "done", "S2": "started"}),
    ([S1_DONE, S2_DONE], [], "", BOTH_DONE),
])
@pytest.mark.parametrize(("kind", "path"), [
    ("untracked", "new dir/Í ü.md"), ("changed", "src/a.py"), ("staged", "docs/c.md.bak"),
    ("deleted", "src/old.py"), ("renamed", "x/docs/c.md"),
    ("untracked", ".planning/graphs/notes.md")])
def test_nothing_starts_or_finishes_over_uncommitted_work(
        repo: Repo, kind: str, path: str, slices: list[tuple[str, str, str]],
        ends: list[tuple[str, ...]], later: str, states: dict[str, str]) -> None:
    repo.record(*slices)
    repo.append(CONTRACT, later)
    for end in ends:
        repo.cc_run("r1-S2-1", end)
    paths = repo.disturb(kind, path)
    runs, before, files = repo.runs(), repo.head(), repo.files()

    result = next_step(repo.root, "r1", False)

    assert result["step"] == "paused"
    assert [named for named in paths if named not in result["pause_reason"]] == []
    assert {**result, "pause_reason": ""} == step("paused", states)
    assert repo.runs() == runs
    assert [message for message, _ in repo.commits(before)] == [CONTRACT_COMMIT] * bool(later)
    assert repo.files() == files


@pytest.mark.parametrize(("contract", "staged", "beside", "expected", "left"), [
    (CONTRACT, [], None, "start slice", MAP),
    (CONTRACT, [CONTRACT, MAP], None, "start slice", MAP),
    ("docs/new.md", [MAP], None, "start slice", MAP),
    ("docs/é c.md", [], None, "start slice", MAP),
    ("untracked/c.md", [], None, "start slice", MAP),
    ("untracked/c.md", [], "untracked/x.md", "paused", "untracked/x.md"),
    (CONTRACT, ["src/a.py"], None, "paused", "src/a.py"),
])
def test_a_changed_contract_is_committed_alone_whatever_is_staged(
        repo: Repo, contract: str, staged: list[str], beside: str | None, expected: str, left: str
        ) -> None:
    repo.plan("S1", "S2", contract=contract)
    repo.record()
    repo.put(contract, RULES + "First note.\n")
    for path in staged:
        repo.append(path, "\n")
        repo.git("add", path)
    repo.append(contract, "Later note.\n")
    if beside is not None:
        repo.put(beside, "Beside.\n")
    before, bytes_now = repo.head(), repo.content(contract)

    result = next_step(repo.root, "r1", False)

    assert (result["step"], left in result["pause_reason"]) == (expected, expected == "paused")
    assert [message for message, _ in repo.commits(before)] == [CONTRACT_COMMIT]
    assert repo.committed_paths() == [contract]
    assert repo.git("rev-parse", f"HEAD:{contract}") == repo.git("hash-object", contract)
    assert repo.content(contract) == bytes_now
    assert list(repo.runs()) == ["S1"] * (expected == "start slice")
    assert repo.changed() == {left}
