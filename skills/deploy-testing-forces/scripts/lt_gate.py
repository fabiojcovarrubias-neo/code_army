"""The gate of a deploy-testing-forces run: source checks, then testing-forces' stub and red checks.

INTENT: Accept a write round's files only on evidence measured from disk, by reusing testing-forces'
    stub check, red judge, evidence records and concurrent scheduler unchanged on a lean run.
OWNS: `LeanRun` (only what the reused functions read: project, folder, full, state["python"],
    contract["tests"], test(id)); the red checker bound to it; the gate's order (the row
    projection, whose refusal is the gate's error, then boundaries, then the Hypothesis allow-list,
    then stubs, then every red check at once) and its evidence file
    (`evidence/gate-r<n>.json`, `evidence/final-gate.json`); the text digest and the tests digest
    an audit names; the profile-guard environment of the red checks (`profile_guard`) and its log
    (`evidence/guard/<label>/`), read back by `unwatched`.
INPUTS: The project, the run folder and state (interpreter, base commit), the accepted evaluation,
    the round's rows; the write and evaluation files for the digest.
OUTPUTS: The gate result (errors, boundary bindings, selected and reused tests, workers, seconds),
    written as evidence; the tests digest.
INVARIANTS: The gate stops at the first failing group, so no red check runs while a source check
    fails; red records are keyed on the projected rows DONE writes, so an unchanged test is never
    rerun; the gate never writes state.json; a property rerun without a clean guard line fails the
    gate and loses its red record, so gating the same files again reruns it under the guard (the
    one exception to record reuse).
EXCLUDES: Formats and ICAA routing (lt_formats.py, lt_run.py); refusals and state (lt_run.py); the
    stub check, red judge, records and scheduler themselves (testing-forces, imported unchanged).
DEPENDS_ON: lt_boundaries.py, lt_source_checks.py, lt_contract.py, guard/lt_profile_guard.py
    (loaded by pytest, not imported); testing-forces tf_tests_phase.py, tf_code_checks.py,
    tf_evidence.py.
SOURCE_OF_TRUTH: references/schema.md "The gate", "Stub and red checks", "The profile guard";
    design §6.4-§6.5.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from lt_boundaries import boundary_bindings
from lt_contract import UndeterminedSeamResources, project_rows
from lt_source_checks import settings_errors
from tf_code_checks import stub_check
from tf_evidence import evidence_path, write_json_atomic
from tf_tests_phase import (
    _conftests,
    recorded_red,
    red_check_once,
    red_workers,
    run_red_checks,
    support_files,
)

GUARD = Path(__file__).resolve().parent / "guard"
GUARD_PLUGIN = "lt_profile_guard"
GUARD_ENV = ("PYTEST_ADDOPTS", "PYTHONPATH", "LT_GUARD_LOG", "LT_GUARD_LEAN")
GUARD_FILE = str((GUARD / f"{GUARD_PLUGIN}.py").resolve())
LEAN_PROBE = ("import json, sys; sys.path.insert(0, sys.argv[1]); import lt_profile_guard as g; "
              "print(json.dumps(g.lean_material()))")


class LeanRun:
    """A lean run as testing-forces' red and stub checks read one; projected rows, no state file."""

    def __init__(self, project: Path, folder: Path, state: dict, rows: list[dict],
                 full: bool = False) -> None:
        self.project, self.folder, self.state, self.full = project, folder, state, full
        self._rows = rows

    @property
    def contract(self) -> dict:
        return {"tests": self._rows}

    def test(self, test_id: str) -> dict:
        return next(row for row in self._rows if row["id"] == test_id)


def red_checker(run: LeanRun) -> partial:
    """`red_check_once` bound to the lean run: what `run_red_checks` calls with a test id."""
    return partial(red_check_once, run)


def run_gate(project: Path, folder: Path, state: dict, evaluation: dict, rows: list[dict],
             label: str, full: bool = False) -> dict:
    """Boundaries, allow-list, stubs, then every red check concurrently; evidence `<label>.json`."""
    started = time.monotonic()
    projected, errors = _projection(rows, evaluation)
    run = LeanRun(project, folder, state, projected, full)
    bindings = {}
    if not errors:
        bindings, errors = boundary_bindings(project, rows, evaluation)
    if not errors:
        errors = settings_errors(project, rows, state["base_commit"])
    if not errors:
        errors = stub_check(run)
    tests, selected, workers = run.contract["tests"], [], 0
    if not errors:
        selected = [t["id"] for t in tests if not recorded_red(run, t["id"])]
        workers = red_workers(len(tests))
        log, lean = evidence_path(folder, "guard", label), lean_baseline(state["python"])
        if "unavailable" in lean:
            errors = [f"the lean baseline cannot be computed: {lean['unavailable'][-500:]}"]
        else:
            with profile_guard(log, lean):
                errors = run_red_checks(tests, red_checker(run), workers)
            errors = errors + unwatched(folder, tests, selected, log, lean)
    result = {"errors": errors, "boundaries": bindings, "selected": selected,
              "reused": [t["id"] for t in tests if workers and t["id"] not in selected],
              "workers": workers, "seconds": round(time.monotonic() - started, 3), "full": full}
    write_json_atomic(evidence_path(folder, f"{label}.json"), result)
    return result


def _projection(rows: list[dict], evaluation: dict) -> tuple[list[dict], list[str]]:
    """The projected rows, or none and the refusal as the gate's error: a seam without
    `resources` stops the gate before any check (lt_contract.UndeterminedSeamResources)."""
    try:
        return project_rows(rows, evaluation), []
    except UndeterminedSeamResources as exc:
        return [], [str(exc)]


@contextmanager
def profile_guard(log: Path, lean: dict):
    """The environment every red check inherits (testing-forces runs pytest with `env=None`): the
    profile guard loaded by `-p` from PYTEST_ADDOPTS, importable from PYTHONPATH, logging to `log`,
    comparing with `lean`; restored afterwards. Why the environment: the reused red check takes no
    extra arguments. Why not thread-safe: one gate runs per process (lt_run.py)."""
    shutil.rmtree(log, ignore_errors=True)
    saved = {name: os.environ.get(name) for name in GUARD_ENV}
    os.environ.update(
        PYTEST_ADDOPTS=f"{saved['PYTEST_ADDOPTS'] or ''} -p {GUARD_PLUGIN}".strip(),
        PYTHONPATH=os.pathsep.join(p for p in (str(GUARD), saved["PYTHONPATH"]) if p),
        LT_GUARD_LOG=str(log), LT_GUARD_LEAN=json.dumps(lean))
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def lean_baseline(python: str) -> dict:
    """The lean profile's material values from the project's interpreter with the tests' own import
    resolution but outside the project (`-P`, cwd the guard folder) and with no pytest, conftest or
    plugin loaded, so nothing the tests load can redefine "lean"."""
    try:
        done = subprocess.run([python, "-P", "-c", LEAN_PROBE, str(GUARD)], capture_output=True,
                              text=True, timeout=120, stdin=subprocess.DEVNULL, cwd=GUARD)
        return json.loads(done.stdout) if done.returncode == 0 else {"unavailable": done.stderr}
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return {"unavailable": str(exc)}


def unwatched(folder: Path, rows: list[dict], selected: list[str], log: Path,
              lean: dict) -> list[str]:
    """Each test rerun in this gate that the guard did not watch cleanly: a property with no clean
    line, or any test with a line from another guard file, another baseline, or problems. Its red
    record is deleted, so the same files gated again are rerun under the guard instead of reusing
    a record the guard never saw."""
    verdicts = _guard_verdicts(log, lean)
    errors = []
    for row in rows:
        node = f"{row['test_file']}::{row['test_name']}"
        found = verdicts.get(node, []) if verdicts is not None else ["its log is unreadable"]
        if row["id"] not in selected:
            continue
        why = [v for v in found if v] or ([] if found or row["kind"] != "property" else
                                          [f"no line (is {GUARD_PLUGIN} unregistered?)"])
        if why:
            errors.append(f"{row['id']}: the profile guard did not watch its red check: {why[0]}")
            _forget_red(evidence_path(folder, "red", f"{row['id']}.json"))
    return errors


def _forget_red(record: Path) -> None:
    """Delete a red record the guard did not vouch for; a not-red record stays as evidence."""
    try:
        red = json.loads(record.read_text(encoding="utf-8")).get("outcome") == "red"
    except (OSError, ValueError, AttributeError):
        red = record.exists()
    if red:
        record.unlink(missing_ok=True)


def _guard_verdicts(log: Path, lean: dict) -> dict[str, list[str]] | None:
    """Node (without parameters) -> one verdict per line ("" if clean); None if unreadable."""
    verdicts: dict[str, list[str]] = {}
    for path in sorted(log.glob("*.jsonl")) if log.is_dir() else []:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
                node, problems = entry["node"].split("[")[0], list(entry["problems"])
                guard, used = entry["guard"], entry["lean"]
            except (ValueError, KeyError, TypeError, AttributeError):
                return None
            verdict = "a guard file other than the skill's" if guard != GUARD_FILE else \
                "a baseline other than the gate's" if used != lean else \
                f"it reported problems: {problems[0]}" if problems else ""
            verdicts.setdefault(node, []).append(verdict)
    return verdicts


def text_sha256(path: Path) -> str:
    """The sha256 of a text file read with CRLF as LF: git may rewrite line endings when it stores
    or checks out a file, and that must never change a digest a run recorded (root cause g,
    2026-12-13: committed WC-1 and WC-2 audits no longer matched a fresh checkout)."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def tests_digest(project: Path, write_file: Path, evaluation_file: Path, rows: list[dict],
                 recorded: dict[str, str] | None = None) -> str:
    """What a tests audit names: the write file, the accepted evaluation and, per row, the files its
    red record keys on (test file, stubs, conftests, support modules). `recorded` gives the
    digest of a file no longer on disk as the audit saw it (lt_rebuild: a stub code replaced)."""
    recorded = recorded or {}
    files = set()
    for row in rows:
        files.add(row["test_file"])
        files.update(s["path"] for s in row["stubs"])
        files.update(_conftests(project, row["test_file"]))
        files.update(support_files(project, row["test_file"]))
    digest = hashlib.sha256()
    for name, path in [("write", write_file), ("evaluation", evaluation_file)] + [
            (rel, project / rel) for rel in sorted(files)]:
        content = recorded.get(name) or (text_sha256(path) if path.is_file() else "-")
        digest.update(f"{name}\0{content}\0".encode())
    return digest.hexdigest()
