"""The start of a deploy-testing-forces run: the run folder, its first state and the health check.

INTENT: Start a run only on a target that can run every later gate: a git work tree with a base
    commit, an interpreter whose pytest collects with every autoloaded plugin, Hypothesis imported
    and pinned at that version, and a computable lean baseline; otherwise refuse and create nothing.
OWNS: The `init` command (`cmd_init`); the run folder's location (ROOT, `<project>/.lean_tests`),
    the active-run pointer (POINTER) and the state file's name (STATE); the first `state.json`;
    RUN_ID; the health check (`health_check`) and its probe timeout HEALTH_TIMEOUT; recording a
    scoped run's scope (lt_scope.open_scope checks it) in that first state, a split's starting
    at WRITE on the DONE run's evaluation (lt_split.split_start).
INPUTS: The parsed `init` arguments; the project (CLAUDE_PROJECT_DIR or the working directory),
    its spec, git and the interpreter.
OUTPUTS: CLI text; GateError on a refusal, which creates no run folder.
INVARIANTS: A run folder exists only after every check passed; an existing folder is never
    reused; the recorded interpreter is absolute.
EXCLUDES: Every later phase and `state.json` after the first write (lt_run's `Run`); the pin rule
    itself (lt_contract.pin_errors); the lean baseline (lt_gate.lean_baseline).
DEPENDS_ON: lt_contract, lt_gate, lt_scope, lt_split; testing-forces tf_evidence, tf_loop, tf_run;
    git.
SOURCE_OF_TRUTH: references/schema.md "States, caps and ledger" (Health (init)), "The Hypothesis
    pin", "Scoped deploy run"; SKILL.md "Before you start".
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

import lt_scope
import lt_split
from lt_contract import pin_errors
from lt_gate import lean_baseline, text_sha256
from tf_evidence import write_json_atomic
from tf_loop import GateError
from tf_run import _default_python, interpreter_path

ROOT, POINTER, STATE = ".lean_tests", "current", "state.json"
HEALTH_TIMEOUT = 180  # seconds for one interpreter probe
RUN_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
PROBE_TEST = "def test_probe():\n    assert True\n"


def cmd_init(args: argparse.Namespace) -> str:
    if not RUN_ID.fullmatch(args.run_id):
        raise GateError("the run id must be lowercase letters, digits and hyphens")
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    spec, folder = Path(args.spec).resolve(), project / ROOT / args.run_id
    if not spec.is_file():
        raise GateError(f"spec {spec} does not exist")
    if folder.exists():
        raise GateError(f"run folder {folder} already exists")
    if (args.entries is not None or args.split) and not args.scope:
        raise GateError("--entries and --split belong to a scoped run; give --scope too")
    python = interpreter_path(args.python) if args.python else _default_python(project)
    version = health_check(python)
    base = _probe(["git", "rev-parse", "--verify", "HEAD"], project,
                  "the project is not a git work tree with a commit; the run needs a base commit"
                  ).stdout.strip()
    if errors := pin_errors(project, version):
        raise GateError("\n".join(errors))
    rel_spec = spec.relative_to(project) if spec.is_relative_to(project) else spec
    scope = lt_scope.open_scope(args.scope, args.entries, project, rel_spec.as_posix(),
                                args.split) if args.scope else None
    folder.mkdir(parents=True)
    start = lt_split.split_start(folder, Path(scope["parent"])) if scope and "split" in scope \
        else {}
    write_json_atomic(folder / STATE, {
        "run_id": args.run_id, "project": project.as_posix(), "spec": rel_spec.as_posix(),
        "spec_sha256": text_sha256(spec), "python": python, "hypothesis_version": version,
        "base_commit": base, "started": time.time(), "phase": "EVALUATE", "round": 1, "attempt": 1,
        "cut": [], **({"scope": scope} if scope else {}), **start})
    (project / ROOT / POINTER).write_text(args.run_id, encoding="utf-8")
    return f"Run {args.run_id} started in {folder.as_posix()}. Next: run status."


def health_check(python: str) -> str:
    """pytest runs, a one-test project collects with every autoloaded plugin, Hypothesis imports;
    returns its version. Refuses quoting the failing output."""
    _probe([python, "-m", "pytest", "--version"], None, "pytest does not run")
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "test_probe.py").write_text(PROBE_TEST, encoding="utf-8")
        _probe([python, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
               Path(tmp), "pytest cannot collect a one-test project (a plugin fails)")
    code = "import hypothesis; print(hypothesis.__version__)"
    version = _probe([python, "-c", code], None, "hypothesis does not import").stdout.strip()
    if "unavailable" in (lean := lean_baseline(python)):  # what every gate's guard needs
        raise GateError(f"the lean baseline cannot be computed:\n{lean['unavailable'][-2000:]}")
    return version


def _probe(command: list[str], cwd: Path | None, why: str) -> subprocess.CompletedProcess:
    try:
        done = subprocess.run(command, cwd=cwd, capture_output=True, text=True,
                              timeout=HEALTH_TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GateError(f"{why}: {' '.join(command)}: {exc}") from exc
    if done.returncode != 0:
        raise GateError(f"{why}: {' '.join(command)} exited {done.returncode}:\n"
                        f"{(done.stdout + done.stderr)[-2000:]}")
    return done
