"""Drive an execute-testing-forces run: pass 1's tests proven on the real code and by mutants.

INTENT: Be the deterministic mechanism of the execute-testing-forces skill, so the order of
    work, every gate and every state change never depend on the coordinator remembering them.
OWNS: The CLI (the only entry point); putting this folder and pass 1's scripts folder on
    sys.path; the run-folder layout and `Run`, the only writer of `state.json` and
    `contract.json`; `init`, its `--improvement-scope` option and the state `improvement_scope` it
    alone writes (D19); `init`'s gate (contract shape for both pass-1 schemas, a lean
    contract's `test_deps` importable at exactly their versions, stubs now real with unchanged
    signatures, pytest and pytest-gremlins 1.15.1 importable, peak memory measured); the phase
    order and the dispatch of `advance` to each phase's module; `resume` after the builder's fix
    (one builder return counted
    per defective test, then the INIT gate again) or, at WAITING_SPEC, after a spec amendment
    (dispatched to ptm_spec_gaps.resume_after_spec, D20); the exit-gate commands `green-check` and `prove`
    (`GATES`, each naming the evidence record it wrote or read), `improve-check` among them; the
    `--full` flag (`Run.full`); the agents' own `check` command for every agent-file kind.
INPUTS: The pass-1 `test_contract.json` named at `init`; the project's files; the interpreter
    recorded at `init`.
OUTPUTS: CLI subcommands (see `main`); exit 0 on success, 1 on a refusal (the reason on stdout),
    2 on misuse.
INVARIANTS: Pass 2 never writes pass 1's files. A test is green only for the files it was
    measured on. A stub still `raise NotImplementedError`, or with a changed signature, is a code
    defect for the builder, never something this run fixes. After the builder's fix `resume` reruns the INIT gate, so a
    builder's fix is measured before BASELINE selects the tests it made stale; `resume` accepts only
    WAITING_BUILDER and WAITING_SPEC. A lean contract
    without a hypothesis pin, or whose pins do not import at their versions, is refused at INIT.
EXCLUDES: Running a test (ptm_baseline.py); caps, refusals and the next action (ptm_loop.py);
    the DIAGNOSIS phase, its green-check gate and the BUILDER_CAP block (ptm_diagnosis.py);
    mutants (ptm_gremlins.py); judging a test or a diagnosis (the agents); writing test code
    (code-commander).
DEPENDS_ON: ptm_baseline.py, ptm_checkpoint.py, ptm_compare.py, ptm_diagnosis.py, ptm_final.py, ptm_formats.py,
    ptm_improve.py, ptm_loop.py, ptm_mutation.py, ptm_spec_gaps.py in this folder;
    tf_code_checks.py, tf_loop.py and tf_run.py of the testing-forces skill.
SOURCE_OF_TRUTH: design §2 phase table, §2.1, §2.2, §2.3 (resume, BUILDER_CAP), §2.6 step 3
    (`prove`), §2.7, §3 "Run
    folder"; for the shapes that differ
    from §3 (the baseline checkpoint record, an INIT defect, the added state keys),
    references/schema.md "Deltas from the approved design" D1-D3, D18 (lean-tests/1) and D19
    (the improvement scope).
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# Why: the skill runs this file as `python3.12 -I ptm_run.py`; -I leaves the script's folder off
# sys.path, and pass 1's modules import each other by bare name from their own folder.
_SCRIPTS = Path(__file__).resolve().parent
PASS1_SCRIPTS = _SCRIPTS.parents[1] / "testing-forces" / "scripts"
if not PASS1_SCRIPTS.is_dir():
    sys.exit(f"the testing-forces scripts folder {PASS1_SCRIPTS} is missing; install testing-forces")
for _folder in (str(_SCRIPTS), str(PASS1_SCRIPTS)):
    if _folder not in sys.path:
        sys.path.insert(0, _folder)

from ptm_baseline import (  # noqa: E402
    MEMORY_FLOOR,
    EnvironmentFailure,
    code_digest,
    code_files,
    plugin_env,
    run_once,
)
from ptm_checkpoint import run_checkpoint  # noqa: E402
from ptm_compare import SCOPES, advance_comparison, bindings_errors  # noqa: E402
from ptm_diagnosis import (  # noqa: E402
    advance_diagnosis,
    green_check,
    hand_to_builder,
    start_diagnosis,
)
from ptm_final import advance_final  # noqa: E402
from ptm_formats import CHECK_KINDS, check_agent_file, check_design  # noqa: E402
from ptm_improve import advance_improvement, improve_check, prove, proving_test  # noqa: E402
from ptm_loop import DEFECTS, fail, next_action  # noqa: E402
from ptm_mutation import advance_mutation  # noqa: E402
from ptm_spec_gaps import resume_after_spec  # noqa: E402
from tf_code_checks import (  # noqa: E402
    _find_symbol,
    _is_stub_body,
    _signature_of,
    _signature_params,
)
from tf_loop import GateError, block, read_json, sha256_file  # noqa: E402
from tf_run import _default_python, write_json  # noqa: E402

ROOT = ".proving_tests"
POINTER = "current"
STATE = "state.json"
CONTRACT = "contract.json"
SCHEMAS = ("testing-forces/1", "lean-tests/1")  # pass 1's and deploy-testing-forces' (D18)
GREMLINS_VERSION = "1.15.1"  # exact: the guard and the cache purge rest on its internals (§5.1)
RUN_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
TEST_FIELDS = ("test_file", "test_name", "stubs", "forces")


class Run:
    """One run folder; only this class writes state.json and contract.json."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.state = read_json(folder / STATE)
        self.project = Path(self.state["project"])
        self.full = False  # `--full`: no evidence record is reused and no selection narrows a run

    def save(self) -> None:
        write_json(self.folder / STATE, self.state)

    @property
    def contract(self) -> dict:
        return read_json(self.folder / CONTRACT)

    def save_contract(self, contract: dict) -> None:
        write_json(self.folder / CONTRACT, contract)

    def tests(self) -> list[dict]:
        """The pass-1 contract's tests, then the tests this run added, in order."""
        contract = self.contract
        return contract["tests"] + contract["added_tests"]

    def test(self, test_id: str) -> dict:
        for test in self.tests():
            if test["id"] == test_id:
                return test
        raise GateError(f"no test {test_id} in the run's contract")


def find_run(run_arg: str | None) -> Run:
    if run_arg:
        return Run(Path(run_arg).resolve())
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    pointer = project / ROOT / POINTER
    if not pointer.exists():
        raise GateError(f"no active run: {pointer} is missing; run init or pass --run")
    return Run(project / ROOT / pointer.read_text(encoding="utf-8").strip())


# ---------------------------------------------------------------- INIT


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
        return "the body is still `raise NotImplementedError`"
    return None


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


def require_tools(python: str) -> None:
    """pytest importable and pytest-gremlins exactly GREMLINS_VERSION in the project's interpreter."""
    probe = "import pytest, pytest_gremlins; print(pytest_gremlins.__version__)"
    try:
        done = subprocess.run([python, "-c", probe], capture_output=True, text=True, timeout=120,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        done = None
    if done is None or done.returncode != 0:
        raise GateError(f"the interpreter {python} cannot import pytest and pytest_gremlins; pass --python")
    if done.stdout.strip() != GREMLINS_VERSION:
        raise GateError(f"pytest-gremlins is {done.stdout.strip()}; this skill needs exactly {GREMLINS_VERSION}")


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


def cmd_init(args: argparse.Namespace) -> str:
    if not RUN_ID.fullmatch(args.run_id):
        raise GateError("the run id must be lowercase letters, digits and hyphens")
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    source = Path(args.contract).resolve()
    contract = read_json(source)
    errors = contract_errors(contract)
    if errors:
        raise GateError("the contract is not a pass-1 contract:\n" + "\n".join(errors))
    folder = project / ROOT / args.run_id
    if folder.exists():
        raise GateError(f"run folder {folder} already exists")
    python = args.python or _default_python(project)
    require_tools(python)
    if dep_errors := dependency_errors(python, contract.get("test_deps", {})):
        raise GateError("\n".join(dep_errors))
    folder.mkdir(parents=True)
    write_json(folder / CONTRACT, dict(contract, source_sha256=sha256_file(source), added_tests=[]))
    write_json(folder / STATE, {
        "run_id": args.run_id, "project": project.as_posix(), "python": python,
        "contract_source": source.as_posix(), "contract_sha256": sha256_file(source),
        "improvement_scope": args.improvement_scope,
        "memory_per_worker": None, "testpaths": [], "phase": "INIT", "item": None, "round": 0, "code_sha256": None,
        "cache_cleared": False, "session": 0, "checkpoint": 0, "green": {}, "deps": {}, "failures": {},
        "fixes": {}, "builder_returns": {}})
    (project / ROOT / POINTER).write_text(args.run_id, encoding="utf-8")
    run = Run(folder)
    init_gate(run)
    return f"Run {args.run_id} started in {folder}. Next:\n{next_action(run)}"


def init_gate(run: Run) -> None:
    """Stubs real and unchanged, else WAITING_BUILDER; then memory and the code digest; BASELINE."""
    defects = stub_defects(run.project, run.tests())
    if defects:
        hand_to_builder(run, defects)
        return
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


# ---------------------------------------------------------------- BASELINE


def advance_baseline(run: Run) -> str:
    """Stale tests REPEATS times each, then one suite checkpoint over every collected test (§2.2,
    §2.8). A node the per-test runs did not collect stays out of the suite, so it cannot stop the
    suite's collection and turn every other test `missing`."""
    record, not_green = run_checkpoint(run)
    if not_green:
        start_diagnosis(run, not_green)
    else:
        run.state.update(phase="MUTATION", item=None, round=0)
        run.save()
    verdicts = {t: r["verdict"] for t, r in record["tests"].items() if r["verdict"] != "green"}
    return f"Baseline checkpoint {run.state['checkpoint']}: not green {verdicts or 'none'}. Next:\n{next_action(run)}"


def advance_init(run: Run) -> str:
    """Retry the INIT gate after a refused measurement; each refusal counts toward FAILURE_CAP."""
    init_gate(run)
    return f"INIT gate: phase {run.state['phase']}. Next:\n{next_action(run)}"


def resume(run: Run) -> str:
    """After the builder's fix: count a return per defective test (BUILDER_CAP), then INIT again.
    At WAITING_SPEC, after the human's spec amendment instead (D20)."""
    if run.state["phase"] == "WAITING_SPEC":
        return resume_after_spec(run)
    if run.state["phase"] != "WAITING_BUILDER":
        raise GateError("resume is for a run waiting for the builder or for the spec; "
                        f"the run is {run.state['phase']}")
    returns = run.state.setdefault("builder_returns", {})
    for test_id in dict.fromkeys(d["test"] for d in read_json(run.folder / DEFECTS)["defects"]):
        returns[test_id] = returns.get(test_id, 0) + 1
    run.state.update(phase="INIT", item=None, round=0)
    run.save()
    init_gate(run)
    return f"Resumed: phase {run.state['phase']}. Next:\n{next_action(run)}"


def cmd_check(run: Run, kind: str, path: str) -> str:
    """An agent's own check of the file it wrote: the format, its round and any digest it names."""
    doc = read_json(Path(path))
    item = run.state.get("item")
    checked = proving_test(run, item) if run.state["phase"] == "IMPROVEMENT" and kind == "check" else None
    if checked:
        errors = check_agent_file(kind, doc, checked["id"], run.state.get("round"))
    elif kind == "bindings":
        errors = bindings_errors(run, doc)
    elif kind == "design":
        errors = check_design(doc, run, item)
    else:
        errors = check_agent_file(kind, doc, item, run.state.get("round"))
    if doc.get("round") != run.state.get("round"):
        errors.append(f"round must be {run.state.get('round')}")
    if kind in ("audit", "check-audit") and not errors:
        target = Path(path).with_name(Path(path).name.replace(".audit.json", ".json"))
        if not target.is_file() or doc["target_sha256"] != sha256_file(target):
            errors.append(f"target_sha256 does not match {target.name} as it is now")
    if kind == "check" and not errors:
        test_file = run.project / (checked or run.test(item))["test_file"]
        if doc["test_file_sha256"] != sha256_file(test_file):
            errors.append("test_file_sha256 does not match the test file as it is now")
    if errors:
        raise GateError("\n".join(errors))
    return "valid"


ADVANCE = {"INIT": advance_init, "BASELINE": advance_baseline, "DIAGNOSIS": advance_diagnosis,
           "MUTATION": advance_mutation, "COMPARISON": advance_comparison, "IMPROVEMENT": advance_improvement,
           "FINAL": advance_final}


def advance(run: Run) -> str:
    phase = run.state["phase"]
    if phase not in ADVANCE:
        raise GateError(f"the run is {phase}: {next_action(run)}")
    return ADVANCE[phase](run)


# ---------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ptm_run.py")
    parser.add_argument("--run", help="run folder (default: the project's active run)")
    parser.add_argument("--full", action="store_true", help="reuse no record and select no subset: run everything")
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("run_id")
    init.add_argument("--contract", required=True, help="the pass-1 test_contract.json")
    init.add_argument("--python", help="interpreter that runs the project's pytest and pytest-gremlins")
    init.add_argument("--improvement-scope", choices=SCOPES, default="risk",
                      help="risk: a lean contract improves only the survivors high-risk "
                           "coverage reaches; all: every survivor whatever its risk "
                           "(only when the human sets that bar)")
    sub.add_parser("status")
    sub.add_parser("advance")
    sub.add_parser("resume")
    proving = sub.add_parser("prove")
    proving.add_argument("item")
    green = sub.add_parser("green-check")
    green.add_argument("test")
    improving = sub.add_parser("improve-check")
    improving.add_argument("item")
    check = sub.add_parser("check")
    check.add_argument("kind", choices=CHECK_KINDS)
    check.add_argument("path")
    digest = sub.add_parser("digest")
    digest.add_argument("path")
    blocked = sub.add_parser("block")
    blocked.add_argument("reason")
    args = parser.parse_args(argv)
    try:
        print(_dispatch(args))
        return 0
    except GateError as exc:
        print(exc)
        return 1


# The exit gates code-commander runs: the check and what passing it means.
GATES = {"prove": (prove, "the test is green, the code unchanged, and the mutant killed by it in a fresh session"),
         "green-check": (green_check, "green on the real code, no weaker, and the production code is unchanged"),
         "improve-check": (improve_check, "green on the real code, no weaker, and the production code is unchanged")}
RECORDS = {"prove": "prove", "green-check": "green", "improve-check": "green"}


def _record_name(run: Run, command: str, target: str) -> str:
    """The record a gate wrote: a test's green record, named by the item's test for improve-check."""
    return proving_test(run, target)["id"] if command == "improve-check" else target


def _dispatch(args: argparse.Namespace) -> str:
    if args.command == "init":
        return cmd_init(args)
    if args.command == "digest":
        return sha256_file(Path(args.path))
    run = find_run(args.run)
    run.full = args.full
    if args.command == "status":
        s = run.state
        return f"Phase {s['phase']}, item {s.get('item')}, round {s.get('round')}.\n{next_action(run)}"
    if args.command == "advance":
        return advance(run)
    if args.command == "resume":
        return resume(run)
    if args.command == "check":
        return cmd_check(run, args.kind, args.path)
    if args.command in GATES:
        check, done = GATES[args.command]
        target = args.test if args.command == "green-check" else args.item
        errors = check(run, target)
        where = f"evidence/{RECORDS[args.command]}/{_record_name(run, args.command, target)}.json"
        if errors:
            raise GateError("\n".join(errors) + f"\n(recorded in {where})")
        return f"{target}: {done} (recorded in {where})"
    block(run, args.reason)
    return f"BLOCKED: {args.reason}"


if __name__ == "__main__":
    sys.exit(main())
