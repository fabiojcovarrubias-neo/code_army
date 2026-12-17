"""Green runs of an execute-testing-forces run: every test passes on the real code, repeatedly.

INTENT: Decide from real pytest runs, never from an agent's word, whether each contract test is green on the
    production code, and record per test which files its green result depends on.
OWNS: How one test is run, repeated, timed, ordered, keyed and measured under coverage: the production-code
    digest and its source roots; the project's test roots; the worker count W (CPU, jobs, memory; no fixed
    ceiling); which tests are state-free; the repeat copies, the per-test runs through pass 1's scheduler and
    each test's slowest copy (state `plain_seconds`); every pytest command's pinned order (state
    `checkpoint_order`); the suite's cases, case seconds and how its limit is sized (reading state
    `suite_limit_hit`; SuiteTimeout carries the limit passed); one run's junit outcome; the measured copy (copy 1
    under coverage with the test's own context, validated before ptm_depmap.py publishes it); the suite under
    coverage for timing only: its batch plan (the only consumer of the CPU load, which ptm_load.py reads; batch
    count N from parallel-safe tests, idle CPUs and free memory), its concurrent batches in measure/suite/<k> and
    the merged junit report; the combine of the current per-test artifacts into coverage.json; dependency maps
    and keys; reached lines (stamp: ptm_checkpoint.py).
INPUTS: A run (ptm_run.Run): its project, interpreter, contract tests, state `contract_sha256`, `deps` and
    `memory_per_worker`; the project's files.
OUTPUTS: Per-test outcomes; dependency files and keys; `coverage.json`;
    reached lines; EnvironmentFailure when a run cannot execute (PerTestFailure carries the tests
    whose copies all finished, SuiteTimeout the suite's limit) or when suite_plan cannot read the CPU load; GateError when the order probe fails or
    reached lines are asked of coverage not shown to be of that code.
INVARIANTS: Only a state-free test's copies overlap each other; no test overlaps a `serial_with` partner; a
    test with no determined PARALLEL setting, or isolation `none` with a resource, runs alone. Every pytest
    command passes `--rootdir=<project>` and a fixed order as an argument, never through the environment:
    `--randomly-seed` while the project loads pytest-randomly (the suite and INIT's run the base seed, copy
    n base+n), else `-p no:randomly`. The code digest covers every non-test `.py` file under the source roots
    and nothing under a hidden folder or `site-packages`. The suite runs the contract nodes it is given, by
    file and `PTM_SUITE_NODES`, so a file that fails to collect in the suite never stops the other files.
    The suite's N batches start at once, each in the base seed's order; its serial tests (ptm_gremlins'
    `serial-*` groups) run in one process after every batch ran its tests, overlapping nothing; every suite
    process is given every contract test file; suite.xml is replaced only after every suite process
    succeeded. A test's lines and deps come only from its own isolated measurement, so they are the same for
    every batch count N, import- and collection-time lines included; suite coverage data is never combined
    (schema D23, which closes D21-R1). A measured copy that passed but left missing, corrupt or another
    context's data is an EnvironmentFailure (any recorded junit outcome is the test's verdict, SESSION_RULINGS
    §9); valid data with no line gives empty lines; only a passing copy publishes; plain_seconds never counts the measured copy; PTM_SUITE_NODES reaches only suite processes.
    The test-time-only line filter (lines_by_test `test_time`) serves reporting alone, never deps.
    Reached lines are served only for the code digest the coverage stamp records, and only while
    coverage.json still has the stamped digest. State is saved only from the caller's thread.
ASSUMES: The test roots are what pytest itself resolved at INIT (state `testpaths`, written by ptm_contexts.py).
    This module runs under the skill's own interpreter, which may lack coverage: coverage data is read
    through the project interpreter's `coverage json --show-contexts`, except that check_measurement reads
    a measured copy's contexts straight from coverage 7.x's SQLite data file (table `context`, labels
    `static|dynamic`), read-only.
EXCLUDES: Which tests a checkpoint runs or reuses, when its suite runs, its record, green keys and INCREMENTAL
    selection (ptm_checkpoint.py); phases and caps (ptm_run.py, ptm_loop.py); diagnosis (DIAGNOSIS agents);
    mutants and MUTATION's order (ptm_gremlins.py, ptm_mutation.py); the project's pytest-timeout, which ptm
    reports and never changes.
DEPENDS_ON: tf_tests_phase.py (run_red_checks, available_memory, size_workers, support_files), tf_code_checks.py
    (run_pytest_node, pytest_node_command, RED_TIMEOUT), ptm_depmap.py (artifact_context, current_artifact,
    publish_artifact, staging_path), tf_formats.py, tf_loop.py; ptm_contexts.py, ptm_imports.py, ptm_gremlins.py (base_node, group_key,
    _parallel_determined, randomly_loaded, OrderProbeFailure, RANDOMLY_SEED, TIMEOUT_FACTOR), ptm_load.py (cpu_reading,
    LOAD_UNMEASURED), ptm_loop.py (fail).
SOURCE_OF_TRUTH: design §2 "Production-code digest", §2.2, §2.8, §4 "Worker count" and "Running tests";
    references/schema.md D11 (reached lines, requester decision of 2026-12-08 after live run split-bill-1),
    D23 (per-test isolated attribution, the human's approval of 2026-12-15);
    ISSUES C1 (WP-mut M1), C3 (G-10), C5, R3 (G-26), R5 (G-9); WP-batch spec_1 §2 (the suite in batches,
    the human's "never in sequence" and "take into account the CPU size and usage").
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING

from ptm_gremlins import (
    RANDOMLY_SEED,
    TIMEOUT_FACTOR,
    OrderProbeFailure,
    _parallel_determined,
    base_node,
    group_key,
    randomly_loaded,
)
from ptm_depmap import CONTEXT_PREFIX, artifact_context, current_artifact, publish_artifact, staging_path
from ptm_load import LOAD_UNMEASURED, cpu_reading
from ptm_loop import fail
from tf_code_checks import RED_TIMEOUT, pytest_node_command, run_pytest_node
from tf_formats import PYTEST_FILE
from tf_loop import sha256_file
from tf_tests_phase import available_memory, run_red_checks, size_workers, support_files

if TYPE_CHECKING:
    from ptm_run import Run

REPEATS = 3  # green runs per test
MEASURED_COPY = 1  # the copy run under coverage (schema D23); plain seconds come from the others
SUITE_NODES = "PTM_SUITE_NODES"  # the suite's node list (ptm_contexts): set for suite processes only
# The most workers a pool may ask for; memory bounds it further (worker_count). One per CPU, no fixed
# ceiling: the user's ruling of 2026-12-14 (ISSUES C5). ptm_mutation imports the name.
MAX_WORKERS = os.cpu_count() or 1
MEMORY_FLOOR = 200 * 2**20  # twice the largest pytest process sampled in a 4-worker session (F23)
SUITE_TIMEOUT = 1800  # floor, in seconds, of the single-process suite checkpoint's limit
# pytest exit codes that mean the session did not run its tests: interrupted, internal error,
# usage error. Exit 0, 1 (failures) and 5 (nothing collected) leave per-test outcomes to judge.
SUITE_NOT_RUN = (2, 3, 4)
COVERAGE_REPORT_TIMEOUT = 600  # seconds for `coverage json` over the checkpoint's data
COVERAGE_REPORT = "coverage.json"  # the last checkpoint's line contexts, named by state `coverage`
MEASURED_KEY = "ptm_measured"  # a line-context report's combined contexts (line_contexts)
SCRIPTS = Path(__file__).resolve().parent
OUTPUT_TAIL = 4000  # characters of a failure text kept in a checkpoint record
# pytest-timeout's thread method (the only one on Windows) prints this and ends the whole process
# with os._exit(1), writing no junit report (pytest_timeout.py timeout_timer).
PYTEST_TIMEOUT_MARK = re.compile(r"\+{3,} Timeout \+{3,}")
JUNIT_COUNTS = ("tests", "failures", "errors", "skipped")  # summed by _merge_junit


class EnvironmentFailure(Exception):
    """A run could not execute (no junit report, a crash, a timeout): never a test verdict."""


class PerTestFailure(EnvironmentFailure):
    """Per-test runs that could not all execute; `finished` holds each test whose copies all ran."""

    def __init__(self, message: str, finished: dict[str, list[str]]) -> None:
        super().__init__(message)
        self.finished = finished


class SuiteTimeout(EnvironmentFailure):
    """The suite checkpoint passed its limit `limit` (seconds)."""

    def __init__(self, message: str, limit: int) -> None:
        super().__init__(message)
        self.limit = limit


# ---------------------------------------------------------------- project files


def is_test_file(project: Path, testpaths: list[str], path: Path) -> bool:
    """pass 1's PYTEST_FILE names, or any file under the test roots pytest resolved."""
    if PYTEST_FILE.fullmatch(path.name):
        return True
    return any(path.is_relative_to(project / root) for root in testpaths)


def source_roots(project: Path, stub_paths: set[str]) -> list[Path]:
    """Each stub's top-level package folder; a stub in no package is its own root."""
    roots = set()
    for rel in stub_paths:
        stub = project / rel
        folder, top = stub.parent, None
        while folder != project and (folder / "__init__.py").is_file():
            top, folder = folder, folder.parent
        roots.add(top or stub)
    return sorted(roots)


def _excluded(path: Path, root: Path) -> bool:
    parts = path.relative_to(root).parts if path != root else ()
    return any(p.startswith(".") or p == "site-packages" for p in parts)


def code_files(project: Path, stub_paths: set[str], testpaths: list[str]) -> list[Path]:
    files = set()
    for root in source_roots(project, stub_paths):
        found = [root] if root.is_file() else root.rglob("*.py")
        files |= {f for f in found if not _excluded(f, root) and not is_test_file(project, testpaths, f)}
    return sorted(files)


def digest_of(project: Path, files: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(files):
        rel = path.relative_to(project).as_posix()
        digest.update(f"{rel}\0{sha256_file(path) if path.is_file() else '-'}\0".encode())
    return digest.hexdigest()


def production_files(run: Run) -> list[Path]:
    """The run's production code: every file the code digest covers."""
    stubs = {s["path"] for t in run.tests() for s in t.get("stubs", [])}
    return code_files(run.project, stubs, run.state["testpaths"])


def code_digest(run: Run) -> str:
    return digest_of(run.project, production_files(run))


# ---------------------------------------------------------------- order


def checkpoint_order(run: Run) -> dict:
    """State `checkpoint_order`, probed once per run on first need: pytest-randomly's base seed from
    the contract digest (known before INIT measures anything), or no plugin (ISSUES R3). A failed
    probe is refused, never guessed. Call it from the run's own thread before any pool starts."""
    if "checkpoint_order" not in run.state:
        try:
            loaded = randomly_loaded(run.state["python"], run.project)
        except OrderProbeFailure as exc:
            fail(run, f"the project's pytest could not say whether it loads pytest-randomly: {exc}")
        seed = int(run.state["contract_sha256"][:8], 16)
        run.state["checkpoint_order"] = {"plugin": "randomly", "seed": seed} if loaded else {"plugin": None, "seed": None}
        run.save()
    return run.state["checkpoint_order"]


def copy_seed(run: Run, copy: int) -> int | None:
    """Copy n's seed (base + n); copy 0 is the suite's and INIT's; None without the plugin."""
    order = checkpoint_order(run)
    return None if order["plugin"] is None else (order["seed"] + copy) % 2**32


def order_args(run: Run, copy: int) -> tuple[str, ...]:
    seed = copy_seed(run, copy)
    return ("-p", "no:randomly") if seed is None else (f"{RANDOMLY_SEED}={seed}",)


def copy_order(run: Run) -> dict:
    """The order a test's REPEATS copies run in, as records keep it."""
    return {"plugin": checkpoint_order(run)["plugin"], "copy_seeds": [copy_seed(run, n) for n in range(1, REPEATS + 1)]}


# ---------------------------------------------------------------- one run


def outcome_of(report: Path) -> dict[str, str]:
    """Per junit case (`classname::name`): passed, failed, error or skipped."""
    outcomes = {}
    for case in ET.parse(report).getroot().iter("testcase"):
        kind = next((k for k in ("error", "failure", "skipped") if case.find(k) is not None), None)
        outcomes[f"{case.get('classname')}::{case.get('name')}"] = {
            None: "passed", "failure": "failed", "error": "error", "skipped": "skipped"}[kind]
    return outcomes


def _junit_id(test: dict) -> tuple[str, str]:
    """The junit classname and function name of a contract test's cases."""
    module = test["test_file"][:-3].replace("/", ".")
    *classes, function = test["test_name"].split("::")
    return ".".join([module, *classes]), function


def node_outcome(test: dict, cases: dict[str, str]) -> str:
    """One test's outcome over its cases; `missing` when pytest collected none of them."""
    classname, function = _junit_id(test)
    mine = [o for key, o in cases.items()
            if key.rsplit("::", 1)[0] == classname and base_node(key.rsplit("::", 1)[1]) == function]
    if not mine:
        return "missing"
    return next((o for o in ("error", "failed", "skipped") if o in mine), "passed")


def run_once(run: Run, test: dict, extra: tuple[str, ...] = (), env: dict | None = None,
             failures: dict[str, str] | None = None, copy: int = 0, measure: Path | None = None) -> str:
    """One run of one test in copy `copy`'s order, in `env` (plain_env when None) never carrying
    PTM_SUITE_NODES, under coverage into the data file `measure` when given (measured_command, plugin_env);
    when it is not green, its failure text goes into `failures` (by test id), so an agent
    diagnosing it reads the recorded text instead of running it. EnvironmentFailure when it could not run,
    and when a measured copy that passed left no valid data of its own context (SESSION_RULINGS §7-§8.4: a
    copy with a junit outcome other than passed is the test's verdict)."""
    node = f"{test['test_file']}::{test['test_name']}"
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.xml"
        options = ("--rootdir", str(run.project), *extra, *order_args(run, copy))
        try:
            if measure is None:
                child = plain_env() if env is None else {k: v for k, v in env.items() if k != SUITE_NODES}
                done = run_pytest_node(run.state["python"], run.project, node, report, RED_TIMEOUT, options, child)
            else:
                measure.parent.mkdir(parents=True, exist_ok=True)
                measure.unlink(missing_ok=True)
                done = subprocess.run(measured_command(run, test, measure, report, options), cwd=run.project,
                                      capture_output=True, text=True, timeout=RED_TIMEOUT, stdin=subprocess.DEVNULL,
                                      env=plugin_env())
        except subprocess.TimeoutExpired as exc:
            raise EnvironmentFailure(f"{test['id']}: pytest did not finish within {RED_TIMEOUT}s") from exc
        if not report.is_file():
            raise EnvironmentFailure(f"{test['id']}: pytest wrote no report (exit {done.returncode}): "
                                     f"{done.stdout[-600:]}{done.stderr[-600:]}")
        outcome = node_outcome(test, outcome_of(report))
        if measure is not None and outcome == "passed":  # a copy that did not pass is its verdict (SESSION_RULINGS §7)
            check_measurement(test, measure)
        if failures is not None and outcome != "passed":
            failures.setdefault(test["id"], failure_text(report) or done.stdout[-OUTPUT_TAIL:])
        return outcome


def failure_text(report: Path, test: dict | None = None) -> str:
    """The failure and error texts of a junit report's cases (only `test`'s cases when given), in
    report order."""
    classname, function = _junit_id(test) if test else (None, None)
    texts = [element.text or "" for case in ET.parse(report).getroot().iter("testcase")
             if test is None or case.get("classname") == classname and base_node(case.get("name", "")) == function
             for element in case if element.tag in ("failure", "error")]
    return "\n".join(texts)


def measured_command(run: Run, test: dict, data: Path, report: Path, options: tuple[str, ...]) -> list[str]:
    """The measured copy's command: testing-forces' own per-test pytest command (pytest_node_command,
    unchanged) under `coverage run` with the run's rc file, the test's static context and its own data
    file, with this skill's context plugins (BUILD_SPEC_4 M2)."""
    node = f"{test['test_file']}::{test['test_name']}"
    pytest_part = pytest_node_command(run.state["python"], node, report,
                                      ("-p", "ptm_contexts", "-p", "ptm_imports", *options))[1:]
    return [run.state["python"], "-m", "coverage", "run", f"--rcfile={run.folder / 'coverage.rc'}",
            f"--context={artifact_context(test)}", f"--data-file={data}", *pytest_part]


def check_measurement(test: dict, data: Path) -> None:
    """EnvironmentFailure unless `data` is a readable coverage data file whose contexts are the test's own:
    missing, unreadable, without coverage's `context` table, or holding only another context's lines. A
    valid file with no context at all is a measurement that ran no in-scope line (audit 3 §(d)2, SESSION_RULINGS
    §9): its lines are empty, never a refusal. Read with sqlite3: coverage 7.18 keeps its data in SQLite,
    contexts in table `context` as `static|dynamic`; this module's interpreter may lack coverage itself."""
    token = artifact_context(test)
    try:
        with closing(sqlite3.connect(f"file:{data.as_posix()}?mode=ro", uri=True)) as db:
            labels = [row[0] for row in db.execute("select context from context")]
    except sqlite3.Error as exc:
        raise EnvironmentFailure(f"{test['id']}: its measured run left no readable coverage data ({exc})") from exc
    if labels and not any(label.split("|", 1)[0] == token for label in labels):
        raise EnvironmentFailure(f"{test['id']}: its measured run recorded no line under its own context")


def plain_env(**extra: str) -> dict[str, str]:
    """The project's environment for a pytest process, without the suite's node list: a per-test run gets
    PTM_SUITE_NODES only if the caller names it (the suite does)."""
    return {k: v for k, v in os.environ.items() if k != SUITE_NODES} | extra


def plugin_env(**extra: str) -> dict[str, str]:
    """plain_env with this skill's plugins importable."""
    env = plain_env()
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(SCRIPTS), env.get("PYTHONPATH")]))
    return env | extra


# ---------------------------------------------------------------- repeated runs


def determined_parallel(test: dict) -> dict | None:
    """The test's PARALLEL setting when someone established it; None otherwise (no setting, or a
    lean-tests/1 row its evaluation did not determine: ptm_gremlins' one rule, ISSUES R4)."""
    parallel = test.get("forces", {}).get("parallel")
    return parallel if parallel is not None and _parallel_determined(test, parallel) else None


def state_free(test: dict) -> bool:
    """A determined setting with isolation `none`, no resource and no serial partner: nothing the
    test touches outlives its own process, so its copies may run at once (ISSUES C3, G-10)."""
    parallel = determined_parallel(test)
    return (parallel is not None and parallel.get("isolation") == "none" and not parallel.get("resources")
            and not parallel.get("serial_with"))


def repeat_copies(tests: list[dict], repeats: int = REPEATS) -> list[dict]:
    """`T1#1..T1#n` per test. A state-free test's copies may overlap each other; any other test's copy
    is serial with its siblings and every copy of its partners; an undetermined test's copies run alone."""
    def copies(test_id: str) -> list[str]:
        return [f"{test_id}#{n}" for n in range(1, repeats + 1)]

    out = []
    for test in tests:
        parallel = determined_parallel(test)
        free = state_free(test)
        for copy_id in copies(test["id"]):
            entry = {"id": copy_id, "forces": {}}
            if parallel is not None:
                partners = [c for other in parallel.get("serial_with", []) for c in copies(other)]
                siblings = [] if free else [c for c in copies(test["id"]) if c != copy_id]
                entry["forces"]["parallel"] = dict(parallel, serial_with=siblings + partners)
            out.append(entry)
    return out


def worker_count(jobs: int, memory_per_worker: int) -> int:
    """W (§4) from CPUs, jobs and free memory, no fixed ceiling; CPUs and jobs alone where memory is unmeasurable."""
    return size_workers(jobs, memory_per_worker, available_memory())


def per_test_runs(run: Run, tests: list[dict], failures: dict[str, str] | None = None,
                  workers: int | None = None) -> dict[str, list[str]]:
    """Every test REPEATS times, each in its own process, copy n in its own pinned order, all copies in
    one scheduler call on `workers` (sized here when None); copy MEASURED_COPY runs under coverage into
    the test's staging file (schema D23); the first failure text of each non-green test goes into
    `failures`; each test's slowest unmeasured copy, contended as a mutant's run is (the W-worker pool),
    goes into state `plain_seconds`. Raises PerTestFailure when a copy could not execute or measure."""
    by_id = {t["id"]: t for t in tests}
    copies = repeat_copies(tests)
    outcomes: dict[str, str] = {}
    seconds: dict[str, float] = {}
    checkpoint_order(run)  # probed here, in the run's thread, before the pool reads it
    write_coverage_rc(run)
    production = [f.relative_to(run.project).as_posix() for f in production_files(run)]

    def check(copy_id: str) -> list[str]:
        test_id, copy = copy_id.split("#")
        test = by_id[test_id]
        measure = staging_path(run.folder, test) if int(copy) == MEASURED_COPY else None
        started = time.monotonic()  # the whole pytest process, start-up included: the safe direction
        try:
            outcomes[copy_id] = run_once(run, test, failures=failures, copy=int(copy), measure=measure)
        except EnvironmentFailure as exc:
            return [str(exc)]
        if measure is None:  # coverage slows the measured copy: never a plain run's time
            seconds[copy_id] = time.monotonic() - started
        elif outcomes[copy_id] != "passed":  # a red test has no measurement: its lines stay unknown
            measure.unlink(missing_ok=True)
        else:  # validated: published at once, so a kept or adopted run carries its measurement; current
            # only while the test file, its conftests, its support modules, its recorded dependency files
            # and the code are as measured
            publish_artifact(run.folder, run.project, test, measure, [
                test["test_file"], *_conftests(run.project, test["test_file"]),
                *support_files(run.project, test["test_file"]), *run.state.get("deps", {}).get(test["id"], []),
                *production])
        return []

    errors = run_red_checks(copies, check, workers or worker_count(len(copies), run.state["memory_per_worker"]))
    # Saved before any error is raised: a gate may measure a test no checkpoint ran (M1.1).
    plain = [n for n in range(1, REPEATS + 1) if n != MEASURED_COPY]
    timed = {t["id"]: [seconds.get(f"{t['id']}#{n}") for n in plain] for t in tests}
    if slowest := {test_id: round(max(times), 3) for test_id, times in timed.items() if None not in times}:
        run.state.setdefault("plain_seconds", {}).update(slowest)
        run.save()
    finished = {t["id"]: [outcomes[f"{t['id']}#{n}"] for n in range(1, REPEATS + 1)] for t in tests
                if all(f"{t['id']}#{n}" in outcomes for n in range(1, REPEATS + 1))}
    if errors:
        raise PerTestFailure("\n".join(errors), finished)
    return finished


# ---------------------------------------------------------------- suite checkpoint and dependencies


def write_coverage_rc(run: Run) -> Path:
    """The run's coverage.rc (source roots and test roots), written only when its text differs: a run's
    text is fixed, so once the checkpoint's own thread wrote it, a concurrent caller never rewrites a file
    a running coverage process reads."""
    stubs = {s["path"] for t in run.tests() for s in t.get("stubs", [])}
    roots = [r if r.is_dir() else r.parent for r in source_roots(run.project, stubs)]
    roots += [run.project / p for p in run.state["testpaths"]]
    rc, text = run.folder / "coverage.rc", "[run]\nsource =\n" + "".join(f"    {r.as_posix()}\n" for r in roots)
    if not rc.is_file() or rc.read_text(encoding="utf-8") != text:
        rc.write_text(text, encoding="utf-8")
    return rc


def suite_cases(run: Run, tests: list[dict]) -> list[tuple[str, float]] | None:
    """Each case of the given tests in the last suite checkpoint (`suite.xml`, under coverage), in report
    order: its test id and seconds; None before any checkpoint wrote one."""
    report = run.folder / "suite.xml"
    if not report.is_file():
        return None
    ids = {_junit_id(t): t["id"] for t in tests}
    cases = [(ids.get((case.get("classname"), base_node(case.get("name") or ""))), float(case.get("time") or 0))
             for case in ET.parse(report).getroot().iter("testcase")]
    return [(test_id, seconds) for test_id, seconds in cases if test_id is not None]


def suite_case_seconds(run: Run, tests: list[dict]) -> dict[str, float] | None:
    """Per given test id, its case seconds, parametrized cases summed and a test with no case absent."""
    if (cases := suite_cases(run, tests)) is None:
        return None
    seconds: dict[str, float] = {}
    for test_id, case_seconds in cases:
        seconds[test_id] = seconds.get(test_id, 0.0) + case_seconds
    return seconds


def suite_seconds(run: Run, tests: list[dict]) -> float | None:
    return None if (seconds := suite_case_seconds(run, tests)) is None else sum(seconds.values())


def checkpoint_timeout(run: Run) -> int:
    """The suite checkpoint's limit: TIMEOUT_FACTOR x the last checkpoint's measured suite, never
    below SUITE_TIMEOUT (WC-2's first checkpoint used 91% of a fixed 1800 s, 2026-12-13); after a suite
    that passed its limit (state `suite_limit_hit`), never below TIMEOUT_FACTOR x that limit: a
    timed-out suite leaves no suite.xml to measure, so the limit is raised, never lowered."""
    measured = suite_seconds(run, run.tests())
    limit = max(SUITE_TIMEOUT, math.ceil(TIMEOUT_FACTOR * measured)) if measured else SUITE_TIMEOUT
    hit = run.state.get("suite_limit_hit")
    return max(limit, math.ceil(TIMEOUT_FACTOR * hit)) if hit else limit


def batch_count(parallel_safe: int, memory_per_worker: int, free_memory: int | None, cpus: int,
                busy: float | None, cap: int | None = None) -> int:
    """N suite batches: one per parallel-safe test, idle CPU and worker's worth of free memory, at most `cap`,
    never under 2 when two or more tests are parallel-safe (schema D22, so above a cap of 1); from CPUs, jobs
    and memory alone when the load is unknown (busy None)."""
    idle = cpus if busy is None else max(1, round(cpus - busy))
    sized = min(size_workers(parallel_safe, memory_per_worker, free_memory), idle, cap or idle)
    return max(min(2, parallel_safe) or 1, sized)


def suite_plan(run: Run, tests: list[dict], cap: int | None = None) -> dict:
    """The suite's batches, read from the machine now: the parallel-safe tests (ptm_gremlins.group_key)
    round-robin in contract order over N batches (at most `cap`, never under D22's floor) and the serial tests, which run alone after
    them; N = 1 is one batch of every test. `inputs` is what N was sized from (state `suite_batches`)."""
    safe = [t["id"] for t in tests if group_key(t).startswith("safe")]
    serial = [t["id"] for t in tests if t["id"] not in safe]
    try:
        (cpus, busy), free = cpu_reading(), available_memory()
    except (OSError, ValueError) as exc:  # counters that exist but cannot be read: refused, never guessed
        raise EnvironmentFailure(f"the CPU load could not be read: {exc}") from exc
    if busy is None:
        print(f"Notice: {LOAD_UNMEASURED}.", flush=True)
    count = batch_count(len(safe), run.state["memory_per_worker"], free, cpus, busy, cap)
    inputs = {"batches": count, "cpus": cpus, "busy_cpus": None if busy is None else round(busy, 2),
              "free_memory": free, "memory_per_worker": run.state["memory_per_worker"],
              "parallel_safe": len(safe), "serial": len(serial)}
    if count == 1:
        return {"batches": [[t["id"] for t in tests]], "serial": [], "inputs": inputs}
    return {"batches": [safe[k::count] for k in range(count)], "serial": serial, "inputs": inputs}


def suite_checkpoint(run: Run, tests: list[dict], plan: dict) -> dict[str, str]:
    """The suite under coverage (timing only: its data is never attribution, schema D23), in the base seed's
    order: `plan`'s batches all at once, then its serial tests alone in one more process (suite_plan). One
    batch is one process writing coverage.data and suite.xml itself; more write theirs under measure/suite/<k>
    and their reports are merged into suite.xml only once every process ran its tests, so a failed checkpoint
    leaves no suite.xml. Per-test suite outcomes; writes no state, so it may run beside the per-test runs."""
    limit = checkpoint_timeout(run)  # read before this checkpoint replaces suite.xml
    rc, data, report = write_coverage_rc(run), run.folder / "coverage.data", run.folder / "suite.xml"
    data.unlink(missing_ok=True)
    report.unlink(missing_ok=True)
    if len(plan["batches"]) == 1 and not plan["serial"]:
        _suite_process(run, rc, limit, tests, run.folder, "")
    else:
        _batched_suite(run, rc, limit, tests, plan)
    cases = outcome_of(report)
    return {t["id"]: node_outcome(t, cases) for t in tests}


def _batched_suite(run: Run, rc: Path, limit: int, tests: list[dict], plan: dict) -> None:
    """Every batch at once, each under `limit`, its data, report and node list in measure/suite/<k>; the
    serial process only after every batch ran its tests; then suite.xml (merged) moved into place. The
    suite's coverage data stays where it is: timing only, never combined, never attribution (schema D23).
    A timeout in any batch is the suite's timeout; otherwise the first batch that did not run its tests is
    named."""
    by_id, folder = {t["id"]: t for t in tests}, run.folder / "measure" / "suite"
    with ThreadPoolExecutor(max_workers=len(plan["batches"])) as pool:
        batches = [pool.submit(_suite_process, run, rc, limit, [by_id[i] for i in ids], folder / str(k), f" (batch {k})")
                   for k, ids in enumerate(plan["batches"], 1)]
    if failed := [f.exception() for f in batches if f.exception() is not None]:
        raise next((e for e in failed if isinstance(e, SuiteTimeout)), failed[0])
    ran = [f.result() for f in batches]
    if plan["serial"]:
        ran.append(_suite_process(run, rc, limit, [by_id[i] for i in plan["serial"]], folder / "serial",
                                  " (serial tests)"))
    merged = _merge_junit([r for _, r in ran], folder / "merged.xml")
    os.replace(merged, run.folder / "suite.xml")


def _suite_process(run: Run, rc: Path, limit: int, tests: list[dict], folder: Path, label: str) -> tuple[Path, Path]:
    """One pytest process over the given nodes under coverage, writing `folder`'s coverage.data, suite.xml
    and suite_nodes.txt: their paths. SuiteTimeout past `limit`; EnvironmentFailure when it did not run its
    tests, naming pytest-timeout when this process's own output shows it ended the process."""
    folder.mkdir(parents=True, exist_ok=True)
    data, report, nodes = folder / "coverage.data", folder / "suite.xml", folder / "suite_nodes.txt"
    data.unlink(missing_ok=True)
    report.unlink(missing_ok=True)
    nodes.write_text("".join(f"{t['test_file']}::{t['test_name']}\n" for t in tests), encoding="utf-8")
    # Files, not node ids, as arguments: a node id whose file fails to collect is a usage error that
    # stops the whole session (exit 4); ptm_contexts keeps only the listed nodes. Every contract file in
    # every process, so a clash between files (a collection error) shows in every batch (schema D23).
    files = sorted({t["test_file"] for t in run.tests()})
    command = [run.state["python"], "-m", "coverage", "run", f"--rcfile={rc}", f"--data-file={data}", "-m",
               "pytest", "-p", "no:cacheprovider", "-p", "ptm_contexts", "-q", f"--rootdir={run.project}",
               "--continue-on-collection-errors", f"--junitxml={report}", *order_args(run, 0), *files]
    try:
        done = subprocess.run(command, cwd=run.project, capture_output=True, text=True, timeout=limit,
                              stdin=subprocess.DEVNULL, env=plugin_env(PTM_SUITE_NODES=str(nodes)))
    except subprocess.TimeoutExpired as exc:
        raise SuiteTimeout(f"the suite checkpoint{label} did not finish within {limit}s", limit) from exc
    if done.returncode in SUITE_NOT_RUN or not report.is_file() or not data.is_file():
        data.unlink(missing_ok=True)  # a session stopped early still writes both: never left as the suite's
        report.unlink(missing_ok=True)
        timed_out = PYTEST_TIMEOUT_MARK.search(done.stdout + done.stderr)
        why = ("a case reached the project's pytest-timeout under coverage, and pytest-timeout ends the "
               "whole process; raise the project's timeout (ptm never changes it). " if timed_out else "")
        raise EnvironmentFailure(f"the suite checkpoint{label} did not run its tests (exit {done.returncode}): "
                                 f"{why}{done.stdout[-600:]}{done.stderr[-600:]}")
    return data, report


def _combine_coverage(run: Run, rc: Path, parts: list[Path], out: Path) -> Path:
    """The named data files in one by `coverage combine --keep`, which keeps every line's contexts and
    leaves each input in place: the per-test artifacts persist across checkpoints."""
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    command = [run.state["python"], "-m", "coverage", "combine", "--keep", f"--rcfile={rc}", f"--data-file={out}",
               *map(str, parts)]
    try:
        done = subprocess.run(command, cwd=run.project, capture_output=True, text=True,
                              timeout=COVERAGE_REPORT_TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EnvironmentFailure(f"coverage combine could not run: {exc}") from exc
    if done.returncode != 0 or not out.is_file():
        raise EnvironmentFailure(f"coverage combine failed (exit {done.returncode}): {done.stderr[-600:]}")
    return out


def _merge_junit(reports: list[Path], out: Path) -> Path:
    """One junit report holding every batch's cases in batch order, with their counts and times summed."""
    merged, counts, seconds = ET.Element("testsuite", name="pytest"), dict.fromkeys(JUNIT_COUNTS, 0), 0.0
    for report in reports:
        for suite in ET.parse(report).getroot().iter("testsuite"):
            counts = {key: counts[key] + int(suite.get(key) or 0) for key in JUNIT_COUNTS}
            seconds += float(suite.get("time") or 0)
            merged.extend(suite.findall("testcase"))
    merged.attrib.update({key: str(value) for key, value in counts.items()}, time=f"{seconds:.3f}")
    root = ET.Element("testsuites")
    root.append(merged)
    ET.ElementTree(root).write(out, encoding="utf-8", xml_declaration=True)
    return out


def _conftests(project: Path, test_file: str) -> list[str]:
    folder, found = (project / test_file).parent, []
    while folder.is_relative_to(project):
        if (folder / "conftest.py").is_file():
            found.append((folder / "conftest.py").relative_to(project).as_posix())
        if folder == project:
            break
        folder = folder.parent
    return found


def line_contexts(run: Run, artifacts: list[Path], out: Path) -> dict[str, dict[str, list[str]]]:
    """Per measured project file: its lines' contexts over exactly the named artifacts (combined into
    measure/staging/.coverage), read by the project's own coverage into the report `out`, which also names
    the contexts it measured (`MEASURED_KEY`: an artifact that ran no in-scope line has no line to name it);
    an empty report when no artifact is named."""
    measured = sorted(CONTEXT_PREFIX + a.name.removeprefix(".coverage.") for a in artifacts)
    if not artifacts:
        out.write_text(json.dumps({"files": {}, MEASURED_KEY: []}), encoding="utf-8")
        return {}
    rc = write_coverage_rc(run)
    data_file = _combine_coverage(run, rc, artifacts, run.folder / "measure" / "staging" / ".coverage")
    command = [run.state["python"], "-m", "coverage", "json", f"--rcfile={run.folder / 'coverage.rc'}",
               f"--data-file={data_file}", "--show-contexts", "-o", str(out)]
    try:
        done = subprocess.run(command, cwd=run.project, capture_output=True, text=True,
                              timeout=COVERAGE_REPORT_TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EnvironmentFailure(f"coverage json could not run: {exc}") from exc
    if done.returncode != 0 or not out.is_file():
        raise EnvironmentFailure(f"coverage json failed (exit {done.returncode}): {done.stderr[-600:]}")
    out.write_text(json.dumps(json.loads(out.read_text(encoding="utf-8")) | {MEASURED_KEY: measured}), encoding="utf-8")
    return read_line_contexts(run, out)


def measured_contexts(report: Path) -> set[str]:
    """The contexts whose artifacts a line-context report combined (line_contexts)."""
    return set(json.loads(report.read_text(encoding="utf-8")).get(MEASURED_KEY, []))


def read_line_contexts(run: Run, report: Path) -> dict[str, dict[str, list[str]]]:
    """A `coverage json --show-contexts` report: per project file (relative, posix), line -> contexts."""
    contexts = {}
    for name, entry in json.loads(report.read_text(encoding="utf-8"))["files"].items():
        path = (run.project / name).resolve()
        if path.is_relative_to(run.project):
            contexts[path.relative_to(run.project).as_posix()] = entry.get("contexts", {})
    return contexts


def lines_by_test(tests: list[dict], contexts: dict[str, dict[str, list[str]]], test_time: bool = False,
                  measured: set[str] = frozenset()) -> dict[str, dict[str, set[int]] | None]:
    """Per test id: per file, every line its own measured process ran (schema D23), credited by the label's
    static part, the part before `|`, which is the test's context (ptm_depmap.artifact_context): import and
    collection time included, or with `test_time` only the lines run while a test ran (labels with a `|`
    part). A test whose context is in `measured` (its artifact was combined) starts with no line; any other
    test no label names is None: it has no measurement in the report."""
    tokens = {artifact_context(t): t["id"] for t in tests}
    reached: dict[str, dict[str, set[int]] | None] = {test_id: {} if token in measured else None
                                                      for token, test_id in tokens.items()}
    for rel, by_line in contexts.items():
        for line, names in ((ln, ns) for ln, ns in by_line.items() if int(ln) > 0):  # 0: an empty module
            for test_id in {tokens.get(name.split("|", 1)[0]) for name in names
                            if not test_time or "|" in name} - {None}:
                reached[test_id] = {} if reached[test_id] is None else reached[test_id]
                reached[test_id].setdefault(rel, set()).add(int(line))
    return reached


def dependency_map(run: Run, tests: list[dict]) -> tuple[dict[str, list[str]], dict]:
    """coverage.json over every test's current artifact (ptm_depmap.current_artifact), the tests' own isolated
    measurements whether or not this checkpoint ran them; per test its file, the conftests on its path and
    every file with a line it ran; and the lines it reached, per file (None without an artifact: its deps are
    the previous checkpoint's, else default_deps)."""
    current = {artifact_context(t): path for t in tests if (path := current_artifact(run.folder, run.project, t))}
    reached = lines_by_test(tests, line_contexts(run, list(current.values()), run.folder / COVERAGE_REPORT),
                            measured=set(current))
    previous = run.state.get("deps", {})
    deps = {t["id"]: (sorted({t["test_file"], *_conftests(run.project, t["test_file"]), *reached[t["id"]]})
                      if reached[t["id"]] is not None else previous.get(t["id"]) or default_deps(run, t))
            for t in tests}
    return deps, reached


def artifact_lines(run: Run, test: dict) -> dict[str, set[int]] | None:
    """The lines of one test's current artifact, read into a report of its own (never coverage.json, which
    the coverage stamp names); None without a current artifact."""
    artifact = current_artifact(run.folder, run.project, test)
    if artifact is None:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        return lines_by_test([test], line_contexts(run, [artifact], Path(tmp) / "one.json"),
                             measured={artifact_context(test)})[test["id"]]


def reached_lines(run: Run, code_sha256: str, test_time: bool = False) -> dict[str, dict[str, set[int]] | None]:
    """Per run test: the lines its own isolated measurement reached (None without a current artifact; with
    `test_time` only those run while a test ran, lines_by_test),
    as the last checkpoint's coverage.json combined them, served only when
    the coverage stamp shows that checkpoint measured the code `code_sha256` and coverage.json is
    still the report it wrote. Anything else is a refusal: lines of other code never stand in."""
    stamp, report = run.state.get("coverage") or {}, run.folder / COVERAGE_REPORT
    if stamp.get("code_sha256") != code_sha256 or not report.is_file() or sha256_file(report) != stamp.get("sha256"):
        fail(run, "the last checkpoint's coverage is not shown to be of the code MUTATION ran on "
                  f"(stamp {stamp or 'missing'}); a test's reached lines cannot be read from it")
    return lines_by_test(run.tests(), read_line_contexts(run, report), test_time, measured_contexts(report))


def default_deps(run: Run, test: dict) -> list[str]:
    """Before any checkpoint mapped a test: its file, its conftests and its stub files."""
    stubs = {s["path"] for s in test.get("stubs", [])}
    return sorted({test["test_file"], *_conftests(run.project, test["test_file"]), *stubs})


def dependency_key(run: Run, files: list[str]) -> str:
    return digest_of(run.project, [run.project / f for f in files])
