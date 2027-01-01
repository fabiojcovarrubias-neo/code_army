"""The repeated runs of tests on the real code: each copy an item of the test runner, then judged.

INTENT: Run every copy of the given tests through the runner (ptm_backend.LocalBackend), so a copy that
    times out ends with everything it started and a run stopped hard goes on from the copies it finished,
    and turn what each copy left into the test's outcomes, measurement and plain seconds.
OWNS: `per_test_runs`; a copy's command, environment, limit and conflicts as a runner item; the copies
    folder `runs/copies` (the runner's store, each copy's junit report, and `request.json`: what the
    request ran and on which files) and what of it may be gone on from; judging a copy (its junit outcome,
    its measured data combined and checked); publishing a measured copy; state `plain_seconds`.
INPUTS: A run (ptm_run.Run): its project, interpreter, state `memory_per_worker` and `deps`; tests; a
    worker count, sized here when None.
OUTPUTS: Per test, its REPEATS outcomes; the first failure text of each test that is not green;
    PerTestFailure when a copy could not execute or measure, with the tests whose copies all finished;
    GateError when a process of a copy may still be running.
INVARIANTS: The copies folder is gone on from only for the same commands on the same files, never under
    `--full`, and only until the runs end: it is closed before the first copy is judged, so a refused
    checkpoint's next attempt runs its unfinished tests again (ptm_checkpoint.py keeps the finished ones).
    Of an unfinished request only a test whose copies all passed is reused, and logged as reused: any other
    runs again whole, since what no digest covers (a package, a setting, the environment) may be put right.
    What a copy that must run left behind before is removed first, so no old report or data is ever read.
    The files are those the tests' green results depend on, never the whole tree: another file may change
    during the runs. When one of them changes, the outcomes stand, as the caller's digests from before the
    runs decide what they are evidence of, but nothing is kept to go on from, and a measured copy whose own
    files changed, or are no longer the same files, is not published; one published is recorded on the
    digests taken before the runs. A copy whose processes could not be ended blocks the run. Two copies
    overlap only when pass 1's scheduler rule allows it. State is saved only from the caller's thread.
EXCLUDES: Which tests run and which reuse a run (ptm_checkpoint.py, ptm_evidence.py); how copies repeat
    and may overlap, their order, the measured command and its validation (ptm_baseline.py); starting,
    timing and ending a process (ptm_backend.py, ptm_item_tree.py); the suite; mutants.
DEPENDS_ON: ptm_backend.py, ptm_baseline.py, ptm_child_coverage.py, ptm_depmap.py, ptm_gremlins.py
    (SessionKillFailure), ptm_loop.py; tf_code_checks.py, tf_evidence.py, tf_loop.py, tf_tests_phase.py.
SOURCE_OF_TRUTH: cc-scaling plan of 2026-12-22, step 3 items 2-4, with the digest of the tests' files in
    place of the whole tree and only passed tests reused (both approved by the Architect the same day); design
    §2.2 (repeats); references/schema.md D23 (the measured copy); ISSUES C3 (overlap).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING
from xml.etree.ElementTree import ParseError

from ptm_backend import (
    Item,
    LocalBackend,
    Result,
    SourceMismatch,
    drop_result,
    load_result,
    refuse_if_blocked,
)
from ptm_baseline import (
    MEASURED_COPY,
    OUTPUT_TAIL,
    REPEATS,
    SUITE_NODES,
    EnvironmentFailure,
    PerTestFailure,
    _conftests,
    check_measurement,
    checkpoint_order,
    copy_seed,
    digest_of,
    failure_text,
    measured_command,
    node_outcome,
    order_args,
    outcome_of,
    plugin_env,
    production_files,
    repeat_copies,
    worker_count,
    write_coverage_rc,
)
from ptm_child_coverage import clear_measurement, collect_parts, measured_env
from ptm_depmap import file_digests, publish_artifact, staging_path
from ptm_gremlins import SessionKillFailure
from ptm_loop import next_action
from tf_code_checks import RED_TIMEOUT, pytest_node_command
from tf_evidence import log_run, write_json_atomic
from tf_loop import GateError, block
from tf_tests_phase import _may_overlap, support_files

if TYPE_CHECKING:
    from ptm_run import Run

COPIES = "runs/copies"  # relative to the run folder
REQUEST = "request.json"


@dataclass(frozen=True)
class Copy:
    """One run of one test: its runner item, its junit report, and its coverage data when measured."""

    test: dict
    item: Item
    report: Path
    measure: Path | None


def per_test_runs(run: Run, tests: list[dict], failures: dict[str, str] | None = None,
                  workers: int | None = None) -> dict[str, list[str]]:
    """Every test REPEATS times, each in its own process, copy n in its own pinned order, all copies in
    one runner call on `workers` (sized here when None); copy MEASURED_COPY runs under coverage into
    the test's staging file (schema D23); the first failure text of each non-green test goes into
    `failures`; each test's slowest unmeasured copy, contended as a mutant's run is (the W-worker pool),
    goes into state `plain_seconds`. Raises PerTestFailure when a copy could not execute or measure."""
    checkpoint_order(run)  # probed here, in the run's thread
    write_coverage_rc(run)
    copies = _copies(run, tests)
    workers = workers or worker_count(len(copies), run.state["memory_per_worker"])
    before = _digests_by_test(run, tests)
    files = sorted({run.project / rel for digests in before.values() for rel in digests})
    results = _run_copies(run, copies, files, workers)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        judged = list(pool.map(partial(_judge, run), copies, results))
    _publish(run, copies, [outcome for outcome, _ in judged], before, _digests_by_test(run, tests))
    shutil.rmtree(run.folder / COPIES, ignore_errors=True)  # judged: the next request empties what is left
    _save_plain_seconds(run, tests, copies, results, judged)
    outcomes = _by_test(tests, copies, [outcome for outcome, _ in judged])
    finished = {test_id: runs for test_id, runs in outcomes.items() if None not in runs}
    for copy, (outcome, text) in zip(copies, judged):  # before any error is raised: a refusal keeps them
        if failures is not None and outcome not in ("passed", None):
            failures.setdefault(copy.test["id"], text)
    if errors := [text for outcome, text in judged if outcome is None]:
        raise PerTestFailure("\n".join(errors), finished)
    return finished


# ---------------------------------------------------------------- the request


def _copies(run: Run, tests: list[dict]) -> list[Copy]:
    """Every copy of every test, in test order, each naming the copies it may not overlap."""
    entries = repeat_copies(tests)
    numbered = [(test, n) for test in tests for n in range(1, REPEATS + 1)]
    return [_copy(run, test, n, frozenset(other["id"] for other in entries
                                          if other is not entry and not _may_overlap(entry, other)))
            for (test, n), entry in zip(numbered, entries)]


def _copy(run: Run, test: dict, number: int, conflicts: frozenset[str]) -> Copy:
    report = run.folder / COPIES / f"{test['id']}-{number}.xml"
    options = ("--rootdir", str(run.project), *order_args(run, number))
    if number == MEASURED_COPY:  # its subprocesses measured too, each into a part combined when judged
        measure = staging_path(run.folder, test)
        command, env = measured_command(run, test, measure, report, options), measured_env(plugin_env())
    else:
        node = f"{test['test_file']}::{test['test_name']}"
        measure, command, env = None, pytest_node_command(run.state["python"], node, report, options), {}
    item = Item(id=f"{test['id']}#{number}", kind="test", argv=tuple(command), seed=copy_seed(run, number),
                env=env | {SUITE_NODES: None}, timeout_s=RED_TIMEOUT, conflicts=conflicts)
    return Copy(test, item, report, measure)


def _digests_by_test(run: Run, tests: list[dict]) -> dict[str, dict[str, str | None]]:
    """Per test, the digests now of the files its measurement is evidence of: its file, conftests, support
    modules and recorded dependency files, and the production code. Each file is read once."""
    production = [path.relative_to(run.project).as_posix() for path in production_files(run)]
    deps = run.state.get("deps", {})
    files = {t["id"]: sorted({t["test_file"], *_conftests(run.project, t["test_file"]), *production,
                              *support_files(run.project, t["test_file"]), *deps.get(t["id"], [])}) for t in tests}
    digests = file_digests(run.project, list({rel for rels in files.values() for rel in rels}))
    return {test_id: {rel: digests[rel] for rel in rels} for test_id, rels in files.items()}


# ---------------------------------------------------------------- the runs


def _run_copies(run: Run, copies: list[Copy], files: list[Path], workers: int) -> list[Result]:
    """Every copy's result, some reused when the copies folder holds this same request."""
    source, items = _source(run.project, files), [copy.item for copy in copies]
    store = _open_folder(run, source, copies)
    backend = LocalBackend(run.project, store, workers, identify=partial(_source, files=files))
    try:
        results = backend.run(source, items)
    except SourceMismatch as exc:
        if exc.results is None:
            raise PerTestFailure(f"the code or tests changed as the runs were starting: {exc}", {}) from exc
        results = exc.results
    except SessionKillFailure as exc:
        block(run, f"{exc}; end that test and every process it started, then start a new run")
        raise GateError(next_action(run)) from None
    (store / REQUEST).unlink()
    return results


def _source(project: Path, files: list[Path]) -> str:
    """The files' digest, short: it names a folder deep in the run folder, and Windows opens no path
    beyond 260 characters unless told to."""
    return digest_of(project, files)[:16]


def _open_folder(run: Run, source: str, copies: list[Copy]) -> Path:
    """The copies folder, emptied unless it holds this same request, unfinished; of a test that must run,
    nothing an earlier start wrote is left."""
    store = run.folder / COPIES
    try:
        refuse_if_blocked(store)
    except SessionKillFailure as exc:
        raise GateError(str(exc)) from None
    items = [copy.item for copy in copies]
    commands = json.dumps([[item.id, item.seed, item.argv, item.timeout_s] for item in items])
    request = {"source": source, "commands": hashlib.sha256(commands.encode()).hexdigest()}
    if run.full or _held_request(store) != request:
        _empty(store)
        write_json_atomic(store / REQUEST, request)
    for first in range(0, len(copies), REPEATS):
        _keep_or_clear(run, store, source, copies[first:first + REPEATS])
    return store


def _empty(store: Path) -> None:
    """The copies folder, new. Its request goes first: a stop here leaves nothing to go on from."""
    try:
        if store.exists():
            (store / REQUEST).unlink(missing_ok=True)
            shutil.rmtree(store)
        store.mkdir(parents=True)
    except OSError as exc:  # Windows: a file another program still holds
        raise PerTestFailure(f"the copies folder of an earlier run could not be emptied: {exc}", {}) from exc


def _keep_or_clear(run: Run, store: Path, source: str, copies: list[Copy]) -> None:
    """One test's copies: reused when an earlier start of each passed, else all cleared."""
    if all(_passed(store, source, copy) for copy in copies):
        log_run(run.folder, kind="copies", phase=run.state["phase"], item=copies[0].test["id"], ran=False,
                why="every copy passed before the run was stopped, on the same files")
        return
    for copy in copies:
        _clear(store, source, copy)


def _passed(store: Path, source: str, copy: Copy) -> bool:
    """Whether an earlier start of the copy ran to its end and its report says passed."""
    held = load_result(store, source, copy.item.key())
    if held is None or held.status != "exited" or not copy.report.is_file():
        return False
    try:
        return node_outcome(copy.test, outcome_of(copy.report)) == "passed"
    except ParseError:  # a power loss can cut the report and keep the filed result
        return False


def _clear(store: Path, source: str, copy: Copy) -> None:
    """Remove all an earlier start of the copy left, so it runs again on nothing old."""
    drop_result(store, source, copy.item.key())
    copy.report.unlink(missing_ok=True)
    if copy.measure is not None:
        clear_measurement(copy.measure)


def _held_request(store: Path) -> dict | None:
    """The request the folder was opened for, while its runs have not ended; None when it says nothing."""
    try:
        return json.loads((store / REQUEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- the verdicts


def _judge(run: Run, copy: Copy, result: Result) -> tuple[str | None, str]:
    """The copy's outcome and, when it did not pass, its failure text; None and the reason when it could
    not run, or passed without valid data of its own context (SESSION_RULINGS §7-§8.4: a measured copy
    with another outcome is the test's verdict)."""
    test_id = copy.test["id"]
    if result.status == "timeout":
        return None, f"{test_id}: pytest did not finish within {RED_TIMEOUT}s"
    if not copy.report.is_file():
        return None, f"{test_id}: pytest wrote no report (exit {result.returncode}): {result.output[-1200:]}"
    outcome = node_outcome(copy.test, outcome_of(copy.report))
    if copy.measure is not None:
        try:
            _check_measured(run, copy.test, copy.measure, outcome == "passed")
        except EnvironmentFailure as exc:
            return None, str(exc)
    return outcome, "" if outcome == "passed" else failure_text(copy.report) or result.output[-OUTPUT_TAIL:]


def _check_measured(run: Run, test: dict, measure: Path, passed: bool) -> None:
    """A measured copy's parts combined and validated when it passed, else removed."""
    if error := collect_parts(run, measure, passed):
        raise EnvironmentFailure(f"{test['id']}: {error}")
    if passed:
        check_measurement(test, measure)


def _publish(run: Run, copies: list[Copy], outcomes: list[str | None], before: dict[str, dict],
             after: dict[str, dict]) -> None:
    """Each passing measured copy's data becomes its test's artifact when the files it ran on are the same
    before and after the runs; otherwise it is removed: a red test's lines, or other code's, stay unknown."""
    for copy, outcome in zip(copies, outcomes):
        if copy.measure is None:
            continue
        digests = before[copy.test["id"]]
        if outcome == "passed" and after[copy.test["id"]] == digests:
            publish_artifact(run.folder, run.project, copy.test, copy.measure, list(digests), digests)
        else:
            copy.measure.unlink(missing_ok=True)


def _by_test(tests: list[dict], copies: list[Copy], values: list) -> dict[str, list]:
    """The copies' values, per test in copy order."""
    return {t["id"]: [value for copy, value in zip(copies, values) if copy.test["id"] == t["id"]] for t in tests}


def _save_plain_seconds(run: Run, tests: list[dict], copies: list[Copy], results: list[Result],
                        judged: list[tuple[str | None, str]]) -> None:
    """Each test's slowest unmeasured copy, for the tests whose unmeasured copies all ran: coverage slows
    the measured one. Saved before any error is raised: a gate may measure a test no checkpoint ran (M1.1)."""
    plain = [(copy, result.duration_s if outcome is not None else None)
             for copy, result, (outcome, _) in zip(copies, results, judged) if copy.measure is None]
    seconds = _by_test(tests, [copy for copy, _ in plain], [value for _, value in plain])
    if slowest := {test_id: round(max(times), 3) for test_id, times in seconds.items() if times and None not in times}:
        run.state.setdefault("plain_seconds", {}).update(slowest)
        run.save()
