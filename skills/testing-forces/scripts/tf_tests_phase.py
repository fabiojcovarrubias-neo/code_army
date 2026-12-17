"""The TESTS phase of a run: stubs, then per test red, check and audit; then the final gate.

INTENT: Accept the stubs and each test only on evidence measured from the files on disk, and
    send a test whose audited check finds a mismatch back to code-commander with the findings.
OWNS: STUBS acceptance; the red-check evidence record of each test (`evidence/red/<T>.json`: its
    digests, command, node, outcome, errors, exception, output, timing) and running a red check
    only when no record holds for the files now (`red_check_once`); recording a test red once the
    red check passes; advancing a test's
    check and audit round; the fix round (CHECK_CAP) that re-renders cc_contract.md; the
    final gate that re-checks every stub and every test before DONE, rerunning only the tests whose
    record is stale (`evidence/final-gate.json`); and the schedule of the final
    gate's red checks, concurrent where the tests' FORCES PARALLEL determinations allow it, on as many
    workers as CPUs, tests and free memory allow (`red_workers`, `size_workers`, `available_memory`);
    where the platform cannot measure free memory, from CPUs and tests alone, with a printed notice
    and `memory_measured` false in `evidence/final-gate.json`.
INPUTS: A run (tf_run.Run) in phase TESTS, the project's stub and test files, and the check and
    audit files of the current round.
OUTPUTS: Next-action text, including a hand-over to the checker or its auditor; GateError on a
    refused attempt, a failed final gate or CHECK_CAP; state changes saved through the run.
INVARIANTS: A red check runs at most once per state of its test file, stub files and contract
    entry, unless `--full`; a run that could not execute is never recorded. A test is accepted only
    when it is red for its current files and its audited check matches; DONE is reached only after
    the final gate passes. In the final gate the stub check runs
    before any red check; two tests that conflict (either lists the other in `serial_with`) never
    run at once; a test with no PARALLEL determination, or with isolation `none` and a resource,
    runs alone; errors are reported in contract order (the reused records' first, then the rerun
    tests'), whatever order the runs finish in.
EXCLUDES: The stub and red checks themselves (tf_code_checks.py), each its own pytest subprocess
    with its own report file, timeout and stdin; status and the shared loop primitives (tf_loop.py);
    the author-auditor phases and merge (tf_run.py); atomic writes and the run log (tf_evidence.py).
    `advance`'s red check of the current test stays one run.
DEPENDS_ON: tf_loop.py, tf_cc_contract.py, tf_code_checks.py, tf_evidence.py, tf_formats.py.
SOURCE_OF_TRUTH: ISSUES C5 (worker sizing, the user's ruling of 2026-12-14; unmeasurable memory: the
    coordinator's ruling on WP-base review_1 m1); the skill's SKILL.md TESTS row and "Run" step 3; references/schema.md
    "The red check" and the `PARALLEL` row of "Forces"; SPEC-parallel-by-default rev 2, "Pass 1
    TESTS changes" (owner decision 1: code-commander's gate reads the valid record).
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import sys
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from tf_cc_contract import render_cc_contract
from tf_code_checks import RedResult, red_check, stub_check
from tf_evidence import evidence_path, log_run, trim, valid_record, write_json_atomic
from tf_formats import PYTEST_FILE, SERIOUS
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
    sha256_file,
    validate_work,
    writer_lines,
)

if TYPE_CHECKING:
    from tf_run import Run

CHECK_CAP = 3  # check-and-fix rounds per test
# Memory one red check's pytest interpreter may need: twice the largest pytest process sampled in a
# 4-worker session (execute-testing-forces F23, its MEMORY_FLOOR); pass 1 measures no test's memory.
RED_CHECK_MEMORY = 200 * 2**20
# Printed, and recorded as `memory_measured` false, when workers are sized without free memory.
MEMORY_UNMEASURED = "free memory cannot be measured on this platform; workers are sized from CPUs alone"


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
        errors = red_check_once(run, item)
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
    """Before DONE, every stub and every test again: a later phase may have changed a shared file.
    A test whose red record is still valid for its files is not rerun; the stale ones run at once."""
    tests = run.contract["tests"]
    errors = stub_check(run)
    reused, stale = _split_by_record(run, tests)
    workers = red_workers(len(stale))
    print(f"Final gate: red-checking {len(stale)} of {len(tests)} tests, {workers} at once; "
          f"{len(reused)} reuse their record.", flush=True)
    started = time.monotonic()
    errors += [e for t in tests if t["id"] in reused for e in reused[t["id"]]["errors"]]
    errors += run_red_checks(stale, partial(_run_and_record, run), workers)
    _write_gate_evidence(run, stale, reused, workers, time.monotonic() - started)
    if errors:
        block(run, "the final gate fails; a later phase broke an accepted stub or test:\n" + "\n".join(errors))
        raise GateError(next_action(run))
    run.save()
    return (f"Every stub matches and every test is red (red-checked {len(stale)} of {len(tests)}; "
            f"{len(reused)} reused). {next_action(run)}")


def _split_by_record(run: Run, tests: list[dict]) -> tuple[dict[str, dict], list[dict]]:
    """The tests whose red record holds for their files now (by id), and the stale ones, in order."""
    reused = {t["id"]: record for t in tests if (record := recorded_red(run, t["id"]))}
    return reused, [t for t in tests if t["id"] not in reused]


def _write_gate_evidence(run: Run, stale: list[dict], reused: dict[str, dict], workers: int, seconds: float) -> None:
    for test_id in reused:
        log_run(run.folder, kind="red-check", item=test_id, ran=False, why="final gate: record valid")
    write_json_atomic(evidence_path(run.folder, "final-gate.json"), {
        "selected": [t["id"] for t in stale], "reused": list(reused), "workers": workers,
        "memory_measured": available_memory() is not None, "seconds": round(seconds, 3), "full": run.full})


# ---------------------------------------------------------------- red-check evidence


def red_record_path(run: Run, test_id: str) -> Path:
    return evidence_path(run.folder, "red", f"{test_id}.json")


def red_digests(run: Run, test_id: str) -> dict | None:
    """What a red result depends on: the red key, the test file, each stub file, every conftest on
    the test file's path and every support module beside it (owner decision 2: a shared file the
    run cannot map widens the record's key), the test's contract entry. None
    before the test has a design or a file (nothing to record)."""
    test = run.test(test_id)
    key = _red_key(run, test_id) if "test_file" in test else None
    if key is None:
        return None
    stubs = sorted({s["path"] for s in test.get("stubs", [])})
    return {"red_key": key, "test_file": _test_file_sha(run, test_id),
            "stubs": {rel: _sha_or_none(run.project / rel) for rel in stubs},
            "conftests": {rel: _sha_or_none(run.project / rel) for rel in _conftests(run.project, test["test_file"])},
            "support": {rel: _sha_or_none(run.project / rel) for rel in support_files(run.project, test["test_file"])},
            "contract_entry": hashlib.sha256(json.dumps(test, sort_keys=True).encode()).hexdigest()}


def _sha_or_none(path: Path) -> str | None:
    return sha256_file(path) if path.is_file() else None


def support_files(project: Path, test_file: str) -> list[str]:
    """The test-support modules beside a test: every `.py` file under its folder that is not a test
    file itself (helpers, factories, plugins), which a later phase may change under it."""
    folder = (project / test_file).parent
    return sorted(p.relative_to(project).as_posix() for p in folder.rglob("*.py")
                  if "__pycache__" not in p.parts and not PYTEST_FILE.fullmatch(p.name))


def _conftests(project: Path, test_file: str) -> list[str]:
    """The conftest.py files pytest loads for a test file under the project root."""
    folder, found = (project / test_file).parent, []
    while folder.is_relative_to(project):
        if (folder / "conftest.py").is_file():
            found.append((folder / "conftest.py").relative_to(project).as_posix())
        if folder == project:
            break
        folder = folder.parent
    return found


def recorded_red(run: Run, test_id: str) -> dict | None:
    """The test's red record when it holds for the files now; never under `--full`."""
    digests = None if run.full else red_digests(run, test_id)
    return valid_record(red_record_path(run, test_id), digests) if digests else None


def red_check_once(run: Run, test_id: str) -> list[str]:
    """The red check's result for the files now: read from a valid record, else run once and recorded."""
    record = recorded_red(run, test_id)
    if record is None:
        return _run_and_record(run, test_id)
    log_run(run.folder, kind="red-check", item=test_id, ran=False, why="record valid for the current digests")
    return record["errors"]


def _recordable(result: list[str], digests: dict | None) -> bool:
    """Only a red check that ran and was judged says something about the test. A timeout or a missing
    report says nothing, and a result without a run (no design, no file, a double) has no command."""
    return digests is not None and isinstance(result, RedResult) and not result.environment \
        and result.command is not None


def _run_and_record(run: Run, test_id: str) -> list[str]:
    """Run `red_check` once and record what it measured, when it is recordable."""
    path = red_record_path(run, test_id)
    why = "--full" if run.full else ("record stale" if path.is_file() else "no record")
    digests, started = red_digests(run, test_id), time.monotonic()
    result = red_check(run, test_id)
    seconds = round(time.monotonic() - started, 3)
    if not _recordable(result, digests):
        return result
    write_json_atomic(path, {
        "kind": "red-check", "item": test_id, "digests": digests, "command": result.command,
        "selected": [result.node], "outcome": "not_red" if result else "red", "errors": list(result),
        "exception": result.exception, "output": trim(result.output), "workers": 1, "seconds": seconds})
    log_run(run.folder, kind="red-check", item=test_id, ran=True, why=why, seconds=seconds)
    return result


def available_memory() -> int | None:
    """Free physical memory in bytes, as the system reports it now; None on a platform that defines no
    measure of it (macOS has no `SC_AVPHYS_PAGES`: `os.sysconf` raises ValueError for the name)."""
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
    try:
        pages = os.sysconf("SC_AVPHYS_PAGES")
    except ValueError:  # the name is not defined here; any other error stays loud
        return None
    return pages * os.sysconf("SC_PAGE_SIZE")


def size_workers(jobs: int, memory_per_worker: int, free_memory: int | None) -> int:
    """W = max(1, min(CPUs, jobs, free memory // memory per worker)), no fixed ceiling (the user's ruling
    of 2026-12-14, ISSUES C5); from CPUs and jobs alone, with MEMORY_UNMEASURED printed, when
    `free_memory` is None."""
    if free_memory is None:
        print(f"Notice: {MEMORY_UNMEASURED}.", flush=True)
        return max(1, min(os.cpu_count() or 1, jobs))
    return max(1, min(os.cpu_count() or 1, jobs, free_memory // memory_per_worker))


def red_workers(test_count: int) -> int:
    """One worker per CPU and per test, fewer when free memory holds fewer red checks (size_workers)."""
    return size_workers(test_count, RED_CHECK_MEMORY, available_memory())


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
