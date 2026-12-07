"""Drive a testing-forces run: one item at a time, author then auditor, into one JSON test contract.

INTENT: Be the deterministic mechanism of the testing-forces skill, so the order of work, the shape
    of every agent's output, the merge into the test contract and the fail-first check never
    depend on the coordinator remembering them.
OWNS: The run-folder layout, `state.json`, `test_contract.json` (only this module writes either),
    the fragment, audit and check formats, the round caps, the phase order, the code-commander
    contract `cc_contract.md` rendered from the test contract, the seam-stub check and the
    fail-first ("red") check.
INPUTS: The component spec named at `init`; agents' files in the run folder; the project's pytest,
    run by the interpreter recorded at `init`.
OUTPUTS: CLI subcommands (see `main`); exit 0 on success, 1 when a check or gate fails (reasons on
    stdout), 2 on misuse.
INVARIANTS: An item is merged only when the audit of its latest round names that round's file by
    digest and has no critical or major finding. A test counts as red only when every one of its
    pytest cases fails with an AssertionError raised in the test file or a NotImplementedError
    raised in one of its declared stub files; a pass, skip, error or any other failure is not red.
    No author-auditor item runs past ROUND_CAP rounds, and no test past CHECK_CAP check rounds.
EXCLUDES: Judging the content of an evaluation, contract, behaviour, design or test (the agents
    do); writing test or stub code (code-commander does); running tests against production code
    or mutation testing (a separate skill's second pass); any network or LLM call.
SOURCE_OF_TRUTH: the skill's SKILL.md and references/schema.md.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = ".testing_forces"
POINTER = "current"
STATE = "state.json"
CONTRACT = "test_contract.json"
CC_CONTRACT = "cc_contract.md"
SCHEMA = "testing-forces/1"
PHASES = ("EVALUATION", "CONTRACT", "BEHAVIOURS", "DESIGN", "TESTS", "DONE", "BLOCKED")
ROUND_CAP = 5  # author-auditor rounds per item
CHECK_CAP = 3  # check-and-fix rounds per test
FAILURE_CAP = 5  # refused attempts per item (invalid or stale files, stubs or tests not passing their gate)
RED_TIMEOUT = 300  # seconds for one test's pytest run
STUBS_ITEM = "STUBS"
RUN_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
SHA = re.compile(r"^[0-9a-f]{64}$")
SEVERITIES = ("critical", "major", "minor")
SERIOUS = frozenset({"critical", "major"})
# The last "path:line: ExceptionName" line of a --tb=long report names the raising frame.
TB_FRAME = re.compile(r"^(?P<path>.+?):(?P<line>\d+): (?P<exc>[A-Za-z_][\w.]*)\s*$", re.MULTILINE)

# phase -> (item directory, writer agent, writer task, auditor task)
LOOP_PHASES = {
    "EVALUATION": ("evaluation", "tf-evaluator", "evaluate-component", "audit-evaluation"),
    "CONTRACT": ("contract", "tf-author", "write-contract", "audit-contract"),
    "BEHAVIOURS": ("behaviours", "tf-author", "write-behaviour", "audit-behaviour"),
    "DESIGN": ("design", "tf-author", "write-design", "audit-design"),
}
CHECK_TASKS = ("tf-evaluator", "check-test", "audit-check")


class GateError(Exception):
    """A check or gate failed; the message says what to do."""


# ---------------------------------------------------------------- files and digests


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GateError(f"{path.name}: not readable JSON ({exc})") from exc
    if not isinstance(value, dict):
        raise GateError(f"{path.name}: the top level must be an object")
    return value


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- format checks


def _require(obj: dict, where: str, fields: dict[str, type]) -> list[str]:
    """Only these fields, each of its type; a name ending in '?' may be absent or empty, any other is
    required and, if a string or list, non-empty."""
    errors = []
    wanted = {name.rstrip("?"): (kind, name.endswith("?")) for name, kind in fields.items()}
    for extra in sorted(set(obj) - set(wanted)):
        errors.append(f"{where}: unknown field {extra!r}")
    for name, (kind, optional) in wanted.items():
        if name not in obj:
            if not optional:
                errors.append(f"{where}: missing field {name!r}")
        elif not isinstance(obj[name], kind) or isinstance(obj[name], bool) and kind is int:
            errors.append(f"{where}.{name}: must be {kind.__name__}")
        elif kind in (str, list) and not optional and not obj[name]:
            errors.append(f"{where}.{name}: must not be empty")
    return errors


def _strings(values: list, where: str) -> list[str]:
    return [f"{where}[{i}]: must be a non-empty string" for i, v in enumerate(values)
            if not isinstance(v, str) or not v.strip()]


def check_evaluation(doc: dict) -> list[str]:
    errors = _require(doc, "evaluation", {"round": int, "behaviours": list, "seams": list,
                                          "dependencies?": list, "risks?": list, "open_questions?": list})
    for i, b in enumerate(doc.get("behaviours", [])):
        errors += _require(b, f"behaviours[{i}]", {"statement": str, "source": str}) if isinstance(b, dict) \
            else [f"behaviours[{i}]: must be an object"]
    for i, s in enumerate(doc.get("seams", [])):
        errors += _require(s, f"seams[{i}]", {"name": str, "kind": str, "why": str}) if isinstance(s, dict) \
            else [f"seams[{i}]: must be an object"]
    for key in ("dependencies", "risks", "open_questions"):
        errors += _strings(doc.get(key, []), key) if isinstance(doc.get(key, []), list) else []
    return errors


def check_contract_fragment(doc: dict) -> list[str]:
    errors = _require(doc, "contract", {"round": int, "component": str, "behaviours": list})
    seen = set()
    for i, b in enumerate(doc.get("behaviours", [])):
        if not isinstance(b, dict):
            errors.append(f"behaviours[{i}]: must be an object")
            continue
        errors += _require(b, f"behaviours[{i}]", {"id": str, "statement": str, "source": str})
        bid = b.get("id")
        if isinstance(bid, str) and not re.fullmatch(r"B[1-9]\d*", bid):
            errors.append(f"behaviours[{i}].id: must be B<n>")
        if bid in seen:
            errors.append(f"behaviours[{i}].id: {bid} repeats")
        seen.add(bid)
    return errors


TEST_PLAN_FIELDS = {"title": str, "seam": str, "given": str, "when": str, "then": list, "anti_gaming": list}


def check_behaviour_fragment(doc: dict, item: str) -> list[str]:
    errors = _require(doc, "behaviour", {"round": int, "behaviour": str, "tests": list})
    if doc.get("behaviour") != item:
        errors.append(f"behaviour: must be {item}")
    for i, t in enumerate(doc.get("tests", [])):
        if not isinstance(t, dict):
            errors.append(f"tests[{i}]: must be an object")
            continue
        errors += _require(t, f"tests[{i}]", TEST_PLAN_FIELDS)
        for key in ("then", "anti_gaming"):
            errors += _strings(t.get(key, []), f"tests[{i}].{key}") if isinstance(t.get(key), list) else []
    return errors


def check_design_fragment(doc: dict, item: str, contract: dict | None) -> list[str]:
    errors = _require(doc, "design", {"round": int, "test": str, "test_file": str, "test_name": str,
                                      "stubs": list, "fixtures?": list, "doubles?": list,
                                      "covers_components": list, "shared_resources?": list})
    if doc.get("test") != item:
        errors.append(f"test: must be {item}")
    test_file = doc.get("test_file")
    if isinstance(test_file, str) and (not test_file.endswith(".py") or Path(test_file).is_absolute()):
        errors.append("test_file: must be a project-relative .py path")
    for i, s in enumerate(doc.get("stubs", [])):
        if not isinstance(s, dict):
            errors.append(f"stubs[{i}]: must be an object")
            continue
        errors += _require(s, f"stubs[{i}]", {"path": str, "symbol": str, "signature": str})
        if isinstance(s.get("signature"), str) and _signature_params(s["signature"]) is None:
            errors.append(f"stubs[{i}].signature: must parse as a Python def or class line")
    for key in ("fixtures", "doubles", "covers_components", "shared_resources"):
        errors += _strings(doc.get(key, []), key) if isinstance(doc.get(key, []), list) else []
    if contract and not errors:
        errors += _stub_conflicts(doc, contract) + _node_conflicts(doc, contract)
    return errors


def _node_conflicts(doc: dict, contract: dict) -> list[str]:
    """No two tests may name the same pytest node."""
    node = (doc["test_file"], doc["test_name"])
    return [f"test_file::test_name is already {t['id']}'s" for t in contract["tests"]
            if t["id"] != doc["test"] and (t.get("test_file"), t.get("test_name")) == node]


def _stub_conflicts(doc: dict, contract: dict) -> list[str]:
    """The same stub declared by another test must carry the same signature."""
    known = {(s["path"], s["symbol"]): (t["id"], s["signature"])
             for t in contract["tests"] if t["id"] != doc["test"] for s in t.get("stubs", [])}
    errors = []
    for s in doc["stubs"]:
        other = known.get((s["path"], s["symbol"]))
        if other and other[1] != s["signature"]:
            errors.append(f"stub {s['path']}::{s['symbol']}: {other[0]} declares {other[1]!r}")
    return errors


def check_check(doc: dict, item: str) -> list[str]:
    errors = _require(doc, "check", {"round": int, "test": str, "test_file_sha256": str,
                                     "verdict": str, "findings?": list})
    if doc.get("test") != item:
        errors.append(f"test: must be {item}")
    if doc.get("verdict") not in ("MATCH", "MISMATCH"):
        errors.append("verdict: must be MATCH or MISMATCH")
    errors += _findings(doc.get("findings", []), targets=None)
    serious = any(f.get("severity") in SERIOUS for f in doc.get("findings", []) if isinstance(f, dict))
    if doc.get("verdict") in ("MATCH", "MISMATCH") and (doc["verdict"] == "MISMATCH") != serious:
        errors.append("verdict: MISMATCH exactly when a finding is critical or major")
    return errors


def check_audit(doc: dict, targets: tuple[str, ...] | None) -> list[str]:
    errors = _require(doc, "audit", {"round": int, "target_sha256": str, "verdict": str, "findings?": list})
    if isinstance(doc.get("target_sha256"), str) and not SHA.fullmatch(doc["target_sha256"]):
        errors.append("target_sha256: must be a sha256 hex digest")
    errors += _findings(doc.get("findings", []), targets)
    serious = any(f.get("severity") in SERIOUS for f in doc.get("findings", []) if isinstance(f, dict))
    if doc.get("verdict") not in ("CLEAN", "ISSUES"):
        errors.append("verdict: must be CLEAN or ISSUES")
    elif (doc["verdict"] == "ISSUES") != serious:
        errors.append("verdict: ISSUES exactly when a finding is critical or major")
    return errors


def _findings(findings: list, targets: tuple[str, ...] | None) -> list[str]:
    errors = []
    fields = {"id": str, "severity": str, "issue": str, "evidence": str}
    if targets:
        fields["target"] = str
    for i, f in enumerate(findings):
        if not isinstance(f, dict):
            errors.append(f"findings[{i}]: must be an object")
            continue
        errors += _require(f, f"findings[{i}]", fields)
        if f.get("severity") not in SEVERITIES:
            errors.append(f"findings[{i}].severity: one of {', '.join(SEVERITIES)}")
        if targets and f.get("target") not in targets:
            errors.append(f"findings[{i}].target: one of {', '.join(targets)}")
    return errors


# ---------------------------------------------------------------- the run


class Run:
    """One run folder and its state; only this class writes state.json and test_contract.json."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.state = read_json(folder / STATE)
        self.project = Path(self.state["project"])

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


# ---------------------------------------------------------------- status: what to do next


def spawn_lines(run: Run, agent: str, task: str, out: Path) -> str:
    return (f"Start agent `{agent}` with exactly these lines:\n"
            f"TF_TASK: {task}\nTF_ITEM: {run.state['item']}\nTF_ROUND: {run.state['round']}\n"
            f"TF_RUN: {run.folder.as_posix()}\nTF_OUT: {out.as_posix()}")


def next_action(run: Run) -> str:
    phase = run.state["phase"]
    if phase == "DONE":
        return f"DONE. Report the contract {(run.folder / CONTRACT).as_posix()} and the red tests, then stop."
    if phase == "BLOCKED":
        return f"BLOCKED: {run.state.get('blocked')}. Report this to the human and stop."
    if phase in LOOP_PHASES:
        return _round_action(run)
    return _tests_action(run)


def writer_lines(run: Run) -> str:
    if run.state["phase"] == "TESTS":
        return spawn_lines(run, CHECK_TASKS[0], CHECK_TASKS[1], run.work_file())
    _, writer, write_task, _ = LOOP_PHASES[run.state["phase"]]
    return spawn_lines(run, writer, write_task, run.work_file())


def auditor_lines(run: Run) -> str:
    task = CHECK_TASKS[2] if run.state["phase"] == "TESTS" else LOOP_PHASES[run.state["phase"]][3]
    return spawn_lines(run, "tf-auditor", task, run.audit_file())


def _round_action(run: Run) -> str:
    if not run.work_file().exists():
        return writer_lines(run)
    if not run.audit_file().exists():
        return auditor_lines(run)
    return "Both files of this round exist: run `advance`."


def cc_command(run: Run, item: str) -> str:
    return f"Run the code-commander skill with: Implement {(run.folder / CC_CONTRACT).as_posix()} phase {item}"


def _tests_action(run: Run) -> str:
    item = run.state["item"]
    if item == STUBS_ITEM:
        return f"{cc_command(run, item)}\nThen run `advance` (it runs stub-check)."
    if not _is_red(run, item):
        return f"{cc_command(run, item)}\nThen run `advance` (it runs red-check {item})."
    return _round_action(run)


# ---------------------------------------------------------------- advance


def advance(run: Run) -> str:
    phase = run.state["phase"]
    if phase in ("DONE", "BLOCKED"):
        raise GateError(f"the run is {phase}")
    if phase == "TESTS":
        return _advance_tests(run)
    work, audit = run.work_file(), run.audit_file()
    if not work.exists() or not audit.exists():
        raise GateError(next_action(run))
    doc = read_json(work)
    errors = validate_work(run, doc)
    if errors:
        fail(run, f"{work.name} is invalid:\n" + "\n".join(errors)
             + f"\nStart the writer again; it overwrites the file:\n{writer_lines(run)}")
    audit_doc = _valid_audit(run, audit, work, targets=None)
    if audit_doc["verdict"] == "ISSUES":
        return _next_round(run, ROUND_CAP, "the audit found critical or major issues")
    merge(run, doc)
    item = run.state["item"]
    run.next_item()
    run.save()
    return f"{item} accepted. Next:\n{next_action(run)}"


def _valid_audit(run: Run, audit: Path, target: Path, targets: tuple[str, ...] | None) -> dict:
    doc = read_json(audit)
    errors = check_audit(doc, targets)
    if not errors and doc["target_sha256"] != sha256_file(target):
        errors.append(f"target_sha256 does not match {target.name} as it is now")
    if not errors and doc["round"] != run.state["round"]:
        errors.append(f"round must be {run.state['round']}")
    if errors:
        fail(run, f"{audit.name} is invalid:\n" + "\n".join(errors)
             + f"\nStart the auditor again; it overwrites the file:\n{auditor_lines(run)}")
    return doc


def fail(run: Run, message: str) -> None:
    """Refuse one attempt at the current item; at FAILURE_CAP refused attempts the run blocks.

    Why: an agent or code-commander that keeps producing invalid, stale or non-red work would
    otherwise loop forever, since only audited rounds count towards the round caps.
    """
    failures = run.state.setdefault("failures", {})
    item = run.state["item"]
    failures[item] = failures.get(item, 0) + 1
    if failures[item] >= FAILURE_CAP:
        block(run, f"{item} was refused {FAILURE_CAP} times; the last reason:\n{message}")
        raise GateError(next_action(run))
    run.save()
    raise GateError(f"{message}\n(refused attempt {failures[item]} of {FAILURE_CAP} for {item})")


def _next_round(run: Run, cap: int, why: str) -> str:
    if run.state["round"] >= cap:
        block(run, f"{run.state['item']} still has critical or major findings after {cap} rounds")
        return next_action(run)
    run.state["round"] += 1
    run.save()
    return f"{why}; round {run.state['round']} of {run.state['item']}. Next:\n{next_action(run)}"


def validate_work(run: Run, doc: dict) -> list[str]:
    phase, item = run.state["phase"], run.state["item"]
    errors = []
    if doc.get("round") != run.state["round"]:
        errors.append(f"round must be {run.state['round']}")
    if phase == "EVALUATION":
        return errors + check_evaluation(doc)
    if phase == "CONTRACT":
        return errors + check_contract_fragment(doc)
    if phase == "BEHAVIOURS":
        return errors + check_behaviour_fragment(doc, item)
    if phase == "DESIGN":
        return errors + check_design_fragment(doc, item, run.contract)
    return errors + check_check(doc, item)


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
    elif phase == "DESIGN":
        test = next(t for t in contract["tests"] if t["id"] == doc["test"])
        for key in ("test_file", "test_name", "stubs", "fixtures", "doubles", "covers_components",
                    "shared_resources"):
            test[key] = doc.get(key, [])
    run.save_contract(contract)


# -- the TESTS phase: stubs, then per test: code-commander, red-check, check, audit; then the final gate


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


def _red_key(run: Run, item: str) -> str | None:
    """Digest of the test file and its stub files: a red result counts only for the files it measured.

    None while the test file does not exist, so a test never written is never red.
    """
    test = run.test(item)
    paths = [test["test_file"]] + sorted({s["path"] for s in test.get("stubs", [])})
    if not (run.project / test["test_file"]).is_file():
        return None
    digest = hashlib.sha256()
    for rel in paths:
        path = run.project / rel
        digest.update(f"{rel}\0{sha256_file(path) if path.is_file() else '-'}\0".encode())
    return digest.hexdigest()


def _is_red(run: Run, item: str) -> bool:
    key = _red_key(run, item)
    return key is not None and run.state.get("red", {}).get(item) == key


def _test_file_sha(run: Run, item: str) -> str | None:
    path = run.project / run.test(item)["test_file"]
    return sha256_file(path) if path.is_file() else None


def _advance_check(run: Run, item: str) -> str:
    work, audit = run.work_file(), run.audit_file()
    if not work.exists() or not audit.exists():
        raise GateError(next_action(run))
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
    errors = stub_check(run)
    for test in run.contract["tests"]:
        errors += red_check(run, test["id"])
    if errors:
        block(run, "the final gate fails; a later phase broke an accepted stub or test:\n" + "\n".join(errors))
        return next_action(run)
    run.save()
    return f"Every stub matches and every test is red. {next_action(run)}"


def _fix_round(run: Run, item: str, findings: list[dict]) -> str:
    if run.state["round"] >= CHECK_CAP:
        block(run, f"{item} still does not match its contract after {CHECK_CAP} rounds")
        return next_action(run)
    run.state.setdefault("fixes", {})[item] = [
        {"severity": f["severity"], "issue": f["issue"], "evidence": f["evidence"]} for f in findings]
    run.state.get("red", {}).pop(item, None)
    run.state["round"] += 1
    run.save()
    render_cc_contract(run)
    return (f"{item} does not match its contract; the findings are in phase {item} of "
            f"{CC_CONTRACT}. Next:\n{next_action(run)}")


def block(run: Run, reason: str) -> None:
    run.state.update(phase="BLOCKED", blocked=reason)
    run.save()


# ---------------------------------------------------------------- stubs and the red check


def _parse_def(signature: str) -> ast.AST | None:
    """The def or class node of one signature line, or None if it does not parse as one."""
    try:
        tree = ast.parse(signature.strip().rstrip(":") + ":\n    ...")
    except SyntaxError:
        return None
    node = tree.body[0] if len(tree.body) == 1 else None
    return node if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else None


def _signature_of(node: ast.AST) -> str:
    """A comparable form: kind, parameters with defaults and annotations, return annotation."""
    if isinstance(node, ast.ClassDef):
        return "class"
    kind = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    return f"{kind}({ast.unparse(node.args)}){returns}"


def _signature_params(signature: str) -> str | None:
    node = _parse_def(signature)
    return None if node is None else _signature_of(node)


def _find_symbol(tree: ast.Module, symbol: str) -> ast.AST | None:
    scope: list[ast.stmt] = tree.body
    found = None
    for part in symbol.split("."):
        found = next((n for n in scope if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                      and n.name == part), None)
        if found is None:
            return None
        scope = found.body
    return found


def _without_docstring(body: list[ast.stmt]) -> list[ast.stmt]:
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        return body[1:]
    return body


def _is_stub_body(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    body = _without_docstring(fn.body)
    if len(body) != 1 or not isinstance(body[0], ast.Raise) or body[0].exc is None:
        return False
    exc = body[0].exc.func if isinstance(body[0].exc, ast.Call) else body[0].exc
    return isinstance(exc, ast.Name) and exc.id == "NotImplementedError"


def _is_stub_class(cls: ast.ClassDef) -> bool:
    """A stub class holds only a docstring, `pass`, `...`, bare annotations and stub methods."""
    for stmt in _without_docstring(cls.body):
        if isinstance(stmt, ast.Pass) or isinstance(stmt, ast.AnnAssign) and stmt.value is None:
            continue
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is ...:
            continue
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_stub_body(stmt):
            continue
        return False
    return True


def stub_check(run: Run, only: str | None = None) -> list[str]:
    errors = []
    seen = set()
    for test in run.contract["tests"]:
        if only and test["id"] != only:
            continue
        for stub in test.get("stubs", []):
            key = (stub["path"], stub["symbol"])
            if key in seen:
                continue
            seen.add(key)
            errors += _check_one_stub(run.project, stub)
    return errors


def _check_one_stub(project: Path, stub: dict) -> list[str]:
    where = f"{stub['path']}::{stub['symbol']}"
    path = project / stub["path"]
    if not path.is_file():
        return [f"{where}: the file does not exist"]
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as exc:
        return [f"{where}: the file does not parse ({exc})"]
    node = _find_symbol(tree, stub["symbol"])
    if node is None:
        return [f"{where}: the symbol is not defined"]
    errors = []
    wanted, actual = _signature_params(stub["signature"]), _signature_of(node)
    if actual != wanted:
        errors.append(f"{where}: signature {actual} differs from the contract's {wanted}")
    if isinstance(node, ast.ClassDef):
        if not _is_stub_class(node):
            errors.append(f"{where}: a stub class may hold only stub methods, annotations and a docstring")
    elif not _is_stub_body(node):
        errors.append(f"{where}: the body must be only `raise NotImplementedError` (a docstring may precede it)")
    return errors


def _has_assertion(project: Path, test: dict) -> bool:
    """The test function holds an `assert` or a `pytest.raises`; a test with neither proves nothing."""
    try:
        tree = ast.parse((project / test["test_file"]).read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return True  # pytest reports the file itself; the red check refuses it there
    node = _find_symbol(tree, test["test_name"].replace("::", "."))
    if node is None:
        return True  # pytest reports the missing node
    for sub in ast.walk(node):
        if isinstance(sub, ast.Assert):
            return True
        if isinstance(sub, ast.Call) and ast.unparse(sub.func).split(".")[-1] == "raises":
            return True
    return False


def red_check(run: Run, test_id: str) -> list[str]:
    """Run one test with pytest and accept it only if every case fails for the right reason."""
    test = run.test(test_id)
    if "test_file" not in test:
        return [f"{test_id} has no design yet"]
    test_file = run.project / test["test_file"]
    if not test_file.is_file():
        return [f"{test_id}: {test['test_file']} does not exist"]
    errors = [f"{test_id}: {e}" for e in stub_check(run, test_id)]
    if not _has_assertion(run.project, test):
        errors.append(f"{test_id}: {test['test_name']} has no assert and no pytest.raises")
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.xml"
        command = [run.state["python"], "-m", "pytest", f"{test['test_file']}::{test['test_name']}",
                   "-p", "no:cacheprovider", "--tb=long", "-q", f"--junitxml={report}"]
        try:
            done = subprocess.run(command, cwd=run.project, capture_output=True, text=True,
                                  timeout=RED_TIMEOUT, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return errors + [f"{test_id}: pytest did not finish within {RED_TIMEOUT}s"]
        if not report.exists():
            return errors + [f"{test_id}: pytest wrote no report (exit {done.returncode}): "
                             f"{done.stdout[-800:]}{done.stderr[-800:]}"]
        return errors + [f"{test_id}: {e}" for e in judge_report(ET.parse(report).getroot(), run.project, test)]


def judge_report(root: ET.Element, project: Path, test: dict) -> list[str]:
    cases = list(root.iter("testcase"))
    if not cases:
        return [f"pytest collected no case for {test['test_file']}::{test['test_name']}"]
    test_path = (project / test["test_file"]).resolve()
    stub_paths = {(project / s["path"]).resolve() for s in test.get("stubs", [])}
    # A test that calls a function stub reaches its NotImplementedError before any assertion on its
    # result; an AssertionError then means the stub was never driven. Only a test whose stubs are all
    # classes may be red by assertion.
    assertion_ok = all(isinstance(_parse_def(s["signature"]), ast.ClassDef) for s in test.get("stubs", []))
    errors = []
    for case in cases:
        name = case.get("name")
        failure = case.find("failure")
        if case.find("error") is not None:
            errors.append(f"{name}: an error, not a failure (setup, collection or fixture)")
        elif case.find("skipped") is not None:
            errors.append(f"{name}: skipped or xfail")
        elif failure is None:
            errors.append(f"{name}: passes before any implementation exists")
        else:
            errors += _judge_failure(name, failure.text or "", project, test_path, stub_paths, assertion_ok)
    return errors


def _judge_failure(name: str, text: str, project: Path, test_path: Path, stub_paths: set[Path],
                   assertion_ok: bool) -> list[str]:
    frames = list(TB_FRAME.finditer(text))
    if not frames:
        return [f"{name}: the failure report names no raising frame"]
    last = frames[-1]
    where = (project / last["path"].strip()).resolve()
    exc = last["exc"].rsplit(".", 1)[-1]
    if exc == "NotImplementedError" and where in stub_paths:
        return []
    if exc == "AssertionError" and where == test_path and assertion_ok:
        return []
    accepted = "a NotImplementedError in one of its stubs" + (
        " or an AssertionError in the test file" if assertion_ok else
        " (an AssertionError does not count: the test declares function stubs, so it never reached them)")
    return [f"{name}: fails with {exc} at {last['path']}:{last['line']}; only {accepted} counts"]


# ---------------------------------------------------------------- the code-commander contract


def render_cc_contract(run: Run) -> None:
    contract = run.contract
    script = Path(__file__).resolve().as_posix()
    # The interpreter running this script is the one the install chose; code-commander reuses it.
    gate = f'"{Path(sys.executable).as_posix()}" -I "{script}" --run "{run.folder.as_posix()}"'
    stubs = {(s["path"], s["symbol"]): s["signature"] for t in contract["tests"] for s in t.get("stubs", [])}
    lines = [
        f"# Test-writing contract: {contract['component']['name']}",
        "",
        f"Generated by testing-forces run `{contract['run_id']}` from `{CONTRACT}`; never edit it by hand.",
        f"Component spec: `{contract['component']['spec']}`.",
        "",
        "## Scope",
        "",
        "- The deliverables are the seam stubs of phase STUBS and the one test function of each T phase.",
        "  They are this contract's production artifacts: cc-implementer writes them. The test file is",
        "  never registered as a proof file, and cc-proof-author never writes or edits it.",
        "- Each phase's only proof is the command in its exit gate. It passes when the stubs match the",
        "  contract (STUBS) or when the test fails for the right reason (T phases).",
        "- Never implement production behaviour. A stub body is exactly `raise NotImplementedError`,",
        "  optionally after a docstring. The production code is built later, elsewhere. The Given / When /",
        "  Then of a T phase describes what the test must check, not behaviour to implement.",
        "- A test that passes is a failed phase: fix the test, never the stub. A test must fail now, and only",
        "  with a NotImplementedError from one of its stubs (or, for a test whose stubs are all classes, an",
        "  AssertionError in its own test file). Never weaken an assertion to make the exit gate pass.",
        "- Mocks or doubles only at the boundaries the phase names.",
        "",
        "## Phase STUBS",
        "",
        "Source ref: TF-STUBS",
        "",
        "- Entry gate: none.",
        "- Work list: create each stub below at its path, with exactly this signature:",
    ]
    lines += [f"  - `{path}` :: `{symbol}`: `{signature}`" for (path, symbol), signature in sorted(stubs.items())]
    lines += ["", f"- Exit gate: `{gate} stub-check` exits 0.", ""]
    fixes = run.state.get("fixes", {})
    for t in contract["tests"]:
        lines += [
            f"## Phase {t['id']}",
            "",
            f"Source ref: TF-{t['id']} (behaviour {t['behaviour']})",
            "",
            "- Entry gate: phase STUBS's exit gate holds.",
            f"- Work list: write the test `{t['test_name']}` in `{t['test_file']}`: {t['title']}.",
            f"  - Seam: {t['seam']}",
            "  - Stubs it calls (already written in phase STUBS; import them, never change them):",
        ]
        lines += [f"    - `{s['path']}` :: `{s['symbol']}`: `{s['signature']}`" for s in t.get("stubs", [])]
        lines += [f"  - Given: {t['given']}", f"  - When: {t['when']}", "  - Then (assert each):"]
        lines += [f"    - {o}" for o in t["then"]]
        lines += ["  - It must defeat these gaming implementations:"]
        lines += [f"    - {g}" for g in t["anti_gaming"]]
        for key, label in (("fixtures", "Fixtures"), ("doubles", "Test doubles (boundaries only)")):
            if t.get(key):
                lines += [f"  - {label}:"] + [f"    - {v}" for v in t[key]]
        if t["id"] in fixes:
            lines += ["  - Review findings to fix in this round:"]
            lines += [f"    - [{f['severity']}] {f['issue']} (evidence: {f['evidence']})" for f in fixes[t["id"]]]
        lines += ["", f"- Exit gate: `{gate} red-check {t['id']}` exits 0.", ""]
    (run.folder / CC_CONTRACT).write_text("\n".join(lines), encoding="utf-8")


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
    python = args.python or _default_python(project)
    folder.mkdir(parents=True)
    rel_spec = spec.relative_to(project).as_posix() if spec.is_relative_to(project) else spec.as_posix()
    write_json(folder / STATE, {"run_id": args.run_id, "project": project.as_posix(), "spec": rel_spec,
                                "spec_sha256": sha256_file(spec), "python": python,
                                "phase": "EVALUATION", "item": "evaluation", "round": 1})
    (project / ROOT / POINTER).write_text(args.run_id, encoding="utf-8")
    run = Run(folder)
    return f"Run {args.run_id} started in {folder}. Next:\n{next_action(run)}"


def _default_python(project: Path) -> str:
    for candidate in (project / ".venv" / "Scripts" / "python.exe", project / ".venv" / "bin" / "python"):
        if candidate.exists():
            return candidate.as_posix()
    return Path(sys.executable).as_posix()


def cmd_check(run: Run, kind: str, path: str) -> str:
    doc = read_json(Path(path))
    item = run.state["item"]
    errors = {
        "evaluation": lambda: check_evaluation(doc),
        "contract": lambda: check_contract_fragment(doc),
        "behaviour": lambda: check_behaviour_fragment(doc, item),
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
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("run_id")
    init.add_argument("--spec", required=True)
    init.add_argument("--python", help="interpreter that runs the project's pytest")
    sub.add_parser("status")
    sub.add_parser("advance")
    check = sub.add_parser("check")
    check.add_argument("kind", choices=("evaluation", "contract", "behaviour", "design", "check", "audit",
                                        "check-audit"))
    check.add_argument("path")
    digest = sub.add_parser("digest")
    digest.add_argument("path")
    red = sub.add_parser("red-check")
    red.add_argument("test")
    stubs = sub.add_parser("stub-check")
    stubs.add_argument("--test")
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
    if args.command == "status":
        s = run.state
        return f"Phase {s['phase']}, item {s.get('item')}, round {s.get('round')}.\n{next_action(run)}"
    if args.command == "advance":
        return advance(run)
    if args.command == "check":
        return cmd_check(run, args.kind, args.path)
    if args.command == "red-check":
        errors = red_check(run, args.test)
        if errors:
            raise GateError("\n".join(errors))
        return f"{args.test} is red for the right reason"
    if args.command == "stub-check":
        errors = stub_check(run, args.test)
        if errors:
            raise GateError("\n".join(errors))
        return "every stub matches the contract"
    block(run, args.reason)
    return f"BLOCKED: {args.reason}"


if __name__ == "__main__":
    sys.exit(main())
