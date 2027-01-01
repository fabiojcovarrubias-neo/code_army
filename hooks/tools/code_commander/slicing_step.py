"""The one command that says which step of a slicing run comes next, after doing the work due.

INTENT: Put the slices of an accepted plan through cc-testing one after another: at every call
    read what is true now, do only the work between two slices that is missing, and name one step.
OWNS: The commits of a slice's accepted tree and of a changed contract; the update of the code map
    file; the count of planning rounds and the pause at 8; the run names of the slices.
INPUTS: The slicing run's name and whether the Architect has answered; CS-2's record, CS-4's plan
    standing, the slice's run files, git, the map file.
OUTPUTS: One `NextStep`; the command prints it as one JSON object.
INVARIANTS: A call cut off and repeated leaves what an uninterrupted one leaves (ST-29). No commit
    hook is skipped; no working file changes but the map file and what graphify and the commit
    hooks write (ST-30). It never pushes.
ASSUMES: The calls for one run come one after another; git ignores `.code_commander/` and
    `graphify-out/`; amendment A3 of the Code Commander contract allows the commits.
EXCLUDES: The map file's layout and size limit (`tracked_map`); judging a plan (`plan_gate`);
    writing a slicing file itself (`slicing_record`); starting an agent or a run; the stop gate's
    instruction (`claude_hook`).
DEPENDS_ON: `slicing_record`, `plan_gate`, `run_state`, `run_binding`, `tracked_map`; git and
    graphify.
SOURCE_OF_TRUTH: cc-slicing/slicing_step.md §5 to §8.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import traceback
from itertools import count
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict

from tools.code_commander.plan_gate import plan_standing
from tools.code_commander.run_binding import CLOSED_KIND, stopped
from tools.code_commander.run_state import (
    ACCEPTED,
    RUNS_DIR,
    ActiveRun,
    RunStateError,
    _git,
    latest_verdicts,
    load_run_file,
    rows_of_kind,
    state_key,
)
from tools.code_commander.slicing_record import (
    SlicingRecordError,
    record_audit_request,
    record_finished_slice,
    record_planning_rounds,
    record_started_slices,
    slice_progress,
)
from tools.graph_map.tracked_map import TrackedMapError, write_tracked_map

if TYPE_CHECKING:
    from tools.code_commander.plan_gate import PlanStanding
    from tools.code_commander.slicing_record import Defect, GivenSlice, SliceRun

_MAP = ".planning/graphs/graph.json"
_GRAPHIFY_RESULT = "graphify-out/graph.json"
_MOST_ROUNDS = 8
_COMMIT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_ANSWERED = "--architect-answered"
_USAGE = f"usage: python -I global_hooks.py tools.code_commander.slicing_step <slicing run> [{_ANSWERED}]"


class NextStep(TypedDict):
    """The step that is due and the state of each slice of the plan (§6)."""

    step: str
    slice: str
    defects: list[Defect]
    pause_reason: str
    slice_states: dict[str, str]


class _Pause(Exception):
    """The work due cannot be done; the text is the reason (§6)."""


def next_step(root: Path, run_name: str, architect_answered: bool) -> NextStep:
    """Do the work that is due in the checkout `root` and return the step that comes next."""
    try:
        due = _due_step(root, run_name, architect_answered)
    # ST-31. The last two: a run file that is not UTF-8, and one nested too deep to parse.
    except (_Pause, SlicingRecordError, RunStateError, OSError, UnicodeDecodeError,
            RecursionError) as error:
        due = _step("paused", reason=str(error))
    return {**due, "slice_states": _slice_states(root, run_name)}


def main(arguments: list[str]) -> int:
    """Answer one command line on standard output and return its exit code (ST-1, 28, 34)."""
    names = [argument for argument in arguments if argument != _ANSWERED]
    if len(names) != 1 or names[0].startswith("-"):
        print(_USAGE, file=sys.stderr)
        return 2
    try:
        here = Path.cwd()
        root = next((one for one in (here, *here.parents) if (one / ".git").exists()), None)
        if root is None:
            answer = _step("paused", reason=f"no git checkout around {here}")
        else:
            answer = next_step(root, names[0], _ANSWERED in arguments)
    except Exception:  # a fault not foreseen (ST-34)
        traceback.print_exc()
        return 1
    print(json.dumps(answer))  # ASCII only, so it is UTF-8 whatever the system's encoding
    return 0


def _step(name: str, slice_id: str = "", defects: list[Defect] | None = None, reason: str = ""
          ) -> NextStep:
    """Return the answer without the slices' states."""
    return {"step": name, "slice": slice_id, "defects": defects or [], "pause_reason": reason,
            "slice_states": {}}


def _slice_states(root: Path, run_name: str) -> dict[str, str]:
    """Return the state of each slice of the plan, none when a file cannot be read (§6)."""
    try:
        planned = plan_standing(root, run_name)["slices"]
        slices = slice_progress(root, run_name)["slices"]
    except SlicingRecordError:
        return {}
    states = {one["slice_id"]: one["state"] for one in slices}
    return {one["slice_id"]: states.get(one["slice_id"], "not started") for one in planned}


def _due_step(root: Path, run_name: str, architect_answered: bool) -> NextStep:
    """Do the parts of a call in their order (ST-35) and return the step."""
    if architect_answered:
        record_planning_rounds(root, run_name, 0)
    contract = _contract_path(plan_standing(root, run_name))
    started = _started_slice(slice_progress(root, run_name)["slices"])
    if started is not None:
        _finish_if_accepted(root, run_name, started, contract)
    slices = slice_progress(root, run_name)["slices"]
    map_updated = False
    if slices and _started_slice(slices) is None:  # between two slices (ST-8)
        _commit_contract(root, run_name, contract)
        map_updated = _bring_map_up_to_date(root)
    standing = plan_standing(root, run_name)
    if standing["standing"] != "accepted":
        return _planning_step(root, run_name, standing)
    return _building_step(root, run_name, standing, map_updated)


def _contract_path(standing: PlanStanding) -> str:
    """Return the contract as git writes paths; `.` for none, which no changed path is (ST-3)."""
    return Path(standing["contract"]).as_posix()


def _started_slice(slices: list[SliceRun]) -> SliceRun | None:
    return next((one for one in slices if one["state"] == "started"), None)


def _run_of(root: Path, one: SliceRun) -> ActiveRun:
    return ActiveRun(root=root, directory=root / RUNS_DIR / one["run_name"])


def _finish_if_accepted(root: Path, run_name: str, started: SliceRun, contract: str) -> None:
    """Commit the accepted tree of the started slice's run and record the slice as finished
    (ST-4 to 7); raise when a file of the run cannot be read, accepted or not (ST-32)."""
    run = _run_of(root, started)
    if run.run_file.exists():
        load_run_file(run)
    if not rows_of_kind(run, CLOSED_KIND):
        return
    accepted = _accepted_tree(run)
    differing = _differing(root, accepted, state_key(root)) - {contract}
    if differing:
        raise _Pause(f"the working tree differs from the tree accepted in {started['run_name']}: "
                     f"{_listed(differing)}")
    _commit_tree(root, accepted,
                 f"{run_name} {started['slice_id']}: accepted in {started['run_name']}")
    record_finished_slice(root, run_name, started["slice_id"])


def _accepted_tree(run: ActiveRun) -> str:
    """Return the one tree the latest verdicts of the run file's partitions accepted (§5)."""
    latest = latest_verdicts(run)
    partitions = load_run_file(run).get("audit_partitions") or []
    verdicts = [latest.get(str(partition), {}) for partition in partitions]
    trees = {one["state_key"] if one.get("verdict") == ACCEPTED else "" for one in verdicts}
    if len(trees) != 1 or "" in trees:
        raise _Pause(f"run {run.directory.name} is closed without a single accepted tree")
    return trees.pop()


def _commit_tree(root: Path, tree: str, message: str) -> None:
    """Make HEAD hold exactly `tree`, by one commit when it does not yet (ST-5, ST-6)."""
    if _head_tree(root) == tree:
        return
    _git(root, ["read-tree", "--reset", tree])  # the index only; working files stay as they are
    _git(root, ["commit", "-m", message])
    if _head_tree(root) != tree:
        raise _Pause(f"the commit {message!r} does not hold the accepted tree {tree}")


def _head_tree(root: Path) -> str:
    return _git(root, ["rev-parse", "HEAD^{tree}"])


def _commit_contract(root: Path, run_name: str, contract: str) -> set[str]:
    """Commit the contract alone if it is changed (ST-20); return what is changed then."""
    changed = _changed(root)
    if contract in changed:
        # `commit --only` takes the working file whatever is staged, but only of a path git tracks.
        _git(root, ["update-index", "--add", "--remove", "--", contract])
        changed = _changed(root)  # without the contract when only its staged text was another
    if contract in changed:
        _git(root, ["commit", "-m", f"{run_name}: contract changed", "--only", "--",
                    f":(literal){contract}"])
        changed = _changed(root)
    return changed


def _changed(root: Path) -> set[str]:
    """Return the paths `git status` shows, a renamed file under both its names (§5)."""
    # The branch line comes first, so `_git` strips no blank off a path's status.
    shown = _git(root, ["status", "--porcelain", "--branch", "-z", "--untracked-files=all",
                        "--no-renames"])
    return {entry[3:] for entry in shown.split("\0")[1:] if entry}


def _differing(root: Path, old: str, new: str) -> set[str]:
    """Return the paths that differ between two trees, a renamed file under both its names (§5)."""
    shown = _git(root, ["diff", "--name-status", "--no-renames", "-z", old, new])
    return set(shown.split("\0")[1::2])  # each status, then its path


def _listed(paths: set[str]) -> str:
    return ", ".join(sorted(paths))


def _bring_map_up_to_date(root: Path) -> bool:
    """Update the code map unless it is current; return whether it was updated (ST-22)."""
    present = _json_object(root / _MAP)
    if present is not None and _describes_head(root, present.get("built_at_commit")):
        return False
    _update_map(root, present is not None)
    return True


def _describes_head(root: Path, built_at: object) -> bool:
    """Return whether `built_at` is a commit's full id and only the map file changed since."""
    if not isinstance(built_at, str) or not _COMMIT_ID.fullmatch(built_at):
        return False
    # An id that git does not know, or that is no commit, gives no line here and no failure.
    if _git(root, ["rev-list", "--no-walk", "--ignore-missing", built_at]) != built_at:
        return False
    return _differing(root, built_at, "HEAD") <= {_MAP}


def _update_map(root: Path, usable: bool) -> None:
    """Have graphify work over the present map if that is `usable`, and put its result in the
    map's place (ST-23, ST-24)."""
    map_file, result = root / _MAP, root / _GRAPHIFY_RESULT
    if usable:
        result.parent.mkdir(exist_ok=True)
        shutil.copyfile(map_file, result)
    _run_graphify(root)
    if _json_object(result) is None:
        raise _Pause(f"graphify left no JSON object in {_GRAPHIFY_RESULT}")
    # Staged where git ignores it: a call cut off here leaves the old map whole and no new file.
    staged = result.with_name(f"{result.name}.tmp")
    try:
        write_tracked_map(result, staged)
    except TrackedMapError as error:
        raise _Pause(f"the code map cannot be stored: {error}") from error
    map_file.parent.mkdir(parents=True, exist_ok=True)
    os.replace(staged, map_file)


def _run_graphify(root: Path) -> None:
    """Run the update; pause with graphify's message when it fails (ST-24)."""
    try:
        ended = subprocess.run(["graphify", "update", "."], cwd=root, check=False,
                               capture_output=True, encoding="utf-8", errors="replace")
    except OSError as error:
        raise _Pause(f"graphify cannot be started: {error}") from error
    if ended.returncode != 0:
        raise _Pause(f"graphify update ended with {ended.returncode}: "
                     f"{ended.stderr.strip()} {ended.stdout.strip()}")


def _json_object(path: Path) -> dict | None:
    """Return the JSON object the file holds, or None when it is missing or holds none."""
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, RecursionError):
        return None
    return content if isinstance(content, dict) else None


def _planning_step(root: Path, run_name: str, standing: PlanStanding) -> NextStep:
    """Count the planning round and return the step for a plan not accepted (ST-9 to 12)."""
    progress = slice_progress(root, run_name)
    rounds, defects = progress["planning_rounds"], standing["defects"]
    correcting = standing["standing"] == "to be corrected"
    if rounds < _MOST_ROUNDS and (correcting or progress["audit_without_verdict"]):
        rounds += 1
        record_planning_rounds(root, run_name, rounds)
    if rounds >= _MOST_ROUNDS:
        return _step("paused", defects=defects,
                     reason=f"{_MOST_ROUNDS} planning rounds ended without an accepted plan")
    if correcting:
        return _step("correct plan", defects=defects)
    record_audit_request(root, run_name, standing["plan_digest"])
    return _step("audit plan")


def _building_step(root: Path, run_name: str, standing: PlanStanding, map_updated: bool
                   ) -> NextStep:
    """Return the step for an accepted plan, its slice recorded (ST-13 to 18)."""
    planned = {one["slice_id"]: one for one in standing["slices"]}
    recorded = slice_progress(root, run_name)["slices"]
    started = _started_slice(recorded)
    running = None if started is None or stopped(_run_of(root, started)) else started
    if running is not None and running["slice_id"] not in planned:
        raise _Pause(f"the plan no longer has the started slice {running['slice_id']}; its run "
                     f"{running['run_name']} must be stopped first")
    given: dict[str, GivenSlice] = {
        one["slice_id"]: {**planned[one["slice_id"]], "run_name": one["run_name"]}
        for one in recorded if one["slice_id"] in planned
    }
    if recorded:
        record_started_slices(root, run_name, list(given.values()))
    if running is not None:
        return _step("continue slice", running["slice_id"])
    _make_ready(root, run_name, _contract_path(standing), map_updated)
    due, number = _slice_to_start(started, given, list(planned))
    if due is None:
        return _step("finished")
    given[due] = {**planned[due], "run_name": _free_run_name(root, f"{run_name}-{due}", number)}
    record_started_slices(root, run_name, list(given.values()))
    return _step("start slice", due)


def _slice_to_start(stopped_slice: SliceRun | None, given: dict[str, GivenSlice],
                    planned: list[str]) -> tuple[str | None, int]:
    """Return the stopped slice if the plan still has it, else the first slice not done, else
    None; and the first number its run may have (ST-16 to 19)."""
    if stopped_slice is not None and stopped_slice["slice_id"] in given:
        return stopped_slice["slice_id"], int(stopped_slice["run_name"].rpartition("-")[2]) + 1
    return next((one for one in planned if one not in given), None), 1


def _free_run_name(root: Path, stem: str, first: int) -> str:
    """Return the first `<stem>-<n>` from `first` that no run folder has (ST-19)."""
    names = (f"{stem}-{number}" for number in count(first))
    return next(name for name in names if not (root / RUNS_DIR / name).is_dir())


def _make_ready(root: Path, run_name: str, contract: str, map_updated: bool) -> None:
    """Leave the checkout committed but for the map file, and the map current (ST-20 to 22)."""
    uncommitted = _commit_contract(root, run_name, contract) - {_MAP}
    if uncommitted:
        raise _Pause(f"uncommitted changes: {_listed(uncommitted)}")
    if not map_updated:
        _bring_map_up_to_date(root)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
