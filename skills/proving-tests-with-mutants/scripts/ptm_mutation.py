"""The MUTATION phase: one Gremlins session per group, resumable, classified by the kill logs.

INTENT: Run pytest-gremlins over the code behind the contract's stubs so that every mutant gets a
    pass-2 class from evidence its own execution wrote, an interrupted or poisoned session is
    rerun rather than read, and no infrastructure failure becomes a kill (ruling 7).
OWNS: The session order (one group per `advance`, sequential, F1 and F12); the cache rules of a
    run: the cache is cleared only before the run's first session (`cache_cleared`), every
    `error` entry is purged only before the first session after an interruption (owner decision
    C4); the session marker (owner decision C2); the kill-log store per group (C1), emptied when
    MUTATION is redone after a code change (F16), which also voids every IMPROVEMENT settlement of
    the old code; the MUTATION gates; `mutants.json`.
INPUTS: A run (ptm_run.Run) in phase MUTATION; the project; Gremlins' report and the kill logs.
OUTPUTS: `gremlins/session-<n>.json` raw copies, `gremlins/classes-<group>.json`, `mutants.json`;
    the next phase (COMPARISON, or BASELINE when Gremlins skips mutation testing); GateError on a
    refusal.
INVARIANTS: A session counts as complete only when the same `advance` that launched it recorded
    exit 0 or 1 and read its fresh report; a `session_running` marker left by an invocation that
    died is an interruption, counted toward FAILURE_CAP like any other. Every interruption purges
    the cache's `error` entries before the next session; a completed session clears that need.
    A session Gremlins skips (an unmutated test fails) sends the run back to BASELINE as a refused
    attempt, so a test failing only under Gremlins blocks the run at FAILURE_CAP.
    A cached row with no valid log has its cache entries deleted and its session rerun, counted
    toward FAILURE_CAP. The production-code digest equals the one recorded at INIT.
EXCLUDES: The commands, purges and the classification table (ptm_gremlins.py); refusals and caps
    (ptm_loop.py); the state file (ptm_run.py); comparing kills with the contract (COMPARISON).
DEPENDS_ON: ptm_baseline.py, ptm_gremlins.py, ptm_loop.py; tf_loop.py, tf_run.py of the
    testing-forces skill.
SOURCE_OF_TRUTH: design §2.4 "Sessions", "Resume", "Classification", "Other gates", §4 "Running
    mutants"; owner decisions C1, C2 and C4 of 2026-12-08 (audit 3).
"""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

from ptm_baseline import MAX_WORKERS, code_digest, worker_count
from ptm_gremlins import (
    Group,
    classify_session,
    forget_gremlins,
    groups_of,
    merge_groups,
    purge_errors,
    run_session,
    session_command,
    targets_of,
)
from ptm_loop import count_refusal, fail, next_action
from tf_loop import read_json
from tf_run import write_json

if TYPE_CHECKING:
    from ptm_run import Run

GREMLINS_VERSION = "1.15.1"


def store_of(run: Run, key: str):
    return run.folder / "gremlins" / "killlog" / key


def enter_mutation(run: Run) -> None:
    """A new MUTATION pass; the kill logs of an earlier pass on other code are void (F16)."""
    previous = run.state.get("mutation_code")
    if previous is not None and previous != run.state["code_sha256"]:
        shutil.rmtree(run.folder / "gremlins" / "killlog", ignore_errors=True)
        # Gremlin ids are tied to the code (F16): an item settled on the old code may name another
        # mutant now, so every IMPROVEMENT settlement of the old code is void.
        run.state.pop("improvement", None)
        run.state.pop("improvement_items", None)
    run.state["mutation_code"] = run.state["code_sha256"]
    run.state["mutation"] = {"done": []}


def _count_interruption(run: Run, why: str) -> None:
    """An interruption the dead invocation could not count: count it now, block at the cap."""
    run.state["purge_pending"] = True
    run.state.pop("session_running", None)
    count_refusal(run, why)


def workers_for(run: Run, group: Group) -> int:
    """W for a mutant-parallel-safe group; 1 for any other, whose tests may not run twice at once (§4)."""
    return worker_count(MAX_WORKERS, run.state["memory_per_worker"]) if group.key.startswith("safe") else 1


def recover_marker(run: Run) -> None:
    """A `session_running` marker left by an invocation that died is an interruption (C2)."""
    marker = run.state.get("session_running")
    if marker:
        _count_interruption(run, f"session {marker['session']} ({marker['group']}) never recorded its exit")


def group_session(run: Run, group: Group, tests: list[dict]) -> tuple[int, dict]:
    """One session of one group with the marker, purge and clear-cache rules: its number and report,
    an empty report when Gremlins skipped mutation. Used by MUTATION, `prove` and FINAL alike."""
    recover_marker(run)
    project = run.project
    if run.state.get("purge_pending"):
        purge_errors(project)
    clear = not run.state["cache_cleared"]
    run.state["cache_cleared"] = True  # set before the first session starts: a retry never clears
    run.state["session"] += 1
    number = run.state["session"]
    run.state["session_running"] = {"group": group.key, "session": number}
    run.save()
    command = session_command(run.state["python"], project, group, targets_of(tests), workers_for(run, group), clear)
    session = run_session(command, project, store_of(run, group.key))
    if session.report is None and not session.skipped:
        run.state["purge_pending"] = True
        run.state.pop("session_running", None)
        fail(run, f"Gremlins session {number} ({group.key}) was interrupted (exit {session.exit_code}); "
                  f"`advance` reruns it:\n{session.output[-800:]}")
    run.state.pop("session_running", None)
    run.state["purge_pending"] = False  # a completed session leaves no poisoned entry behind
    run.save()
    if session.skipped:
        (run.folder / "gremlins").mkdir(parents=True, exist_ok=True)
        (run.folder / "gremlins" / f"session-{number}.out").write_text(session.output, encoding="utf-8")
        return number, {}
    write_json(run.folder / "gremlins" / f"session-{number}.json", session.report)
    return number, session.report


def advance_mutation(run: Run) -> str:
    if not run.state.get("mutation"):
        enter_mutation(run)
    recover_marker(run)
    if code_digest(run) != run.state["code_sha256"]:
        fail(run, "the production-code digest changed during MUTATION; gremlin ids are tied to the code (F16)")
    tests = run.tests()
    pending = [g for g in groups_of(tests) if g.key not in run.state["mutation"]["done"]]
    if not pending:
        return _finish(run, tests)
    group = pending[0]
    number, report = group_session(run, group, tests)
    if not report:
        note = count_refusal(run, f"Gremlins skipped mutation testing in session {number}")
        run.state.update(phase="BASELINE", mutation=None)
        run.save()
        return (f"Gremlins skipped mutation testing in session {number}: a test fails on the unmutated code "
                f"under Gremlins; its output is gremlins/session-{number}.out. Back to BASELINE {note}. "
                f"Next:\n{next_action(run)}")
    return _classify(run, group, number, report)


def session_rows(run: Run, group: Group, number: int, report: dict, name: str) -> list[dict]:
    """A session's classified rows after its gates (§2.4): the summary total, a valid log for every
    fresh row, and the repair of cached rows with none (their cache entries deleted, the session
    to be rerun, a refused attempt). Kept in `gremlins/classes-<name>.json`."""
    if report["summary"]["total"] != len(report["results"]):
        fail(run, f"session {number}: summary.total {report['summary']['total']} != {len(report['results'])} rows")
    classes = classify_session(report, store_of(run, group.key), run.project, group)
    if classes.errors:
        fail(run, f"session {number} ({group.key}) fails its gate:\n" + "\n".join(classes.errors))
    if classes.repair:
        forget_gremlins(run.project, classes.repair)
        fail(run, f"session {number} ({group.key}): {len(classes.repair)} cached rows had no valid kill log; "
                  f"their cache entries are deleted and `advance` reruns the session")
    write_json(run.folder / "gremlins" / f"classes-{name}.json", {"session": number, "rows": classes.rows})
    return classes.rows


def _classify(run: Run, group: Group, number: int, report: dict) -> str:
    rows = session_rows(run, group, number, report, group.key)
    run.state["mutation"]["done"].append(group.key)
    run.save()
    return f"Session {number} ({group.key}) classified {len(rows)} mutants. Next:\n{next_action(run)}"


def _finish(run: Run, tests: list[dict]) -> str:
    per_group = {key: read_json(run.folder / "gremlins" / f"classes-{key}.json")["rows"]
                 for key in run.state["mutation"]["done"]}
    write_json(run.folder / "mutants.json", {"code_sha256": run.state["code_sha256"],
                                             "gremlins_version": GREMLINS_VERSION, "operators": "all",
                                             "mutants": merge_groups(per_group)})
    run.state.pop("comparison", None)  # bindings of an earlier pass name gremlins of earlier code
    run.state.update(phase="COMPARISON", mutation=None, item=None, round=0)
    run.save()
    return f"Every group's session is classified into mutants.json. Next:\n{next_action(run)}"
