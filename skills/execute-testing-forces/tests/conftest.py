"""Shared helpers: tiny target projects under tmp_path, and real pytest-gremlins sessions on them.

Every Gremlins-dependent test drives the real pytest-gremlins 1.15.1 in the interpreter running
these tests, with this skill's kill guard loaded exactly as a run loads it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
PASS1_SCRIPTS = Path(__file__).resolve().parents[2] / "testing-forces" / "scripts"
# lean contracts
LEAN_SCRIPTS = Path(__file__).resolve().parents[2] / "deploy-testing-forces" / "scripts"
for _path in (SCRIPTS, PASS1_SCRIPTS, LEAN_SCRIPTS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

PYPROJECT = '[tool.pytest.ini_options]\npythonpath = ["src"]\ntestpaths = ["tests"]\n'
SESSION_TIMEOUT = 400  # seconds for one real Gremlins session on a fixture project

import ptm_baseline  # noqa: E402  (the scripts folder is on sys.path above)

REAL_BATCH_COUNT = ptm_baseline.batch_count


SERIAL_MARKER = "serial_timing"


def pytest_configure(config):
    """Register the serial lane (SKILL.md "Testing this skill"): a test whose oracle is real
    wall-clock time against a fixed budget, so concurrent batches exclude it and it runs alone
    after them."""
    config.addinivalue_line(
        "markers", f"{SERIAL_MARKER}: real wall-clock budget; run alone, never beside a batch")


@pytest.fixture(autouse=True)
def one_suite_batch(monkeypatch):
    """The CPU reading pinned saturated, never sampled, so every suite's batch count comes from the real,
    unmodified batch_count on fixed inputs: D22's floor gives two or more parallel-safe tests two batches.
    REAL_BATCH_COUNT stays exported for the tests that name the formula."""
    cpus = os.cpu_count() or 1
    monkeypatch.setattr(ptm_baseline, "cpu_reading", lambda: (cpus, float(cpus)))


def make_project(root: Path, files: dict[str, str]) -> Path:
    """A target project: pyproject with `src` on the path and `tests` as testpaths, plus `files`."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def guard_env(store: Path, guard: bool = True) -> dict[str, str]:
    """The run's environment for a session; `guard=False` models a guard that did not load."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_ADDOPTS", "PYTHONPATH", "ACTIVE_GREMLIN")}
    env.update(PYTHONPATH=str(SCRIPTS), PTM_KILL_LOG=str(store))
    if guard:
        env["PYTEST_ADDOPTS"] = "-p ptm_kill_guard"
    return env


def run_gremlins(project: Path, nodes: list[str], targets: str, store: Path,
                 extra: tuple[str, ...] = ("--gremlin-workers=4", "--gremlin-cache"), guard: bool = True) -> dict:
    """One real Gremlins session with the guard writing into `store`; returns the JSON report."""
    store.mkdir(parents=True, exist_ok=True)
    report = project / "coverage" / "gremlins" / "gremlins.json"
    report.unlink(missing_ok=True)
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *nodes, "--gremlins",
         f"--gremlin-targets={targets}", "--gremlin-report=json", *extra],
        cwd=project, env=guard_env(store, guard), capture_output=True, text=True,
        timeout=SESSION_TIMEOUT, stdin=subprocess.DEVNULL)
    assert done.returncode in (0, 1), done.stdout[-2000:] + done.stderr[-2000:]
    return json.loads(report.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- pass-1 contracts


def _pass1_cli(*argv: str) -> str:
    import contextlib
    import io

    import tf_run

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = tf_run.main(list(argv))
    assert code == 0, out.getvalue()
    return out.getvalue()


def _pass1_accept(run_folder: Path, doc: dict, rel: str) -> None:
    """One round's work and a clean audit of it, then pass 1's own `advance` merges it."""
    from tf_loop import sha256_file

    work = run_folder / rel
    work.parent.mkdir(parents=True, exist_ok=True)
    work.write_text(json.dumps(doc), encoding="utf-8")
    audit = {"round": doc["round"], "target_sha256": sha256_file(work), "verdict": "CLEAN", "findings": []}
    work.with_name(f"r{doc['round']}.audit.json").write_text(json.dumps(audit), encoding="utf-8")
    _pass1_cli("--run", str(run_folder), "advance")


FORCES_DEFAULTS = {
    "INCREMENTAL": {"tier": "every_change", "impact_note": ""},
    "MUTATION": {"mutation": "required", "reason": "the rule has a comparison a mutant can change"},
    "IMPROVEMENT": {"improvement": "none", "reason": "the assertion is exact"},
    "PARALLEL": {"resources": [], "isolation": "none", "serial_with": []},
}


def pass1_contract(project: Path, tests: list[dict], monkeypatch) -> Path:
    """A pass-1 test_contract.json written by pass 1's own merge, up to its DESIGN phase.

    Each entry of `tests`: `file`, `name`, `stubs` (path, symbol, signature), and optional
    `forces` overrides per item, `kills` (expected_kills) or `no_kill_reason`, `in_process`.
    """
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    (project / "spec.md").write_text("# Spec\nThe rules the tests prove.\n", encoding="utf-8")
    _pass1_cli("init", "p1", "--spec", str(project / "spec.md"), "--python", sys.executable)
    run_folder = project / ".testing_forces" / "p1"
    _pass1_accept(run_folder, {"round": 1, "behaviours": [{"statement": "the rules", "source": "spec"}],
                               "seams": [{"name": "calc", "kind": "module", "why": "public"}]},
                  "evaluation/r1.json")
    _pass1_accept(run_folder, {"round": 1, "component": "calc", "behaviours": [
        {"id": "B1", "statement": "the rules", "source": "spec", "from_evaluation": [0]}]}, "contract/r1.json")
    plan = {"title": "a rule", "seam": "calc", "given": "an input", "when": "called", "then": ["the result"],
            "anti_gaming": ["a constant fails"]}
    _pass1_accept(run_folder, {"round": 1, "behaviour": "B1", "tests": [plan] * len(tests)},
                  "behaviours/B1/r1.json")
    ids = [f"T{n}" for n in range(1, len(tests) + 1)]
    for item, defaults in FORCES_DEFAULTS.items():
        entries = [dict({"test": i}, **dict(defaults, **t.get("forces", {}).get(item, {})))
                   for i, t in zip(ids, tests)]
        _pass1_accept(run_folder, {"round": 1, "item": item, "tests": entries}, f"forces/{item}/r1.json")
    for test_id, t in zip(ids, tests):
        doc = {"round": 1, "test": test_id, "test_file": t["file"], "test_name": t["name"],
               "stubs": [{"path": p, "symbol": s, "signature": sig} for p, s, sig in t["stubs"]],
               "in_process": t.get("in_process", True)}
        if "no_kill_reason" in t:
            doc["no_kill_reason"] = t["no_kill_reason"]
        else:
            doc["expected_kills"] = t.get("kills") or [
                {"symbol": t["stubs"][0][1], "operator": "return", "mutation": "return value to None",
                 "killed_by": "the result assertion"}]
        _pass1_accept(run_folder, doc, f"design/{test_id}/r1.json")
    return run_folder / "test_contract.json"


def ptm_cli(*argv: str) -> tuple[int, str]:
    import contextlib
    import io

    import ptm_run

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = ptm_run.main(list(argv))
    return code, out.getvalue()


def ptm_state(project: Path, run_id: str = "r1") -> dict:
    return json.loads((project / ".proving_tests" / run_id / "state.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- run folders and session launches


def edit_state(project, **changes) -> None:
    """Set state keys of a tmp run, as a run folder written before a change would hold them."""
    path = (project / ".proving_tests" / "r1") / "state.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    state.update(changes)
    path.write_text(json.dumps(state), encoding="utf-8")


def set_case_seconds(project, seconds: float) -> None:
    import re

    report = (project / ".proving_tests" / "r1") / "suite.xml"
    report.write_text(re.sub(r'time="[0-9.]+"', f'time="{seconds}"', report.read_text(encoding="utf-8")),
                      encoding="utf-8")


def cut_launches(monkeypatch) -> list[dict]:
    """Every session `advance` launches, recorded and cut at once: no Gremlins process runs."""
    import ptm_gremlins
    import ptm_mutation

    launched = []

    def cut(command, *args, **kwargs):
        launched.append({"command": command, **kwargs})
        if kwargs.get("output"):
            kwargs["output"].parent.mkdir(parents=True, exist_ok=True)
            kwargs["output"].write_text("cut by the test\n", encoding="utf-8")
        return ptm_gremlins.Session(None, None, "cut by the test\n")

    monkeypatch.setattr(ptm_mutation, "run_session", cut)
    return launched


def flag(command: list[str], name: str) -> str | None:
    return next((a.split("=", 1)[1] for a in command if a.startswith(f"--gremlin-{name}=")), None)


def kill_logs(project: Path, key: str = "safe-in") -> dict[str, dict]:
    store = project / ".proving_tests" / "r1" / "gremlins" / "killlog" / key
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in store.glob("*.json")}


def runs_log(project: Path) -> list[dict]:
    path = project / ".proving_tests" / "r1" / "evidence" / "runs.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def collected_order(project, nodes: list[str], seed: int) -> list[str]:
    done = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
                           f"--randomly-seed={seed}", *nodes], cwd=project, capture_output=True, text=True,
                          timeout=120, stdin=subprocess.DEVNULL)
    return [line.strip() for line in done.stdout.splitlines() if "::" in line]


def session_processes(monkeypatch) -> list[tuple[list[str], dict]]:
    """Every Gremlins session process started (command and keyword arguments); probes are not recorded."""
    import ptm_gremlins

    real_popen, started = subprocess.Popen, []

    def recorder(command, *args, **kwargs):
        if "--gremlins" in command:
            started.append((command, kwargs))
        return real_popen(command, *args, **kwargs)

    monkeypatch.setattr(ptm_gremlins.subprocess, "Popen", recorder)
    return started


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    (root / "code.py").write_text("X = 1\n")
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "base"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    return root


@pytest.fixture
def evidence(tmp_path: Path) -> Path:
    folder = tmp_path / "evidence"
    folder.mkdir()
    return folder
