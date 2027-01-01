"""Drive a testing-forces run: one item at a time, author then auditor, into one JSON test contract.

INTENT: Be the deterministic mechanism of the testing-forces skill, so the order of work, the shape
    of every agent's output, the merge into the test contract and the fail-first check never
    depend on the coordinator remembering them.
OWNS: The CLI (the only entry point), the run-folder layout and the run's state and contract
    (`Run`: only it writes `state.json` and `test_contract.json`), the phase order and the items
    of each phase, `init`, the `--full` flag (`Run.full`: no evidence record is reused),
    advancing an author-auditor round (ROUND_CAP), merging an accepted fragment into the contract,
    and keeping a clean audit's minor findings as state `minors` for
    the next author-auditor writer (`record_minors`).
INPUTS: The component spec named at `init`; agents' files in the run folder; the project's pytest,
    run by the interpreter recorded at `init`.
OUTPUTS: CLI subcommands (see `main`); exit 0 on success, including an `advance` that only hands
    the round to its next writer or auditor; 1 on a refusal: an invalid or stale file, a failed
    check or gate, or a cap that blocks the run (reasons on stdout); 2 on misuse.
INVARIANTS: An item is merged only when the audit of its latest round names that round's file by
    digest and has no critical or major finding; no author-auditor item runs past ROUND_CAP rounds
    unless a standing rule continued that cap, which state `standing_rules` records.
EXCLUDES: Judging the content of an evaluation, contract, behaviour, forces determination, design
    or test (the agents do); writing test or stub code (code-commander does); running tests against
    production code, running mutants, incremental or parallel execution (a separate skill's second
    pass: FORCES only records what that pass will need); any network or LLM call; the shared loop
    primitives and status (tf_loop.py); continuing a cap (tf_standing_rule.py); the TESTS phase
    (tf_tests_phase.py); rendering
    cc_contract.md (tf_cc_contract.py); the format checks (tf_formats.py); the stub and red checks
    (tf_code_checks.py).
DEPENDS_ON: tf_loop.py, tf_standing_rule.py, tf_tests_phase.py, tf_cc_contract.py,
    tf_formats.py, tf_code_checks.py, tf_evidence.py, all in this script's folder.
SOURCE_OF_TRUTH: the skill's SKILL.md and references/schema.md.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

# Why: the skill runs this file as `<python> -I tf_run.py`, and -I (which implies -P) leaves the
# script's own folder off sys.path, so its sibling modules are found only through this entry.
_SCRIPTS = str(Path(__file__).resolve().parent)
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

from tf_cc_contract import render_cc_contract  # noqa: E402
from tf_code_checks import stub_check  # noqa: E402
from tf_evidence import write_json_atomic  # noqa: E402
from tf_formats import (  # noqa: E402
    FORCES_ITEMS,
    check_audit,
    check_behaviour_fragment,
    check_check,
    check_contract_fragment,
    check_design_fragment,
    check_evaluation,
    check_forces_fragment,
)
from tf_loop import (  # noqa: E402
    CONTRACT,
    FAILURE_CAP,  # noqa: F401  (re-exported: the tests read the caps through tf_run)
    LOOP_PHASES,
    MUTATION_TOOL,
    STUBS_ITEM,
    GateError,
    _evaluation_count,
    _next_round,
    _red_key,  # noqa: F401  (re-exported: the tests reach it through tf_run)
    _test_file_sha,
    _valid_audit,
    block,
    fail,
    next_action,
    read_json,
    restart_rounds,
    sha256_file,
    validate_work,
    writer_lines,
)
from tf_standing_rule import COMMAND, add_parser, apply_standing_rule  # noqa: E402
from tf_tests_phase import (  # noqa: E402
    CHECK_CAP,  # noqa: F401  (re-exported: the tests read the caps through tf_run)
    _advance_tests,
    red_check_once,
    red_record_path,
)

ROOT = ".testing_forces"
POINTER = "current"
STATE = "state.json"
ROUND_CAP = 5  # author-auditor rounds per item
SCHEMA = "testing-forces/1"
PHASES = ("EVALUATION", "CONTRACT", "BEHAVIOURS", "FORCES", "DESIGN", "TESTS", "DONE", "BLOCKED")
RUN_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def write_json(path: Path, value: dict) -> None:
    """Every state and contract file is replaced whole (tf_evidence.py), so concurrent runs and an
    interrupted command never leave half a file."""
    write_json_atomic(path, value)


# ---------------------------------------------------------------- the run


class Run:
    """One run folder and its state; only this class writes state.json and test_contract.json."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.state = read_json(folder / STATE)
        self.project = Path(self.state["project"])
        self.full = False  # `--full`: no record is reused, every check runs again

    # -- persistence

    def save(self) -> None:
        write_json(self.folder / STATE, self.state)

    @property
    def contract(self) -> dict | None:
        path = self.folder / CONTRACT
        return read_json(path) if path.exists() else None

    def save_contract(self, contract: dict) -> None:
        write_json(self.folder / CONTRACT, contract)

    # -- item paths

    def item_dir(self, phase: str | None = None, item: str | None = None) -> Path:
        phase = phase or self.state["phase"]
        item = item or self.state["item"]
        if phase == "TESTS":
            return self.folder / "checks" / item
        directory = LOOP_PHASES[phase][0]
        return self.folder / directory if phase in ("EVALUATION", "CONTRACT") else self.folder / directory / item

    def work_file(self, round_no: int | None = None) -> Path:
        return self.item_dir() / f"r{round_no or self.state['round']}.json"

    def audit_file(self, round_no: int | None = None) -> Path:
        return self.item_dir() / f"r{round_no or self.state['round']}.audit.json"

    # -- items of each phase

    def items(self, phase: str) -> list[str]:
        contract = self.contract
        if phase in ("EVALUATION",):
            return ["evaluation"]
        if phase == "CONTRACT":
            return ["contract"]
        if phase == "BEHAVIOURS":
            return [b["id"] for b in contract["behaviours"]]
        if phase == "FORCES":
            return list(FORCES_ITEMS)
        if phase == "DESIGN":
            return [t["id"] for t in contract["tests"]]
        if phase == "TESTS":
            return [STUBS_ITEM] + [t["id"] for t in contract["tests"]]
        return []

    def enter(self, phase: str) -> None:
        self.state["phase"] = phase
        items = self.items(phase)
        self.state["item"] = items[0] if items else None
        self.state["round"] = 1
        if phase == "TESTS":
            render_cc_contract(self)
        if phase in LOOP_PHASES or phase == "TESTS":
            if not items:
                raise GateError(f"{phase} has no items: the contract lists nothing to work on")

    def next_item(self) -> None:
        items = self.items(self.state["phase"])
        index = items.index(self.state["item"]) + 1
        if index < len(items):
            self.state["item"] = items[index]
            self.state["round"] = 1
            return
        following = PHASES[PHASES.index(self.state["phase"]) + 1]
        if following == "DONE":
            self.state.update(phase="DONE", item=None, round=0)
        else:
            self.enter(following)

    def test(self, test_id: str) -> dict:
        for t in self.contract["tests"]:
            if t["id"] == test_id:
                return t
        raise GateError(f"no test {test_id} in the contract")


def find_run(run_arg: str | None) -> Run:
    if run_arg:
        return Run(Path(run_arg).resolve())
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    pointer = project / ROOT / POINTER
    if not pointer.exists():
        raise GateError(f"no active run: {pointer} is missing; run init or pass --run")
    return Run(project / ROOT / pointer.read_text(encoding="utf-8").strip())


# ---------------------------------------------------------------- advance


def advance(run: Run) -> str:
    phase = run.state["phase"]
    if phase in ("DONE", "BLOCKED"):
        raise GateError(f"the run is {phase}")
    if phase == "TESTS":
        return _advance_tests(run)
    work, audit = run.work_file(), run.audit_file()
    if not work.exists() or not audit.exists():
        return next_action(run)  # a hand-over to the writer or the auditor, not a refusal
    doc = read_json(work)
    errors = validate_work(run, doc)
    if errors:
        fail(run, f"{work.name} is invalid:\n" + "\n".join(errors)
             + f"\nStart the writer again; it overwrites the file:\n{writer_lines(run)}")
    audit_doc = _valid_audit(run, audit, work, targets=None)
    if audit_doc["verdict"] == "ISSUES":
        return _next_round(run, ROUND_CAP, "the audit found critical or major issues")
    merge(run, doc)
    record_minors(run, audit, audit_doc)
    item = run.state["item"]
    run.next_item()
    if run.state["phase"] not in LOOP_PHASES:  # no author-auditor writer is left to read them
        run.state.pop("minors", None)
    run.save()
    return f"{item} accepted. Next:\n{next_action(run)}"


def record_minors(run: Run, audit: Path, audit_doc: dict) -> None:
    """Keep the minor findings of the clean audit just accepted for the next writer to read.

    Why: a CLEAN audit ends its item, so its minor findings reached no one; the next writer reads
    them from state.json `minors`, and the next accepted item replaces them.
    """
    minors = [f for f in audit_doc.get("findings", []) if f["severity"] == "minor"]
    if not minors:
        run.state.pop("minors", None)
        return
    run.state["minors"] = {"item": run.state["item"], "findings": minors,
                           "audit": audit.relative_to(run.folder).as_posix()}


def merge(run: Run, doc: dict) -> None:
    """Fold one accepted fragment into the run: only this function grows the test contract."""
    phase = run.state["phase"]
    if phase == "EVALUATION":
        run.state["evaluation"] = str(run.work_file().relative_to(run.folder).as_posix())
        return
    if phase == "CONTRACT":
        run.save_contract({
            "schema": SCHEMA, "run_id": run.state["run_id"],
            "component": {"name": doc["component"], "spec": run.state["spec"],
                          "spec_sha256": run.state["spec_sha256"]},
            "behaviours": [dict(b, tests=[]) for b in doc["behaviours"]],
            "dropped": doc.get("dropped", []),
            "mutation_tool": dict(MUTATION_TOOL),
            "tests": [],
        })
        return
    contract = run.contract
    if phase == "BEHAVIOURS":
        behaviour = next(b for b in contract["behaviours"] if b["id"] == doc["behaviour"])
        number = len(contract["tests"])
        for plan in doc["tests"]:
            number += 1
            contract["tests"].append(dict(id=f"T{number}", behaviour=doc["behaviour"], **plan))
            behaviour["tests"].append(f"T{number}")
    elif phase == "FORCES":
        for entry in doc["tests"]:
            test = next(t for t in contract["tests"] if t["id"] == entry["test"])
            determination = {k: v for k, v in entry.items() if k != "test"}
            test.setdefault("forces", {})[doc["item"].lower()] = determination
    elif phase == "DESIGN":
        test = next(t for t in contract["tests"] if t["id"] == doc["test"])
        for key in ("test_file", "test_name", "stubs", "fixtures", "doubles", "shared_resources",
                    "expected_kills"):
            test[key] = doc.get(key, [])
        test["in_process"] = doc["in_process"]
        if "no_kill_reason" in doc:  # MUTATION required, yet no mutant reachable through this test
            test["no_kill_reason"] = doc["no_kill_reason"]
        test["then"] = test["then"] + doc.get("added_then", [])  # outcomes that kill a mutant
    run.save_contract(contract)


# ---------------------------------------------------------------- commands


def cmd_init(args: argparse.Namespace) -> str:
    if not RUN_ID.fullmatch(args.run_id):
        raise GateError("the run id must be lowercase letters, digits and hyphens")
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    spec = Path(args.spec).resolve()
    if not spec.is_file():
        raise GateError(f"spec {spec} does not exist")
    folder = project / ROOT / args.run_id
    if folder.exists():
        raise GateError(f"run folder {folder} already exists")
    python = interpreter_path(args.python) if args.python else _default_python(project)
    _require_pytest(python)
    folder.mkdir(parents=True)
    rel_spec = spec.relative_to(project).as_posix() if spec.is_relative_to(project) else spec.as_posix()
    write_json(folder / STATE, {"run_id": args.run_id, "project": project.as_posix(), "spec": rel_spec,
                                "spec_sha256": sha256_file(spec), "python": python,
                                "phase": "EVALUATION", "item": "evaluation", "round": 1})
    (project / ROOT / POINTER).write_text(args.run_id, encoding="utf-8")
    run = Run(folder)
    return f"Run {args.run_id} started in {folder}. Next:\n{next_action(run)}"


def _require_pytest(python: str) -> None:
    """Refuse init when the interpreter cannot import pytest: every red check would fail later."""
    try:
        done = subprocess.run([python, "-c", "import pytest"], capture_output=True, timeout=60,
                              stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise GateError(f"the interpreter {python} was not found, so it has no pytest; pass --python") from None
    except (OSError, subprocess.TimeoutExpired):
        done = None
    if done is None or done.returncode != 0:
        raise GateError(f"the interpreter {python} has no pytest; pass --python")


def interpreter_path(given: str) -> str:
    """`--python` as recorded by every pass's init: a relative path resolved against the working
    directory it was typed in, since later commands run in other folders (a group's mirror); an
    absolute path or a bare name (`python`, left to PATH) as given."""
    if Path(given).is_absolute() or Path(given).name == given:
        return given
    return os.path.abspath(given)  # abspath, not resolve: a venv's python may be a link


def _default_python(project: Path) -> str:
    for candidate in (project / ".venv" / "Scripts" / "python.exe", project / ".venv" / "bin" / "python"):
        if candidate.exists():
            return candidate.as_posix()
    return Path(sys.executable).as_posix()


def cmd_check(run: Run, kind: str, path: str) -> str:
    doc = read_json(Path(path))
    item = run.state["item"]
    if kind == "forces" and run.state["phase"] != "FORCES":  # the item names which FORCES box
        raise GateError("check forces runs only in the FORCES phase; "
                        f"the run is in {run.state['phase']}")
    errors = {
        "evaluation": lambda: check_evaluation(doc),
        "contract": lambda: check_contract_fragment(doc, _evaluation_count(run)),
        "behaviour": lambda: check_behaviour_fragment(doc, item),
        "forces": lambda: check_forces_fragment(doc, item, run.contract),
        "design": lambda: check_design_fragment(doc, item, run.contract),
        "check": lambda: check_check(doc, item),
        "audit": lambda: check_audit(doc, None),
        "check-audit": lambda: check_audit(doc, ("test", "check")),
    }[kind]()
    if doc.get("round") != run.state.get("round"):
        errors.append(f"round must be {run.state.get('round')}")
    if kind in ("audit", "check-audit") and not errors:
        target = Path(path).with_name(Path(path).name.replace(".audit.json", ".json"))
        if not target.is_file() or doc["target_sha256"] != sha256_file(target):
            errors.append(f"target_sha256 does not match {target.name} as it is now")
    if kind == "check" and not errors and doc["test_file_sha256"] != _test_file_sha(run, item):
        errors.append("test_file_sha256 does not match the test file as it is now")
    if errors:
        raise GateError("\n".join(errors))
    return "valid"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tf_run.py")
    parser.add_argument("--run", help="run folder (default: the project's active run)")
    parser.add_argument("--full", action="store_true", help="reuse no evidence record: rerun every check")
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("run_id")
    init.add_argument("--spec", required=True)
    init.add_argument("--python", help="interpreter that runs the project's pytest")
    sub.add_parser("status")
    sub.add_parser("advance")
    check = sub.add_parser("check")
    check.add_argument("kind", choices=("evaluation", "contract", "behaviour", "forces", "design",
                                        "check", "audit", "check-audit"))
    check.add_argument("path")
    digest = sub.add_parser("digest")
    digest.add_argument("path")
    red = sub.add_parser("red-check")
    red.add_argument("test")
    stubs = sub.add_parser("stub-check")
    stubs.add_argument("--test")
    add_parser(sub)
    blocked = sub.add_parser("block")
    blocked.add_argument("reason")
    args = parser.parse_args(argv)
    try:
        print(_dispatch(args))
        return 0
    except GateError as exc:
        print(exc)
        return 1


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
    moves = {"advance": lambda: advance(run),
             "check": lambda: cmd_check(run, args.kind, args.path),
             COMMAND: lambda: apply_standing_rule(run, args, restart_rounds)}
    if args.command in moves:
        return moves[args.command]()
    if args.command == "red-check":
        errors = red_check_once(run, args.test)
        record = red_record_path(run, args.test)
        where = f" (recorded in {record.relative_to(run.folder).as_posix()})" if record.is_file() else " (not recorded)"
        if errors:
            raise GateError("\n".join(errors) + f"\n{where.strip()}")
        return f"{args.test} is red for the right reason{where}"
    if args.command == "stub-check":
        errors = stub_check(run, args.test)
        if errors:
            raise GateError("\n".join(errors))
        return "every stub matches the contract"
    block(run, args.reason)
    return f"BLOCKED: {args.reason}"


if __name__ == "__main__":
    sys.exit(main())
