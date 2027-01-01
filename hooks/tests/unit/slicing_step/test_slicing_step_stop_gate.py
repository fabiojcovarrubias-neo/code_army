"""The stop gate sends the session of an accepted slice's run back to the slicing loop.

INTENT: Show ST-25 to ST-27 through the hook's own Stop event, and which runs count as a slice's.
EXCLUDES: The rest of the gate, which its existing tests show (slicing_step.md §10).
SOURCE_OF_TRUTH: cc-slicing/slicing_step.md ST-25 to ST-27, §6, AC-5.
"""

from __future__ import annotations

import json
import shutil

import pytest
from code_commander_hook_harness import stop_event
from slicing_repo import BUILD, RECORD, RUNS, S1_DONE, S1_STARTED, SLICING, Repo, accepted_at

from tools.code_commander.claude_hook import respond, slicing_instruction
from tools.code_commander.host_events import read_event
from tools.code_commander.run_state import ActiveRun, module_command, rows_of_kind

OTHER_SLICING = ".code_commander/slicing/r2"
OTHER_RECORD = f"{OTHER_SLICING}/slicing_record.json"
FALLBACK = ("fallback-approval",)  # the state key alone binds the audit of such a run
OTHER_TREE = "0" * 40
DAMAGED = "{"


@pytest.fixture(autouse=True)
def _session(repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:
    """A session in the project, where r1 has started S1 and a second slicing run r2 stands."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo.root))
    monkeypatch.delenv("CODE_COMMANDER_RUN_MINUTES", raising=False)
    repo.record(S1_STARTED)
    shutil.copytree(repo.root / SLICING, repo.root / OTHER_SLICING)
    repo.put(OTHER_RECORD, (repo.content(RECORD) or b"").decode("utf-8").replace("r1-", "r2-"))


def _complete(repo: Repo, name: str, tree: str) -> ActiveRun:
    """The active run says COMPLETE, its audit accepted at `tree`."""
    repo.put(".code_commander/current", name)
    return repo.cc_run(name, FALLBACK, accepted_at(tree), phase="COMPLETE")


def _stop(repo: Repo) -> dict | None:
    """The hook's answer to a Stop event of the session."""
    return respond(read_event(json.dumps(stop_event(repo.root)).encode("utf-8")))


def _instruction(repo: Repo, run_name: str, slicing_run: str = "r1") -> str:
    return (f"slice run {run_name} is accepted. Go on with the slicing loop of the code-commander "
            f"skill; its command, run in {repo.root.as_posix()}, is: "
            f"{module_command('tools.code_commander.slicing_step')} {slicing_run}")


@pytest.mark.parametrize("damaged", [False, True])
def test_an_accepted_slices_run_sends_the_session_on_once(repo: Repo, damaged: bool) -> None:
    if damaged:
        repo.put(RECORD, DAMAGED)
    unknown = _complete(repo, "other-run", OTHER_TREE)
    as_today = _stop(repo)
    run = _complete(repo, "r1-S1-1", OTHER_TREE)
    # COMPLETE without an audit at the current tree: the answer any other run gets.
    assert _stop(repo) == as_today
    assert as_today is not None and as_today["decision"] == "block"
    assert "slicing" not in as_today["reason"]
    assert rows_of_kind(run, "closed") + rows_of_kind(unknown, "closed") == []

    _complete(repo, "r1-S1-1", repo.tree())
    assert _stop(repo) == {"decision": "block",
                           "reason": f"Code Commander: {_instruction(repo, 'r1-S1-1')}"}
    assert len(rows_of_kind(run, "closed")) == 1
    assert slicing_instruction(run) == _instruction(repo, "r1-S1-1")

    assert _stop(repo) is None
    assert len(rows_of_kind(run, "closed")) == 1


@pytest.mark.parametrize(("name", "recorded", "damaged"), [
    ("r1-S1-1", None, None),
    ("r1-S1-10", "r1-S1-1", None),
    ("r1-S1-1", "r1-S1-10", None),
    ("r1-S1", "r1-S1-1", RECORD),
    ("r1-S1-10", "r1-S1-1", OTHER_RECORD),
])
def test_an_accepted_run_no_slicing_record_names_stops_as_today(
        repo: Repo, name: str, recorded: str | None, damaged: str | None) -> None:
    if recorded is None:
        shutil.rmtree(repo.root / ".code_commander" / "slicing")
    else:
        repo.record(("S1", "started", recorded))
    if damaged is not None:
        repo.put(damaged, DAMAGED)
    run = _complete(repo, name, repo.tree())

    assert _stop(repo) is None
    assert len(rows_of_kind(run, "closed")) == 1
    assert slicing_instruction(run) is None


@pytest.fixture
def run(request: pytest.FixtureRequest, repo: Repo) -> ActiveRun:
    """The run whose name a row gives."""
    return ActiveRun(repo.root, repo.root / RUNS / request.param)


@pytest.mark.parametrize(("run", "recorded", "damaged", "slicing_run"), [
    ("r1-S1-10", [S1_STARTED], RECORD, "r1"),
    ("r1-S1-10", [S1_STARTED], BUILD, "r1"),
    ("my_run-S1-1", [S1_STARTED], None, None),
    ("my-r1-S1-1", [("S1", "started", "my-r1-S1-1")], None, "my-r1"),
    ("r1-S10-1", [S1_DONE, ("S10", "started", "r1-S10-1")], None, "r1"),
], indirect=["run"])
def test_only_its_own_slicing_run_makes_a_run_a_slices(
        repo: Repo, run: ActiveRun, recorded: list[tuple[str, str, str]], damaged: str | None,
        slicing_run: str | None) -> None:
    repo.record(*recorded)
    if slicing_run == "my-r1":
        (repo.root / SLICING).rename((repo.root / SLICING).with_name(slicing_run))
    if damaged is not None:
        repo.put(damaged, DAMAGED)

    instruction = slicing_instruction(run)

    assert instruction == (
        None if slicing_run is None else _instruction(repo, run.directory.name, slicing_run))
