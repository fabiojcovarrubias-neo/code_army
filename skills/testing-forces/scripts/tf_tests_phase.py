"""The TESTS phase of a run: stubs, then per test red, check and audit; then the final gate.

INTENT: Accept the stubs and each test only on evidence measured from the files on disk, and
    send a test whose audited check finds a mismatch back to code-commander with the findings.
OWNS: STUBS acceptance; recording a test red once the red check passes; advancing a test's
    check and audit round; the fix round (CHECK_CAP) that re-renders cc_contract.md; the
    final gate that re-checks every stub and every test before DONE; and the schedule of the final
    gate's red checks, concurrent where the tests' FORCES PARALLEL determinations allow it.
INPUTS: A run (tf_run.Run) in phase TESTS, the project's stub and test files, and the check and
    audit files of the current round.
OUTPUTS: Next-action text, including a hand-over to the checker or its auditor; GateError on a
    refused attempt, a failed final gate or CHECK_CAP; state changes saved through the run.
INVARIANTS: A test is accepted only when it is red for its current files and its audited check
    matches; DONE is reached only after the final gate passes. In the final gate the stub check runs
    before any red check; two tests that conflict (either lists the other in `serial_with`) never
    run at once; a test with no PARALLEL determination, or with isolation `none` and a resource,
    runs alone; errors are reported in contract order, whatever order the runs finish in.
EXCLUDES: The stub and red checks themselves (tf_code_checks.py), each its own pytest subprocess
    with its own report file, timeout and stdin; status and the shared loop primitives (tf_loop.py);
    the author-auditor phases and merge (tf_run.py). `advance`'s red check of the current test
    stays one run.
DEPENDS_ON: tf_loop.py, tf_cc_contract.py, tf_code_checks.py, tf_formats.py.
SOURCE_OF_TRUTH: the skill's SKILL.md TESTS row and "Run" step 3; references/schema.md
    "The red check" and the `PARALLEL` row of "Forces".
"""

from __future__ import annotations

import os
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from functools import partial
from typing import TYPE_CHECKING

from tf_cc_contract import render_cc_contract
from tf_code_checks import red_check, stub_check
from tf_formats import SERIOUS
from tf_loop import (
    CC_CONTRACT,
    STUBS_ITEM,
    GateError,
    _is_red,
    _next_round,
    _red_key,
    _test_file_sha,
    _valid_audit,
    block,
    cc_command,
    fail,
    next_action,
    read_json,
    validate_work,
    writer_lines,
)

if TYPE_CHECKING:
    from tf_run import Run

CHECK_CAP = 3  # check-and-fix rounds per test
# Each red check is a whole pytest interpreter that may run for up to RED_TIMEOUT. More than 8 at
# once mostly adds memory and scheduler contention on a workstation that also runs the agent
# session, and contention that pushes a run past its timeout turns a correct test into a false
# gate failure.
MAX_RED_WORKERS = 8


def _advance_tests(run: Run) -> str:
    item = run.state["item"]
    if item == STUBS_ITEM:
        errors = stub_check(run)
        if errors:
            fail(run, "stub-check fails; the STUBS phase is not done:\n" + "\n".join(errors)
                 + f"\n{cc_command(run, item)}")
        run.next_item()
        run.save()
        return f"Stubs accepted. Next:\n{next_action(run)}"
    if not _is_red(run, item):
        errors = red_check(run, item)
        if errors:
            fail(run, f"red-check {item} fails; the code-commander phase is not done:\n" + "\n".join(errors)
                 + f"\n{cc_command(run, item)}")
        run.state.setdefault("red", {})[item] = _red_key(run, item)
        run.save()
        return f"{item} is red for the right reason. Next:\n{next_action(run)}"
    return _advance_check(run, item)


def _advance_check(run: Run, item: str) -> str:
    work, audit = run.work_file(), run.audit_file()
    if not work.exists() or not audit.exists():
        return next_action(run)  # a hand-over to the checker or its auditor, not a refusal
    doc = read_json(work)
    errors = validate_work(run, doc)
    if not errors and doc["test_file_sha256"] != _test_file_sha(run, item):
        errors.append("test_file_sha256 does not match the test file as it is now")
    if errors:
        fail(run, f"{work.name} is invalid:\n" + "\n".join(errors)
             + f"\nStart the evaluator again; it overwrites the file:\n{writer_lines(run)}")
    audit_doc = _valid_audit(run, audit, work, targets=("test", "check"))
    serious = [f for f in audit_doc.get("findings", []) if f["severity"] in SERIOUS]
    test_findings = [f for f in serious if f["target"] == "test"]
    check_findings = [f for f in serious if f["target"] == "check"]
    if doc["verdict"] == "MISMATCH" and not check_findings:
        test_findings = [f for f in doc["findings"] if f["severity"] in SERIOUS] + test_findings
    if test_findings:
        return _fix_round(run, item, test_findings)
    if check_findings:
        return _next_round(run, CHECK_CAP, "the auditor rejected the check")
    run.next_item()
    if run.state["phase"] == "DONE":
        return _final_gate(run)
    run.save()
    return f"{item} matches its contract. Next:\n{next_action(run)}"


def _final_gate(run: Run) -> str:
    """Before DONE, every stub and every test again: a later phase may have changed a shared file."""
    tests = run.contract["tests"]
    errors = stub_check(run)
    errors += run_red_checks(tests, partial(red_check, run), red_workers(len(tests)))
    if errors:
        block(run, "the final gate fails; a later phase broke an accepted stub or test:\n" + "\n".join(errors))
        raise GateError(next_action(run))
    run.save()
    return f"Every stub matches and every test is red. {next_action(run)}"


def red_workers(test_count: int) -> int:
    """One worker per CPU, at most MAX_RED_WORKERS and one per test, never fewer than one."""
    return max(1, min(os.cpu_count() or 1, MAX_RED_WORKERS, test_count))


def _parallel_of(test: dict) -> dict | None:
    """The test's FORCES PARALLEL determination; None in a contract older than FORCES."""
    return test.get("forces", {}).get("parallel")


def _unisolated_resource(parallel: dict) -> bool:
    """Isolation `none` around a resource another test may also touch: nothing keeps them apart."""
    return parallel.get("isolation") == "none" and bool(parallel.get("resources"))


def _runs_alone(test: dict) -> bool:
    parallel = _parallel_of(test)
    return parallel is None or _unisolated_resource(parallel)


def _serial_with(test: dict, other: dict) -> bool:
    """Either names the other in `serial_with` (symmetric by schema; one side is enough)."""
    return (other["id"] in _parallel_of(test).get("serial_with", [])
            or test["id"] in _parallel_of(other).get("serial_with", []))


def _may_overlap(test: dict, other: dict) -> bool:
    if _runs_alone(test) or _runs_alone(other):
        return False
    return not _serial_with(test, other)


def _startable(waiting: list[dict], running: list[dict], workers: int) -> list[dict]:
    """The waiting tests to start now, in contract order: each may overlap every running test and
    every test chosen before it, within the free workers. With nothing running the first waiting
    test always fits, so every test eventually runs."""
    chosen: list[dict] = []
    for test in waiting:
        if len(running) + len(chosen) == workers:
            break
        if all(_may_overlap(test, other) for other in running + chosen):
            chosen.append(test)
    return chosen


def run_red_checks(tests: list[dict], check: Callable[[str], list[str]], workers: int) -> list[str]:
    """Run `check` on every test, concurrently where allowed; errors in the tests' order."""
    waiting = list(tests)
    running: dict[Future, dict] = {}
    results: dict[str, list[str]] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while waiting or running:
            for test in _startable(waiting, list(running.values()), workers):
                waiting.remove(test)
                running[pool.submit(check, test["id"])] = test
            done, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in done:
                results[running.pop(future)["id"]] = future.result()
    return [error for test in tests for error in results[test["id"]]]


def _fix_round(run: Run, item: str, findings: list[dict]) -> str:
    if run.state["round"] >= CHECK_CAP:
        block(run, f"{item} still does not match its contract after {CHECK_CAP} rounds")
        raise GateError(next_action(run))
    run.state.setdefault("fixes", {})[item] = [
        {"severity": f["severity"], "issue": f["issue"], "evidence": f["evidence"]} for f in findings]
    run.state.get("red", {}).pop(item, None)
    run.state["round"] += 1
    run.save()
    render_cc_contract(run)
    return (f"{item} does not match its contract; the findings are in phase {item} of "
            f"{CC_CONTRACT}. Next:\n{next_action(run)}")
