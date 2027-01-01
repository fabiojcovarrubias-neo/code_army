"""Runs of the deploy-testing-forces scripts of this work tree, on a small project of their own.

INTENT: Reach a DONE run and drive a scoped run over it through `lt_run.main`, writing only the
    files its agents write: an evaluation, a write round, an audit and the tests.
OWNS: The project `calc` with its two rules; the agents' files; the reading of a hand-out.
EXCLUDES: Assertions about a rule, but that a step the builder needs exits 0.
SOURCE_OF_TRUTH: deploy-testing-forces references/schema.md "Run folder", "Scoped deploy run";
    cc-slicing/slice_run_start.md SS-24 to SS-28.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path

import lt_gate
import lt_kept
import lt_run
import pytest
from slice_runs import commit, file_of, put, put_json, read
from slice_runs import new_repository as new_git_repository

STUB = {"path": "calc.py", "symbol": "add", "signature": "def add(left, right)"}
SEAM = {**STUB, "name": "calc.add", "resources": []}
VERSION = "import hypothesis; print(hypothesis.__version__)"


lean_baseline = functools.cache(lt_gate.lean_baseline)


def start_less(patch: pytest.MonkeyPatch) -> None:
    """Spare the deploy scripts what gives the same result each time: plugins installed beside
    pytest, of which the small project uses none, and the lean profile's values, which depend on
    the interpreter alone."""
    patch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    patch.delenv("PYTEST_ADDOPTS", raising=False)  # may hold options of a plugin left out here
    for module in (lt_gate, lt_kept):
        patch.setattr(module, "lean_baseline", lean_baseline)


def lt(*arguments: str) -> tuple[int, str]:
    """One call of the deploy script: its exit code and what it prints."""
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        code = lt_run.main(list(arguments))
    return code, printed.getvalue()


def done(*arguments: str) -> str:
    code, printed = lt(*arguments)
    assert code == 0, printed
    return printed


def evaluation() -> dict:
    return {"round": 1, "seams": [SEAM], "boundaries": [], "open_questions": [], "rules": [
        {"id": rule, "statement": f"spec rule {rule}", "source": "spec.md", "risk": "high",
         "risk_reason": "computes a value", "budget": 6, "budget_reason": "room for new tests"}
        for rule in ("R1", "R2")]}


def row(test_id: str) -> dict:
    """The write row of one test: T2 covers R2, every other test R1."""
    return {"id": test_id, "rules": ["R2" if test_id == "T2" else "R1"], "kind": "example",
            "seam": "calc.add", "given": "two numbers", "when": "they are added",
            "then": [f"{test_id} holds"], "anti_gaming": ["another sum per test"],
            "boundaries": [], "test_file": file_of(test_id),
            "test_name": f"test_{test_id.lower()}", "stubs": [STUB], "in_process": True}


def write_round(*test_ids: str, round_no: int = 1, answered: str = "") -> dict:
    """The author's file of a round; `answered` is the finding of the last audit it fixes."""
    responses = [{"finding": answered, "action": "fixed", "note": "rewritten"}] if answered else []
    return {"round": round_no, "tests": [row(test_id) for test_id in test_ids],
            "icaa_outcome": "VERIFIED_LOCAL", "icaa_open": [], "icaa_audits": 1,
            "evaluation_defects": [], **({"responses": responses} if round_no > 1 else {})}


def write_tests(project: Path, *test_ids: str) -> None:
    for test_id in test_ids:
        put(project, file_of(test_id), "from calc import add\n\n\n"
            f"def test_{test_id.lower()}():\n    assert add({test_id[1:]}, 1) == "
            f"{int(test_id[1:]) + 1}\n")


def accept_evaluation(folder: Path) -> None:
    put_json(folder, "evaluation/r1.json", evaluation())
    digest = hashlib.sha256((folder / "evaluation/r1.json").read_bytes()).hexdigest()
    put_json(folder, "evaluation/r1.audit.json", {
        "round": 1, "target_sha256": digest, "verdict": "CLEAN", "findings": []})
    done("--run", str(folder), "advance")


def advance_write(folder: Path, *test_ids: str, round_no: int = 1,
                  answered: str = "") -> tuple[int, str]:
    """The author's round, its tests on disk, then `advance`."""
    write_tests(folder.parents[1], *test_ids)
    put_json(folder, f"write/r{round_no}.json",
             write_round(*test_ids, round_no=round_no, answered=answered))
    return lt("--run", str(folder), "advance")


def advance_audit(folder: Path, round_no: int = 1, holds: bool = False) -> str:
    """The tests' audit, with one major finding when `holds`, then `advance`."""
    findings = [{"id": "F1", "severity": "major", "rule": "R1", "issue": "an issue",
                 "evidence": "a line"}] if holds else []
    put_json(folder, f"audit/r{round_no}.audit.json", {
        "round": round_no, "target_sha256": done("--run", str(folder), "digest").strip(),
        "verdict": "ISSUES" if holds else "CLEAN", "findings": findings})
    return done("--run", str(folder), "advance")


def build_finished_run(root: Path) -> None:
    """A project whose run `a` over T1 and T2 is DONE; T9 stands among its cut ids."""
    new_git_repository(root)
    version = subprocess.run([sys.executable, "-c", VERSION], capture_output=True, text=True,
                             check=True).stdout.strip()
    (root / "conftest.py").unlink()
    (root / "pkg/sub/conftest.py").unlink()
    put(root, "pyproject.toml", '[tool.pytest.ini_options]\npythonpath = ["."]\n\n'
        f'[dependency-groups]\ndev = ["hypothesis=={version}"]\n')
    put(root, "spec.md", "# Adding\nTwo rules.\n")
    put(root, "calc.py", "def add(left, right):\n    raise NotImplementedError\n")
    commit(root)
    done("init", "a", "--spec", str(root / "spec.md"), "--python", sys.executable)
    folder = root / ".lean_tests" / "a"
    accept_evaluation(folder)
    code, printed = advance_write(folder, "T1", "T2")
    assert code == 0, printed
    advance_audit(folder)
    put_json(folder, "state.json", {**read(folder, "state.json"), "cut": ["T9"]})


def moved_to(root: Path) -> Path:
    """The finished run of a copied project, its state naming the copy."""
    folder = root / ".lean_tests" / "a"
    put_json(folder, "state.json", {**read(folder, "state.json"), "project": root.as_posix()})
    return folder


def start(finished: Path, entries: str, *options: str, run_id: str = "s") -> tuple[int, str]:
    return lt("init", run_id, "--spec", str(finished.parents[1] / "spec.md"), "--python",
              sys.executable, "--scope", str(finished), "--entries", entries, *options)


def scoped_run(finished: Path, entries: str) -> Path:
    """A scoped run started over `finished`, its evaluation accepted: it waits for round 1."""
    code, printed = start(finished, entries)
    assert code == 0, printed
    folder = finished.parent / "s"
    accept_evaluation(folder)
    return folder


def item_handed_out(folder: Path) -> str:
    """The `LT_ITEM` of the agent the run waits for."""
    lines = done("--run", str(folder), "status").splitlines()
    return next(line.removeprefix("LT_ITEM: ") for line in lines if line.startswith("LT_ITEM: "))


def scope_of(folder: Path) -> dict:
    return json.loads((folder / "state.json").read_text(encoding="utf-8"))["scope"]
