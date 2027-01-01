"""Drive an execute-testing-forces run: pass 1's tests proven on the real code and by mutants.

INTENT: Be the deterministic mechanism of the execute-testing-forces skill, so the order of
    work, every gate and every state change never depend on the coordinator remembering them.
OWNS: The CLI (the only entry point); putting this folder and pass 1's scripts folder on
    sys.path; the run-folder layout and `Run`, the only writer of `state.json` and
    `contract.json`, with the tests it proves (`tests`: all but state `left_out`) and every test it
    holds (`all_tests`); `init`, its options and the state they alone write (`--improvement-scope`,
    D19; `--built-pieces`, `--checkpoint-run`, CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 items 1 and 2);
    the phase order and the dispatch of `advance` to each phase's module; `resume`: after the
    builder's fix (one builder return counted per defective test, none in a checkpoint run, then
    the INIT gate again), at DONE once the source contract changed (ptm_reread.py, item 9) or, in
    built-pieces mode, once another unit is built, at WAITING_SPEC after a
    spec amendment or with the human's adjudication file (`--adjudication`, D24, refused anywhere
    else; ptm_spec_gaps.resume_after_spec, D20), and at an undecided BLOCKED or a waiting FIX- or
    IMPROVE- phase with the Architect's round-8 reply (`--reply`; ptm_continue); the exit-gate
    commands `green-check` and `prove` (`GATES`, each naming the evidence record it wrote or read),
    `improve-check` among them; the `--full` flag (`Run.full`); the agents' own `check` command for
    every agent-file kind; `capabilities`, the run-start probe's view of this skill (CC3-37); the
    dispatch of `stub-check` (ptm_stub_check.py).
INPUTS: The pass-1 `test_contract.json` named at `init`; the project's files; the interpreter
    recorded at `init`.
OUTPUTS: CLI subcommands (see `main`); exit 0 on success, 1 on a refusal (the reason on stdout),
    2 on misuse.
INVARIANTS: Pass 2 never writes pass 1's files. A test is green only for the files it was
    measured on. After the builder's fix `resume` reruns the INIT gate, so a builder's fix is
    measured before BASELINE selects the tests it made stale. A refused `resume` writes nothing.
    No count of builder returns or test-fix rounds ever blocks a test (§3.6.3 item 3).
EXCLUDES: The INIT gate and its checks (ptm_init.py); re-reading a changed source
    contract (ptm_reread.py); continuing a paused test (ptm_continue.py) or a cap
    (tf_standing_rule.py); running a test (ptm_copies.py); caps, refusals and the next action (ptm_loop.py); the
    DIAGNOSIS phase and its green-check gate (ptm_diagnosis.py); mutants (ptm_gremlins.py); judging
    a test or a diagnosis (the agents); writing test code (deploy-testing-forces' repair-one-test
    step).
DEPENDS_ON: ptm_baseline.py, ptm_checkpoint.py, ptm_compare.py, ptm_continue.py, ptm_diagnosis.py,
    ptm_final.py, ptm_formats.py, ptm_improve.py, ptm_init.py, ptm_loop.py, ptm_mutation.py,
    ptm_reread.py, ptm_spec_gaps.py, ptm_stub_check.py in this folder; testing-forces'
    tf_loop.py, tf_run.py and tf_standing_rule.py.
SOURCE_OF_TRUTH: design §2 phase table, §2.2, §2.3 (resume), §2.6 step 3 (`prove`), §2.7, §3 "Run
    folder"; for the shapes that differ from §3, references/schema.md "Deltas from the approved
    design" D1-D3, D18, D19 and D25; CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 items 1-4 and 9.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import types
from pathlib import Path

# Why: the skill runs this file as `<python> -I ptm_run.py`; -I leaves the script's folder off
# sys.path, and pass 1's modules import each other by bare name from their own folder.
_SCRIPTS = Path(__file__).resolve().parent
PASS1_SCRIPTS = _SCRIPTS.parents[1] / "testing-forces" / "scripts"
if not PASS1_SCRIPTS.is_dir():
    sys.exit(f"the testing-forces scripts folder {PASS1_SCRIPTS} is missing; install testing-forces")
for _folder in (str(_SCRIPTS), str(PASS1_SCRIPTS)):
    if _folder not in sys.path:
        sys.path.insert(0, _folder)

import ptm_diagnosis  # noqa: E402
from ptm_cc_contract import cc_command  # noqa: E402
from ptm_checkpoint import run_checkpoint  # noqa: E402
from ptm_child_coverage import PATCH, measured_env  # noqa: E402
from ptm_chosen import ALL, NONE  # noqa: E402
from ptm_compare import SCOPES, advance_comparison, bindings_errors  # noqa: E402
from ptm_continue import (  # noqa: E402
    read_reply,
    record_reply,
    reply_errors,
    resume_paused,
    undecided_test,
)
from ptm_diagnosis import advance_diagnosis, green_check, hand_to_builder, start_diagnosis  # noqa: E402
from ptm_final import advance_final  # noqa: E402
from ptm_formats import CHECK_KINDS, check_agent_file, check_design  # noqa: E402
from ptm_improve import advance_improvement, improve_check, prove, proving_test  # noqa: E402
from ptm_init import (  # noqa: E402
    advance_init,
    contract_errors,
    dependency_errors,
    init_gate,
    require_built,
    require_tools,
)
from ptm_loop import DEFECTS, next_action, restart_rounds  # noqa: E402
from ptm_mutation import advance_mutation  # noqa: E402
from ptm_reread import forget_reread_mutants, keep_source, reread_source, source_changed  # noqa: E402
from ptm_spec_gaps import permitted_errors, resume_after_spec  # noqa: E402
from ptm_stub_check import STUB_CHECK, add_stub_parser, stub_check  # noqa: E402
from tf_loop import GateError, block, read_json, sha256_file  # noqa: E402
from tf_run import _default_python, interpreter_path, write_json  # noqa: E402
from tf_standing_rule import COMMAND, add_parser, apply_standing_rule  # noqa: E402

ROOT = ".proving_tests"
POINTER = "current"
STATE = "state.json"
CONTRACT = "contract.json"
RUN_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")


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

    def all_tests(self) -> list[dict]:
        """The pass-1 contract's tests, then the tests this run added, in order."""
        contract = self.contract
        return contract["tests"] + contract["added_tests"]

    def tests(self) -> list[dict]:
        """The tests this run proves: every test but those built-pieces mode left out (state `left_out`)."""
        left_out = set(self.state.get("left_out", []))
        return [t for t in self.all_tests() if t["id"] not in left_out]

    def contract_tests(self) -> list[dict]:
        """The pass-1 contract's tests this run proves (no added test, none left out), in order."""
        left_out = set(self.state.get("left_out", []))
        return [t for t in self.contract["tests"] if t["id"] not in left_out]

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
    python = interpreter_path(args.python) if args.python else _default_python(project)
    require_tools(python)
    if dep_errors := dependency_errors(python, contract.get("test_deps", {})):
        raise GateError("\n".join(dep_errors))
    folder.mkdir(parents=True)
    digest = keep_source(folder, source)
    write_json(folder / CONTRACT, dict(contract, source_sha256=digest, added_tests=[]))
    write_json(folder / STATE, {
        "run_id": args.run_id, "project": project.as_posix(), "python": python,
        "contract_source": source.as_posix(), "contract_sha256": digest,
        "improvement_scope": args.improvement_scope, "checkpoint_run": args.checkpoint_run,
        "built_pieces": args.built_pieces, "left_out": [],
        "memory_per_worker": None, "testpaths": [], "phase": "INIT", "item": None, "round": 0, "code_sha256": None,
        "cache_cleared": False, "session": 0, "checkpoint": 0, "green": {}, "deps": {}, "failures": {},
        "fixes": {}, "builder_returns": {}, "mutants_file":
        args.mutants if args.mutants in (NONE, ALL) else str(Path(args.mutants).resolve())})
    (project / ROOT / POINTER).write_text(args.run_id, encoding="utf-8")
    run = Run(folder)
    init_gate(run)
    return f"Run {args.run_id} started in {folder}. Next:\n{next_action(run)}"


# ---------------------------------------------------------------- BASELINE


def advance_baseline(run: Run) -> str:
    """Stale tests REPEATS times each, then one suite checkpoint over every collected test (§2.2,
    §2.8). A node the per-test runs did not collect stays out of the suite, so it cannot stop the
    suite's collection and turn every other test `missing`."""
    record, not_green = run_checkpoint(run)
    if not_green:
        start_diagnosis(run, not_green)
    else:
        forget_reread_mutants(run)
        run.state.update(phase="MUTATION", item=None, round=0)
        run.save()
    verdicts = {t: r["verdict"] for t, r in record["tests"].items() if r["verdict"] != "green"}
    return f"Baseline checkpoint {run.state['checkpoint']}: not green {verdicts or 'none'}. Next:\n{next_action(run)}"


def resume(run: Run, adjudication: str | None = None, reply: str | None = None) -> str:
    """After the builder's fix: one return counted per defective test (none in a checkpoint run, §3.6.3
    item 2), then INIT again; at DONE, once the source contract changed (item 9) or, in built-pieces mode,
    another unit is built (item 1). At WAITING_SPEC,
    after the human's spec amendment or with their adjudication file (D20, D24). At BLOCKED (an undecided
    verdict only) or a waiting FIX- or IMPROVE- phase, through ptm_continue; `--reply` carries the
    Architect's round-8 reply (item 4). Anything else is refused with the state untouched."""
    phase = run.state["phase"]
    if phase == "WAITING_SPEC" and reply is None:
        return resume_after_spec(run, adjudication)
    if adjudication is not None:
        raise GateError(f"--adjudication is for a run waiting for the spec; the run is {phase}")
    if phase in ("BLOCKED", "DIAGNOSIS", "IMPROVEMENT"):
        return resume_paused(run, reply)
    if phase == "DONE" and reply is None:
        _continue_done(run)
    elif phase == "WAITING_BUILDER":
        _count_return(run, reply)
    else:
        raise GateError(f"resume is for a run waiting for the builder, the spec, a test's fix or round, or a "
                        f"run at DONE; the run is {phase}")
    run.state.update(phase="INIT", item=None, round=0, step=None)
    run.save()
    init_gate(run)
    return f"Resumed: phase {run.state['phase']}. Next:\n{next_action(run)}"


def _continue_done(run: Run) -> None:
    """What a run at DONE goes on with: the changed source contract, re-read and merged (item 9), else, in
    built-pieces mode, a unit built since (item 1); refused with neither."""
    if source_changed(run):
        reread_source(run)
    else:
        require_built(run)


def _count_return(run: Run, reply: str | None) -> None:
    """One builder return per defective test, unless a checkpoint run; a round-8 reply is about one of them."""
    waiting = list(dict.fromkeys(d["test"] for d in read_json(run.folder / DEFECTS)["defects"]))
    if reply is not None:
        doc = read_reply(reply)
        if errors := reply_errors(run, doc, waiting):
            raise GateError("\n".join(errors))
        record_reply(run, reply, doc)
    returns = run.state.setdefault("builder_returns", {})
    for test_id in [] if run.state.get("checkpoint_run") else waiting:
        returns[test_id] = returns.get(test_id, 0) + 1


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
    if kind == "triage" and not errors:
        errors = permitted_errors(run, doc)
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


def build_parser() -> argparse.ArgumentParser:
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
    init.add_argument("--built-pieces", action="store_true",
                      help="leave out the tests of unbuilt stubs instead of waiting for the builder; at DONE, "
                           "`resume` takes in each unit built since (CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 1)")
    init.add_argument("--checkpoint-run", action="store_true",
                      help="an implementer's checkpoint run inside Code Commander: it counts no builder "
                           "return (CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 2, CC3-40)")
    init.add_argument("--mutants", default=NONE, help="the audited list of mutants to plant, or `all` (D26)")
    sub.add_parser("status")
    sub.add_parser("advance")
    resuming = sub.add_parser("resume")
    resuming.add_argument("--reply", help="the Architect's recorded reply to a test's round-8 question, "
                          "as a file {test, reply} (CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 4)")
    resuming.add_argument("--adjudication", help="at WAITING_SPEC: the human's ruling file that adjudicates "
                          "the gaps; a permitted_by_spec triage may then cite it (D24)")
    add_parser(sub)
    sub.add_parser("prove").add_argument("item")
    sub.add_parser("green-check").add_argument("test")
    sub.add_parser("improve-check").add_argument("item")
    check = sub.add_parser("check")
    check.add_argument("kind", choices=CHECK_KINDS)
    check.add_argument("path")
    sub.add_parser("digest").add_argument("path")
    add_stub_parser(sub)
    sub.add_parser("block").add_argument("reason")
    sub.add_parser("capabilities", help="the run-start probe's view of this skill, as JSON (CC3-37)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        print(_dispatch(args))
        return 0
    except GateError as exc:
        print(exc)
        return 1


def capabilities(parser: argparse.ArgumentParser) -> dict:
    """Each CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 change of this skill, found by running the code that carries
    it on a throw-away probe run (CC3-37): what the code does, never what a document claims; the CLI
    options are read from the parser."""
    commands = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction)).choices

    def option(command: str, flag: str) -> str | None:
        return flag if any(flag in a.option_strings for a in commands[command]._actions) else None

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "m.py").write_text("def f(x):\n    return x\n", encoding="utf-8")
        stub = {"path": "m.py", "symbol": "f", "signature": "def f(x)"}

        entry = {"id": "T1", "stubs": [stub], "test_name": "test_f", "test_file": "test_m.py", "seam": "m",
                 "in_process": True, "given": "x", "when": "f(x)", "then": ["x"], "anti_gaming": []}

        def probe(**state) -> types.SimpleNamespace:
            return types.SimpleNamespace(folder=folder, project=folder, state=state, save=lambda: None,
                                         all_tests=lambda: [entry], test=lambda _: entry)

        def refused(check, *args) -> bool:
            try:
                check(*args)
            except GateError:
                return True
            return False

        returning = probe(builder_returns={"T1": 99}, checkpoint_run=False)
        hand_to_builder(returning, [{"test": "T1"}])  # a 100th return: still the builder's turn?
        _count_return(returning, None)
        checkpoint = probe(builder_returns={}, checkpoint_run=True)
        _count_return(checkpoint, None)
        write_json(folder / "d.json", {"fix": "x", "evidence": "x", "spec_source": "x"})
        fixing = probe(run_id="probe", phase="DIAGNOSIS", item="T1", step="check", round=99, round_base=99, green={},
                       fixes={"T1": {"diagnosis": "d.json", "rounds": 99, "findings": []}})
        try:  # a 100th test-fix round of one test: still a fix round, never a block?
            ptm_diagnosis._fix_round(fixing, "T1", [{"severity": "major", "issue": "x", "evidence": "x"}])
        except GateError:
            pass
        held = probe(phase="BLOCKED", blocked_on={"kind": "undecided", "test": "T1", "phase": "DIAGNOSIS"})
        return {
            "built_pieces": {"init_option": option("init", "--built-pieces"),
                             "resume_at_done": refused(require_built, probe(built_pieces=False, left_out=["T1"]))
                             and not refused(require_built, probe(built_pieces=True, left_out=["T1"])),
                             "resume_on_changed_contract": _rereads_changed_contract(folder / "run", entry)},
            "checkpoint_run": {"init_option": option("init", "--checkpoint-run"),
                               "counts_builder_returns": checkpoint.state["builder_returns"] != {}},
            "per_test_limits": {
                "builder_returns": None if (returning.state["phase"], returning.state["builder_returns"])
                == ("WAITING_BUILDER", {"T1": 100}) else "capped",
                "test_fix_rounds": None if (fixing.state["step"], fixing.state["fixes"]["T1"]["rounds"])
                == ("fix", 100) else "capped"},
            "resume": {"round_8_reply_option": option("resume", "--reply"), "undecided": undecided_test(held) == "T1"},
            "fix_route": _fix_route(cc_command(probe(), "FIX-T1")),
            "subprocess_lines": {"coverage_patch": PATCH, "startup_hook": _hook_starts_coverage(folder)},
        }


def _rereads_changed_contract(folder: Path, entry: dict) -> bool:
    """Whether a probe run at DONE takes in its changed source contract, and is refused before the change."""
    source, changed = folder / "test_contract.json", entry | {"title": "changed", "forces": {}}
    contract = {"schema": "testing-forces/1", "tests": [entry | {"forces": {}}]}
    write_json(source, contract)
    digest = keep_source(folder, source)
    write_json(folder / CONTRACT, contract | {"source_sha256": digest, "added_tests": []})
    write_json(folder / STATE, {"project": str(folder), "python": sys.executable, "contract_source": str(source),
                                "contract_sha256": digest})
    run = Run(folder)
    try:
        _continue_done(run)
        return False
    except GateError:
        write_json(source, contract | {"tests": [changed]})
    try:
        _continue_done(run)
    except GateError:
        return False
    return run.contract["tests"] == [changed]


def _fix_route(command: str) -> str:
    return "deploy-testing-forces repair-one-test" if "deploy-testing-forces" in command and \
        "repair-one-test" in command else command


def _hook_starts_coverage(folder: Path) -> bool | None:
    """Whether a Python child of a measured copy starts coverage (this interpreter's; None without coverage)."""
    rc = folder / "probe.rc"
    rc.write_text("[run]\ndata_file = " + (folder / ".coverage").as_posix() + "\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("COVERAGE_")} | {"COVERAGE_PROCESS_START": str(rc)}
    code = "import coverage; print(coverage.Coverage.current() is not None)"
    done = subprocess.run([sys.executable, "-c", code], env=measured_env(env), capture_output=True, text=True,
                          timeout=120, stdin=subprocess.DEVNULL, cwd=folder)
    return {"True": True, "False": False}.get(done.stdout.strip()) if done.returncode == 0 else None


# The exit gates of the FIX- and IMPROVE- phases: the check and what passing it means.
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
    if args.command == STUB_CHECK:
        return stub_check(args)
    if args.command == "capabilities":
        return json.dumps(capabilities(build_parser()), indent=2, sort_keys=True)
    run = find_run(args.run)
    run.full = args.full
    s = run.state
    where = f"Phase {s['phase']}, item {s.get('item')}, round {s.get('round')}."
    moves = {"status": lambda: f"{where}\n{next_action(run)}",
             "advance": lambda: advance(run),
             "check": lambda: cmd_check(run, args.kind, args.path),
             "resume": lambda: resume(run, args.adjudication, args.reply),
             COMMAND: lambda: apply_standing_rule(run, args, restart_rounds)}
    if args.command in moves:
        return moves[args.command]()
    if args.command in GATES:
        check, done = GATES[args.command]
        target = args.test if args.command == "green-check" else args.item
        errors = check(run, target)
        record = f"evidence/{RECORDS[args.command]}/{_record_name(run, args.command, target)}.json"
        if errors:
            raise GateError("\n".join(errors) + f"\n(recorded in {record})")
        return f"{target}: {done} (recorded in {record})"
    block(run, args.reason)
    return f"BLOCKED: {args.reason}"


if __name__ == "__main__":
    sys.exit(main())
