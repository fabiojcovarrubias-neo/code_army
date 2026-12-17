"""Drive a deploy-testing-forces run: evaluate, write through ICAA, gate, one batched audit, DONE.

INTENT: Be the deterministic mechanism of the deploy-testing-forces skill, so the order of work, the
    hand-outs, ICAA-outcome routing, refusals, caps and the DONE contract never depend on the
    coordinator remembering them.
OWNS: The CLI (the only entry point); the run folder, its paths (FILES, `amend/r<n>*.json` too),
    `state.json` (only `Run` saves it); `test_contract.json` at DONE; `init` (health, pin, git
    base); EVALUATE, WRITE, AUDIT, DONE, BLOCKED with rounds and attempts, and where AMEND's live
    (`Run.counter`); EVAL_ROUNDS, AUTHOR_ROUNDS, REFUSALS; refusals; ICAA-outcome routing; cut
    ids; the ledger (`evidence/ledger.jsonl`) and its measures.
INPUTS: The spec named at `init`; the agents' files in the run folder; the project, its git base
    and its pytest, run by the interpreter recorded at `init`.
OUTPUTS: CLI text; exit 0 on success or a hand-over, 1 on a refusal, a block or a cap, 2 on misuse.
INVARIANTS: Only `status` names an agent, once per (task, round, attempt); a tenth refusal in a
    round, a round past its cap, evaluation defects, WRITER_COLLISION, a failed final gate or pin
    BLOCK the run (in AMEND they end the amendment, lt_amend); the author's `gate` never writes
    state.json; no contract exists before DONE; 30 minutes and 10 agents are measures only.
EXCLUDES: Judging content (agents); file formats (lt_formats); source checks (lt_source_checks);
    the gate and digest (lt_gate); the contract projection and pin check (lt_contract); AMEND's
    command and transitions (lt_amend); writing tests or stubs; pass 2 and mutants.
DEPENDS_ON: lt_amend, lt_formats, lt_gate, lt_contract (this folder); testing-forces tf_loop,
    tf_evidence, tf_run (`_default_python`), imported from its sibling folder; git.
SOURCE_OF_TRUTH: references/schema.md "States, caps and ledger", "ICAA outcome", "The gate",
    "Parallel amendment"; SKILL.md "Run"; WP-amend spec_1 §3 (decisions D1-D4).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

# Why: the skill runs this file as `python3.12 -I lt_run.py`; -I leaves the script's folder off
# sys.path, and testing-forces' modules import each other by bare name from their own folder.
_SCRIPTS = Path(__file__).resolve().parent
PASS1_SCRIPTS = _SCRIPTS.parents[1] / "testing-forces" / "scripts"
if not PASS1_SCRIPTS.is_dir():
    sys.exit(f"the testing-forces scripts {PASS1_SCRIPTS} are missing; install testing-forces")
for _folder in (str(_SCRIPTS), str(PASS1_SCRIPTS)):
    if _folder not in sys.path:
        sys.path.insert(0, _folder)

import lt_amend  # noqa: E402
from lt_contract import CONTRACT_FILE, build_contract, pin_errors  # noqa: E402
from lt_formats import (  # noqa: E402
    VERIFIED,
    check_audit,
    check_evaluation,
    check_icaa,
    check_write,
    holding,
)
from lt_gate import lean_baseline, run_gate, tests_digest, text_sha256  # noqa: E402
from tf_evidence import evidence_path, write_json_atomic  # noqa: E402
from tf_loop import GateError, read_json  # noqa: E402
from tf_run import _default_python  # noqa: E402

ROOT, POINTER, STATE, LEDGER = ".lean_tests", "current", "state.json", "ledger.jsonl"
EVAL_ROUNDS, AUTHOR_ROUNDS, REFUSALS = 10, 10, 10  # the only blocking caps (schema)
TIME_TARGET_MIN, AGENT_TARGET = 30, 10  # acceptance measures, recorded and reported, never stops
HEALTH_TIMEOUT = 180  # seconds for one interpreter probe
RUN_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
FILES = {"evaluation": "evaluation/r{n}.json", "evaluation-audit": "evaluation/r{n}.audit.json",
         "write": "write/r{n}.json", "audit": "audit/r{n}.audit.json",
         "amendment": "amend/r{n}.json", "amendment-audit": "amend/r{n}.audit.json"}
# One file by lt-evaluator, audited by lt-auditor: (file kind, task, audit task, LT_ITEM).
AUDITED_WORK = {"EVALUATE": ("evaluation", "evaluate", "audit-evaluation", "evaluation"),
                "AMEND": ("amendment", "determine-resources", "audit-resources", "parallel")}
PROBE_TEST = "def test_probe():\n    assert True\n"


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
        """Where the round and attempt live: AMEND keeps its own, so the test loop's never move."""
        return self.state["amendment"] if self.state["phase"] == "AMEND" else self.state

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
        if attempt >= REFUSALS:
            self.block(f"{REFUSALS} refused attempts in round {count['round']}:\n"
                       + "\n".join(errors))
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

    def block(self, reason: str) -> NoReturn:
        """BLOCK the run; in AMEND only the amendment ends blocked (lt_amend); always raises."""
        if self.state["phase"] == "AMEND":
            lt_amend.block_amendment(self, reason)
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
        return f"{head}\nBLOCKED: {s['blocked']}"
    handed = hand_out(run)
    if handed is None:
        return f"{head}\nNext: run advance."
    agent, task, out = handed
    _ledger_once(run, agent, task)
    return (f"{head}\nStart a fresh {agent} agent with exactly these lines:\nLT_TASK: {task}\n"
            f"LT_ITEM: {AUDITED_WORK[s['phase']][3] if s['phase'] in AUDITED_WORK else 'tests'}\n"
            f"LT_ROUND: {round_no}\nLT_RUN: {run.folder.as_posix()}\nLT_OUT: {out.as_posix()}")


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
        _append_ledger(run, dict(key, agent=agent, minutes=elapsed(run)))


def elapsed(run: Run) -> float:
    """Minutes from init to DONE or BLOCKED, or to now while the run is live."""
    return round((run.state.get("ended", time.time()) - run.state["started"]) / 60, 1)


def measures(run: Run) -> str:
    entries = ledger_entries(run)
    agents = sum(1 for e in entries if "task" in e) + sum(e.get("icaa_audits", 0) for e in entries)
    return (f"Measures: {elapsed(run)} of {TIME_TARGET_MIN} min, {agents} of {AGENT_TARGET} agents "
            "(recorded, never a stop).")


# ---------------------------------------------------------------- advance


def advance(run: Run) -> str:
    phase = run.state["phase"]
    if phase in ("DONE", "BLOCKED"):
        raise GateError(f"the run is {phase}")
    steps = {"EVALUATE": advance_evaluation, "WRITE": advance_write, "AUDIT": advance_audit,
             "AMEND": lt_amend.advance_amendment}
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
    if run.state["round"] >= EVAL_ROUNDS:
        run.block(f"the evaluation still has holding findings after {EVAL_ROUNDS} rounds")
    run.enter("EVALUATE", run.state["round"] + 1)
    return "The evaluation audit holds findings; a new evaluation round. Next: run status."


def write_errors(run: Run, doc: dict) -> list[str]:
    """§6.1 against the accepted evaluation, the previous audit and the cut ids."""
    previous = run.file("audit", run.state["round"] - 1)
    previous_audit = read_json(previous) if run.state["round"] > 1 and previous.is_file() else None
    return check_write(doc, run.evaluation(), previous_audit, frozenset(run.state.get("cut", []))) \
        + _round_errors(run, doc)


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
    result = run_gate(run.project, run.folder, run.state, run.evaluation(), doc["tests"],
                      f"gate-r{run.state['round']}", run.full)
    if result["errors"]:
        run.refuse([work], result["errors"])
    if run.state["round"] > 1:
        before = {t["id"] for t in read_json(run.file("write", run.state["round"] - 1))["tests"]}
        now = {t["id"] for t in doc["tests"]}
        run.state["cut"] = sorted(set(run.state.get("cut", [])) | before - now)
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
        if run.state["round"] >= AUTHOR_ROUNDS:
            run.block(f"the tests still have holding findings after {AUTHOR_ROUNDS} rounds")
        run.enter("WRITE", run.state["round"] + 1)
        return "The audit holds findings; a fix round. Next: run status."
    return finish(run, rows)


def finish(run: Run, rows: list[dict]) -> str:
    final = run_gate(run.project, run.folder, run.state, run.evaluation(), rows, "final-gate",
                     run.full)
    if final["errors"]:
        run.block("the final gate fails:\n" + "\n".join(final["errors"]))
    if errors := pin_errors(run.project, run.state["hypothesis_version"]):
        run.block("the pin re-check fails: " + "\n".join(errors))
    write_json_atomic(run.folder / CONTRACT_FILE, build_contract(run.state, run.evaluation(), rows))
    run.state["ended"] = time.time()
    run.enter("DONE", run.state["round"])
    return f"DONE: {(run.folder / CONTRACT_FILE).as_posix()}\n{measures(run)}"


# ---------------------------------------------------------------- init and its health check


def cmd_init(args: argparse.Namespace) -> str:
    if not RUN_ID.fullmatch(args.run_id):
        raise GateError("the run id must be lowercase letters, digits and hyphens")
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    spec, folder = Path(args.spec).resolve(), project / ROOT / args.run_id
    if not spec.is_file():
        raise GateError(f"spec {spec} does not exist")
    if folder.exists():
        raise GateError(f"run folder {folder} already exists")
    python = args.python or _default_python(project)
    version = health_check(python)
    base = _probe(["git", "rev-parse", "--verify", "HEAD"], project,
                  "the project is not a git work tree with a commit; the run needs a base commit"
                  ).stdout.strip()
    if errors := pin_errors(project, version):
        raise GateError("\n".join(errors))
    folder.mkdir(parents=True)
    rel_spec = spec.relative_to(project) if spec.is_relative_to(project) else spec
    write_json_atomic(folder / STATE, {
        "run_id": args.run_id, "project": project.as_posix(), "spec": rel_spec.as_posix(),
        "spec_sha256": text_sha256(spec), "python": python, "hypothesis_version": version,
        "base_commit": base, "started": time.time(), "phase": "EVALUATE", "round": 1, "attempt": 1,
        "cut": []})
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
    result = run_gate(run.project, run.folder, run.state, run.evaluation(), doc["tests"],
                      f"gate-r{run.state['round']}", run.full)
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
    for name in ("status", "advance", "digest", "gate", "amend-parallel"):
        sub.add_parser(name)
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
    run = find_run(args.run)
    run.full = args.full
    commands = {"status": status, "advance": advance, "digest": digest, "gate": cmd_gate,
                "amend-parallel": lt_amend.cmd_amend_parallel}
    if args.command in commands:
        return commands[args.command](run)
    if args.command == "check":
        return cmd_check(run, args.kind, args.path)
    run.block(args.reason)
    return ""


if __name__ == "__main__":
    sys.exit(main())
