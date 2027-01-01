"""The item-and-round loop every phase of a testing-forces run shares.

INTENT: Hold, once, the loop primitives both the author-auditor phases (tf_run.py) and the TESTS
    phase (tf_tests_phase.py) use, so neither imports the other.
OWNS: What both sides read: the contract and cc_contract file names, the STUBS item, the
    mutation tool, the phase-to-agent table; GateError; reading JSON and file digests; the next
    action (status) for every phase, with a note when state.json `minors` holds findings for an
    author-auditor writer; the red status of a test (its recorded red result counts
    only for the file digests it measured); refusing an attempt (FAILURE_CAP), blocking the run
    and noting the cap that did (state `capped`), counting an item's rounds towards its cap,
    the next round at a given cap, and validating a round's work and audit files.
INPUTS: A run (tf_run.Run): its folder, state, project folder and accepted contract.
OUTPUTS: Next-action text; GateError on a refused attempt; state changes saved through the run.
INVARIANTS: An item refused FAILURE_CAP times, or a round past its cap, blocks the run and raises
    GateError, a refusal; only a recorded standing rule (state `standing_rules`) lets the item go
    on, for one more cap; a test is red only while its recorded key equals the digest
    of its test and stub files now.
EXCLUDES: The run's state file, its layout and writer, phase order, items, advance, merge and
    ROUND_CAP (tf_run.py); the TESTS-phase gates and CHECK_CAP (tf_tests_phase.py); rendering
    cc_contract.md (tf_cc_contract.py); the format, stub and red checks themselves (tf_formats.py,
    tf_code_checks.py).
DEPENDS_ON: tf_formats.py.
SOURCE_OF_TRUTH: the skill's SKILL.md "Run" steps and caps; references/schema.md.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING

from tf_formats import (
    check_audit,
    check_behaviour_fragment,
    check_check,
    check_contract_fragment,
    check_design_fragment,
    check_evaluation,
    check_forces_fragment,
)

if TYPE_CHECKING:
    from tf_run import Run

CONTRACT = "test_contract.json"
CC_CONTRACT = "cc_contract.md"
FAILURE_CAP = 5  # refused attempts per item (invalid or stale files, stubs or tests not passing their gate)
STUBS_ITEM = "STUBS"
# The diagram's "Should use PyTest-Gremlins": named in the contract for the second pass, which
# installs and runs it (the operators a kill may name are in tf_formats.py).
MUTATION_TOOL = {"name": "pytest-gremlins", "min_version": "1.15.1"}

# phase -> (item directory, writer agent, writer task, auditor task)
LOOP_PHASES = {
    "EVALUATION": ("evaluation", "tf-evaluator", "evaluate-component", "audit-evaluation"),
    "CONTRACT": ("contract", "tf-author", "write-contract", "audit-contract"),
    "BEHAVIOURS": ("behaviours", "tf-author", "write-behaviour", "audit-behaviour"),
    "FORCES": ("forces", "tf-evaluator", "evaluate-forces", "audit-forces"),
    "DESIGN": ("design", "tf-author", "write-design", "audit-design"),
}
CHECK_TASKS = ("tf-evaluator", "check-test", "audit-check")


class GateError(Exception):
    """A check or gate failed; the message says what to do."""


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


def spawn_lines(run: Run, agent: str, task: str, out: Path) -> str:
    return (f"Start agent `{agent}` with exactly these lines:\n"
            f"TF_TASK: {task}\nTF_ITEM: {run.state['item']}\nTF_ROUND: {run.state['round']}\n"
            f"TF_RUN: {run.folder.as_posix()}\nTF_OUT: {out.as_posix()}")


def next_action(run: Run) -> str:
    phase = run.state["phase"]
    if phase == "DONE":
        contract = (run.folder / CONTRACT).as_posix()
        return (f"DONE. Report the contract {contract} and the red tests, then stop."
                + rules_note(run.state))
    if phase == "BLOCKED":
        return blocked_text(run.state)
    if phase in LOOP_PHASES:
        return _round_action(run)
    return _tests_action(run)


def blocked_text(state: dict) -> str:
    """What to do at a block; only one at a cap may go on under a standing rule."""
    text = f"BLOCKED: {state.get('blocked')}. Report this to the human and stop"
    if "capped" not in state:
        return text + "."
    return (text + ", unless their standing instructions cover this cap: then run `standing-rule` "
            "(SKILL.md, \"Standing rules at a cap\").")


def rules_note(state: dict) -> str:
    """At DONE: how many caps were continued, so the report names them; empty when none."""
    count = len(state.get("standing_rules", []))
    return (f" Also report the {count} cap(s) continued under a standing rule (state.json "
            "`standing_rules`)." if count else "")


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
        return _minors_note(run) + writer_lines(run)
    if not run.audit_file().exists():
        return auditor_lines(run)
    return "Both files of this round exist: run `advance`."


def _minors_note(run: Run) -> str:
    """Tell the coordinator that the author-auditor writer has minor findings to read; the
    writer's prompt stays the five lines, so the agent reads them from state.json itself."""
    minors = run.state.get("minors")
    if not minors:
        return ""
    count = len(minors["findings"])
    return (f"Note: state.json `minors` holds {count} minor finding{'s' if count > 1 else ''} "
            f"from {minors['item']}'s clean audit; the writer reads them.\n")


def cc_command(run: Run, item: str) -> str:
    return f"Run the code-commander skill with: Implement {(run.folder / CC_CONTRACT).as_posix()} phase {item}"


def _tests_action(run: Run) -> str:
    item = run.state["item"]
    if item == STUBS_ITEM:
        return f"{cc_command(run, item)}\nThen run `advance` (it runs stub-check)."
    if not _is_red(run, item):
        return f"{cc_command(run, item)}\nThen run `advance` (it runs red-check {item})."
    return _round_action(run)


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
        block(run, f"{item} was refused {FAILURE_CAP} times; the last reason:\n{message}", "refusals")
        raise GateError(next_action(run))
    run.save()
    raise GateError(f"{message}\n(refused attempt {failures[item]} of {FAILURE_CAP} for {item})")


def rounds_used(run: Run) -> int:
    """The item's rounds since it started or, once a standing rule continued its cap, since then."""
    base = run.state.get("cap_base", {})
    here = base.get("phase") == run.state["phase"] and base.get("item") == run.state["item"]
    return run.state["round"] - (base["round"] if here else 0)


def restart_rounds(run: Run) -> None:
    """Count the current item's rounds towards its cap from here; its round numbers go on."""
    run.state["cap_base"] = {key: run.state[key] for key in ("phase", "item", "round")}


def _next_round(run: Run, cap: int, why: str) -> str:
    if rounds_used(run) >= cap:
        block(run, f"{run.state['item']} still has critical or major findings after {cap} rounds",
              "rounds")
        raise GateError(next_action(run))
    run.state["round"] += 1
    run.save()
    return f"{why}; round {run.state['round']} of {run.state['item']}. Next:\n{next_action(run)}"


def block(run: Run, reason: str, cap: str | None = None) -> None:
    """Block the run. `cap` ("rounds" or "refusals") names the cap that did it: state `capped` keeps
    where, which is the only block a standing rule may continue (tf_standing_rule.py)."""
    run.state.pop("capped", None)
    if cap:
        phase = run.state["phase"]
        run.state["capped"] = {"cap": cap, "phase": phase, "item": run.state.get("item") or phase,
                               "round": run.state.get("round"), "reason": reason}
    run.state.update(phase="BLOCKED", blocked=reason)
    run.save()


def validate_work(run: Run, doc: dict) -> list[str]:
    phase, item = run.state["phase"], run.state["item"]
    errors = []
    if doc.get("round") != run.state["round"]:
        errors.append(f"round must be {run.state['round']}")
    if phase == "EVALUATION":
        return errors + check_evaluation(doc)
    if phase == "CONTRACT":
        return errors + check_contract_fragment(doc, _evaluation_count(run))
    if phase == "BEHAVIOURS":
        return errors + check_behaviour_fragment(doc, item)
    if phase == "FORCES":
        return errors + check_forces_fragment(doc, item, run.contract)
    if phase == "DESIGN":
        return errors + check_design_fragment(doc, item, run.contract)
    return errors + check_check(doc, item)


def _evaluation_count(run: Run) -> int:
    """How many behaviours the accepted evaluation lists: the contract must trace each one."""
    if not run.state.get("evaluation"):
        raise GateError("no accepted evaluation yet: the contract is checked against it")
    return len(read_json(run.folder / run.state["evaluation"])["behaviours"])
