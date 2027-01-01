"""The loop primitives of an execute-testing-forces run: caps, rounds, refusals, next action.

INTENT: Hold once the rules every phase shares, so the order of work, the agent hand-overs and the
    caps never depend on the coordinator remembering them.
OWNS: The caps (FAILURE_CAP, ROUND_CAP; no per-test cap, §3.6.3 item 3); the table of agent steps (the
    round folder, writer agent and task, auditor task of each); the five spawn lines; the round
    numbers of an item's step and its cap; refusing an attempt at the current item (FAILURE_CAP);
    validating an audit file against the round's work file; the next action printed by `status`
    and after every `advance`, the WAITING_SPEC text among them (every gap of `spec_gaps.json`,
    D20).
INPUTS: A run (ptm_run.Run): its folder, state, phase, item, step and round.
OUTPUTS: Next-action text; GateError on a refusal or a cap; state changes saved through the run.
INVARIANTS: An item refused FAILURE_CAP times, or a round cap reached, blocks the run and raises
    GateError; only a recorded standing rule (state `standing_rules`) lets it go on, for one more
    cap. Round files are never reused: a step that starts again on an item numbers
    its rounds after the highest round file already in its folder, and its cap counts only the
    rounds since that start (`round_base`) or since a standing rule continued it. An audit counts
    only when it names the work file by digest and has the current round.
EXCLUDES: The state file and its writer, phase order and advance (ptm_run.py, ptm_diagnosis.py);
    the green runs (ptm_baseline.py); pass 1's `fail`, `_next_round` and `next_action`, which name
    pass 1's own phases; the format checks (ptm_formats.py, tf_formats.py).
DEPENDS_ON: ptm_cc_contract.py (cc_command); tf_formats.py (check_audit), tf_loop.py (GateError,
    block, blocked_text, read_json, rules_note, sha256_file) of the testing-forces skill.
SOURCE_OF_TRUTH: design §2 "Caps" and the phase table; §3 run folder; ruling 4 (no writer without
    an auditor, one item audited before the next); CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 3 (no
    per-test limit ends a test's 8-round cycle).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from ptm_cc_contract import cc_command
from tf_formats import check_audit
from tf_loop import GateError, block, blocked_text, read_json, rules_note, sha256_file

if TYPE_CHECKING:
    from ptm_run import Run

FAILURE_CAP = 5  # refused attempts per item: an invalid file, a failed gate, an interrupted session
ROUND_CAP = 5  # author/evaluator-auditor rounds per item
# No per-test limit on builder returns or test-fix rounds: a test's rounds run in Code Commander's
# 8-round cycles with no cap, and round 8 is the Architect's, never a block of this skill
# (CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 3, §4.3). Both counts are still kept per test.
DEFECTS = "defects.json"
SPEC_GAPS = "spec_gaps.json"  # the open spec gaps a run under the scope `all` waits on (D20)
AUDITOR = "ptm-auditor"
ROUND_FILE = re.compile(r"^r(\d+)\.json$")

# (phase, step) -> (round folder, writer agent, writer task, auditor task)
AGENT_STEPS = {
    ("DIAGNOSIS", "diagnose"): ("diagnosis", "ptm-evaluator", "diagnose-red", "audit-diagnosis"),
    ("DIAGNOSIS", "check"): ("checks", "ptm-evaluator", "check-test", "audit-check"),
    ("COMPARISON", "bind"): ("bindings", "ptm-evaluator", "bind-kills", "audit-bindings"),
    ("IMPROVEMENT", "triage"): ("triage", "ptm-evaluator", "triage-survivor", "audit-triage"),
    ("IMPROVEMENT", "design"): ("design", "ptm-author", "write-design", "audit-design"),
    ("IMPROVEMENT", "check"): ("checks", "ptm-evaluator", "check-test", "audit-check"),
}


# ---------------------------------------------------------------- rounds


def step_folder(run: Run, step: str | None = None) -> Path:
    step = step or run.state["step"]
    return run.folder / AGENT_STEPS[(run.state["phase"], step)][0] / run.state["item"]


def start_rounds(run: Run, folder: Path) -> None:
    """Number this step's rounds after every round file already in its folder."""
    used = [int(m.group(1)) for p in folder.glob("r*.json") if (m := ROUND_FILE.match(p.name))]
    run.state["round"] = run.state["round_base"] = max(used, default=0) + 1


def restart_rounds(run: Run) -> None:
    """Count this step's rounds towards its cap from the next one; its round numbers go on."""
    run.state["round_base"] = run.state["round"] + 1


def rounds_used(run: Run) -> int:
    return run.state["round"] - run.state["round_base"] + 1


def work_files(run: Run) -> tuple[Path, Path]:
    folder, round_no = step_folder(run), run.state["round"]
    return folder / f"r{round_no}.json", folder / f"r{round_no}.audit.json"


def next_round(run: Run, cap: int, why: str, on_cap: Callable[[str], None] | None = None) -> str:
    """The item's next round of its step, or at `cap` rounds a block: `on_cap(reason)` when given (an
    undecided verdict `resume` continues, ptm_continue.block_undecided), else a plain one."""
    if rounds_used(run) >= cap:
        reason = f"{run.state['item']} still has critical or major findings after {cap} rounds"
        if on_cap is None:
            block(run, reason, "rounds")
        else:
            on_cap(reason)
        raise GateError(next_action(run))
    run.state["round"] += 1
    run.save()
    return f"{why}; round {run.state['round']} of {run.state['item']}. Next:\n{next_action(run)}"


# ---------------------------------------------------------------- refusals and audits


def count_refusal(run: Run, message: str) -> str:
    """Count one refused attempt at the current item (its id, else the phase); at FAILURE_CAP the
    run blocks and GateError is raised. Returns the attempt note for a refusal message. A gate run
    on a BLOCKED run counts nothing, so it never replaces what stopped the run."""
    if run.state["phase"] == "BLOCKED":
        return "(the run is BLOCKED; this attempt is not counted)"
    failures = run.state.setdefault("failures", {})
    item = run.state.get("item") or run.state["phase"]
    failures[item] = failures.get(item, 0) + 1
    if failures[item] >= FAILURE_CAP:
        block(run, f"{item} was refused {FAILURE_CAP} times; the last reason:\n{message}",
              "refusals")
        raise GateError(next_action(run))
    run.save()
    return f"(refused attempt {failures[item]} of {FAILURE_CAP} for {item})"


def fail(run: Run, message: str) -> None:
    """Refuse one attempt at the current item; at FAILURE_CAP refused attempts the run blocks."""
    raise GateError(f"{message}\n{count_refusal(run, message)}")


def valid_audit(run: Run, audit: Path, target: Path, targets: tuple[str, ...] | None) -> dict:
    """The audit of this round's work file, or a refused attempt."""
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


# ---------------------------------------------------------------- hand-overs


def spawn_lines(run: Run, agent: str, task: str, out: Path) -> str:
    return (f"Start agent `{agent}` with exactly these lines:\n"
            f"PTM_TASK: {task}\nPTM_ITEM: {run.state['item']}\nPTM_ROUND: {run.state['round']}\n"
            f"PTM_RUN: {run.folder.as_posix()}\nPTM_OUT: {out.as_posix()}")


def writer_lines(run: Run) -> str:
    _, writer, task, _ = AGENT_STEPS[(run.state["phase"], run.state["step"])]
    return spawn_lines(run, writer, task, work_files(run)[0])


def auditor_lines(run: Run) -> str:
    task = AGENT_STEPS[(run.state["phase"], run.state["step"])][3]
    return spawn_lines(run, AUDITOR, task, work_files(run)[1])


def _round_action(run: Run) -> str:
    work, audit = work_files(run)
    if not work.exists():
        return writer_lines(run)
    if not audit.exists():
        return auditor_lines(run)
    return "Both files of this round exist: run `advance`."


def _spec_gaps_text(run: Run) -> str:
    """Every gap of `spec_gaps.json` with what the spec leaves undefined, then the stop."""
    doc = read_json(run.folder / SPEC_GAPS)
    lines = [f"WAITING_SPEC: {len(doc['gaps'])} surviving mutants are spec gaps, listed in "
             f"{(run.folder / SPEC_GAPS).as_posix()}:"]
    for gap in doc["gaps"]:
        mutant = gap["mutant"]
        lines.append(f"- {gap['item']} at {mutant['file']}:{mutant['line']} ({mutant['description']}): "
                     f"the spec leaves undefined {gap['behaviour']}. Reason: {gap['reason']}")
    lines += ["Under the improvement scope `all` an unspecified mutant never closes, and no test may "
              "assert behaviour the spec leaves free.",
              "Report every gap to the human and stop.",
              f"Once the human has amended the spec {doc['spec']}, run `resume`: it re-triages exactly "
              "these items.",
              "If instead the human has ruled in a file that the spec already leaves a gap's change free, "
              "run `resume --adjudication <that file>`: the re-triage may then close it as "
              "`permitted_by_spec`, quoting the spec clause and citing that file (D24)."]
    return "\n".join(lines)


def next_action(run: Run) -> str:
    phase, step = run.state["phase"], run.state.get("step")
    if phase == "DONE":
        return (f"DONE. Report {(run.folder / 'report.json').as_posix()} to the human, then stop."
                + rules_note(run.state))
    if phase == "FINAL":
        return ("Run `advance` in the background: the final checkpoint (rerun only when a test changed), "
                "then every group's changed mutants in one session per group at once, then the report.")
    if phase == "BLOCKED":
        return blocked_text(run.state)
    if phase == "WAITING_BUILDER":
        return (f"WAITING_BUILDER: the production code has defects, listed in "
                f"{(run.folder / DEFECTS).as_posix()}. Report them to the human and stop. Once the "
                "builder has fixed the code, run `resume`.")
    if phase == "WAITING_SPEC":
        return _spec_gaps_text(run)
    if phase == "BASELINE":
        return "Run `advance`: it runs the stale tests on the real code and then the suite checkpoint."
    if phase == "MUTATION":
        return "Run `advance` in the background: it runs every pending group's Gremlins session at once."
    if phase == "IMPROVEMENT" and step == "write":
        item = run.state["item"]
        return (f"{cc_command(run, f'IMPROVE-{item}')}\nThen run `advance` in the background: it reads the "
                f"improve-check record and runs the one targeted proof session of {item}.")
    if phase == "DIAGNOSIS" and step == "fix":
        item = run.state["item"]
        return f"{cc_command(run, f'FIX-{item}')}\nThen run `advance` (it runs green-check {item})."
    if (phase, step) in AGENT_STEPS:
        return _round_action(run)
    return f"Run `advance` (phase {phase})."
