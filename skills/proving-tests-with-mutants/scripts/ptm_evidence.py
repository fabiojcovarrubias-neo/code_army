"""The green-check record of a proving-tests-with-mutants run: a gate's test runs, once per state.

INTENT: Let the cheap gates (a FIX phase's green-check, an IMPROVE phase's improve-check) run their
    test's repeats once per state of its files and the production code, so code-commander's focused
    verification, its completion audit and `advance` all read one recorded result.
OWNS: The reuse rule of every pass-2 gate record (`reusable`, `why_run`); the green record
    `evidence/green/<T>.json` (digests, node, outcomes, errors, failure text, workers, timing), its
    digests (test file, contract entry, dependency key, the support modules beside the test,
    production-code digest, the assertion
    count the gate holds the test to), and `green_once`.
INPUTS: A run (ptm_run.Run); the test's contract entry and the assertion floor of its gate.
OUTPUTS: The gate's errors, empty when it passes; the record and a run-log line.
INVARIANTS: A record is reused only while every digest it names equals the digest now and never
    under `--full`; a run that could not execute is never recorded; the gate's three conditions
    (production code unchanged, no fewer assertions, green REPEATS times) are all part of it.
EXCLUDES: Running the test (ptm_baseline.py); counting assertions (ptm_diagnosis.py); which
    assertion floor a gate uses and the targeted proof's record (ptm_improve.py); atomic writes,
    validity and the run log (tf_evidence.py).
DEPENDS_ON: ptm_baseline.py; tf_evidence.py, tf_loop.py of the testing-forces skill.
SOURCE_OF_TRUTH: SPEC-parallel-by-default rev 2, user stories 8, 9, 19-21 and "Code-commander's
    exit gate for test phases" (owner decision 1).
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import TYPE_CHECKING

from ptm_baseline import (
    REPEATS,
    EnvironmentFailure,
    code_digest,
    default_deps,
    dependency_key,
    per_test_runs,
    worker_count,
)
from tf_evidence import evidence_path, log_run, trim, valid_record, write_json_atomic
from tf_loop import sha256_file
from tf_tests_phase import support_files

if TYPE_CHECKING:
    from ptm_run import Run


def entry_digest(test: dict) -> str:
    return hashlib.sha256(json.dumps(test, sort_keys=True).encode()).hexdigest()


def green_digests(run: Run, test: dict, assertions_before: int) -> dict:
    path = run.project / test["test_file"]
    deps = run.state.get("deps", {}).get(test["id"]) or default_deps(run, test)
    support = dependency_key(run, support_files(run.project, test["test_file"]))  # helpers a new import may use
    return {"test_file": sha256_file(path) if path.is_file() else None, "entry": entry_digest(test),
            "deps": dependency_key(run, deps), "support": support, "code": code_digest(run),
            "assertions_before": assertions_before}


def green_record_path(run: Run, test_id: str):
    return evidence_path(run.folder, "green", f"{test_id}.json")


def reusable(run: Run, path, digests: dict, kind: str, item: str) -> dict | None:
    """The one reuse rule of a pass-2 record: valid for `digests`, never under `--full`; a reuse is logged."""
    record = None if run.full else valid_record(path, digests)
    if record is not None:
        log_run(run.folder, kind=kind, phase=run.state["phase"], item=item, ran=False,
                why="record valid for the current digests")
    return record


def why_run(run: Run, path) -> str:
    return "--full" if run.full else ("record stale" if path.is_file() else "no record")


def green_once(run: Run, test: dict, assertions: int, assertions_before: int) -> list[str]:
    """The gate's errors for the files now: read from a valid record, else measured once and recorded."""
    path, digests = green_record_path(run, test["id"]), green_digests(run, test, assertions_before)
    record = reusable(run, path, digests, "green-check", test["id"])
    if record is not None:
        return record["errors"]
    why = why_run(run, path)
    errors = []
    if digests["code"] != run.state["code_sha256"]:
        errors.append("the production-code digest changed; a test change may never change production code")
    if assertions < assertions_before:
        errors.append(f"{test['id']} lost assertions: it has {assertions} assert/pytest.raises, fewer than the "
                      f"{assertions_before} before")
    started, failures = time.monotonic(), {}
    try:
        outcomes = per_test_runs(run, [test], failures)[test["id"]]
    except EnvironmentFailure as exc:
        return errors + [str(exc)]
    if outcomes != ["passed"] * len(outcomes):
        errors.append(f"{test['id']} is not green on the real code: {outcomes}")
    seconds = round(time.monotonic() - started, 3)
    write_json_atomic(path, {
        "kind": "green-check", "item": test["id"], "digests": digests,
        "selected": [f"{test['test_file']}::{test['test_name']}"], "outcomes": outcomes, "errors": errors,
        "output": trim(failures.get(test["id"], "")), "outcome": "fail" if errors else "pass",
        "workers": worker_count(REPEATS, run.state["memory_per_worker"]), "seconds": seconds})
    log_run(run.folder, kind="green-check", phase=run.state["phase"], item=test["id"], ran=True, why=why,
            seconds=seconds)
    return errors
