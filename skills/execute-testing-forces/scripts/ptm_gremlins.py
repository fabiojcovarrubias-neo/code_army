"""The Gremlins side of an execute-testing-forces run: kill evidence and mutant classes.

INTENT: Run one Gremlins session for one group of tests with the kill guard loaded, and turn its
    report and its group's kill-log store into pass-2 mutant classes by a total table in which
    only the guard's log can make a kill (ruling 7); merge the split groups' classes per mutant.
OWNS: The groups of a run's tests (mutant-parallel-safe or not, in or out of process; a lean
    contract's test only with a determined parallel setting) and their targets; one Gremlins
    session: its command, environment (kill guard, pinned test order), the stale-report removal,
    its streamed output, the idle cut with the process-tree kill and its bounded wait
    (`SessionKillFailure`), its exit and whether its coverage pre-scan ran; asking the project's pytest whether pytest-randomly is loaded;
    the cache purges (every `error` entry; one gremlin's entries); reading a Gremlins JSON report;
    reading a kill log and deciding whether it is valid for the current files and for the
    session's group (owner decision C1); the classification table (design §2.4 rows 1-8); the merge
    precedence across groups; node-id to test-id mapping.
INPUTS: The run's tests (groups, targets); the project's interpreter and folder; the group's
    kill-log folder; a parsed Gremlins report; the project's `.gremlins_cache/results.db`.
OUTPUTS: The session command and environment; `Session` (exit code, fresh report or None,
    output, skipped) and the session's output file; the pre-scan state (`used`, `disabled`,
    `off`); the number of cache entries a purge deleted; `SessionClasses`: the classified rows of
    one group, the gate errors (a fresh row with no valid log) and the cached gremlins to
    repair (a cached row with no valid log).
INVARIANTS: A session's report is read only when the session exited 0 or 1, after the stale
    report was removed before it started (F9); exit 1 with Gremlins' "skipping mutation testing"
    is a skip, never a report; a group that is not mutant-parallel-safe is never given more than
    one worker by its caller, and an out-of-process group always gets
    `--gremlin-no-coverage-filter`. A session is cut only after `idle_limit` seconds in which no
    kill log, no output byte and no heartbeat changed, and then its whole process tree is killed;
    a session the kill does not end within KILL_WAIT_SECONDS raises SessionKillFailure, never a hang.
    A row is `killed` only when its valid log holds a `call`-phase failure; a log is
    valid only when every test file it recorded still has its digest, every node it selected is
    one of the group's nodes, and, for a fresh row, it selected exactly the row's `selected_tests`.
    Merged class precedence: pardoned, then killed in any group, then invalid, then timeout, then
    survived (a group that does not cover a mutant reports a vacuous `survived`, F17). The design
    ranks invalid and timeout equally; invalid is put first so the order is total. A pardon is a
    source pragma, the same in every group, so it is decided first.
ASSUMES: Groups are disjoint (keyed by safe and `in_process`, design §4) and every session that
    writes into a group's own store selects all of that group's nodes (the full MUTATION, FINAL and
    `prove --full` sessions, §2.4 and §2.6 step 3); a session over a subset of the nodes (a targeted
    proof or FINAL session) runs without the cache and in its own store, so its logs never meet a
    full session's cached rows. The cached-row check "every logged node is a node of this group" rejects another
    group's log only under these two facts: a gremlin's own selection is the covering subset
    (F17), so equality with the group's nodes cannot be required.
EXCLUDES: When a session runs, its limits, when the cache is purged, resume, the test order
    recorded in state and the phase gates (ptm_mutation.py); writing mutants.json
    and state; writing the logs and the heartbeat (ptm_kill_guard.py).
DEPENDS_ON: tf_loop.py (sha256_file) of the testing-forces skill, put on sys.path by the entry point;
    ptm_kill_guard.py (HEARTBEAT).
SOURCE_OF_TRUTH: design §2.4 "Kill-log store", "Sessions", "Freshness", "Classification",
    "Split groups"; §4 "Running mutants"; §5.1 facts 1-5; owner decision C1 of 2026-12-08;
    ISSUES 2026-12-14 C2, R2, R3, R4 (WP-mut spec_1 M2-M4, review_1 m-3, WP-lean spec_1 §6).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from ptm_kill_guard import HEARTBEAT
from tf_loop import sha256_file

REPORT = Path("coverage") / "gremlins" / "gremlins.json"  # fixed by Gremlins (F1)
CACHE_DB = Path(".gremlins_cache") / "results.db"  # table results(cache_key, result_json) (§5.1 fact 5)
SKIPPED = "skipping mutation testing"  # Gremlins' words when an unmutated test fails (F9)
# Gremlins' words when the coverage pre-scan timed out, could not start or, by the kill guard, was
# cut short (plugin.py `_warn_prescan_timeout`, `_warn_prescan_launch_failure`): every mutant then
# runs every node.
PRESCAN_DISABLED = "coverage-guided test selection disabled"
# Why 2: every test that finishes beats the kill guard's heartbeat, so the longest silence of a valid
# session is one hung mutant's run to its limit plus one start-up and one test, and each test takes
# under limit / TIMEOUT_FACTOR. Kill logs alone go silent through Gremlins'
# whole serial confirmation phase, which grows with every hung mutant (WP-mut probe P5).
# Two silences no beat covers: Gremlins' parent between the pre-scan and the pool (generating and
# instrumenting mutants), and a pre-scan shard collecting before its first test ends. Each is one
# collection or less, and the limit's plain seconds already hold a start-up and imports, so the
# second limit covers them (review_1 m-4).
IDLE_FACTOR = 2
POLL_SECONDS = 1  # how often a running session's progress is read
# Seconds to wait for a session to end after its tree kill: the kill is forced, so a session still
# running after this is one the kill could not reach (taskkill refused, say), not a slow exit.
KILL_WAIT_SECONDS = 60
# Every measured limit is this multiple of measured test time: Gremlins keeps a timed-out mutant a
# kill only when its unmutated selection took at most half the limit (verdicts.py
# TIMEOUT_CONFIRMATION_HEADROOM), so 2 is the least that can work and 2.5 leaves load margin.
TIMEOUT_FACTOR = 2.5
ORDER_PROBE_TIMEOUT = 120  # seconds for `pytest --help`, which only collects plugins and options
RANDOMLY_SEED = "--randomly-seed"  # listed by `pytest --help` only while pytest-randomly is loaded
MAX_GREMLINS_TIMEOUT = 86_400  # Gremlins refuses a longer timeout (config.py MAX_TIMEOUT_SECONDS)
SCRIPTS = Path(__file__).resolve().parent
PARAMS = re.compile(r"\[.*\]$")  # a parametrized case's suffix: `test_x[18]` belongs to `test_x`
OUT_OF_PROCESS_NOTE = "out-of-process; not observable"


def base_node(nodeid: str) -> str:
    return PARAMS.sub("", nodeid)


def id_order(test_id: str) -> int:
    return int(test_id[1:])


@dataclass
class Group:
    """One Gremlins session's selection: its key, its contract nodes and how its tests run."""

    key: str
    nodes: dict[str, str]  # `test_file::test_name` -> test id
    in_process: bool = True


def group_key(test: dict) -> str:
    """Mutant-parallel-safe only with a determined PARALLEL setting, no resource and no serial partner
    (§4): two Gremlins workers may run the same test at once, a conflict the schema cannot name."""
    parallel = test.get("forces", {}).get("parallel")
    safe = (parallel is not None and _parallel_determined(test, parallel) and not parallel.get("resources")
            and not parallel.get("serial_with"))
    return f"{'safe' if safe else 'serial'}-{'in' if test.get('in_process', True) else 'out'}"


def _parallel_determined(test: dict, parallel: dict) -> bool:
    """Whether someone established the test's parallel setting. deploy-testing-forces fills every
    row's setting with parallel-safe defaults, so a test of a `lean-tests/1` contract (its entries
    carry the lean schema's `rules`; tests this run added carry `added_by`) counts only when the
    lean evaluation determined it (`determined_by`). testing-forces/1 tests and ptm-added tests
    were determined and audited by their own evaluators. SOURCE_OF_TRUTH: ISSUES R4; WP-lean
    spec_1 §6 hand-off."""
    from_lean_contract = "rules" in test and "added_by" not in test
    return not from_lean_contract or bool(parallel.get("determined_by"))


GROUP_ORDER = ("safe-in", "safe-out", "serial-in", "serial-out")


def groups_of(tests: list[dict]) -> list[Group]:
    nodes: dict[str, dict[str, str]] = {}
    for test in tests:
        nodes.setdefault(group_key(test), {})[f"{test['test_file']}::{test['test_name']}"] = test["id"]
    return [Group(key, nodes[key], in_process=key.endswith("-in")) for key in GROUP_ORDER if key in nodes]


def targets_of(tests: list[dict]) -> str:
    return ",".join(sorted({s["path"] for t in tests for s in t.get("stubs", [])}))


@dataclass
class SessionClasses:
    rows: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    repair: list[str] = field(default_factory=list)


def read_log(store: Path, gremlin_id: str) -> dict | None:
    try:
        log = json.loads((store / f"{gremlin_id}.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return log if isinstance(log, dict) else None


def log_is_valid(log: dict | None, project: Path, group: Group, row: dict) -> bool:
    """The log was written by the execution behind this row (design §2.4 row 4, owner C1)."""
    if log is None or not isinstance(log.get("selected"), list) or not isinstance(log.get("test_files"), dict):
        return False
    for rel, digest in log["test_files"].items():
        path = project / rel
        if not path.is_file() or sha256_file(path) != digest:
            return False
    if any(base_node(n) not in group.nodes for n in log["selected"]):
        return False  # another group's execution overwrote or shares this store
    fresh = row.get("selected_tests")
    return fresh is None or set(fresh) == set(log["selected"])


def _test_ids(nodes: list[str], group: Group) -> list[str]:
    return sorted({group.nodes[base_node(n)] for n in nodes}, key=id_order)


def _kill_cells(log: dict, group: Group) -> tuple[list[str], list[str]]:
    """The tests failing in `call` (the kills) and those failing only outside it (infra cells)."""
    in_call = [f["test"] for f in log["failed"] if f["phase"] == "call"]
    elsewhere = [f["test"] for f in log["failed"] if f["phase"] != "call"]
    killed_by = _test_ids(in_call, group)
    return killed_by, [t for t in _test_ids(elsewhere, group) if t not in killed_by]


def _class_from_log(status: str, log: dict, group: Group) -> tuple[str, list[str], list[str]]:
    """Rows 5-8: the log alone makes a kill; Gremlins' status can only downgrade the row."""
    killed_by, infra_in = _kill_cells(log, group)
    if status == "zapped":
        return ("killed", killed_by, infra_in) if killed_by else ("invalid", [], infra_in)
    return ("survived", [], []) if not log["failed"] else ("invalid", [], infra_in)


def _shell(row: dict, project: Path) -> dict:
    path = Path(row["file_path"]).resolve()
    rel = path.relative_to(project).as_posix() if path.is_relative_to(project) else path.as_posix()
    return {"id": row["gremlin_id"], "file": rel, "line": row["line_number"], "operator": row["operator"],
            "description": row["description"], "class": None, "killed_by": [], "infra_in": []}


def _covering(row: dict, log: dict | None, group: Group) -> list[str] | None:
    if not group.in_process:
        return None
    nodes = row.get("selected_tests") or (log or {}).get("selected") or []
    return _test_ids([n for n in nodes if base_node(n) in group.nodes], group)


def classify_session(report: dict, store: Path, project: Path, group: Group) -> SessionClasses:
    """Apply the total table, top-down, to every row of one group's session report."""
    project = project.resolve()
    out = SessionClasses()
    for row in report["results"]:
        mutant = _shell(row, project)
        status, fresh = row["status"], "selected_tests" in row
        log = read_log(store, row["gremlin_id"])
        valid = log_is_valid(log, project, group, row)
        if status == "pardoned":
            mutant["class"] = "pardoned"
        elif status == "timeout":
            mutant["class"] = "timeout"
        elif status == "error" or row.get("killing_test") == "<collection>":
            mutant["class"] = "invalid"
        elif status not in ("zapped", "survived"):
            out.errors.append(f"{row['gremlin_id']}: unknown Gremlins status {status!r}")
            continue
        elif not valid and fresh:
            out.errors.append(f"{row['gremlin_id']}: a fresh {status} row has no valid kill log; "
                              "the kill guard did not load")
            continue
        elif not valid:
            out.repair.append(row["gremlin_id"])
            continue
        else:
            mutant["class"], mutant["killed_by"], mutant["infra_in"] = _class_from_log(status, log, group)
        mutant["covering"] = _covering(row, log if valid else None, group)
        if mutant["covering"] is None:
            mutant["covering_note"] = OUT_OF_PROCESS_NOTE
        out.rows.append(mutant)
    return out


MERGE_ORDER = ("pardoned", "killed", "invalid", "timeout", "survived")


def merge_groups(per_group: dict[str, list[dict]]) -> list[dict]:
    """One row per mutant from every group's rows; each row keeps its per-group cells in `groups`."""
    merged: dict[str, dict] = {}
    for key, rows in per_group.items():
        for row in rows:
            mutant = merged.setdefault(row["id"], {k: row[k] for k in ("id", "file", "line", "operator",
                                                                        "description")} | {"groups": {}})
            mutant["groups"][key] = {k: row.get(k) for k in ("class", "killed_by", "infra_in", "covering",
                                                              "tests_sha")}
    for mutant in merged.values():
        _merge_cells(mutant)
    return sorted(merged.values(), key=lambda m: (m["file"], m["line"], m["id"]))


def _merge_cells(mutant: dict) -> None:
    cells = list(mutant["groups"].values())
    classes = {c["class"] for c in cells}
    mutant["class"] = next(c for c in MERGE_ORDER if c in classes)
    killing = [c for c in cells if c["class"] == "killed"]
    mutant["killed_by"] = sorted({t for c in killing for t in c["killed_by"]}, key=id_order)
    mutant["infra_in"] = sorted({t for c in cells for t in c["infra_in"]} - set(mutant["killed_by"]),
                                key=id_order)
    seen = [c["covering"] for c in cells if c["covering"] is not None]
    mutant["covering"] = sorted({t for c in seen for t in c}, key=id_order) if seen else None
    mutant.pop("covering_note", None)
    if len(seen) < len(cells):
        mutant["covering_note"] = OUT_OF_PROCESS_NOTE


# ---------------------------------------------------------------- sessions and the cache


@dataclass
class Session:
    """One Gremlins run: its exit code (None when cut short), its fresh report (None unless the run
    completed and mutated), and whether Gremlins skipped mutation because an unmutated test failed."""

    exit_code: int | None
    report: dict | None
    output: str
    skipped: bool = False


def _cache_rows(project: Path) -> sqlite3.Connection | None:
    path = project / CACHE_DB
    return sqlite3.connect(path) if path.is_file() else None


def purge_errors(project: Path) -> int:
    """Delete every cached `error` entry, so gremlins poisoned by an interruption rerun (F13)."""
    db = _cache_rows(project)
    if db is None:
        return 0
    with db:
        doomed = [key for key, row in db.execute("SELECT cache_key, result_json FROM results")
                  if json.loads(row).get("status") == "error"]
        db.executemany("DELETE FROM results WHERE cache_key = ?", [(k,) for k in doomed])
    db.close()
    return len(doomed)


def forget_gremlins(project: Path, gremlin_ids: list[str]) -> int:
    """Delete one gremlin's cache entries (key prefix `<id>:`), so its next session reruns it."""
    db = _cache_rows(project)
    if db is None:
        return 0
    with db:
        removed = sum(db.execute("DELETE FROM results WHERE substr(cache_key, 1, ?) = ?",
                                 (len(g) + 1, f"{g}:")).rowcount for g in gremlin_ids)
    db.close()
    return removed


def session_command(python: str, project: Path, group: Group, targets: str, workers: int,
                    clear_cache: bool, cache: bool = True, *, mutant_limit: int, coverage_limit: int) -> list[str]:
    """`cache=False` for a session over a subset of the group's nodes: Gremlins keys its cache on
    the selected test files, not nodes (cache/incremental.py `_build_cache_key`), so a subset
    session would store results that a full session of the same files later reads as its own.
    The limits are measured (ptm_mutation.session_limits); an in-process group's
    coverage pre-scan is sharded over the session's own workers, so each mutant runs only its
    covering tests instead of every node."""
    command = [python, "-m", "pytest", "-p", "no:cacheprovider", f"--rootdir={project}", *group.nodes,
               "--gremlins", f"--gremlin-targets={targets}", "--gremlin-report=json",
               *(["--gremlin-cache"] if cache else []), f"--gremlin-workers={workers}",
               f"--gremlin-mutant-timeout={mutant_limit}"]
    if group.in_process:
        command += [f"--gremlin-coverage-timeout={coverage_limit}", f"--gremlin-prescan-workers={workers}"]
    else:
        command.append("--gremlin-no-coverage-filter")  # coverage cannot see a subprocess's code
    if clear_cache:
        command.append("--gremlin-clear-cache")
    return command


class OrderProbeFailure(Exception):
    """The project's pytest could not say which plugins it loads: never a guessed test order."""


def randomly_loaded(python: str, project: Path) -> bool:
    """Whether the project's own pytest loads pytest-randomly (installed and not disabled by its
    configuration, such as an addopts `-p no:randomly`): only then does it list `--randomly-seed`."""
    command = [python, "-m", "pytest", "--help", "-p", "no:cacheprovider", f"--rootdir={project}"]
    try:
        done = subprocess.run(command, cwd=project, capture_output=True, text=True, timeout=ORDER_PROBE_TIMEOUT,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OrderProbeFailure(str(exc)) from exc
    if done.returncode != 0:
        raise OrderProbeFailure(f"`pytest --help` exited {done.returncode}: {done.stderr[-600:]}")
    return RANDOMLY_SEED in done.stdout


def order_option(test_order: dict) -> str:
    """The pytest option that fixes the order: the recorded seed while pytest-randomly is loaded,
    else `-p no:randomly`, which pytest accepts for a plugin it does not have."""
    return f"{RANDOMLY_SEED}={test_order['seed']}" if test_order["plugin"] == "randomly" else "-p no:randomly"


def session_env(store: Path, test_order: dict) -> dict[str, str]:
    """The kill guard and the pinned test order in every process of a session (§5.1 fact 1): the
    Gremlins parent, its pre-scan shards, gremlin subprocesses and unmutated runs all inherit them."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(SCRIPTS), env.get("PYTHONPATH")]))
    env["PYTEST_ADDOPTS"] = " ".join(filter(None, [env.get("PYTEST_ADDOPTS"), "-p ptm_kill_guard",
                                                   order_option(test_order)]))
    env["PTM_KILL_LOG"] = str(store)
    return env


def session_idle_limit(mutant_limit: int) -> int:
    """Seconds a session may go without progress before it is cut short: a fixed session cap cut
    WC-2's valid sessions at the same queue position every hour (diagnosis 2026-12-13)."""
    return IDLE_FACTOR * mutant_limit


def prescan_of(output: str, in_process: bool) -> str:
    """`off` for an out-of-process group (no pre-scan is asked for), `disabled` when Gremlins says
    the pre-scan timed out, could not start or was cut short, else `used`."""
    if not in_process:
        return "off"
    return "disabled" if PRESCAN_DISABLED in output else "used"


def _progress(store: Path, output: Path) -> tuple[float, float, int]:
    """What changes while a session works: the newest kill log, the kill guard's heartbeat (every
    finished test in any of the session's processes) and the session's output size."""
    logs = [p.stat().st_mtime for p in store.glob("*.json")]
    beat = store / HEARTBEAT
    return (max(logs, default=0.0), beat.stat().st_mtime if beat.is_file() else 0.0,
            output.stat().st_size if output.is_file() else 0)


class SessionKillFailure(Exception):
    """A session cut short was still running KILL_WAIT_SECONDS after its process-tree kill."""


def _kill_tree(process: subprocess.Popen) -> None:
    """End the session and every worker it started, then wait for it, at most KILL_WAIT_SECONDS; a
    lone kill left a gremlin's test running. A session that already ended leaves nothing to kill.
    Raises SessionKillFailure, naming what the kill reported, when the session outlives the wait."""
    if sys.platform == "win32":
        # errors="replace": taskkill writes the OEM code page, which a localized Windows fills with
        # bytes the ANSI decode rejects; the report is only quoted, so a lossy decode is enough.
        done = subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True,
                              text=True, errors="replace", stdin=subprocess.DEVNULL)  # non-zero if already ended
        kill_report = f"taskkill exited {done.returncode}: {(done.stderr or done.stdout).strip()[-300:]}"
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        kill_report = "its process group was sent SIGKILL"
    try:
        process.wait(timeout=KILL_WAIT_SECONDS)
    except subprocess.TimeoutExpired:
        raise SessionKillFailure(f"session process {process.pid} was still running {KILL_WAIT_SECONDS}s "
                                 f"after its process-tree kill ({kill_report})") from None


def run_session(command: list[str], project: Path, store: Path, output: Path, *, idle_limit: int,
                test_order: dict) -> Session:
    """Run one session after removing the stale report (F9); a report counts only after exit 0 or 1.
    Its output streams into `output` as it runs, kept whatever the end. The session is cut short only
    after `idle_limit` seconds without progress, and the cut is noted at the end of `output`."""
    report = project / REPORT
    report.unlink(missing_ok=True)
    store.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as sink:
        process = subprocess.Popen(command, cwd=project, env=session_env(store, test_order), stdout=sink,
                                   stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL,
                                   start_new_session=sys.platform != "win32")
        cut = _wait_for_progress(process, store, output, idle_limit)
    if cut:
        with output.open("a", encoding="utf-8") as sink:
            sink.write(f"\ncut short after {idle_limit}s with no progress\n")
        return Session(None, None, output.read_text(encoding="utf-8", errors="replace"))
    text = output.read_text(encoding="utf-8", errors="replace")
    if process.returncode == 1 and SKIPPED in text:
        return Session(1, None, text, skipped=True)
    complete = process.returncode in (0, 1) and report.is_file()
    return Session(process.returncode, json.loads(report.read_text(encoding="utf-8")) if complete else None,
                   text)


def _wait_for_progress(process: subprocess.Popen, store: Path, output: Path, idle_limit: int) -> bool:
    """Wait for the session's exit; True when it went `idle_limit` seconds without progress and its
    process tree was killed (SessionKillFailure when the kill did not end it)."""
    seen, quiet_since = _progress(store, output), time.monotonic()
    while process.poll() is None:
        time.sleep(POLL_SECONDS)
        now = _progress(store, output)
        if now != seen:
            seen, quiet_since = now, time.monotonic()
        elif time.monotonic() - quiet_since > idle_limit:
            _kill_tree(process)
            return True
    return False
