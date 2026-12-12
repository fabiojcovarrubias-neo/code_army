"""Green runs of a proving-tests-with-mutants run: every test passes on the real code, repeatedly.

INTENT: Decide from real pytest runs, never from an agent's word, whether each contract test is
    green on the production code, and record per test which files its green result depends on.
OWNS: The production-code digest and its source roots; the project's test roots; the worker
    count W (CPU, MAX_WORKERS, jobs, memory); the repeat copies of each test and the per-test
    runs through pass 1's scheduler; one run's outcome from its junit report; the suite
    checkpoint under coverage with node-id contexts; the verdict per test; the dependency map,
    dependency keys and INCREMENTAL selection; a checkpoint's record and green keys
    (`run_checkpoint`, used by BASELINE and FINAL; refused toward FAILURE_CAP when it cannot run);
    the coverage stamp (state `coverage`) and the lines each test's own execution reached; the
    failure text of a non-green run in its checkpoint record; handing each checkpoint's measured
    dependency map to ptm_depmap.py and logging the checkpoint.
INPUTS: A run (ptm_run.Run): its project, interpreter, contract tests, state `green`, `deps` and
    `memory_per_worker`; the project's files.
OUTPUTS: Outcomes per test and verdicts (green, red, flaky, missing); dependency file lists and
    keys; `runs/checkpoint-<n>.json` (kind `baseline` or `final`); `coverage.json` and its stamp;
    reached lines per test; EnvironmentFailure when a run cannot execute, GateError when a
    checkpoint cannot or when reached lines are asked of coverage not shown to be of that code.
INVARIANTS: A test never overlaps another copy of itself nor a `serial_with` partner; a test with
    no PARALLEL determination, or isolation `none` with a resource, runs alone. The code digest
    covers every non-test `.py` file under the source roots and nothing under a hidden folder or
    `site-packages`. Every pytest command passes `--rootdir=<project>`. The suite checkpoint
    runs the contract nodes it is given, by file and `PTM_SUITE_NODES`, so a file that fails to
    collect in the suite never stops the other files. Reached lines are served only for the code
    digest the coverage stamp records, and only while coverage.json still has the stamped digest.
    A green result counts while the digest of every file it depended on is unchanged, or while the
    affected-set rule (ptm_affected.py) shows that no change since can affect it; `--full` reruns
    every test.
ASSUMES: The test roots are what pytest itself resolved at INIT (state `testpaths`, written by
    ptm_contexts.py), so every config form and glob pytest accepts is honoured. This module runs
    under the skill's own interpreter, which may lack coverage: coverage data is read through
    the project interpreter's `coverage json --show-contexts`.
EXCLUDES: Phase changes and caps (ptm_run.py, ptm_loop.py), except that `run_checkpoint` saves
    the checkpoint number, `deps` and `green` through the run and refuses through ptm_loop.fail; diagnosing a non-green
    test (DIAGNOSIS agents); mutants (ptm_gremlins.py).
DEPENDS_ON: tf_tests_phase.py (run_red_checks, MAX_RED_WORKERS), tf_code_checks.py
    (run_pytest_node, RED_TIMEOUT), tf_formats.py (PYTEST_FILE), tf_loop.py (sha256_file);
    tf_evidence.py (log_run); ptm_depmap.py (save_measured, affected_since_green);
    tf_run.py (write_json); ptm_contexts.py, ptm_gremlins.py (base_node) and ptm_loop.py (fail).
SOURCE_OF_TRUTH: design §2 "Production-code digest", §2.2, §2.8, §4 "Worker count" and
    "Running tests"; references/schema.md D11 (reached lines, requester decision of 2026-12-08
    after live run split-bill-1, whose kills sat in helper functions).
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import TYPE_CHECKING

from ptm_depmap import affected_since_green, save_measured
from ptm_gremlins import base_node
from ptm_loop import fail
from tf_code_checks import RED_TIMEOUT, run_pytest_node
from tf_evidence import log_run
from tf_formats import PYTEST_FILE
from tf_loop import sha256_file
from tf_run import write_json
from tf_tests_phase import MAX_RED_WORKERS, run_red_checks

if TYPE_CHECKING:
    from ptm_run import Run

REPEATS = 3  # green runs per test
MAX_WORKERS = MAX_RED_WORKERS  # pass 1's bound, for the same reason
MEMORY_FLOOR = 200 * 2**20  # twice the largest pytest process sampled in a 4-worker session (F23)
SUITE_TIMEOUT = 1800  # seconds for the single-process suite checkpoint
# pytest exit codes that mean the session did not run its tests: interrupted, internal error,
# usage error. Exit 0, 1 (failures) and 5 (nothing collected) leave per-test outcomes to judge.
SUITE_NOT_RUN = (2, 3, 4)
COVERAGE_REPORT_TIMEOUT = 600  # seconds for `coverage json` over the checkpoint's data
COVERAGE_REPORT = "coverage.json"  # the last checkpoint's line contexts, named by state `coverage`
SCRIPTS = Path(__file__).resolve().parent
OUTPUT_TAIL = 4000  # characters of a failure text kept in a checkpoint record


class EnvironmentFailure(Exception):
    """A run could not execute (no junit report, a crash, a timeout): never a test verdict."""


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


# ---------------------------------------------------------------- workers


def available_memory() -> int:
    if sys.platform == "win32":
        class Status(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong) for n in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile",
                                                  "ullAvailPageFile", "ullTotalVirtual", "ullAvailVirtual",
                                                  "ullAvailExtendedVirtual")]
        status = Status()
        status.dwLength = ctypes.sizeof(Status)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            raise OSError("GlobalMemoryStatusEx failed")
        return status.ullAvailPhys
    return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")


def worker_count(jobs: int, memory_per_worker: int) -> int:
    """W = max(1, min(CPUs, MAX_WORKERS, jobs, available memory // memory per worker)) (§4)."""
    return max(1, min(os.cpu_count() or 1, MAX_WORKERS, jobs, available_memory() // memory_per_worker))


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
             failures: dict[str, str] | None = None) -> str:
    """One run of one test; when it is not green, its failure text goes into `failures` (by test id),
    so an agent diagnosing it reads the recorded text instead of running the test itself."""
    node = f"{test['test_file']}::{test['test_name']}"
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.xml"
        rootdir = ("--rootdir", str(run.project))
        try:
            done = run_pytest_node(run.state["python"], run.project, node, report, RED_TIMEOUT, rootdir + extra, env)
        except subprocess.TimeoutExpired as exc:
            raise EnvironmentFailure(f"{test['id']}: pytest did not finish within {RED_TIMEOUT}s") from exc
        if not report.is_file():
            raise EnvironmentFailure(f"{test['id']}: pytest wrote no report (exit {done.returncode}): "
                                     f"{done.stdout[-600:]}{done.stderr[-600:]}")
        outcome = node_outcome(test, outcome_of(report))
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


def plugin_env(**extra: str) -> dict[str, str]:
    """The project's environment with this skill's plugins importable."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(SCRIPTS), env.get("PYTHONPATH")]))
    return env | extra


# ---------------------------------------------------------------- repeated runs


def repeat_copies(tests: list[dict], repeats: int = REPEATS) -> list[dict]:
    """`T1#1..T1#n` per test: each copy serial with its siblings and every copy of its partners."""
    def copies(test_id: str) -> list[str]:
        return [f"{test_id}#{n}" for n in range(1, repeats + 1)]

    out = []
    for test in tests:
        parallel = test.get("forces", {}).get("parallel")
        for copy_id in copies(test["id"]):
            entry = {"id": copy_id, "forces": {}}
            if parallel is not None:
                partners = [c for other in parallel.get("serial_with", []) for c in copies(other)]
                serial = [c for c in copies(test["id"]) if c != copy_id] + partners
                entry["forces"]["parallel"] = dict(parallel, serial_with=serial)
            out.append(entry)
    return out


def per_test_runs(run: Run, tests: list[dict], failures: dict[str, str] | None = None) -> dict[str, list[str]]:
    """Every test REPEATS times, each in its own process, all copies in one scheduler call; the
    first failure text of each non-green test goes into `failures`."""
    by_id = {t["id"]: t for t in tests}
    copies = repeat_copies(tests)
    outcomes: dict[str, str] = {}

    def check(copy_id: str) -> list[str]:
        try:
            outcomes[copy_id] = run_once(run, by_id[copy_id.split("#")[0]], failures=failures)
        except EnvironmentFailure as exc:
            return [str(exc)]
        return []

    errors = run_red_checks(copies, check, worker_count(len(copies), run.state["memory_per_worker"]))
    if errors:
        raise EnvironmentFailure("\n".join(errors))
    return {t["id"]: [outcomes[f"{t['id']}#{n}"] for n in range(1, REPEATS + 1)] for t in tests}


def verdict(outcomes: list[str], suite: str | None) -> str:
    """§2.2: `missing` when no run collected the node; a node the per-test runs collected but the
    suite did not (a suite-only collection error) is the suite disagreeing: `flaky`."""
    if "missing" in outcomes or suite == "missing" and not outcomes:
        return "missing"
    seen = set(outcomes) | ({suite} if suite else set())
    if seen == {"passed"}:
        return "green"
    return "red" if len(seen) == 1 else "flaky"


# ---------------------------------------------------------------- suite checkpoint and dependencies


def write_coverage_rc(run: Run) -> Path:
    stubs = {s["path"] for t in run.tests() for s in t.get("stubs", [])}
    roots = [r if r.is_dir() else r.parent for r in source_roots(run.project, stubs)]
    roots += [run.project / p for p in run.state["testpaths"]]
    rc = run.folder / "coverage.rc"
    rc.write_text("[run]\nsource =\n" + "".join(f"    {r.as_posix()}\n" for r in roots), encoding="utf-8")
    return rc


def suite_checkpoint(run: Run, tests: list[dict]) -> tuple[dict[str, str], dict[str, list[str]], dict]:
    """One pytest process over every given node under coverage: outcomes and dependency files."""
    rc, data = write_coverage_rc(run), run.folder / "coverage.data"
    data.unlink(missing_ok=True)
    report = run.folder / "suite.xml"
    report.unlink(missing_ok=True)
    nodes = run.folder / "suite_nodes.txt"
    nodes.write_text("".join(f"{t['test_file']}::{t['test_name']}\n" for t in tests), encoding="utf-8")
    # Files, not node ids, as arguments: a node id whose file fails to collect is a usage error that
    # stops the whole session (exit 4); ptm_contexts keeps only the listed nodes.
    files = sorted({t["test_file"] for t in tests})
    command = [run.state["python"], "-m", "coverage", "run", f"--rcfile={rc}", f"--data-file={data}", "-m",
               "pytest", "-p", "no:cacheprovider", "-p", "ptm_contexts", "-q", f"--rootdir={run.project}",
               "--continue-on-collection-errors", f"--junitxml={report}", *files]
    try:
        done = subprocess.run(command, cwd=run.project, capture_output=True, text=True, timeout=SUITE_TIMEOUT,
                              stdin=subprocess.DEVNULL, env=plugin_env(PTM_SUITE_NODES=str(nodes)))
    except subprocess.TimeoutExpired as exc:
        raise EnvironmentFailure(f"the suite checkpoint did not finish within {SUITE_TIMEOUT}s") from exc
    if done.returncode in SUITE_NOT_RUN or not report.is_file() or not data.is_file():
        raise EnvironmentFailure(f"the suite checkpoint did not run its tests (exit {done.returncode}): "
                                 f"{done.stdout[-600:]}{done.stderr[-600:]}")
    cases = outcome_of(report)
    return ({t["id"]: node_outcome(t, cases) for t in tests}, *dependency_map(run, tests, data))


def _conftests(project: Path, test_file: str) -> list[str]:
    folder, found = (project / test_file).parent, []
    while folder.is_relative_to(project):
        if (folder / "conftest.py").is_file():
            found.append((folder / "conftest.py").relative_to(project).as_posix())
        if folder == project:
            break
        folder = folder.parent
    return found


def line_contexts(run: Run, data_file: Path) -> dict[str, dict[str, list[str]]]:
    """Per measured project file: its lines' contexts, read by the project's own coverage into
    `coverage.json`, the report the coverage stamp names."""
    out = run.folder / COVERAGE_REPORT
    command = [run.state["python"], "-m", "coverage", "json", f"--rcfile={run.folder / 'coverage.rc'}",
               f"--data-file={data_file}", "--show-contexts", "-o", str(out)]
    try:
        done = subprocess.run(command, cwd=run.project, capture_output=True, text=True,
                              timeout=COVERAGE_REPORT_TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EnvironmentFailure(f"coverage json could not run: {exc}") from exc
    if done.returncode != 0 or not out.is_file():
        raise EnvironmentFailure(f"coverage json failed (exit {done.returncode}): {done.stderr[-600:]}")
    return read_line_contexts(run, out)


def read_line_contexts(run: Run, report: Path) -> dict[str, dict[str, list[str]]]:
    """A `coverage json --show-contexts` report: per project file (relative, posix), line -> contexts."""
    contexts = {}
    for name, entry in json.loads(report.read_text(encoding="utf-8"))["files"].items():
        path = (run.project / name).resolve()
        if path.is_relative_to(run.project):
            contexts[path.relative_to(run.project).as_posix()] = entry.get("contexts", {})
    return contexts


def lines_by_test(tests: list[dict], contexts: dict[str, dict[str, list[str]]]) -> dict[str, dict[str, set[int]]]:
    """Per test id: per file, the lines run under that test's node id (a parametrized case counts
    for its base node); lines run under no test's id (imports, collection) belong to none."""
    nodes = {f"{t['test_file']}::{t['test_name']}": t["id"] for t in tests}
    reached: dict[str, dict[str, set[int]]] = {t["id"]: {} for t in tests}
    for rel, by_line in contexts.items():
        for line, names in by_line.items():
            for test_id in {nodes.get(base_node(name)) for name in names} - {None}:
                reached[test_id].setdefault(rel, set()).add(int(line))
    return reached


def dependency_map(run: Run, tests: list[dict], data_file: Path) -> tuple[dict[str, list[str]], dict]:
    """Per test: its file, the conftests on its path, and every file with a line in its contexts;
    and the lines it reached, per file."""
    reached = lines_by_test(tests, line_contexts(run, data_file))
    deps = {t["id"]: sorted({t["test_file"], *_conftests(run.project, t["test_file"]), *reached[t["id"]]})
            for t in tests}
    return deps, reached


def coverage_stamp(run: Run, measured: str) -> dict:
    """What the last checkpoint's coverage.json is evidence of: the code digest taken before its
    suite (None when the code changed while the suite ran) and the report's own digest."""
    return {"checkpoint": run.state["checkpoint"], "code_sha256": measured if code_digest(run) == measured else None,
            "sha256": sha256_file(run.folder / COVERAGE_REPORT)}


def reached_lines(run: Run, code_sha256: str) -> dict[str, dict[str, set[int]]]:
    """Per run test: the lines its own execution reached in the last checkpoint, served only when
    the coverage stamp shows that checkpoint measured the code `code_sha256` and coverage.json is
    still the report it wrote. Anything else is a refusal: lines of other code never stand in."""
    stamp, report = run.state.get("coverage") or {}, run.folder / COVERAGE_REPORT
    if stamp.get("code_sha256") != code_sha256 or not report.is_file() or sha256_file(report) != stamp.get("sha256"):
        fail(run, "the last checkpoint's coverage is not shown to be of the code MUTATION ran on "
                  f"(stamp {stamp or 'missing'}); a test's reached lines cannot be read from it")
    return lines_by_test(run.tests(), read_line_contexts(run, report))


def default_deps(run: Run, test: dict) -> list[str]:
    """Before any checkpoint mapped a test: its file, its conftests and its stub files."""
    stubs = {s["path"] for s in test.get("stubs", [])}
    return sorted({test["test_file"], *_conftests(run.project, test["test_file"]), *stubs})


def dependency_key(run: Run, files: list[str]) -> str:
    return digest_of(run.project, [run.project / f for f in files])


def run_checkpoint(run: Run, kind: str = "baseline") -> tuple[dict, list[str]]:
    """Stale tests REPEATS times each, then one suite checkpoint over every collected test (§2.2,
    §2.8): the record `runs/checkpoint-<n>.json`, the new dependency map and green keys, and the
    non-green tests in contract order. A node the per-test runs did not collect stays out of the
    suite, so it cannot stop the suite's collection and turn every other test `missing`."""
    tests = run.tests()
    started = time.monotonic()
    try:
        failures: dict[str, str] = {}
        stale = stale_tests(run, tests)
        print(f"Checkpoint: {len(stale)} of {len(tests)} tests stale, {REPEATS} runs each, then the suite.", flush=True)
        repeated = per_test_runs(run, stale, failures)
        collected = [t for t in tests if "missing" not in repeated.get(t["id"], [])]
        measured = code_digest(run)
        suite, deps, reached = suite_checkpoint(run, collected)
    except EnvironmentFailure as exc:
        fail(run, f"the checkpoint could not execute:\n{exc}")
    run.state["checkpoint"] += 1
    record = {"kind": kind, "repeats": len(next(iter(repeated.values()), [])), "tests": {}}
    if kind == "baseline":
        run.state["baseline_checkpoint"] = run.state["checkpoint"]
    for test in tests:
        outcomes = repeated.get(test["id"], [])
        in_suite = suite.get(test["id"], "missing")
        record["tests"][test["id"]] = {"outcomes": outcomes, "suite": in_suite,
                                       "verdict": verdict(outcomes, in_suite)}
        if test["id"] not in failures and in_suite in ("failed", "error") and (run.folder / "suite.xml").is_file():
            # failing in the suite only: its text sits beside the entries, whose shape stays fixed
            record.setdefault("suite_failures", {})[test["id"]] = failure_text(run.folder / "suite.xml", test)[
                -OUTPUT_TAIL:]
        if test["id"] in failures:  # what diagnose-red reads; a green test's entry is unchanged
            record["tests"][test["id"]]["output"] = failures[test["id"]][-OUTPUT_TAIL:]
    write_json(run.folder / "runs" / f"checkpoint-{run.state['checkpoint']}.json", record)
    run.state["deps"] = deps
    run.state["coverage"] = coverage_stamp(run, measured)
    save_measured(run.folder, run.project, collected, deps, reached, _production_rels(run))
    log_run(run.folder, kind="checkpoint", phase=run.state["phase"], item=kind, ran=True,
            tests=len(stale), selected=[t["id"] for t in stale], seconds=round(time.monotonic() - started, 3),
            workers=worker_count(REPEATS * max(1, len(stale)), run.state["memory_per_worker"]))
    not_green = []
    for test in tests:
        if record["tests"][test["id"]]["verdict"] == "green" and test["id"] in deps:
            run.state["green"][test["id"]] = dependency_key(run, deps[test["id"]])
        else:
            run.state["green"].pop(test["id"], None)
            not_green.append(test["id"])
    run.save()
    return record, not_green


def stale_tests(run: Run, tests: list[dict]) -> list[dict]:
    """INCREMENTAL selection: tests not green, or green with a changed dependency key that the
    affected-set rule says the change can affect (ptm_affected.py); every test under `--full`."""
    if run.full:
        return list(tests)
    green, deps = run.state.get("green", {}), run.state.get("deps", {})
    changed = [t["id"] for t in tests if t["id"] in green
               and dependency_key(run, deps.get(t["id"]) or default_deps(run, t)) != green[t["id"]]]
    affected = affected_since_green(run.folder, run.project, changed, _production_rels(run)) if changed else {}
    return [t for t in tests if t["id"] not in green or t["id"] in affected]


def _production_rels(run: Run) -> list[str]:
    return [f.relative_to(run.project).as_posix() for f in production_files(run)]
