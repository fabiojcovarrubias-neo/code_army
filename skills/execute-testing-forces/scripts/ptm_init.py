"""The INIT phase of an execute-testing-forces run: is the code ready to be proven, and which tests.

INTENT: Start a run, and every resume through INIT, only on code whose tests can be measured: a pass-1
    contract of a known schema, pytest and pytest-gremlins 1.15.1 in the project's interpreter, a lean
    contract's pins at their versions, coverage able to measure subprocesses, and every stub of the run's tests built with its contract
    signature; in built-pieces mode the tests of unbuilt stubs are left out instead (§3.6.3 item 1).
OWNS: The contract-shape check (`contract_errors`, both pass-1 schemas, D18); the tool and pin probes
    (`require_tools`, `dependency_errors`); the stub check (`stub_defects`, an INIT defect's shape D2;
    `unbuilt_tests`, `UNBUILT`); the INIT measurement (memory per worker, pytest's resolved testpaths);
    when the approved list of mutants is read (ptm_chosen.py, D26); the INIT gate itself
    (`init_gate`: the state `left_out` in built-pieces mode, then WAITING_BUILDER,
    BLOCKED or BASELINE with the code digest); `advance_init`; the built-pieces condition to resume at
    DONE (`require_built`).
INPUTS: A run (ptm_run.Run) in phase INIT; its contract, state `built_pieces`, the project's files and
    interpreter.
OUTPUTS: State changes saved through the run (`left_out`, `memory_per_worker`, `testpaths`,
    `code_sha256`, phase); `defects.json` through ptm_diagnosis.hand_to_builder; GateError on a refusal.
INVARIANTS: A stub still `raise NotImplementedError`, or with a changed signature, is a code defect for
    the builder, never something this run fixes; in built-pieces mode only an unbuilt stub's test is
    left out, a built piece's defect still waits for the builder, and a run with no built test blocks.
    A lean contract without a hypothesis pin, or whose pins do not import at their versions, is
    refused. An empty production file set blocks (fail closed: its digest would prove nothing).
EXCLUDES: The run folder, `init` and `resume` dispatch (ptm_run.py); the builder hand-off and
    `defects.json` (ptm_diagnosis.py); running a test (ptm_baseline.py).
DEPENDS_ON: ptm_baseline.py, ptm_diagnosis.py, ptm_loop.py; tf_code_checks.py, tf_loop.py of the
    testing-forces skill.
SOURCE_OF_TRUTH: design §2.1 (INIT), §2.3 (resume); references/schema.md D2, D18;
    CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 1 (built-pieces mode).
"""

from __future__ import annotations

import ast
import json
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from ptm_baseline import (
    MEMORY_FLOOR,
    EnvironmentFailure,
    code_digest,
    code_files,
    plugin_env,
    run_once,
)
from ptm_chosen import take_chosen
from ptm_diagnosis import hand_to_builder
from ptm_loop import fail, next_action
from tf_code_checks import _find_symbol, _is_stub_body, _signature_of, _signature_params
from tf_loop import GateError, block

if TYPE_CHECKING:
    from ptm_run import Run

SCHEMAS = ("testing-forces/1", "lean-tests/1")  # pass 1's and deploy-testing-forces' (D18)
GREMLINS_VERSION = "1.15.1"  # exact: the guard and the cache purge rest on its internals (§5.1)
TEST_FIELDS = ("test_file", "test_name", "stubs", "forces")


def contract_errors(contract: dict) -> list[str]:
    if contract.get("schema") not in SCHEMAS:
        return [f"schema must be one of {', '.join(SCHEMAS)}"]
    deps = contract.get("test_deps", {})
    if not isinstance(deps, dict) or not all(isinstance(v, str) for v in deps.values()):
        return ["test_deps: a map of package name to its exact version"]
    if contract["schema"] == SCHEMAS[1] and "hypothesis" not in deps:
        return ["test_deps: a lean-tests/1 contract pins hypothesis (its properties were proven red "
                "under that version)"]
    tests = contract.get("tests")
    if not isinstance(tests, list) or not tests:
        return ["tests: the contract lists no test"]
    return [f"{t.get('id')}: missing {field}" for t in tests for field in TEST_FIELDS if field not in t]


UNBUILT = "the body is still `raise NotImplementedError`"  # a stub the builder has not replaced yet


def _stub_defect(project: Path, stub: dict) -> str | None:
    """None when the symbol exists, keeps its contract signature and is no longer a stub."""
    path = project / stub["path"]
    if not path.is_file():
        return "the file does not exist"
    try:
        node = _find_symbol(ast.parse(path.read_text(encoding="utf-8")), stub["symbol"])
    except SyntaxError as exc:
        return f"the file does not parse ({exc})"
    if node is None:
        return "the symbol is not defined"
    if _signature_of(node) != _signature_params(stub["signature"]):
        return f"the signature is {_signature_of(node)}"
    bodies = [node] if not isinstance(node, ast.ClassDef) else [
        n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if any(_is_stub_body(fn) for fn in bodies):
        return UNBUILT
    return None


def unbuilt_tests(project: Path, tests: list[dict]) -> list[str]:
    """The ids of the tests with at least one stub still unbuilt, in contract order (built-pieces mode)."""
    return [t["id"] for t in tests if any(_stub_defect(project, s) == UNBUILT for s in t["stubs"])]


def stub_defects(project: Path, tests: list[dict]) -> list[dict]:
    defects, seen = [], set()
    for test in tests:
        for stub in test["stubs"]:
            where = f"{stub['path']}::{stub['symbol']}"
            if where in seen:
                continue
            seen.add(where)
            observed = _stub_defect(project, stub)
            if observed:
                defects.append({"test": test["id"], "stub": where, "observed": observed,
                                "expected": f"real code with the signature `{stub['signature']}`"})
    return defects


COVERAGE_MIN = (7, 10)  # the first coverage with `[run] patch = subprocess` (ptm_child_coverage, §3.6.3 item 8)


def require_tools(python: str) -> None:
    """pytest importable, pytest-gremlins exactly GREMLINS_VERSION, and coverage at least COVERAGE_MIN in
    the project's interpreter: an older coverage ignores `patch = subprocess`, so a test's subprocess
    lines would be lost silently (fail closed, §3.6.3 item 8)."""
    probe = ("import coverage, pytest, pytest_gremlins; "
             "print(pytest_gremlins.__version__, *coverage.version_info[:2])")
    try:
        done = subprocess.run([python, "-c", probe], capture_output=True, text=True, timeout=120,
                              stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise GateError(f"the interpreter {python} was not found; pass --python") from None
    except (OSError, subprocess.TimeoutExpired):
        done = None
    if done is None or done.returncode != 0:
        raise GateError(f"the interpreter {python} cannot import coverage, pytest and pytest_gremlins; "
                        "pass --python")
    gremlins, *coverage = done.stdout.split()
    if gremlins != GREMLINS_VERSION:
        raise GateError(f"pytest-gremlins is {gremlins}; this skill needs exactly {GREMLINS_VERSION}")
    if tuple(map(int, coverage)) < COVERAGE_MIN:
        raise GateError(f"coverage is {'.'.join(coverage)}; this skill needs {'.'.join(map(str, COVERAGE_MIN))} "
                        "or later to measure a test's subprocesses")


DEP_PROBE = ("import importlib, importlib.metadata, json, sys\nfound = {}\n"
             "for name in sys.argv[1:]:\n    try:\n        importlib.import_module(name)\n"
             "        found[name] = importlib.metadata.version(name)\n"
             "    except Exception:\n        found[name] = None\nprint(json.dumps(found))\n")


def dependency_errors(python: str, test_deps: dict[str, str]) -> list[str]:
    """Each `test_deps` package imports in the project's interpreter at exactly its recorded version
    (D18, P7): a lean contract's properties were proven red under that Hypothesis."""
    if not test_deps:
        return []
    try:
        done = subprocess.run([python, "-c", DEP_PROBE, *sorted(test_deps)], capture_output=True,
                              text=True, timeout=120, stdin=subprocess.DEVNULL)
        found = json.loads(done.stdout) if done.returncode == 0 else {}
    except (OSError, subprocess.TimeoutExpired, ValueError):
        found = {}
    return [f"{name}=={version} is in the contract's test_deps; the interpreter {python} has "
            f"{found.get(name) or 'none'}" for name, version in sorted(test_deps.items())
            if found.get(name) != version]


def measure_project(run: Run) -> None:
    """One per-test run under ptm_contexts: memory_per_worker = max(MEMORY_FLOOR, 2 x its peak)
    (§4), and the test roots pytest itself resolved (every command passes `--rootdir`)."""
    with tempfile.TemporaryDirectory() as tmp:
        peak, config = Path(tmp) / "peak.txt", Path(tmp) / "config.json"
        env = plugin_env(PTM_PEAK_FILE=str(peak), PTM_CONFIG_FILE=str(config))
        try:
            run_once(run, run.tests()[0], ("-p", "ptm_contexts"), env)
        except EnvironmentFailure as exc:
            fail(run, f"the INIT measurement could not run: {exc}")
        if not peak.is_file() or not config.is_file():
            fail(run, "the INIT measurement wrote nothing; ptm_contexts did not load")
        resolved = json.loads(config.read_text(encoding="utf-8"))
        run.state["memory_per_worker"] = max(MEMORY_FLOOR, 2 * int(peak.read_text(encoding="utf-8")))
        run.state["testpaths"] = resolved["testpaths"]


def init_gate(run: Run) -> None:
    """Stubs real and unchanged, else WAITING_BUILDER; then memory and the code digest; BASELINE.
    In built-pieces mode the tests of unbuilt stubs are left out first (state `left_out`, §3.6.3 item 1),
    so only a built piece's defect waits for the builder."""
    if run.state.get("built_pieces"):
        run.state["left_out"] = unbuilt_tests(run.project, run.all_tests())
        if not run.tests():
            block(run, "built-pieces mode: no test has every stub built yet, so there is nothing to prove")
            raise GateError(next_action(run))
    defects = stub_defects(run.project, run.tests())
    if defects:
        hand_to_builder(run, defects)
        return
    take_chosen(run)
    measure_project(run)
    stubs = {s["path"] for t in run.tests() for s in t["stubs"]}
    if not code_files(run.project, stubs, run.state["testpaths"]):
        # Fail closed: an empty file set gives a constant digest, so every "code unchanged" gate
        # would pass whatever the production code became (pytest testpaths cover the source roots).
        block(run, "no production file is left under the stub packages once pytest's testpaths are "
                   f"excluded (testpaths {run.state['testpaths']}); the code digest would prove nothing")
        raise GateError(next_action(run))
    run.state["code_sha256"] = code_digest(run)
    run.state.update(phase="BASELINE", item=None, round=0)
    run.save()


def advance_init(run: Run) -> str:
    """Retry the INIT gate after a refused measurement; each refusal counts toward FAILURE_CAP."""
    init_gate(run)
    return f"INIT gate: phase {run.state['phase']}. Next:\n{next_action(run)}"



def require_built(run: Run) -> None:
    """On an unchanged source contract a run resumes at DONE only in built-pieces mode, once a left-out test
    has every stub built (§3.6.3 item 1)."""
    if not run.state.get("built_pieces"):
        raise GateError("the run is DONE and its source contract is unchanged; only a built-pieces run "
                        "resumes then, when another unit is built")
    left_out = run.state["left_out"]
    if unbuilt_tests(run.project, [t for t in run.all_tests() if t["id"] in left_out]) == left_out:
        raise GateError(f"the run is DONE and no left-out test is built yet ({', '.join(left_out)}); "
                        "resume once another unit is built")
