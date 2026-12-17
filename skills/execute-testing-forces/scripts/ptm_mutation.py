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
    C4); each session's measured limits, computed for the whole batch before its marker is set,
    and the refusal of a batch selecting a test with no plain seconds; the test order of a
    MUTATION pass (state `test_order`); each session's own output file `gremlins/session-<n>.out`
    and its line in `evidence/runs.jsonl` (limits, pre-scan state, order); blocking the run when a
    session outlives its tree kill; the session marker
    (owner decision C2); the kill-log store per group (C1), emptied when
    MUTATION is redone after a code change (F16), which also voids every IMPROVEMENT settlement of
    the old code; the MUTATION gates; `mutants.json`.
INPUTS: A run (ptm_run.Run) in phase MUTATION; the project; Gremlins' report and the kill logs.
OUTPUTS: `gremlins/session-<n>.json` raw copies and `gremlins/session-<n>.out` outputs,
    `gremlins/classes-<group>.json`, `mutants.json`; the next phase (COMPARISON, or BASELINE when
    Gremlins skips mutation testing or a selected test has no plain seconds); GateError on a refusal.
INVARIANTS: A session counts as complete only when the same `advance` that launched it recorded
    exit 0 or 1 and read its fresh report; a `session_running` marker left by an invocation that
    died is an interruption, counted toward FAILURE_CAP like any other. Every interruption purges
    the cache's `error` entries before the next session; a completed session clears that need.
    A session Gremlins skips (an unmutated test fails) sends the run back to BASELINE as a refused
    attempt, so a test failing only under Gremlins blocks the run at FAILURE_CAP.
    A cached row with no valid log has its cache entries deleted and its session rerun, counted
    toward FAILURE_CAP. No session starts, and no marker is set, for a selection with an unmeasured
    test; no limit is guessed. Every session of a pass runs in the order recorded when the pass
    started. The production-code digest equals the one recorded at INIT. Of a batch,
    every session that finished is classified even when another was interrupted, and only the
    interrupted ones are rerun by the next `advance`. A session its tree kill could not end blocks
    the run (ptm_gremlins.SessionKillFailure); it is never rerun beside a session still running. A
    group whose mirror cannot be built, or puts one of the session's test or target files beyond
    MAX_PATH while long paths are off, is an interrupted session of its own; its siblings go on.
EXCLUDES: The commands, purges and the classification table (ptm_gremlins.py); refusals and caps
    (ptm_loop.py); the state file (ptm_run.py); comparing kills with the contract (COMPARISON).
DEPENDS_ON: ptm_baseline.py, ptm_concurrent.py, ptm_depmap.py, ptm_gremlins.py, ptm_loop.py;
    tf_evidence.py, tf_loop.py, tf_run.py of the testing-forces skill.
SOURCE_OF_TRUTH: design §2.4 "Sessions", "Resume", "Classification", "Other gates", §4 "Running
    mutants"; owner decisions C1, C2 and C4 of 2026-12-08 (audit 3); SPEC-parallel-by-default rev 2
    "Concurrency of sessions" and "Targeted Gremlins session"; ISSUES 2026-12-14 C1, C2, R1-R3
    (WP-mut spec_1 M1-M4, review_1 m-3).
"""

from __future__ import annotations

import math
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from ptm_baseline import MAX_WORKERS, code_digest, suite_case_seconds, worker_count
from ptm_concurrent import (
    MAX_PATH,
    beyond_max_path,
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
    MAX_GREMLINS_TIMEOUT,
    TIMEOUT_FACTOR,
    Group,
    OrderProbeFailure,
    Session,
    SessionKillFailure,
    classify_session,
    forget_gremlins,
    groups_of,
    id_order,
    merge_groups,
    prescan_of,
    purge_errors,
    randomly_loaded,
    run_session,
    session_command,
    session_idle_limit,
    targets_of,
)
from ptm_loop import count_refusal, fail, next_action
from tf_evidence import log_run
from tf_loop import GateError, block, read_json
from tf_run import write_json

if TYPE_CHECKING:
    from ptm_run import Run

GREMLINS_VERSION = "1.15.1"
# Gremlins' own pre-scan default (plugin.py): the floor covers each pre-scan shard's interpreter
# start-up and collection, which junit case times leave out, so a small group never times out on it.
PRESCAN_TIMEOUT_FLOOR = 120
GREMLINS_MUTANT_TIMEOUT = 30  # Gremlins' own default, the least a measured mutant limit may be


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
    run.state.pop("test_order", None)
    record_test_order(run)


def record_test_order(run: Run) -> None:
    """State `test_order`, kept by every Gremlins session of this pass (MUTATION and its retries,
    targeted proofs, FINAL): pytest-randomly's seed, derived from the code digest without any RNG so
    one code gives one order, or no plugin when the project's pytest does not load it (ISSUES R3)."""
    try:
        loaded = randomly_loaded(run.state["python"], run.project)
    except OrderProbeFailure as exc:
        fail(run, f"the project's pytest could not say whether it loads pytest-randomly: {exc}")
    seed = int(run.state["code_sha256"][:8], 16)
    run.state["test_order"] = {"plugin": "randomly", "seed": seed} if loaded else {"plugin": None, "seed": None}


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


@dataclass(frozen=True)
class Limits:
    """One session's measured limits: per mutant, for the coverage pre-scan, and without progress
    before it is cut; `capped` when Gremlins' maximum bound either measured limit."""

    mutant: int
    coverage: int
    idle: int
    capped: bool


def _bounded(floor: int, seconds: float) -> tuple[int, bool]:
    """TIMEOUT_FACTOR x the measured seconds, never below `floor` and never above what Gremlins
    accepts; and whether that cap bound."""
    wanted = max(floor, math.ceil(TIMEOUT_FACTOR * seconds))
    return min(wanted, MAX_GREMLINS_TIMEOUT), wanted > MAX_GREMLINS_TIMEOUT


def session_limits(run: Run, launch: Launch) -> Limits:
    """The limits of a session selecting the launch's nodes (a group's, or a targeted subset), every
    one measured plain (`refuse_unmeasured`). Per mutant from their plain seconds; for the pre-scan,
    which runs under coverage, from their suite case seconds. A node with no case there has no
    coverage time, so the pre-scan gets at least the mutant limit; a pre-scan that still times out
    is reported by its session (`prescan`), never silent."""
    plain = run.state["plain_seconds"]
    mutant, mutant_capped = _bounded(GREMLINS_MUTANT_TIMEOUT, sum(plain[t] for t in launch.group.nodes.values()))
    selected = [dict(zip(("test_file", "test_name"), node.split("::", 1)), id=test_id)
                for node, test_id in launch.group.nodes.items()]
    cases = suite_case_seconds(run, selected) or {}
    coverage, coverage_capped = _bounded(PRESCAN_TIMEOUT_FLOOR, sum(cases.values()))
    coverage = coverage if len(cases) == len(selected) else max(coverage, mutant)
    return Limits(mutant, coverage, session_idle_limit(mutant), mutant_capped or coverage_capped)


def refuse_unmeasured(run: Run, launches: list[Launch]) -> None:
    """Refuse, before any marker or process, a batch that selects a test with no plain seconds: its
    limit cannot be sized and is never guessed. MUTATION goes back to BASELINE, which measures it."""
    plain = run.state.get("plain_seconds", {})
    missing = sorted({t for launch in launches for t in launch.group.nodes.values() if t not in plain}, key=id_order)
    if not missing:
        return
    message = (f"no plain seconds are measured for {', '.join(missing)}, so no Gremlins session can size its "
               "mutant limit; no session started")
    note = count_refusal(run, message)
    if run.state["phase"] == "MUTATION":
        run.state.update(phase="BASELINE", mutation=None)
        run.save()
        message += ". Back to BASELINE, which measures them"
    raise GateError(f"{message} {note}\nNext:\n{next_action(run)}")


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
    refuse_unmeasured(run, launches)
    if "test_order" not in run.state:  # a run folder made before the order was pinned
        record_test_order(run)
    limits = {launch.group.key: session_limits(run, launch) for launch in launches}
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
        jobs = [partial(_run_one, run, by_key[key], numbers[key], budget[key], clear, limits[key]) for key in wave]
        sessions |= dict(zip(wave, _run_wave_or_block(run, jobs)))
    run.state.pop("session_running", None)
    run.state["purge_pending"] = any(s.report is None and not s.skipped for s in sessions.values())
    run.save()
    return [_record_session(run, numbers[key], sessions[key]) for key in keys]


def _run_wave_or_block(run: Run, jobs: list[Callable[[], Session]]) -> list[Session]:
    """One wave's sessions at once. A session its process-tree kill could not end blocks the run: a
    rerun would race it over the same files and cache, so it is not an ordinary interruption."""
    try:
        return run_wave(jobs)
    except SessionKillFailure as exc:
        block(run, f"{exc}; end that session and every process it started before the run goes on")
        raise GateError(next_action(run)) from None


def session_output(run: Run, number: int) -> Path:
    """Where a session's output streams while it runs and stays afterwards, one file per session."""
    return run.folder / "gremlins" / f"session-{number}.out"


def _run_one(run: Run, launch: Launch, number: int, workers: int, clear: bool, limits: Limits) -> Session:
    root = root_of(run, launch.group.key)
    if root != run.project:
        try:
            sync_mirror(run.project, root)
        except OSError as exc:  # shutil.Error included: this group alone is interrupted, never its siblings
            return _unbuilt_mirror(run, launch, number, f"the mirror {root} could not be built: {exc}")
        own = sorted({node.split("::", 1)[0] for node in launch.group.nodes} | set(launch.targets.split(",")))
        if unreachable := beyond_max_path(root, own):
            return _unbuilt_mirror(run, launch, number, (
                f"the mirror {root} puts {', '.join(unreachable)} beyond Windows' MAX_PATH ({MAX_PATH}), which "
                "the session's interpreter cannot open while LongPathsEnabled is 0; shorten the run folder's path "
                "or enable long paths"))
    print(f"Gremlins session {number} ({launch.group.key}): {len(launch.group.nodes)} tests, {workers} workers, "
          f"targets {launch.targets}; mutant limit {limits.mutant}s, pre-scan limit {limits.coverage}s, cut "
          f"after {limits.idle}s without progress.", flush=True)
    if limits.capped:
        print(f"Session {number}: a measured limit exceeds Gremlins' maximum and is capped at it.", flush=True)
    command = session_command(run.state["python"], root, launch.group, launch.targets, workers,
                              clear and launch.cache, launch.cache, mutant_limit=limits.mutant,
                              coverage_limit=limits.coverage)
    started = time.monotonic()
    session = run_session(command, root, launch.store, output=session_output(run, number), idle_limit=limits.idle,
                          test_order=run.state["test_order"])
    prescan = prescan_of(session.output, launch.group.in_process)
    if prescan == "disabled":
        print(f"Session {number} ({launch.group.key}): Gremlins disabled its coverage pre-scan, so every mutant "
              f"ran every node; see {session_output(run, number).as_posix()}.", flush=True)
    log_run(run.folder, kind="session", phase=run.state["phase"], group=launch.group.key, session=number,
            ran=True, workers=workers, tests=len(launch.group.nodes), targets=launch.targets,
            targeted=not launch.cache, seconds=round(time.monotonic() - started, 3), limit=limits.mutant,
            coverage_limit=limits.coverage, idle_limit=limits.idle, limit_capped=limits.capped, prescan=prescan,
            test_order=run.state["test_order"])
    return session


def _unbuilt_mirror(run: Run, launch: Launch, number: int, why: str) -> Session:
    """The interrupted session of a group whose mirror is unusable: no process started; the reason
    is its output, so the refusal names it and the next `advance` reruns the group."""
    reason = f"group {launch.group.key}: {why}; no session started"
    output = session_output(run, number)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(reason + "\n", encoding="utf-8")
    print(f"Gremlins session {number} ({launch.group.key}): {reason}", flush=True)
    return Session(exit_code=None, report=None, output=reason)


def _record_session(run: Run, number: int, session: Session) -> tuple[int, dict | None]:
    """Its number and report: None when interrupted, {} when Gremlins skipped mutation (its output
    stays in `session_output`); a fresh report is copied to `gremlins/session-<n>.json`."""
    if session.report is None:
        return number, {} if session.skipped else None
    write_json(run.folder / "gremlins" / f"session-{number}.json", session.report)
    return number, session.report


def refuse_interrupted(run: Run, launches: list[Launch], results: list[tuple[int, dict | None]]) -> None:
    """A refused attempt naming every interrupted session; the next `advance` reruns only those."""
    cut = [(launch.group.key, number) for launch, (number, report) in zip(launches, results) if report is None]
    if cut:
        output = session_output(run, cut[0][1]).read_text(encoding="utf-8", errors="replace")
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
