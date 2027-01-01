"""Drive a deploy-testing-forces run: evaluate, write through ICAA, gate, one batched audit, DONE.

INTENT: Be the deterministic mechanism of the deploy-testing-forces skill, so the order of work, the
    hand-outs, ICAA-outcome routing, refusals, caps and the DONE contract never depend on the
    coordinator remembering them.
OWNS: The CLI (the only entry point) and its self-description (`capabilities`, CAPABILITIES);
    the run folder's paths (FILES, `amend/r<n>*.json` and `repair/r<n>.json` too), `state.json`
    (only `Run` saves it); `test_contract.json` at DONE, with the kept stubs (lt_kept.keep);
    EVALUATE, WRITE, AUDIT, DONE, BLOCKED with rounds and attempts, and where AMEND's and
    REPAIR's live (`Run.counter`); EVAL_ROUNDS, AUTHOR_ROUNDS, REFUSALS; refusals; ICAA-outcome
    routing; cut ids; the ledger (`evidence/ledger.jsonl`) and its measures.
INPUTS: The spec named at `init`; the agents' files in the run folder; the project, its git base
    and its pytest, run by the interpreter recorded at `init`.
OUTPUTS: CLI text; exit 0 on success or a hand-over, 1 on a refusal, a block or a cap, 2 on misuse.
INVARIANTS: Only `status` names an agent, once per (task, round, attempt); a refusal or round
    cap, evaluation defects, WRITER_COLLISION, a failed final gate or pin BLOCK the run (only a
    cap is ever continued, by a recorded standing rule; in AMEND they end the amendment,
    lt_amend; in REPAIR they refuse the round, lt_repair); the author's `gate` never writes
    state.json; no contract exists before DONE; 30 minutes and 10 agents are measures only.
EXCLUDES: Judging content (agents); file formats (lt_formats); source checks (lt_boundaries,
    lt_source_checks); the gate and digest (lt_gate); the contract projection and pin check
    (lt_contract); AMEND's command and transitions (lt_amend); `init` and its health check
    (lt_init); repairing a test (lt_repair), the kept files (lt_kept), their rebuild (lt_rebuild);
    a scoped run's checks and merge (lt_scope); a cap a standing rule continues (lt_continue);
    writing tests or stubs; pass 2 and mutants.
DEPENDS_ON: lt_amend, lt_continue, lt_formats, lt_gate, lt_contract, lt_init, lt_kept, lt_rebuild,
    lt_repair, lt_scope (this folder); testing-forces tf_loop, tf_evidence, tf_standing_rule.
SOURCE_OF_TRUTH: references/schema.md "States, caps and ledger", "ICAA outcome", "The gate",
    "Parallel amendment", "Repair one test", "Scoped deploy run"; SKILL.md "Run"; WP-amend spec_1
    §3 (decisions D1-D4); Code Commander contract v3.2 §3.6.3 items 5 and 7, CC3-37 (the probe).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

# Why: the skill runs this file as `<python> -I lt_run.py`; -I leaves the script's folder off
# sys.path, and testing-forces' modules import each other by bare name from their own folder.
_SCRIPTS = Path(__file__).resolve().parent
PASS1_SCRIPTS = _SCRIPTS.parents[1] / "testing-forces" / "scripts"
if not PASS1_SCRIPTS.is_dir():
    sys.exit(f"the testing-forces scripts {PASS1_SCRIPTS} are missing; install testing-forces")
for _folder in (str(_SCRIPTS), str(PASS1_SCRIPTS)):
    if _folder not in sys.path:
        sys.path.insert(0, _folder)

import lt_amend  # noqa: E402
import lt_kept  # noqa: E402
import lt_repair  # noqa: E402
import lt_scope  # noqa: E402
from lt_continue import apply_standing_rule, elapsed, limit, note_cap  # noqa: E402
from lt_contract import CONTRACT_FILE, build_contract, pin_errors  # noqa: E402
from lt_formats import (  # noqa: E402
    VERIFIED,
    check_audit,
    check_evaluation,
    check_icaa,
    check_write,
    holding,
)
from lt_gate import run_gate, tests_digest, text_sha256  # noqa: E402
from lt_init import POINTER, ROOT, STATE, cmd_init  # noqa: E402
from lt_rebuild import cmd_rebuild_kept  # noqa: E402
from tf_evidence import evidence_path, write_json_atomic  # noqa: E402
from tf_loop import GateError, blocked_text, read_json, rules_note  # noqa: E402
from tf_standing_rule import COMMAND, add_parser  # noqa: E402

LEDGER = "ledger.jsonl"
EVAL_ROUNDS, AUTHOR_ROUNDS, REFUSALS = 10, 10, 10  # the only blocking caps (schema)
TIME_TARGET_MIN, AGENT_TARGET = 30, 10  # acceptance measures, recorded and reported, never stops
FILES = {"evaluation": "evaluation/r{n}.json", "evaluation-audit": "evaluation/r{n}.audit.json",
         "write": "write/r{n}.json", "audit": "audit/r{n}.audit.json",
         "amendment": "amend/r{n}.json", "amendment-audit": "amend/r{n}.audit.json",
         "repair": "repair/r{n}.json"}
# One file by lt-evaluator, audited by lt-auditor: (file kind, task, audit task, LT_ITEM).
AUDITED_WORK = {"EVALUATE": ("evaluation", "evaluate", "audit-evaluation", "evaluation"),
                "AMEND": ("amendment", "determine-resources", "audit-resources", "parallel")}
COUNTERS = {"AMEND": "amendment", "REPAIR": "repair"}  # phases that keep their own round
# What Code Commander's run-start probe reads (contract CC3-37); each command it names dispatches.
CAPABILITIES = {
    "schema": "deploy-testing-forces-capabilities/1", "kept_stubs": True, "repair_one_test": {
        "command": "repair-test", "usage": "repair-test <id> --design <file> [--improve] "
        "[--fix-digest <sha256 of the design file>]", "kinds": ["fix", "improve"],
        "checks": ["kept_stub_red", "real_code_green", "no_weaker"], "contract_entry_write": True,
        "counts_rounds": False}, "scoped_deploy": {"command": "init", "new_entries": "new",
        "options": ["--scope", "--entries"], "stubs_in_existing_files": True,
        "split": "--split <ruling.json>: an approved split of the one entry --entries names",
        "usage": "init <run_id> --spec <spec> --scope <DONE run folder> --entries <T<k>,...>",
        "writes": "the named entries of the DONE run's test_contract.json and their tests"}}


class Run:
    """One run folder; only this class saves state.json."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.state = read_json(folder / STATE)
        self.project = Path(self.state["project"])
        self.full = False

    def save(self) -> None:
        write_json_atomic(self.folder / STATE, self.state)

    def counter(self) -> dict:
        """Where the round and attempt live: AMEND and REPAIR keep their own, so the test loop's
        never move."""
        return self.state.get(COUNTERS.get(self.state["phase"], ""), self.state)

    def file(self, kind: str, round_no: int | None = None) -> Path:
        return self.folder / FILES[kind].format(n=round_no or self.counter()["round"])

    def evaluation(self) -> dict:
        return read_json(self.folder / self.state["evaluation"])

    def refuse(self, paths: list[Path], errors: list[str]) -> NoReturn:
        """Rename the refused files, count the attempt, BLOCK at REFUSALS; always raises."""
        count = self.counter()
        attempt = count["attempt"]
        for path in paths:
            if path.is_file():
                path.replace(path.with_name(path.name.replace(".json", f".refused-{attempt}.json")))
        count["last_refusal"] = {"phase": self.state["phase"], "round": count["round"],
                                 "attempt": attempt, "errors": errors}
        if attempt >= limit(self, "refusals", REFUSALS):
            self.block(f"{attempt} refused attempts in round {count['round']}:\n"
                       + "\n".join(errors), "refusals")
        count["attempt"] = attempt + 1
        self.save()
        raise GateError("Refused:\n" + "\n".join(errors) + "\nNext: run status for a fresh agent.")

    def audited(self, work: Path, audit: Path, work_errors: Callable) -> tuple[dict, dict]:
        """A work file and its evaluation-type audit (EVALUATE, AMEND), each valid or refused."""
        doc = self._valid_work(work, audit, work_errors)
        audit_doc = _read(self, audit)
        if errors := (check_audit(audit_doc, None) + _round_errors(self, audit_doc)
                      + _stale_errors(work, audit_doc)):
            self.refuse([audit], errors)  # an invalid or stale audit goes alone
        return doc, audit_doc

    def _valid_work(self, work: Path, audit: Path, work_errors: Callable) -> dict:
        """The work file; refused with the audit that judged it when unreadable or invalid."""
        try:
            doc = read_json(work)
        except GateError as exc:
            self.refuse([work, audit], [str(exc)])
        if errors := work_errors(doc) + _round_errors(self, doc):
            self.refuse([work, audit], errors)
        return doc

    def block(self, reason: str, cap: str | None = None) -> NoReturn:
        """BLOCK the run, by `cap` if one did it; in AMEND only the amendment ends blocked
        (lt_amend), in REPAIR only the round, refused (lt_repair); always raises."""
        if self.state["phase"] == "AMEND":
            lt_amend.block_amendment(self, reason, cap)
        if self.state["phase"] == "REPAIR":
            lt_repair.refuse_repair(self, [reason])
        note_cap(self, self.state, cap, reason)
        self.state.update(phase="BLOCKED", blocked=reason)
        self.state.setdefault("ended", time.time())  # a run that already ended keeps its clock
        self.save()
        raise GateError(f"BLOCKED: {reason}")

    def enter(self, phase: str, round_no: int, attempt: int = 1) -> None:
        """Move on; a round's attempts carry from its WRITE into its AUDIT (one REFUSALS count)."""
        self.state.update(phase=phase, round=round_no, attempt=attempt)
        self.state.pop("last_refusal", None)
        self.save()


def find_run(run_arg: str | None) -> Run:
    if run_arg:
        return Run(Path(run_arg).resolve())
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    pointer = project / ROOT / POINTER
    if not pointer.exists():
        raise GateError(f"no active run: {pointer} is missing; run init or pass --run")
    return Run(project / ROOT / pointer.read_text(encoding="utf-8").strip())


# ---------------------------------------------------------------- status and the ledger


def hand_out(run: Run) -> tuple[str, str, Path] | None:
    """The agent the run waits for (agent, task, its out file), or None when advance is next."""
    phase, round_no = run.state["phase"], run.state["round"]
    if phase == "REPAIR":
        return lt_repair.hand_out(run)
    if phase in AUDITED_WORK:
        kind, task, audit_task, _ = AUDITED_WORK[phase]
        if not run.file(kind).exists():
            return "lt-evaluator", task, run.file(kind)
        if not run.file(f"{kind}-audit").exists():
            return "lt-auditor", audit_task, run.file(f"{kind}-audit")
    if phase == "WRITE" and not run.file("write").exists():
        return "lt-author", "write-tests" if round_no == 1 else "fix-tests", run.file("write")
    if phase == "AUDIT" and not run.file("audit").exists():
        return "lt-auditor", "audit-tests", run.file("audit")
    return None


def status(run: Run) -> str:
    s, (round_no, attempt) = run.state, (run.counter()["round"], run.counter()["attempt"])
    head = f"Phase {s['phase']}, round {round_no}, attempt {attempt}. {measures(run)}"
    if s["phase"] == "DONE":
        return f"{head}\nDONE: {(run.folder / CONTRACT_FILE).as_posix()}{lt_amend.done_note(run)}"
    if s["phase"] == "BLOCKED":
        return f"{head}\n{blocked_text(s)}"
    handed = hand_out(run)
    if handed is None:
        return f"{head}\nNext: run advance."
    agent, task, out = handed
    _ledger_once(run, agent, task)
    return (f"{head}\nStart a fresh {agent} agent with exactly these lines:\nLT_TASK: {task}\n"
            f"LT_ITEM: {_item(run)}\n"
            f"LT_ROUND: {round_no}\nLT_RUN: {run.folder.as_posix()}\nLT_OUT: {out.as_posix()}")


def _item(run: Run) -> str:
    if run.state["phase"] == "REPAIR":
        return lt_repair.item(run)
    if run.state["phase"] in AUDITED_WORK:
        return AUDITED_WORK[run.state["phase"]][3]
    return lt_scope.item(run) if "scope" in run.state else "tests"


def ledger_entries(run: Run) -> list[dict]:
    path = evidence_path(run.folder, LEDGER)
    if not path.is_file():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def _append_ledger(run: Run, entry: dict) -> None:
    path = evidence_path(run.folder, LEDGER)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as ledger:
        ledger.write(json.dumps(dict(entry, ts=time.strftime("%Y-%m-%dT%H:%M:%S"))) + "\n")


def _ledger_once(run: Run, agent: str, task: str) -> None:
    """One line per (task, round, attempt): a repeated status reprints, never recounts."""
    key = {"task": task, "round": run.counter()["round"], "attempt": run.counter()["attempt"]}
    if not any({k: e.get(k) for k in key} == key for e in ledger_entries(run)):
        _append_ledger(run, dict(key, agent=agent, minutes=elapsed(run.state)))


def measures(run: Run) -> str:
    entries = ledger_entries(run)
    agents = sum(1 for e in entries if "task" in e) + sum(e.get("icaa_audits", 0) for e in entries)
    return (f"Measures: {elapsed(run.state)} of {TIME_TARGET_MIN} min, {agents} of {AGENT_TARGET} "
            "agents (recorded, never a stop).")


# ---------------------------------------------------------------- advance


def advance(run: Run) -> str:
    phase = run.state["phase"]
    if phase in ("DONE", "BLOCKED"):
        raise GateError(f"the run is {phase}")
    steps = {"EVALUATE": advance_evaluation, "WRITE": advance_write, "AUDIT": advance_audit,
             "AMEND": lt_amend.advance_amendment, "REPAIR": lt_repair.advance_repair}
    return steps[phase](run)


def _read(run: Run, path: Path) -> dict:
    try:
        return read_json(path)
    except GateError as exc:
        run.refuse([path], [str(exc)])


def _stale_errors(work: Path, audit_doc: dict) -> list[str]:
    stale = audit_doc.get("target_sha256") != text_sha256(work)
    return [f"target_sha256 does not match {work.name} as it is now"] if stale else []


def _round_errors(run: Run, doc: dict) -> list[str]:
    round_no = run.counter()["round"]
    return [] if doc.get("round") == round_no else [f"round must be {round_no}"]


def advance_evaluation(run: Run) -> str:
    work, audit = run.file("evaluation"), run.file("evaluation-audit")
    if not work.exists() or not audit.exists():
        return "Nothing to accept yet. Next: run status."
    _, audit_doc = run.audited(work, audit, check_evaluation)
    if holding(audit_doc):
        return _next_evaluation_round(run)
    run.state["evaluation"] = work.relative_to(run.folder).as_posix()
    run.enter("WRITE", 1)
    return "Evaluation accepted. Next: run status."


def _next_evaluation_round(run: Run) -> str:
    """A holding audit: the next evaluation round, or BLOCKED at EVAL_ROUNDS."""
    if (round_no := run.state["round"]) >= limit(run, "rounds", EVAL_ROUNDS):
        run.block(f"the evaluation still has holding findings after {round_no} rounds", "rounds")
    run.enter("EVALUATE", run.state["round"] + 1)
    return "The evaluation audit holds findings; a new evaluation round. Next: run status."


def write_errors(run: Run, doc: dict) -> list[str]:
    """§6.1 against the accepted evaluation, the previous audit and the cut ids."""
    previous = run.file("audit", run.state["round"] - 1)
    previous_audit = read_json(previous) if run.state["round"] > 1 and previous.is_file() else None
    cut = frozenset(run.state.get("cut", []))
    if "scope" in run.state:
        return lt_scope.write_errors(run, doc, previous_audit, cut) + _round_errors(run, doc)
    return check_write(doc, run.evaluation(), previous_audit, cut) + _round_errors(run, doc)


def gate(run: Run, rows: list[dict], label: str) -> dict:
    """The gate of a round: a scoped run's red checks run at the stubs as they are or as kept."""
    if "scope" in run.state:
        return lt_scope.gate(run, rows, label)
    return run_gate(run.project, run.folder, run.state, run.evaluation(), rows, label, run.full)


def advance_write(run: Run) -> str:
    work = run.file("write")
    if not work.exists():
        return "Nothing to accept yet. Next: run status."
    doc = _read(run, work)
    if errors := check_icaa(doc):
        run.refuse([work], errors)
    _append_ledger(run, {"event": "icaa", "round": run.state["round"],
                         "attempt": run.state["attempt"], "icaa_audits": doc["icaa_audits"]})
    _route_icaa(run, work, doc)
    if errors := write_errors(run, doc):
        run.refuse([work], errors)
    result = gate(run, doc["tests"], f"gate-r{run.state['round']}")
    if result["errors"]:
        run.refuse([work], result["errors"])
    if run.state["round"] > 1:
        before = {t["id"] for t in read_json(run.file("write", run.state["round"] - 1))["tests"]}
        now = {t["id"] for t in doc["tests"]}
        run.state["cut"] = sorted(set(run.state.get("cut", [])) | before - now)
    lt_scope.follow_round(run, doc["tests"])
    run.enter("AUDIT", run.state["round"], run.state["attempt"])
    return f"Round {run.state['round']} passed the gate. Next: run status."


def _route_icaa(run: Run, work: Path, doc: dict) -> None:
    """The ICAA outcome decides first (schema "ICAA outcome"); returns only for a clean, verified
    one."""
    outcome = doc["icaa_outcome"]
    if outcome == "WRITER_COLLISION":
        run.block("the author reports WRITER_COLLISION: another writer touched the files")
    if doc["evaluation_defects"]:  # whatever the outcome: v1 has no reopen (schema "ICAA outcome")
        run.block("evaluation defects (v1 has no reopen): " + "; ".join(doc["evaluation_defects"]))
    if outcome not in VERIFIED:
        run.refuse([work], [f"ICAA outcome {outcome}; its open findings:"] + doc["icaa_open"])
    if doc["icaa_open"]:
        run.refuse([work], ["icaa_open: a verified outcome leaves no open finding"]
                   + doc["icaa_open"])
    if doc["icaa_audits"] < 1:  # schema "ICAA outcome": nothing audited is nothing verified
        run.refuse([work], ["icaa_audits: a verified outcome needs an audit"])


def digest(run: Run) -> str:
    if run.state["phase"] in AUDITED_WORK:
        return text_sha256(run.file(AUDITED_WORK[run.state["phase"]][0]))
    rows = read_json(run.file("write"))["tests"]
    return tests_digest(run.project, run.file("write"), run.folder / run.state["evaluation"], rows)


def advance_audit(run: Run) -> str:
    audit = run.file("audit")
    if not audit.exists():
        return "Nothing to accept yet. Next: run status."
    doc, rows = _read(run, audit), read_json(run.file("write"))["tests"]
    errors = check_audit(doc, {r["id"] for r in rows}) + _round_errors(run, doc)
    if not errors and doc["target_sha256"] != digest(run):
        errors.append("target_sha256 does not match the tests as they are now (lt_run.py digest)")
    if errors:
        run.refuse([audit], errors)
    if holding(doc):
        if (round_no := run.state["round"]) >= limit(run, "rounds", AUTHOR_ROUNDS):
            run.block(f"the tests still have holding findings after {round_no} rounds", "rounds")
        run.enter("WRITE", run.state["round"] + 1)
        return "The audit holds findings; a fix round. Next: run status."
    return finish(run, rows)


def finish(run: Run, rows: list[dict]) -> str:
    final = gate(run, rows, "final-gate")
    if final["errors"]:
        run.block("the final gate fails:\n" + "\n".join(final["errors"]))
    if errors := pin_errors(run.project, run.state["hypothesis_version"]):
        run.block("the pin re-check fails: " + "\n".join(errors))
    contract, merged = build_contract(run.state, run.evaluation(), rows), ""
    if "scope" in run.state:  # blocks, writing nothing, if anything outside the scope moved
        merged = f"\nMerged into {lt_scope.merge(run, rows, contract)}"
        parent = Path(run.state["scope"]["parent"])  # the DONE run is the active run again
        (parent.parent / POINTER).write_text(parent.name, encoding="utf-8")
    else:
        write_json_atomic(run.folder / CONTRACT_FILE, contract)
        lt_kept.keep(run.folder, run.project, rows)  # the stubs outlive the code (§3.6.3)
    run.state["ended"] = time.time()
    run.enter("DONE", run.state["round"])
    return (f"DONE: {(run.folder / CONTRACT_FILE).as_posix()}{merged}\n{measures(run)}"
            + rules_note(run.state))


# ---------------------------------------------------------------- commands


def cmd_check(run: Run, kind: str, path: str) -> str:
    doc = read_json(Path(path))
    if kind == "evaluation":
        errors = check_evaluation(doc)
    elif kind == "write":
        errors = write_errors(run, doc)
    elif kind == "amendment":
        errors = lt_amend.amendment_errors(run, doc)
    else:
        ids = None if run.state["phase"] in AUDITED_WORK else {
            r["id"] for r in read_json(run.file("write"))["tests"]}
        errors = check_audit(doc, ids)
    if errors:
        raise GateError("\n".join(errors))
    return "valid"


def cmd_gate(run: Run) -> str:
    """The author's own gate: everything advance checks after the ICAA outcome; no state written."""
    if run.state["phase"] != "WRITE":
        raise GateError(f"gate runs in WRITE; the run is in {run.state['phase']}")
    doc = read_json(run.file("write"))
    if errors := write_errors(run, doc):
        raise GateError("\n".join(errors))
    result = gate(run, doc["tests"], f"gate-r{run.state['round']}")
    if result["errors"]:
        raise GateError("\n".join(result["errors"]))
    return f"The gate passes: every test fails at its stub (ran {result['selected']})."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lt_run.py")
    parser.add_argument("--run", help="run folder (default: the project's active run)")
    parser.add_argument("--full", action="store_true", help="reuse no red record")
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("run_id")
    init.add_argument("--spec", required=True)
    init.add_argument("--python", help="interpreter that runs the project's pytest")
    init.add_argument("--scope", help="a DONE run folder: a scoped run over --entries of it")
    init.add_argument("--entries", help="comma-separated entry ids to rewrite or add, or `new`")
    init.add_argument("--split", help="the Architect's approved split of the one --entries id")
    for name in "status advance digest gate amend-parallel capabilities rebuild-kept".split():
        sub.add_parser(name)
    repair = sub.add_parser("repair-test")
    repair.add_argument("test_id")
    repair.add_argument("--design", required=True, help="the fix or improvement design")
    repair.add_argument("--improve", action="store_true", help="a new suite-improvement test")
    repair.add_argument("--fix-digest", help="sha256 the design file must have")
    add_parser(sub)
    check = sub.add_parser("check")
    check.add_argument("kind", choices=("evaluation", "write", "audit", "amendment"))
    check.add_argument("path")
    sub.add_parser("block").add_argument("reason")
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
    if args.command == "capabilities":
        return json.dumps(CAPABILITIES, indent=1)
    run = find_run(args.run)
    run.full = args.full
    lt_scope.refuse_merged(run, args.command)
    commands = {"status": status, "advance": advance, "digest": digest, "gate": cmd_gate,
                "amend-parallel": lt_amend.cmd_amend_parallel, "rebuild-kept": cmd_rebuild_kept,
                COMMAND: lambda run: apply_standing_rule(run, args),
                "check": lambda run: cmd_check(run, args.kind, args.path),
                "repair-test": lambda run: lt_repair.cmd_repair_test(
                    run, args.test_id, args.design, args.improve, args.fix_digest)}
    if args.command in commands:
        return commands[args.command](run)
    run.block(args.reason)
    return ""


if __name__ == "__main__":
    sys.exit(main())
