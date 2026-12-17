"""A checkpoint of an execute-testing-forces run: which tests run, which reuse a run, the suite, the record.

INTENT: Turn one BASELINE or FINAL checkpoint into a record of every contract test's repeated outcomes and
    suite outcome, without running a test whose runs on the same files are already held, and without
    losing a finished run when the checkpoint is refused.
OWNS: `run_checkpoint` (BASELINE and FINAL); the INCREMENTAL selection (`stale_tests`); which stale tests
    reuse a run instead of running (a BASELINE adopts a green-check record, both kinds use a refused
    checkpoint's kept runs `runs/checkpoint-pending.json`); whether the suite runs beside the per-test runs;
    the record `runs/checkpoint-<n>.json` (outcomes, suite, verdict, failure texts, `reused_runs`, `order`,
    `slowest_case`); when the suite's batch plan is read and how many W slots it gets beside the per-test runs;
    state `checkpoint`, `baseline_checkpoint`, `deps`, `coverage`, `green`, `suite_limit_hit` and
    `suite_batches`; the refusal text; logging the checkpoint and handing its map to ptm_depmap.py.
INPUTS: A run (ptm_run.Run): its contract tests, state `green`, `deps`, `plain_seconds`, `memory_per_worker`.
OUTPUTS: The record and the non-green tests in contract order; GateError through ptm_loop.fail when the
    checkpoint cannot execute, after the finished runs are kept.
INVARIANTS: The suite runs every contract test. It starts beside the per-test runs only when every contract
    test is state-free, some test is to run, W = worker_count(copies + 1) is at least 2 and its N batches fit
    in W // 2 (D22's floor can exceed it); they then take at most W // 2 slots and the per-test pool W - N,
    so at most W pytest processes run at once; otherwise it runs after them, and not at all when they could not all execute. A reused run counts only on the run digests and copy
    order of now, for a test with plain seconds, never under `--full`; FINAL adopts no green record. A
    refused checkpoint keeps every test whose REPEATS copies all finished, each under the run digests taken
    before its runs (or those its reused run was validated on); the kept file is deleted once a record is
    written. State `deps` and the coverage stamp come from every contract test's current isolated
    measurement, taken after the per-test runs and the suite, never from the suite's coverage (schema
    D23); the stamp's code digest is the run's `code_sha256` only while the code still has it. State is
    saved only from the caller's thread.
EXCLUDES: Running one test, its order, the suite command and how its limit is sized, timing (ptm_baseline.py); the green
    record and the one rule by which held runs may be reused (ptm_evidence.py runs_reusable); phase
    changes (ptm_run.py, ptm_final.py); the refusal count (ptm_loop.py).
DEPENDS_ON: ptm_baseline.py, ptm_evidence.py (run_digests, adoptable_green,
    runs_reusable, held_record), ptm_depmap.py (save_measured,
    affected_since_green), ptm_loop.py (fail); tf_evidence.py (log_run, write_json_atomic), tf_loop.py,
    tf_run.py (write_json), tf_tests_phase.py (available_memory).
SOURCE_OF_TRUTH: design §2.2, §2.8; ISSUES C3 (G-10), C4 (G-8), R3 (G-26), R5 (G-9); WP-base spec_1 §1, §2, §4;
    WP-batch spec_1 §2.1, §2.4, §2.6.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from ptm_baseline import (
    COVERAGE_REPORT,
    OUTPUT_TAIL,
    REPEATS,
    EnvironmentFailure,
    PerTestFailure,
    SuiteTimeout,
    checkpoint_order,
    code_digest,
    copy_order,
    copy_seed,
    default_deps,
    dependency_key,
    dependency_map,
    failure_text,
    per_test_runs,
    production_files,
    state_free,
    suite_cases,
    suite_checkpoint,
    suite_plan,
    worker_count,
    write_coverage_rc,
)
from ptm_depmap import affected_since_green, read_depmap, save_measured
from ptm_evidence import adoptable_green, held_record, run_digests, runs_reusable
from ptm_loop import fail
from tf_evidence import log_run, write_json_atomic
from tf_loop import sha256_file
from tf_run import write_json
from tf_tests_phase import available_memory

if TYPE_CHECKING:
    from ptm_run import Run

PENDING = "runs/checkpoint-pending.json"  # a refused checkpoint's finished runs, relative to the run folder


def run_checkpoint(run: Run, kind: str = "baseline") -> tuple[dict, list[str]]:
    """Stale tests REPEATS times each, unless a run of them is reused, and one suite over every contract
    test (§2.2, §2.8): the record, the new dependency map and green keys, and the non-green tests in
    contract order."""
    tests, started, failures = run.tests(), time.monotonic(), {}
    checkpoint_order(run)  # probed in this thread, before any pool reads it
    write_coverage_rc(run)  # likewise: the suite and the measured copies only read it
    stale = stale_tests(run, tests)
    reused, sources, digests = reused_runs(run, stale, kind, failures)
    to_run = [t for t in stale if t["id"] not in reused]
    digests |= {t["id"]: run_digests(run, t) for t in to_run}  # taken before the runs: what they ran on
    workers = beside_workers(run, tests, to_run)
    print(f"Checkpoint: {len(stale)} of {len(tests)} tests stale, {len(reused)} reuse a run, {len(to_run)} run "
          f"{REPEATS} times each; the suite {'beside them' if workers else 'after them'}.", flush=True)
    ran, suite_result, errors, plan = _execute(run, tests, to_run, failures, workers)
    if plan is not None:  # what this checkpoint's batch count was sized from (written, never read)
        run.state["suite_batches"] = plan["inputs"]
    if not errors:
        try:  # coverage.json over every current per-test artifact, this checkpoint's runs included
            deps, reached = dependency_map(run, tests)
        except EnvironmentFailure as exc:
            errors.append(str(exc))
    if errors:
        kept = keep_runs(run, kind, reused | ran, failures, digests)
        fail(run, "the checkpoint could not execute:\n" + "\n".join(errors) + f"\nThe runs of {len(kept)} tests "
                  f"are kept in {PENDING}; the next attempt reruns only the other tests and the suite.")
    repeated = reused | ran
    record = _record(run, kind, tests, repeated, suite_result, failures)
    record.update(reused_runs=sources, order=copy_order(run) | {"suite_seed": copy_seed(run, 0)},
                  slowest_case=slowest_case(run, tests))
    write_json(run.folder / "runs" / f"checkpoint-{run.state['checkpoint']}.json", record)
    (run.folder / PENDING).unlink(missing_ok=True)
    if record["slowest_case"]:
        print(f"Slowest suite case: {record['slowest_case']['test']}, {record['slowest_case']['seconds']} s under "
              "coverage; compare it with the project's own pytest timeout.", flush=True)
    collected = [t for t in tests if "missing" not in repeated.get(t["id"], [])]
    run.state["deps"] = deps
    run.state["coverage"] = coverage_stamp(run)
    save_measured(run.folder, run.project, collected, deps, reached, _production_rels(run))
    log_run(run.folder, kind="checkpoint", phase=run.state["phase"], item=kind, ran=True, tests=len(to_run),
            selected=[t["id"] for t in to_run], reused=len(reused), seconds=round(time.monotonic() - started, 3),
            workers=workers or worker_count(REPEATS * max(1, len(to_run)), run.state["memory_per_worker"]),
            memory_measured=available_memory() is not None, suite_batches=plan["inputs"]["batches"])
    not_green = []
    for test in tests:
        if record["tests"][test["id"]]["verdict"] == "green" and test["id"] in deps:
            run.state["green"][test["id"]] = dependency_key(run, deps[test["id"]])
        else:
            run.state["green"].pop(test["id"], None)
            not_green.append(test["id"])
    run.save()
    return record, not_green


def beside_workers(run: Run, tests: list[dict], to_run: list[dict]) -> int | None:
    """W when the suite may run beside the per-test runs (every contract test state-free, some test to run,
    W at least 2); None when it runs after them."""
    if not to_run or not all(state_free(t) for t in tests):
        return None
    workers = worker_count(REPEATS * len(to_run) + 1, run.state["memory_per_worker"])
    return workers if workers >= 2 else None


def _execute(run: Run, tests: list[dict], to_run: list[dict], failures: dict[str, str],
             workers: int | None) -> tuple[dict[str, list[str]], dict | None, list[str], dict | None]:
    """The per-test runs and the suite, beside them when `workers` is given: the outcomes of each test whose
    copies all finished, the suite's outcomes (None when it did not finish), the errors and the suite's batch
    plan (None when the suite did not start). The plan is read in
    this thread just before the suite starts; beside the per-test runs its N batches take at most half the W
    slots and the per-test pool the other W - N. Only this thread writes state."""
    errors: list[str] = []
    suite_result, plan, suite = None, None, None
    with ThreadPoolExecutor(max_workers=1) as pool:
        if workers and (plan := _suite_plan(run, tests, errors, cap=workers // 2)):
            if len(plan["batches"]) > workers // 2:  # D22's floor does not fit beside: the suite runs after
                plan = None
            else:
                suite = pool.submit(suite_checkpoint, run, tests, plan)
        try:
            ran = per_test_runs(run, to_run, failures, workers - len(plan["batches"]) if plan else None)
        except PerTestFailure as exc:
            ran = exc.finished
            errors.append(str(exc))
        if suite is None and not errors:
            if plan := _suite_plan(run, tests, errors):
                suite = pool.submit(suite_checkpoint, run, tests, plan)
        try:
            suite_result = suite.result() if suite is not None else None
        except SuiteTimeout as exc:
            run.state["suite_limit_hit"] = exc.limit
            errors.append(str(exc))
        except EnvironmentFailure as exc:
            errors.append(str(exc))
    if suite_result is not None:
        run.state.pop("suite_limit_hit", None)
    return ran, suite_result, errors, plan


def _suite_plan(run: Run, tests: list[dict], errors: list[str], cap: int | None = None) -> dict | None:
    """The suite's batch plan, or None with the reason in `errors` when the machine cannot be read."""
    try:
        return suite_plan(run, tests, cap)
    except EnvironmentFailure as exc:
        errors.append(str(exc))
        return None


def _record(run: Run, kind: str, tests: list[dict], repeated: dict[str, list[str]], suite: dict[str, str],
            failures: dict[str, str]) -> dict:
    """The next checkpoint number and its per-test entries; a failure text sits beside a fixed-shape entry."""
    run.state["checkpoint"] += 1
    if kind == "baseline":
        run.state["baseline_checkpoint"] = run.state["checkpoint"]
    record = {"kind": kind, "repeats": len(next(iter(repeated.values()), [])), "tests": {}}
    for test in tests:
        outcomes, in_suite = repeated.get(test["id"], []), suite.get(test["id"], "missing")
        record["tests"][test["id"]] = {"outcomes": outcomes, "suite": in_suite, "verdict": verdict(outcomes, in_suite)}
        if test["id"] not in failures and in_suite in ("failed", "error") and (run.folder / "suite.xml").is_file():
            # failing in the suite only: its text sits beside the entries, whose shape stays fixed
            record.setdefault("suite_failures", {})[test["id"]] = failure_text(run.folder / "suite.xml", test)[
                -OUTPUT_TAIL:]
        if test["id"] in failures:  # what diagnose-red reads; a green test's entry is unchanged
            record["tests"][test["id"]]["output"] = failures[test["id"]][-OUTPUT_TAIL:]
    return record


def verdict(outcomes: list[str], suite: str | None) -> str:
    """§2.2: `missing` when no run collected the node; a node the per-test runs collected but the
    suite did not (a suite-only collection error) is the suite disagreeing: `flaky`."""
    if "missing" in outcomes or suite == "missing" and not outcomes:
        return "missing"
    seen = set(outcomes) | ({suite} if suite else set())
    if seen == {"passed"}:
        return "green"
    return "red" if len(seen) == 1 else "flaky"


def slowest_case(run: Run, tests: list[dict]) -> dict | None:
    """The largest single case time in the last suite.xml: the margin against the project's own per-case
    timeout, which ptm cannot read and never changes (ISSUES R5)."""
    test_id, seconds = max(suite_cases(run, tests) or [], key=lambda case: case[1], default=(None, None))
    return None if test_id is None else {"test": test_id, "seconds": seconds}


def coverage_stamp(run: Run) -> dict:
    """What the last checkpoint's coverage.json is evidence of: the run's code (state `code_sha256`, fixed
    for the run, so the code every combined artifact measured; None when the code is not that code now)
    and the report's own digest."""
    code = run.state["code_sha256"]
    return {"checkpoint": run.state["checkpoint"], "code_sha256": code if code_digest(run) == code else None,
            "sha256": sha256_file(run.folder / COVERAGE_REPORT)}


# ---------------------------------------------------------------- reused runs


def reused_runs(run: Run, stale: list[dict], kind: str,
                failures: dict[str, str]) -> tuple[dict[str, list[str]], dict[str, str], dict[str, dict]]:
    """The stale tests whose runs are reused: their outcomes, where each came from and the run digests it
    was taken on; a refused checkpoint's kept runs first, then (BASELINE only) green-check records. A kept
    failure text goes into `failures`."""
    held = _kept_runs(run, stale)
    if kind == "baseline":
        adopted = adoptable_green(run, [t for t in stale if t["id"] not in held])
        held |= {test_id: dict(entry, output="", source=f"evidence/green/{test_id}.json")
                 for test_id, entry in adopted.items()}
    failures.update({test_id: entry["output"] for test_id, entry in held.items() if entry["output"]})
    return ({test_id: entry["outcomes"] for test_id, entry in held.items()},
            {test_id: entry.get("source", PENDING) for test_id, entry in held.items()},
            {test_id: entry["digests"] for test_id, entry in held.items()})


def _kept_runs(run: Run, stale: list[dict]) -> dict[str, dict]:
    """The kept entries ptm_evidence's reuse rule still accepts; an absent or unreadable file keeps nothing."""
    entries = held_record(run.folder / PENDING).get("tests")
    entries = entries if isinstance(entries, dict) else {}
    return {t["id"]: dict(entry, output=entry.get("output", "")) for t in stale
            if isinstance(entry := entries.get(t["id"]), dict) and runs_reusable(run, t, entry, entry.get("digests"))}


def keep_runs(run: Run, kind: str, finished: dict[str, list[str]], failures: dict[str, str],
              digests: dict[str, dict]) -> dict[str, dict]:
    """Write the finished runs of a refused checkpoint, each under the run digests it was taken on, to the
    kept file, atomically; returns its entries."""
    order = copy_order(run)
    entries = {test_id: {"digests": digests[test_id], "order": order, "outcomes": outcomes,
                         "output": failures.get(test_id, "")[-OUTPUT_TAIL:]} for test_id, outcomes in finished.items()}
    write_json_atomic(run.folder / PENDING, {"kind": kind, "tests": entries})
    return entries


# ---------------------------------------------------------------- INCREMENTAL selection


def stale_tests(run: Run, tests: list[dict]) -> list[dict]:
    """INCREMENTAL selection: tests not green, or green with a changed dependency key, or green while a
    production file changed, that the affected-set rule says the change can affect (ptm_affected.py), or
    unmeasured plain; all under `--full`. A production file in no test's deps (no test imports it, or it is
    new or removed: import-time lines are in deps, SESSION_RULINGS §8.2) changes no dependency key, so the
    production digests recorded with the depmap (`moved`) bring every green test to the rule, where D15's
    module-level change makes every test stale."""
    if run.full:
        return list(tests)
    green, deps, plain = (run.state.get(key, {}) for key in ("green", "deps", "plain_seconds"))
    production = _production_rels(run)
    recorded = read_depmap(run.folder)["production"]
    moved = bool(recorded) and (set(recorded) != set(production) or any(  # no depmap yet: keys alone decide
        recorded[rel] != sha256_file(run.project / rel) for rel in production))
    changed = [t["id"] for t in tests if t["id"] in green
               and (moved or dependency_key(run, deps.get(t["id"]) or default_deps(run, t)) != green[t["id"]])]
    affected = affected_since_green(run.folder, run.project, changed, production) if changed else {}
    return [t for t in tests if t["id"] not in green or t["id"] in affected or t["id"] not in plain]


def _production_rels(run: Run) -> list[str]:
    return [f.relative_to(run.project).as_posix() for f in production_files(run)]
