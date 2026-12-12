"""The MUTATION phase and every session launch: one Gremlins session per group, all at once, resumable.

INTENT: Run pytest-gremlins over the code behind the contract's stubs so that every mutant gets a
    pass-2 class from evidence its own execution wrote, an interrupted or poisoned session is
    rerun rather than read, and no infrastructure failure becomes a kill (ruling 7).
OWNS: Launching sessions (`Launch`, `launch_sessions`: every pending group of one `advance` at once,
    in waves and on a split budget through ptm_concurrent.py, each group in its root, which is the
    project or the group's mirror, F1 and F12; one marker per batch); the targeted launch of a subset
    of a group's nodes (uncached, its own store); renaming a mirror's rows to the project's gremlin
    ids, refused when the id rule does not reproduce Gremlins' ids; refusing a session that mutated
    files outside its root; stamping each row with its covering tests' digests; the cache rules of a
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
    toward FAILURE_CAP. The production-code digest equals the one recorded at INIT. Of a batch,
    every session that finished is classified even when another was interrupted, and only the
    interrupted ones are rerun by the next `advance`.
EXCLUDES: The commands, purges and the classification table (ptm_gremlins.py); refusals and caps
    (ptm_loop.py); the state file (ptm_run.py); comparing kills with the contract (COMPARISON).
DEPENDS_ON: ptm_baseline.py, ptm_concurrent.py, ptm_depmap.py, ptm_gremlins.py, ptm_loop.py;
    tf_evidence.py, tf_loop.py, tf_run.py of the testing-forces skill.
SOURCE_OF_TRUTH: design §2.4 "Sessions", "Resume", "Classification", "Other gates", §4 "Running
    mutants"; owner decisions C1, C2 and C4 of 2026-12-08 (audit 3); SPEC-parallel-by-default rev 2
    "Concurrency of sessions" and "Targeted Gremlins session".
"""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from ptm_baseline import MAX_WORKERS, code_digest, worker_count
from ptm_concurrent import (
    first_group,
    gremlin_id_at,
    mirrors_isolated,
    run_wave,
    session_root,
    split_budget,
    sync_mirror,
    waves,
)
from ptm_depmap import test_digests
from ptm_gremlins import (
    Group,
    Session,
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
from tf_evidence import log_run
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


@dataclass
class Launch:
    """One session to run: the group (all its nodes, or a subset), its target files, its kill-log
    store, and whether it may use the Gremlins cache."""

    group: Group
    targets: str
    store: Path
    cache: bool


def root_of(run: Run, key: str) -> Path:
    """Where a group's sessions run: the project for the run's project group (the first group at the
    run's first session, pinned so a later test never moves it), else the group's mirror."""
    pinned = run.state.setdefault("project_group", first_group([g.key for g in groups_of(run.tests())]))
    if "mirrors" not in run.state:
        run.state["mirrors"] = mirrors_isolated(run.state["python"], run.project, run.folder)
    return session_root(run.project, run.folder, pinned, key) if run.state["mirrors"] else run.project


def project_ids(run: Run, root: Path, rows: list[dict]) -> None:
    """Rename a mirror's rows to the project's ids, after checking that the rule reproduces the ids
    Gremlins gave in the mirror: an id this run cannot map is a refusal, never a guess."""
    for row in rows:
        if gremlin_id_at(row["id"], row["file"], root) != row["id"]:
            fail(run, f"{row['id']}: its id does not follow `<stem>_<path digest>_g<NNN>` at {root}; "
                      "a mirror's gremlins cannot be tied to the project's")
        row["id"] = gremlin_id_at(row["id"], row["file"], run.project)


def report_by_project_id(run: Run, key: str, report: dict) -> dict[str, dict]:
    """A session report's rows by the project's gremlin ids."""
    root = root_of(run, key)
    rows = {}
    for row in report.get("results", []):
        path = Path(row["file_path"]).resolve()
        rel = path.relative_to(root.resolve()).as_posix() if path.is_relative_to(root.resolve()) else None
        rows[row["gremlin_id"] if root == run.project or rel is None
             else gremlin_id_at(row["gremlin_id"], rel, run.project)] = row
    return rows


def group_session(run: Run, group: Group, tests: list[dict]) -> tuple[int, dict]:
    """One full session of one group with the marker, purge and clear-cache rules: its number and
    report, an empty report when Gremlins skipped mutation. Used by `prove --full`."""
    return launch_session(run, Launch(group, targets_of(tests), store_of(run, group.key), cache=True))


def launch_session(run: Run, launch: Launch) -> tuple[int, dict]:
    number, report = launch_sessions(run, [launch])[0]
    refuse_interrupted(run, [launch], [(number, report)])
    return number, report or {}


def launch_sessions(run: Run, launches: list[Launch]) -> list[tuple[int, dict | None]]:
    """Run the sessions under one marker, each wave's sessions at once on a split worker budget; the
    cache is cleared only before the run's first cached session, and `error` entries are purged
    after an interruption. Per launch: its number and report ({} when Gremlins skipped mutation,
    None when the session was interrupted)."""
    recover_marker(run)
    keys = [launch.group.key for launch in launches]
    roots = {key: root_of(run, key) for key in keys}  # also decides once whether mirrors are safe
    if run.state.get("purge_pending"):
        for root in {run.project, *roots.values()}:
            purge_errors(root)
    clear = not run.state["cache_cleared"]
    if any(launch.cache for launch in launches):
        run.state["cache_cleared"] = True  # set before the first session starts: a retry never clears
    numbers = {key: run.state["session"] + n for n, key in enumerate(keys, start=1)}
    run.state["session"] += len(keys)
    run.state["session_running"] = {"group": ",".join(keys), "session": numbers[keys[0]]}
    run.save()
    by_key = {launch.group.key: launch for launch in launches}
    sessions = {}
    for wave in waves(keys) if run.state.get("mirrors") else [[key] for key in keys]:
        budget = ({wave[0]: workers_for(run, by_key[wave[0]].group)} if len(wave) == 1 else
                  split_budget(worker_count(MAX_WORKERS, run.state["memory_per_worker"]), wave))
        jobs = [partial(_run_one, run, by_key[key], numbers[key], budget[key], clear) for key in wave]
        sessions |= dict(zip(wave, run_wave(jobs)))
    run.state.pop("session_running", None)
    run.state["purge_pending"] = any(s.report is None and not s.skipped for s in sessions.values())
    run.save()
    return [_record_session(run, numbers[key], sessions[key]) for key in keys]


def _run_one(run: Run, launch: Launch, number: int, workers: int, clear: bool) -> Session:
    root = root_of(run, launch.group.key)
    if root != run.project:
        sync_mirror(run.project, root)
    print(f"Gremlins session {number} ({launch.group.key}): {len(launch.group.nodes)} tests, {workers} workers, "
          f"targets {launch.targets}.", flush=True)
    command = session_command(run.state["python"], root, launch.group, launch.targets, workers,
                              clear and launch.cache, launch.cache)
    started = time.monotonic()
    session = run_session(command, root, launch.store)
    log_run(run.folder, kind="session", phase=run.state["phase"], group=launch.group.key, session=number,
            ran=True, workers=workers, tests=len(launch.group.nodes), targets=launch.targets,
            targeted=not launch.cache, seconds=round(time.monotonic() - started, 3))
    return session


def _record_session(run: Run, number: int, session: Session) -> tuple[int, dict | None]:
    if session.report is None and not session.skipped:
        (run.folder / "gremlins").mkdir(parents=True, exist_ok=True)
        (run.folder / "gremlins" / f"session-{number}.out").write_text(session.output, encoding="utf-8")
        return number, None
    if session.skipped:
        (run.folder / "gremlins").mkdir(parents=True, exist_ok=True)
        (run.folder / "gremlins" / f"session-{number}.out").write_text(session.output, encoding="utf-8")
        return number, {}
    write_json(run.folder / "gremlins" / f"session-{number}.json", session.report)
    return number, session.report


def refuse_interrupted(run: Run, launches: list[Launch], results: list[tuple[int, dict | None]]) -> None:
    """A refused attempt naming every interrupted session; the next `advance` reruns only those."""
    cut = [(launch.group.key, number) for launch, (number, report) in zip(launches, results) if report is None]
    if cut:
        output = (run.folder / "gremlins" / f"session-{cut[0][1]}.out").read_text(encoding="utf-8")
        fail(run, "Gremlins session " + ", ".join(f"{n} ({k})" for k, n in cut) + " was interrupted; "
             f"`advance` reruns it:\n{output[-800:]}")


def targeted_session(run: Run, group: Group, nodes: dict[str, str], mutant_ids: list[str]) -> tuple[int, dict]:
    """One session over only `nodes` of a group (see `targeted_launch`)."""
    return launch_session(run, targeted_launch(run, group, nodes, mutant_ids))


def targeted_launch(run: Run, group: Group, nodes: dict[str, str], mutant_ids: list[str]) -> Launch:
    """A session over only `nodes` of a group, mutating only the files that hold `mutant_ids`.

    Why the whole files: pytest-gremlins 1.15.1 cannot select single gremlins, and a gremlin id is
    a per-file counter over every operator (instrumentation/transformer.py), so only whole target
    files keep the ids of the full sessions. Without the cache and in its own kill-log store, so a
    subset session neither stores results a full session would reuse nor overwrites the logs a
    full session's cached rows are judged by."""
    files = {m["id"]: m["file"] for m in read_json(run.folder / "mutants.json")["mutants"]}
    store = store_of(run, f"{group.key}-targeted")
    shutil.rmtree(store, ignore_errors=True)
    return Launch(Group(group.key, nodes, group.in_process), ",".join(sorted({files[g] for g in mutant_ids})),
                  store, cache=False)


def advance_mutation(run: Run) -> str:
    """Every pending group's session at once (ptm_concurrent.py), then each classified in group order."""
    if not run.state.get("mutation"):
        enter_mutation(run)
    recover_marker(run)
    if code_digest(run) != run.state["code_sha256"]:
        fail(run, "the production-code digest changed during MUTATION; gremlin ids are tied to the code (F16)")
    tests = run.tests()
    pending = [g for g in groups_of(tests) if g.key not in run.state["mutation"]["done"]]
    if not pending:
        return _finish(run, tests)
    launches = [Launch(g, targets_of(tests), store_of(run, g.key), cache=True) for g in pending]
    results = launch_sessions(run, launches)
    skipped = next((number for number, report in results if report == {}), None)
    if skipped is not None:
        note = count_refusal(run, f"Gremlins skipped mutation testing in session {skipped}")
        run.state.update(phase="BASELINE", mutation=None)
        run.save()
        return (f"Gremlins skipped mutation testing in session {skipped}: a test fails on the unmutated code "
                f"under Gremlins; its output is gremlins/session-{skipped}.out. Back to BASELINE {note}. "
                f"Next:\n{next_action(run)}")
    lines = [_classify(run, group, number, report) for group, (number, report) in zip(pending, results) if report]
    refuse_interrupted(run, launches, results)
    return "\n".join(lines) + f"\nNext:\n{next_action(run)}"


def session_rows(run: Run, group: Group, number: int, report: dict, name: str,
                 store: Path | None = None, keep: Callable[[dict], bool] | None = None) -> list[dict]:
    """A session's classified rows after its gates (§2.4): the summary total, a valid log for every
    fresh row, and the repair of cached rows with none (their cache entries deleted, the session
    to be rerun, a refused attempt). Kept in `gremlins/classes-<name>.json`."""
    if report["summary"]["total"] != len(report["results"]):
        fail(run, f"session {number}: summary.total {report['summary']['total']} != {len(report['results'])} rows")
    root = root_of(run, group.key)
    outside = [r["file_path"] for r in report["results"]
               if not Path(r["file_path"]).resolve().is_relative_to(root.resolve())]
    if outside:  # the session mutated files its tests do not import (an editable install, a path entry)
        fail(run, f"session {number} ({group.key}) mutated files outside its root {root}: {outside[:3]}")
    classes = classify_session(report, store or store_of(run, group.key), root, group)
    if classes.errors:
        fail(run, f"session {number} ({group.key}) fails its gate:\n" + "\n".join(classes.errors))
    if classes.repair:
        forget_gremlins(root, classes.repair)
        fail(run, f"session {number} ({group.key}): {len(classes.repair)} cached rows had no valid kill log; "
                  f"their cache entries are deleted and `advance` reruns the session")
    if root != run.project:
        project_ids(run, root, classes.rows)
    rows = [r for r in classes.rows if keep is None or keep(r)]
    stamp_test_digests(run, group, rows)
    write_json(run.folder / "gremlins" / f"classes-{name}.json", {"session": number, "rows": rows})
    return rows


def stamp_test_digests(run: Run, group: Group, rows: list[dict]) -> None:
    """Each row's covering tests with their digests at classification, so FINAL can tell which rows
    a later test change touched (ptm_affected.stale_cells)."""
    tests = [{"id": test_id, "test_file": node.split("::", 1)[0], "test_name": node.split("::", 1)[1]}
             for node, test_id in group.nodes.items()]
    digests = test_digests(run.project, tests, run.state.get("deps", {}))
    for row in rows:
        row["tests_sha"] = None if row["covering"] is None else {t: digests.get(t) for t in row["covering"]}


def _classify(run: Run, group: Group, number: int, report: dict) -> str:
    rows = session_rows(run, group, number, report, group.key)
    run.state["mutation"]["done"].append(group.key)
    run.save()
    return f"Session {number} ({group.key}) classified {len(rows)} mutants.\n{next_action(run)}"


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
