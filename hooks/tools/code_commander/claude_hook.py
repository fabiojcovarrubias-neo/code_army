"""Claude Code hook adapter that enforces the Code Commander controls assigned to hooks.

INTENT: Make the controls the contract assigns to hooks hold in Claude Code whatever the model
    remembers: the stop gate, the contract screen and word cap on human questions, the
    operational budgets, the auditor command allowlist, the
    expectation freeze, audit-verdict and approval recording, the coordinator's exclusion
    from both coding skills, the implementer's restriction to `master-coder-ICAA`, and the
    exclusion of competing upstream skills from a run.
OWNS: The Code Commander rules applied to each hook event (SessionStart, UserPromptSubmit,
    PreToolUse, PostToolUse, Stop) during an active run, as block / deny / additional-context
    responses and verification-ledger rows.
INPUTS: One hook event, read into facts by `host_events`; `CODE_COMMANDER_REPAIR_CAP`
    (default 3); `CODE_COMMANDER_RUN_MINUTES` (default 480, counted as active time: gaps of
    more than 15 minutes between hook events are recorded idle and not counted).
OUTPUTS: A JSON hook response on stdout, or nothing. Exit 0 on every handled event; exit 1
    with `CODE_COMMANDER_HOOK_ANOMALY` when the event itself is unreadable. An unreadable run
    file is reported on stderr and fails open, because the only safe default for a stop gate or
    tool gate without state is to let the session stop or act under its ordinary permissions.
INVARIANTS: Never emits `allow`. Does nothing when no run is active. Never writes `run.json`
    or the expectation log. A budget stop never denies the session its run file; the
    completion auditor writes nothing (§11.7). An auditor verdict is recorded only from the
    auditor's own report, for the partition it was spawned for: a foreground auditor's at the
    state key current at its finished result, a background auditor's at its launch state key.
    A spent budget or a claim at its repair cap pauses the run until the Architect answers its
    question; neither ends it. A BLOCKED stop carries a short explanation to the Architect.
ASSUMES: The facts `host_events` derives, not raw event shapes. The auditor's own frontmatter
    hook was observed not to fire on Claude Code 2.1.293, so this settings-level hook
    enforces the auditor allowlist by agent type. A background auditor's result never
    finishes, so its own report is taken from its SubagentHandback (PreToolUse hook): the
    auditor's own result in the sense of §11.7, recorded by the host.
PRESERVES: `master-coder`, `master-coder-ICAA` and their shared entry gate unchanged; Code
    Commander as the run-file writer. The governing contract is the one installed with the
    code-commander skill: the run file's `cc_contract`, else the copy found from this file's own
    location (`contract_path`).
EXCLUDES: Host event shapes (`host_events`); convergence, proof judgement, diagnosis and
    contract semantics; Bash writes, which file-tool hooks cannot observe (the audit checks
    registered-file blob ids instead).
DEPENDS_ON: `tools.code_commander.host_events`, `tools.code_commander.run_state`.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §3.6, §3.7, §11.1, §11.2, §11.6, §11.7, §11.8,
    §12.1, §12.12, CC3-18, CC3-26 and Appendix A; the question screen and 150-word cap, ICAA as
    the only coding skill, the budget and repair-cap pauses and the BLOCKED explanation are
    design decisions taken after the contract and recorded here.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

from tools.code_commander.host_events import (
    AgentResult,
    HookEvent,
    HookEventError,
    ToolCall,
    read_event,
)
from tools.code_commander.run_state import (
    ACCEPTED,
    ActiveRun,
    RunStateError,
    active_run,
    append_ledger,
    approved_files,
    current_commands,
    idle_seconds,
    latest_verdicts,
    ledger_rows,
    load_run_file,
    mark_event,
    registered_files,
    row_epoch,
    rows_of_kind,
    run_file_digest,
    seconds_since_last_event,
    state_key,
)

ANOMALY = "CODE_COMMANDER_HOOK_ANOMALY"
CONTRACT_PARTS = ("skills", "code-commander", "references", "CODE_COMMANDER_CONTRACT_V3.2.md")
# The hooks folder: `<claude dir>/code_army/hooks` when installed, `<repository>/hooks` in a clone.
HOOKS_ROOT = Path(__file__).resolve().parents[2]
AUDITOR = "cc-completion-auditor"
IMPLEMENTER = "cc-implementer"
PROOF_AUTHOR = "cc-proof-author"
REPAIR_AGENTS = frozenset({IMPLEMENTER, PROOF_AUTHOR})
REPAIR_PHASES = frozenset({"REPAIRING_PRODUCTION", "REPAIRING_VERIFIER"})
WAITING_PHASES = frozenset({"BLOCKED", "HUMAN_DECISION"})
STOPPED_PHASES = WAITING_PHASES | {"COMPLETE"}
MASTER_CODER = "master-coder"
# The only coding skill of a run.
MASTER_CODER_ICAA = "master-coder-ICAA"
CODING_SKILLS = frozenset({MASTER_CODER, MASTER_CODER_ICAA})
# Upstream superpowers skills that would compete with the run's own control (§3.7). Gated here,
# during a run only, so they stay available to ordinary sessions; see Appendix A.
COMPETING_SKILLS = frozenset({
    "systematic-debugging",
    "test-driven-development",
    "executing-plans",
    "subagent-driven-development",
    "writing-plans",
    "using-superpowers",
})
# Ledger rows holding an auditor's hand-back verdict lines; `evidence` carries its agent id.
HANDBACK_KIND = "audit-handback"
# Ledger rows naming the partition a background auditor was launched for; `evidence` carries
# its agent id, so its later hand-back can be recorded as that partition's verdict.
LAUNCH_KIND = "audit-launch"
INCONCLUSIVE = "INCONCLUSIVE"
# A question reaches the human only after a contract screen leaves every issue open, and only
# as a short conceptual statement (a decision taken after the contract).
OPEN_SCREEN_RESULTS = ("UNRESOLVED", "CONFLICT")
MAX_QUESTION_WORDS = 150
DEFAULT_REPAIR_CAP = 3
DEFAULT_RUN_MINUTES = 480
# A gap between hook events longer than this is idle, not work: waiting for the human, a night,
# or one long command. A runaway loop fires events seconds apart, so it is still counted.
IDLE_GAP_SECONDS = 15 * 60
START_KIND = "start"
STOP_KIND = "budget-stop"
# The Architect's answer to a budget question opens a fresh budget.
EXTEND_KIND = "budget-extend"
BUDGET_QUESTION_KIND = "budget"
_PAUSE_QUESTION = (
    'Write phase HUMAN_DECISION with a question whose "kind": "{kind}" and whose text, in at '
    "most 150 words and conceptually (no file:line or proof detail), tells the Architect "
    "{subject}; options A) {more}, B) stop. Then stop; the answer resumes the run."
)
BUDGET_QUESTION_RULE = _PAUSE_QUESTION.format(
    kind=BUDGET_QUESTION_KIND, more="continue with a new budget", subject="what the run was "
    "doing, what is done and what is left, and the root cause of the time spent")
# A claim at its repair-round cap pauses the run for the Architect instead of ending it, and its
# answer grants fresh rounds; `CAP_KIND` names both the ledger row and the question kind.
CAP_KIND = "repair-cap"
CAP_EXTEND_KIND = "repair-extend"
CAP_QUESTION_RULE = _PAUSE_QUESTION.format(
    kind=CAP_KIND, more="grant more repair rounds", subject="what the claim needs, what the "
    "repairs tried, and the root cause they failed on")
PAUSE_RULES = {BUDGET_QUESTION_KIND: BUDGET_QUESTION_RULE, CAP_KIND: CAP_QUESTION_RULE}
BLOCKER_RULE = (
    "record in the run file's `blocker`, in at most 150 words and conceptually, what is blocked, "
    "its root cause, and the smallest decision or action the Architect can take."
)
VERDICT_LINE = re.compile(
    r"^CC_AUDIT_VERDICT:\s*(\S+)\s+(ACCEPTED|REJECTED|INCONCLUSIVE)\s*$", re.MULTILINE
)
CLAIM_LINE = re.compile(r"^CLAIM:\s*(\S.*?)\s*$", re.MULTILINE)
PARTITION_LINE = re.compile(r"^PARTITION:\s*(\S+)\s*$", re.MULTILINE)


def _setting(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def deny(reason: str) -> dict:
    """Return a PreToolUse denial."""
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"Code Commander: {reason}",
        }
    }


def block_stop(reason: str) -> dict:
    """Return a Stop response that keeps the session working."""
    return {"decision": "block", "reason": f"Code Commander: {reason}"}


def context(event_name: str, text: str) -> dict:
    """Return additional context for a SessionStart response."""
    return {"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": text}}


def record_start(run: ActiveRun) -> None:
    """Record the run's start the first time any hook sees it (§11.8 time budget)."""
    if not rows_of_kind(run, START_KIND):
        append_ledger(run, START_KIND)


def record_activity(run: ActiveRun) -> None:
    """Record a gap since the previous hook event as idle when it is too long to be work."""
    gap = seconds_since_last_event(run)
    if gap is not None and gap > IDLE_GAP_SECONDS:
        append_ledger(run, "idle", evidence=str(int(gap)))
    mark_event(run)


def budget_window(run: ActiveRun) -> list[dict[str, str]]:
    """Return the ledger rows of the current budget: those since the latest extension."""
    rows = ledger_rows(run)
    extensions = [index for index, row in enumerate(rows) if row.get("kind") == EXTEND_KIND]
    return rows[extensions[-1]:] if extensions else rows


def budget_paused(run: ActiveRun) -> bool:
    """Return whether the current budget ran out and the Architect has not yet answered."""
    return any(row.get("kind") == STOP_KIND for row in budget_window(run))


def active_seconds(window: list[dict[str, str]]) -> float | None:
    """Return the active time a budget window has used, or None before the run starts."""
    starts = [row for row in window if row.get("kind") in (START_KIND, EXTEND_KIND)]
    if not starts:
        return None
    return time.time() - row_epoch(starts[0]) - idle_seconds(window)


def budget_spent(run: ActiveRun) -> bool:
    """Return whether the current budget's active time is used up or already recorded spent."""
    if budget_paused(run):
        return True
    used = active_seconds(budget_window(run))
    minutes = _setting("CODE_COMMANDER_RUN_MINUTES", DEFAULT_RUN_MINUTES)
    return used is not None and used > minutes * 60


def relative_target(run: ActiveRun, path: Path) -> str | None:
    """Return the repository-relative posix path of a target, or None outside the root."""
    try:
        return path.relative_to(run.root.resolve()).as_posix()
    except ValueError:
        return None


def budget_gate(call: ToolCall, run: ActiveRun) -> dict | None:
    """Deny every tool except reading and writing the run file once the run budget is spent."""
    # Claude Code refuses to write an existing file the session has not read, so the run file
    # must stay readable for the session to ask the budget question.
    if call.opens_a_file and call.target == run.run_file.resolve():
        return None
    if not budget_paused(run):
        append_ledger(run, STOP_KIND, evidence="run time budget spent")
    return deny(f"the run's time budget is spent (§11.8); the run pauses, it does not end. "
                f"{BUDGET_QUESTION_RULE} Ledger facts for the root cause: {budget_facts(run)}.")


def budget_facts(run: ActiveRun) -> str:
    """Summarise where the spent budget went, from the ledger, for the budget question."""
    window = budget_window(run)
    used = active_seconds(window) or 0.0
    repairs: dict[str, int] = {}
    for row in window:
        if row.get("kind") == "repair":
            repairs[row.get("claim", "")] = repairs.get(row.get("claim", ""), 0) + 1
    by_claim = ", ".join(f"{claim} x{count}" for claim, count in sorted(repairs.items())) or "none"
    return (f"{int(used // 60)} active minutes, {int(idle_seconds(window) // 60)} idle minutes "
            f"not counted, repair handoffs by claim: {by_claim}")


def auditor_gate(call: ToolCall, run: ActiveRun) -> dict | None:
    """Limit the completion auditor's Bash to recorded commands and registered-file hashing."""
    if call.actor.agent_type != AUDITOR:
        return None
    hash_checks = {f"git hash-object {path}" for path in registered_files(run)}
    if call.command in current_commands(run) | hash_checks:
        return None
    return deny(f"the completion auditor may run only recorded proof commands (§11.7): "
                f"{call.command}")


def auditor_write_gate(call: ToolCall) -> dict | None:
    """Deny the completion auditor every file tool (§11.7): a background auditor's result has
    no edit count, so its write-nothing rule is held at the tool call."""
    if call.actor.agent_type != AUDITOR or not call.edits_a_file:
        return None
    return deny("the completion auditor writes nothing (§11.7).")


def claim_reference(prompt: str) -> str | None:
    """Return the claim a handoff names on its `CLAIM:` line, if any."""
    match = CLAIM_LINE.search(prompt)
    return match.group(1) if match else None


def partition_named(prompt: str) -> str | None:
    """Return the partition an auditor prompt names on its `PARTITION:` line, if any."""
    match = PARTITION_LINE.search(prompt)
    return match.group(1) if match else None


def inventory_references(run: ActiveRun) -> set[str]:
    """Return the source references of the run's inventory entries."""
    inventory = load_run_file(run).get("inventory") or []
    return {str(entry.get("source_ref", "")) for entry in inventory if isinstance(entry, dict)}


def repair_gate(call: ToolCall, run: ActiveRun) -> dict | None:
    """Count repair handoffs per claim and deny those beyond the cap (§11.8)."""
    spawn = call.spawn
    if spawn is None or spawn.agent_type not in REPAIR_AGENTS:
        return None
    if load_run_file(run).get("phase") not in REPAIR_PHASES:
        return None
    claim = claim_reference(spawn.prompt)
    if claim is None:
        return deny("a repair handoff must name its claim on a `CLAIM: <source-ref>` line.")
    if claim not in inventory_references(run):
        return deny(f"claim {claim} is not in the run's inventory.")
    cap = _setting("CODE_COMMANDER_REPAIR_CAP", DEFAULT_REPAIR_CAP)
    if repair_rounds(run, claim) >= cap:
        return cap_gate(run, claim, cap)
    append_ledger(run, "repair", claim=claim, writer=spawn.agent_type)
    return None


def repair_rounds(run: ActiveRun, claim: str) -> int:
    """Return the repair handoffs of one claim since the Architect last granted it rounds."""
    rounds = 0
    for row in ledger_rows(run):
        if row.get("claim") != claim:
            continue
        if row.get("kind") == "repair":
            rounds += 1
        elif row.get("kind") == CAP_EXTEND_KIND:
            rounds = 0
    return rounds


def capped_claims(run: ActiveRun) -> list[str]:
    """Return the claims at their repair-round cap that the Architect has not yet answered."""
    capped: list[str] = []
    for row in ledger_rows(run):
        claim = row.get("claim", "")
        if row.get("kind") == CAP_KIND and claim not in capped:
            capped.append(claim)
        elif row.get("kind") == CAP_EXTEND_KIND and claim in capped:
            capped.remove(claim)
    return capped


def cap_gate(run: ActiveRun, claim: str, cap: int) -> dict:
    """Pause a claim's repairs at its cap and tell the session to ask the Architect (§11.8)."""
    if claim not in capped_claims(run):
        append_ledger(run, CAP_KIND, claim=claim, evidence=f"{cap} repair rounds used")
    return deny(f"claim {claim} reached its repair-round cap of {cap} (§11.8); the run pauses, "
                f"it does not end. {CAP_QUESTION_RULE}")


def auditor_spawn_gate(call: ToolCall) -> dict | None:
    """Require an auditor spawn that names its partition and is not explicitly backgrounded."""
    spawn = call.spawn
    if spawn is None or spawn.agent_type != AUDITOR:
        return None
    if spawn.background:
        return deny("run the completion auditor in the foreground; a background result is not "
                    "recorded.")
    if partition_named(spawn.prompt) is None:
        return deny("an auditor prompt must name its partition on a `PARTITION: <name>` line.")
    return None


def nesting_gate(call: ToolCall) -> dict | None:
    """Deny an implementer spawning another implementer (§11.1)."""
    spawned = call.spawn.agent_type if call.spawn else ""
    if call.actor.agent_type == IMPLEMENTER and spawned == IMPLEMENTER:
        return deny("an implementer may not spawn another implementer.")
    return None


def coordinator_coding_gate(call: ToolCall) -> dict | None:
    """Deny the coordinating session entering either coding skill during a run (§11.1)."""
    if call.skill not in CODING_SKILLS or not call.actor.is_coordinator:
        return None
    return deny(f"the coordinating session never enters {call.skill}; delegate to cc-implementer, "
                "or empty .code_commander/current if no Code Commander run is in progress.")


def implementer_skill_gate(call: ToolCall) -> dict | None:
    """Deny cc-implementer entering plain master-coder: a run codes only through ICAA."""
    if call.skill != MASTER_CODER or call.actor.agent_type != IMPLEMENTER:
        return None
    return deny(f"a Code Commander implementer enters {MASTER_CODER_ICAA}, never {MASTER_CODER} "
                "(only master-coder-ICAA codes in a run).")


def competing_skill_gate(call: ToolCall) -> dict | None:
    """Deny every context of a run entering a competing upstream skill (§3.7, Appendix A)."""
    if call.skill not in COMPETING_SKILLS:
        return None
    return deny(f"`{call.skill}` is not part of a Code Commander run (§3.7); diagnosis goes to "
                "cc-diagnoser and `diagnose-failed-proof`, production repair to cc-implementer.")


def _trailing_stripped_rows(text: str) -> list[str]:
    """Return the log's rows without trailing whitespace, the form the Write tool preserves."""
    return [row.rstrip() for row in text.splitlines()]


def expectation_log_gate(call: ToolCall, run: ActiveRun) -> dict | None:
    """Allow only appending writes to the expectation log (§3.6).

    Rows are compared with trailing whitespace stripped because the Claude Code Write tool
    strips it from every line, so a row ending in empty TSV columns can never be reproduced
    byte for byte. Any change, deletion or reordering of an existing row is still denied.
    """
    if call.replaces_whole_file:
        current = run.expectations.read_text(encoding="utf-8") if run.expectations.is_file() else ""
        existing_rows = _trailing_stripped_rows(current)
        written_rows = _trailing_stripped_rows(call.written_text)
        if written_rows[: len(existing_rows)] == existing_rows:
            return None
    return deny("the expectation log is append-only; write the whole file with new rows appended.")


def registered_file_gate(call: ToolCall, run: ActiveRun, relative: str) -> dict | None:
    """Deny edits to registered proof files except approved proof-author edits (§11.1)."""
    if relative not in registered_files(run):
        return None
    if call.actor.agent_type == PROOF_AUTHOR and relative in approved_files(run):
        return None
    return deny(
        f"{relative} is a registered proof file; only the proof author may edit it, after the "
        "human's recorded approval (§11.1)."
    )


def file_gate(call: ToolCall, run: ActiveRun) -> dict | None:
    """Apply the run-file and expectation-freeze rules to one file edit."""
    path = call.target
    if path is None:
        return None
    if path == run.ledger.resolve():
        return deny("the verification ledger is written only by hooks.")
    if path == run.expectations.resolve():
        return expectation_log_gate(call, run)
    relative = relative_target(run, path)
    return None if relative is None else registered_file_gate(call, run, relative)


def own_partition_verdicts(verdicts: list[tuple[str, str]],
                           partition: str | None) -> list[tuple[str, str]]:
    """Return the verdict lines that count: those for the partition the auditor was given."""
    if partition is None:
        return verdicts or [("", INCONCLUSIVE)]
    own = [verdict for verdict in verdicts if verdict[0] == partition]
    return own or [(partition, INCONCLUSIVE)]


def append_verdicts(run: ActiveRun, verdicts: list[tuple[str, str, str]], key: str) -> None:
    """Append (partition, verdict, evidence) rows at the state key audited (§11.3, §11.7)."""
    for partition, verdict, evidence in verdicts:
        append_ledger(run, "verdict", claim=partition, state_key=key, verdict=verdict,
                      evidence=evidence, writer=AUDITOR)


def launch_of(run: ActiveRun, agent_id: str) -> dict[str, str] | None:
    """Return the launch row of a background auditor: its partition and launch state key."""
    launches = [row for row in rows_of_kind(run, LAUNCH_KIND) if row.get("evidence") == agent_id]
    return launches[-1] if launches else None


def record_handback(call: ToolCall, run: ActiveRun) -> None:
    """Keep an auditor's hand-back lines for its finished result (foreground), and record them
    now as its launched partition's verdict when its result never finishes (background)."""
    agent_id = call.actor.agent_id
    if call.actor.agent_type != AUDITOR or not agent_id:
        return
    verdicts = VERDICT_LINE.findall(call.report or "")
    for partition, verdict in verdicts:
        append_ledger(run, HANDBACK_KIND, claim=partition, verdict=verdict, evidence=agent_id,
                      writer=AUDITOR)
    record_background_verdict(run, agent_id, verdicts)


def record_background_verdict(run: ActiveRun, agent_id: str,
                              verdicts: list[tuple[str, str]]) -> None:
    """Record a background auditor's hand-back at the state key it was launched on: the session
    keeps working meanwhile, and a later tree must make the verdict stale (§11.3, §11.6)."""
    launch = launch_of(run, agent_id)
    if launch is None:
        return
    evidence = f"hand-back of background auditor {agent_id}"
    own = own_partition_verdicts(verdicts, launch["claim"])
    append_verdicts(run, [(claim, verdict, evidence) for claim, verdict in own],
                    launch["state_key"])


def tool_gates(call: ToolCall, run: ActiveRun) -> dict | None:
    """Apply the integrity gates of the tool about to run."""
    if call.runs_command:
        return auditor_gate(call, run)
    if call.spawn is not None:
        return nesting_gate(call) or auditor_spawn_gate(call) or repair_gate(call, run)
    if call.enters_skill:
        return (competing_skill_gate(call) or coordinator_coding_gate(call)
                or implementer_skill_gate(call))
    if call.edits_a_file:
        return file_gate(call, run)
    return None


def on_pre_tool(event: HookEvent, run: ActiveRun) -> dict | None:
    """Route one PreToolUse event through the budget gate (while working) and the tool gates."""
    call = event.call
    if call.is_handback:
        # Never denied, not even by a spent budget: denying it would strand the subagent's report.
        record_handback(call, run)
        return None
    # Before the budget gate, whose run-file exception must not let an auditor write (§11.7).
    auditor_write = auditor_write_gate(call)
    if auditor_write is not None:
        return auditor_write
    # Only the budget gate pauses once the run stops working: the phase is model-written, so
    # the integrity gates must not depend on it (closed runs are released in `respond`).
    working = load_run_file(run).get("phase") not in STOPPED_PHASES
    if working and budget_spent(run):
        return budget_gate(call, run)
    return tool_gates(call, run)


def handed_back_verdicts(run: ActiveRun, agent_id: str) -> list[tuple[str, str]]:
    """Return the verdict lines one auditor's hand-back carried, kept by `record_handback`."""
    if not agent_id:
        return []
    rows = rows_of_kind(run, HANDBACK_KIND)
    return [(row["claim"], row["verdict"]) for row in rows if row.get("evidence") == agent_id]


def record_finished_verdicts(result: AgentResult, run: ActiveRun) -> None:
    """Record a finished auditor's verdict lines at the current state key.

    The lines come from its result, else from its own hand-back: one source only, so a host
    that repeats the report in the result never records it twice. An auditor that edited files
    never records ACCEPTED.
    """
    lines = VERDICT_LINE.findall(result.report) or handed_back_verdicts(run, result.agent_id)
    verdicts = own_partition_verdicts(lines, partition_named(result.prompt))
    append_verdicts(run, [finished_verdict(partition, verdict, result.edited_files > 0)
                          for partition, verdict in verdicts], state_key(run.root))


def finished_verdict(partition: str, verdict: str, edited: bool) -> tuple[str, str, str]:
    """Return one finished auditor's ledger verdict: an auditor that edited is never ACCEPTED."""
    if edited and verdict == ACCEPTED:
        return partition, INCONCLUSIVE, "auditor edited files"
    return partition, verdict, "auditor reported its verdict"


def record_launch(result: AgentResult, run: ActiveRun) -> None:
    """Remember a background auditor's partition and launch state (see `record_handback`)."""
    partition = partition_named(result.prompt)
    if partition is not None and result.agent_id:
        append_ledger(run, LAUNCH_KIND, claim=partition, state_key=state_key(run.root),
                      evidence=result.agent_id, writer="hook")


def on_post_tool(event: HookEvent, run: ActiveRun) -> dict | None:
    """Record a completion auditor's verdict when it finishes, or its partition when launched."""
    result = event.result
    if result is None or result.agent_type != AUDITOR:
        return None
    if result.finished:
        record_finished_verdicts(result, run)
    elif result.launched:
        record_launch(result, run)
    return None


def first_token(text: str) -> str:
    """Return the first word of a human answer, upper-cased."""
    match = re.match(r"\s*([A-Za-z0-9]+)", text)
    return match.group(1).upper() if match else ""


def on_user_prompt(event: HookEvent, run: ActiveRun) -> dict | None:
    """Record the human's answer, and approvals it grants, while a decision is open."""
    data = load_run_file(run)
    question = data.get("question")
    if data.get("phase") != "HUMAN_DECISION" or not isinstance(question, dict):
        return None
    answer = event.human_text
    append_ledger(run, "answer", evidence=answer[:300], writer="human")
    record_pause_answer(run, question)
    if first_token(answer) != str(question.get("approve_option", "")).upper():
        return None
    for path in question.get("approval_files") or []:
        append_ledger(run, "approval", evidence=str(path).replace("\\", "/"), writer="human")
    return None


def record_pause_answer(run: ActiveRun, question: dict) -> None:
    """Record an answer to the open pause's question as a fresh budget or fresh repair rounds."""
    pause = pause_kind(run)
    if pause == BUDGET_QUESTION_KIND:
        append_ledger(run, EXTEND_KIND, evidence="the Architect answered the budget question",
                      writer="human")
    elif pause == CAP_KIND and question.get("kind") == CAP_KIND:
        for claim in capped_claims(run):
            append_ledger(run, CAP_EXTEND_KIND, claim=claim, writer="human",
                          evidence="the Architect answered the repair-cap question")


def verdict_supports_complete(row: dict[str, str], key: str) -> bool:
    """Return whether one partition's latest verdict is ACCEPTED for the current state."""
    if row.get("verdict") != ACCEPTED:
        return False
    return row.get("state_key") == key


def audit_accepted(run: ActiveRun, data: dict) -> bool:
    """Return whether every required partition is ACCEPTED at the current state key."""
    partitions = data.get("audit_partitions") or []
    if not partitions:
        return False
    key = state_key(run.root)
    verdicts = latest_verdicts(run)
    return all(verdict_supports_complete(verdicts.get(str(p), {}), key) for p in partitions)


def complete_stop(run: ActiveRun, data: dict) -> dict | None:
    """Allow a COMPLETE stop only with a current ACCEPTED audit; then close the run."""
    try:
        accepted = audit_accepted(run, data)
    except (RunStateError, OSError) as error:
        # §11.6: a verdict that cannot be evaluated never closes the run. Like every other stop
        # gate, an unchanged run file after a block lets the session stop without closing it.
        return gated_stop(run, f"the completion audit cannot be evaluated ({error}); COMPLETE "
                               "is blocked until it can.")
    if not accepted:
        return gated_stop(run, "COMPLETE needs an ACCEPTED audit verdict for every partition at "
                               "the current state key; run the completion audit (§11.7).")
    append_ledger(run, "closed", evidence="COMPLETE accepted")
    return None


def no_progress(run: ActiveRun) -> bool:
    """Return whether the run file is unchanged since the gate last blocked."""
    blocks = rows_of_kind(run, "block")
    return bool(blocks) and blocks[-1].get("evidence") == run_file_digest(run)


def screen_lines(question: dict) -> list[str]:
    """Return the contract-screen lines a question carries, one per grouped issue."""
    screen = question.get("screen")
    lines = [screen] if isinstance(screen, str) else screen if isinstance(screen, list) else []
    return [str(line).strip() for line in lines]


def screen_defect(question: dict) -> str | None:
    """Name a missing contract screen, or one that found an issue the contract already answers.

    The hook sees only the recorded screen lines; it cannot tell whether the screen was honest.
    """
    lines = screen_lines(question)
    if lines and all(line.startswith(OPEN_SCREEN_RESULTS) for line in lines):
        return None
    return ("screen the contract before asking: record in question.screen one line per issue "
            "from a fresh contract screen, each UNRESOLVED or CONFLICT. An issue the screen "
            "found RESOLVED is applied, not asked.")


def length_defect(question: dict) -> str | None:
    """Name a question text longer than the human-question word cap."""
    words = len(str(question.get("text", "")).split())
    if words <= MAX_QUESTION_WORDS:
        return None
    return (f"the question is {words} words; restate it conceptually in at most "
            f"{MAX_QUESTION_WORDS} words and keep file and proof detail in the run file.")


def question_defect(data: dict, pause: str | None) -> str | None:
    """Name why a HUMAN_DECISION question may not go to the human yet, or return None.

    While the run is paused the question must be that pause's question, which is operational
    and so skips the contract screen; otherwise every question is screened.
    """
    question = data.get("question")
    if not isinstance(question, dict):
        return "HUMAN_DECISION has no question in the run file."
    if pause is not None:
        return pause_kind_defect(question, pause) or length_defect(question)
    return screen_defect(question) or length_defect(question)


def pause_kind(run: ActiveRun) -> str | None:
    """Return the question kind the paused run must ask, the budget first, or None."""
    if budget_paused(run):
        return BUDGET_QUESTION_KIND
    return CAP_KIND if capped_claims(run) else None


def pause_kind_defect(question: dict, pause: str) -> str | None:
    """Name a question asked during a pause that is not that pause's question."""
    if question.get("kind") == pause:
        return None
    return f"the run is paused ({pause}). {PAUSE_RULES[pause]}"


def blocker_defect(data: dict) -> str | None:
    """Name a BLOCKED run file without a short explanation to the Architect, or return None."""
    blocker = data.get("blocker")
    words = len(blocker.split()) if isinstance(blocker, str) else 0
    if 0 < words <= MAX_QUESTION_WORDS:
        return None
    return f"BLOCKED needs a short explanation to the Architect: {BLOCKER_RULE}"


def gated_stop(run: ActiveRun, reason: str) -> dict | None:
    """Block a stop for `reason`, unless the run file is unchanged since the last block."""
    if no_progress(run):
        append_ledger(run, "no-progress", evidence=run_file_digest(run))
        return None
    append_ledger(run, "block", evidence=run_file_digest(run))
    return block_stop(reason)


def human_decision_stop(run: ActiveRun, data: dict, pause: str | None) -> dict | None:
    """Let the session stop to ask only a screened, concise question (CC3-18, CC3-26)."""
    defect = question_defect(data, pause)
    return None if defect is None else gated_stop(run, f"Do not ask yet: {defect}")


def blocked_stop(run: ActiveRun, data: dict) -> dict | None:
    """Let a BLOCKED run stop only with a short explanation to the Architect."""
    defect = blocker_defect(data)
    return None if defect is None else gated_stop(run, defect)


def on_stop(event: HookEvent, run: ActiveRun) -> dict | None:
    """Keep the session working until the run reaches a state that may stop (§11.6).

    The session may always stop to wait for running background tasks. A spent budget or a
    reached repair cap never ends the run: the session may stop only to ask its question.
    """
    if event.running_tasks:
        # Background subagents report later through their hand-back; the session must be free
        # to wait for them, and blocking would only add rows.
        append_ledger(run, "waiting", evidence=" ".join(event.running_tasks))
        return None
    data = load_run_file(run)
    phase = data.get("phase")
    pause = pause_kind(run)
    if phase == "HUMAN_DECISION":
        return human_decision_stop(run, data, pause)
    if pause is not None:
        return gated_stop(run, f"Do not stop yet: {PAUSE_RULES[pause]}")
    if phase == "BLOCKED":
        return blocked_stop(run, data)
    if phase == "COMPLETE":
        return complete_stop(run, data)
    return gated_stop(run, f"phase {phase} still has work. Continue the run and update the run "
                           "file; stop only in COMPLETE, BLOCKED or HUMAN_DECISION.")


def installed_contract() -> Path:
    """Return the Code Commander contract installed with the skill: in the `.claude` folder that
    holds `code_army/hooks`, else beside the hooks folder in a clone of the repository."""
    installed = HOOKS_ROOT.parent.parent.joinpath(*CONTRACT_PARTS)
    cloned = HOOKS_ROOT.parent.joinpath(*CONTRACT_PARTS)
    return cloned if cloned.is_file() and not installed.is_file() else installed


def contract_path(data: dict) -> Path:
    """Return the contract the run recorded in `cc_contract`, else the installed one."""
    recorded = data.get("cc_contract")
    if isinstance(recorded, str) and recorded.strip() and Path(recorded).is_file():
        return Path(recorded)
    return installed_contract()


def contract_reference(data: dict) -> str:
    """Return the contract's path for the session, flagged when the file is missing."""
    path = contract_path(data)
    if path.is_file():
        return path.as_posix()
    return f"{path.as_posix()} (missing: reinstall code_army with install.py)"


def on_session_start(event: HookEvent, run: ActiveRun) -> dict | None:
    """Re-inject the active run's phase and blocker after start, resume or compaction."""
    data = load_run_file(run)
    lines = [
        f"Code Commander run {run.directory.name} is active. Phase: {data.get('phase')}. "
        f"Blocker: {data.get('blocker') or 'none'}.",
        f"Governing contract: {contract_reference(data)}. Re-read the run file and §3.6, §3.7 and "
        "§11.6–§11.8 before continuing.",
    ]
    pause = pause_kind(run)
    if pause is not None:
        capped = ", ".join(capped_claims(run)) or "none"
        lines.append(f"The run is paused ({pause}; claims at their repair cap: {capped}). "
                     f"{PAUSE_RULES[pause]}")
    return context("SessionStart", "\n".join(lines))


HANDLERS = {
    "SessionStart": on_session_start,
    "UserPromptSubmit": on_user_prompt,
    "PreToolUse": on_pre_tool,
    "PostToolUse": on_post_tool,
    "Stop": on_stop,
}


def respond(event: HookEvent) -> dict | None:
    """Route one hook event to its handler during an active run."""
    handler = HANDLERS.get(event.name)
    run = active_run(event.project)
    if handler is None or run is None:
        return None
    if rows_of_kind(run, "closed"):
        return None
    record_start(run)
    record_activity(run)
    return handler(event, run)


def main() -> int:
    try:
        event = read_event(sys.stdin.buffer.read())
    except HookEventError as error:
        print(f"{ANOMALY}: {error}", file=sys.stderr)
        return 1
    try:
        response = respond(event)
    except (RunStateError, OSError) as error:
        print(f"{ANOMALY}: {error}; gate not applied", file=sys.stderr)
        return 0
    if response is not None:
        print(json.dumps(response))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
