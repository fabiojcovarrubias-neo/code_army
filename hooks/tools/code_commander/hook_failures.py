"""What a Code Commander hook does when it cannot decide: it fails closed.

INTENT: Keep every run hook but the competing-skills hook closed when the hook itself fails, so
    a crash, an unreadable event or an unreadable run record never lets a gated call through or
    a gated session stop, and an event the hook could not record is never lost silently. A run
    conflict (the governing run unknown) still denies every tool call but lets the Architect's
    prompt and every stop through, so the human can always stop or redirect the session. A
    corrupt or forged session binding is no conflict: the run may be the session's own, so its
    tools are denied and its stops blocked until the Architect's STOP, kept as a stop permit.
OWNS: The response to a hook failure (the exit code, the denial or stop block, the
    `CODE_COMMANDER_HOOK_ANOMALY` line on stderr); the ledger row `hook-anomaly`; the
    `hook-anomaly` pause, its gate and its question rule; the answer to a corrupt binding.
INPUTS: The hook event when it was readable (else None), the error, and whether the caller
    lets that event's call through on failure (`hook_entry.passes_failed_hook`).
OUTPUTS: The hook's exit code; a JSON response on stdout; one `hook-anomaly` ledger row when
    the run's ledger is still writable.
INVARIANTS: An unreadable event exits 2, which blocks a tool call or a stop. A PreToolUse the
    hook cannot decide is denied unless the caller lets it through. A stop is always blocked,
    `stop_hook_active` or not (§11.6: the gate does not exit early on it), unless the
    Architect's STOP could not be recorded and is kept as a stop permit (a prompt the hook
    cannot record passes and the human is told it reached no run), and except on a run conflict,
    where a prompt, a Stop and a SubagentStop pass with the conflict and its recovery shown to
    the human (`systemMessage`) and no row is written. On a corrupt or forged binding, or a run
    ledger that cannot be read (`host_events.RunRecordFaultError`), a tool call exits 2 and a
    Stop or SubagentStop is blocked, unless the Architect's typed STOP left the session a stop
    permit; the prompt always passes; no row is written, so the human is told the prompt reached
    no run and must be sent again once recovered, and what to repair is named. Every failure in
    an active run leaves a `hook-anomaly` row when the ledger is writable; from that row until
    the Architect answers a `hook-anomaly` question, every gated call but opening the run file
    is denied and the session may stop only to ask that question. With no active run the hook
    gates nothing, as on any event.
ASSUMES: Claude Code's exit-2 semantics (hooks reference, checked 2026-12-20); a process that
    dies before this module runs is answered by `hook_entry`, the launcher and `onFailure`.
EXCLUDES: Every gate's own decision (`claude_hook`, `testing_run`, `stop_routes`); which calls
    fail open (`hook_entry.passes_failed_hook`); the screening of the question (`claude_hook`).
DEPENDS_ON: `run_state` (the run and its ledger), `testing_run.deny`, `hook_entry` (the
    anomaly marker and the blocking exit code).
SOURCE_OF_TRUTH: ADR-CCTF-CC-TEST-FLOW ruling 3, its 2026-12-21 run-conflict ruling and the
    derived corrupt-binding rule in the 03:25 section;
    CODE_COMMANDER_CONTRACT_V3.2.md Appendix A rows
    "Competing user-level skills" and "Fail-closed run hooks".
"""

from __future__ import annotations

import json
import sys

import tools.code_commander.run_binding as run_binding
from tools.code_commander.hook_entry import ANOMALY, BLOCKING_EXIT
from tools.code_commander.host_events import HookEvent, RunRecordFaultError, RunRootError, ToolCall
from tools.code_commander.run_state import (
    ActiveRun,
    RunStateError,
    active_run,
    append_ledger,
    ledger_rows,
)
from tools.code_commander.testing_run import deny

ANOMALY_KIND = "hook-anomaly"  # the ledger row and the question kind that answers it
ANOMALY_RULE = (
    'Write phase HUMAN_DECISION with a question whose "kind": "hook-anomaly" and whose text, in '
    "at most 150 words, tells the Architect which hook event failed and why (the ledger's "
    "`hook-anomaly` rows); options A) continue, B) stop, with `approve_option` \"A\" and "
    '`stop_option` "B". Then stop; the answer resumes the run.'
)
CANNOT_DECIDE = "the hook could not decide (ADR-CCTF-CC-TEST-FLOW ruling 3)"
# On a run conflict the human can always stop or redirect the session (ruling 2026-12-21).
CONFLICT_PASSES = frozenset({"UserPromptSubmit", "Stop", "SubagentStop"})
CONFLICT_RECOVERY = ("clear the nearer checkout's .code_commander/current to end its run "
                     "there, then retry")
STOP_EVENTS = frozenset({"Stop", "SubagentStop"})
# With the binding corrupt the run is unknown, so no prompt reaches it (as on a run conflict).
BINDING_PROMPT_LOST = (" This prompt was recorded in no run: once recovered, send it again (a "
                       "STOP included), or the run carries on.")
CONFLICT_PROMPT_LOST = (" This prompt was recorded in neither run: once recovered, send it again "
                        "(a STOP included).")


def unresolved(run: ActiveRun) -> bool:
    """Return whether a `hook-anomaly` row came after the Architect's last answer to one."""
    anomaly = answered = -1
    for index, row in enumerate(ledger_rows(run)):
        if row.get("kind") == ANOMALY_KIND:
            anomaly = index
        elif row.get("kind") == "answer" and row.get("question") == ANOMALY_KIND:
            answered = index
    return anomaly > answered


def anomaly_gate(call: ToolCall, run: ActiveRun) -> dict | None:
    """Deny every call but opening the run file, which the session needs to ask its question."""
    if call.opens_a_file and call.target == run.run_file.resolve():
        return None
    return deny(f"a hook could not record a run event, so the run pauses. {ANOMALY_RULE}")


def fail(event: HookEvent | None, error: Exception, *, fails_open: bool) -> int:
    """Report a hook that could not decide, answer it closed, and return the exit code."""
    print(f"{ANOMALY}: {type(error).__name__}: {error}", file=sys.stderr)
    if isinstance(error, RunRootError):
        return run_conflict(error)
    if isinstance(error, RunRecordFaultError):
        return run_record_fault(error.event, error.recovery)
    if event is None:
        return BLOCKING_EXIT
    try:
        run = active_run(event.project)
    except (OSError, RunStateError):  # the pointer is unreadable: a run may be active, closed
        run, active = None, True
    else:
        active = run is not None
    if not active:
        return 0  # no active run: the hook gates nothing
    if run is not None:
        _record(run, event, error)
    response = closed_response(event, fails_open)
    if response is not None:
        print(json.dumps(response))
    return 0


def run_conflict(error: RunRootError) -> int:
    """Answer an event whose governing run is unknown, writing no row: either run may be another
    session's. Tool calls stay blocked; the prompt and the stops pass, telling the human why."""
    if error.event_name not in CONFLICT_PASSES:
        print(f"{ANOMALY}: to recover, {CONFLICT_RECOVERY}.", file=sys.stderr)
        return BLOCKING_EXIT
    lost = CONFLICT_PROMPT_LOST if error.event_name == "UserPromptSubmit" else ""
    print(json.dumps({"systemMessage": f"Code Commander cannot tell which run governs this "
                                       f"session ({error}); tool calls stay denied. To recover, "
                                       f"{CONFLICT_RECOVERY}.{lost}"}))
    return 0


def run_record_fault(event: HookEvent, recovery: str) -> int:
    """Answer an event whose run records cannot establish its run, writing no row: tool calls
    exit 2 and stops are blocked, the prompt passes, and the Architect's STOP leaves a permit
    that lets the next stop through (ruling of 2026-12-21 01:03 UTC: his STOP always does)."""
    if event.name == "UserPromptSubmit":
        print(json.dumps({"systemMessage": _prompt_answer(event, recovery)}))
        return 0
    if event.name not in STOP_EVENTS:
        print(f"{ANOMALY}: to recover, {recovery}.", file=sys.stderr)
        return BLOCKING_EXIT
    if _stop_permitted(event):
        print(json.dumps({"systemMessage": f"Code Commander lets this stop through on the "
                                           f"Architect's STOP, which reached no run: once "
                                           f"recovered, send it again. To recover, {recovery}."}))
    else:
        print(json.dumps({"decision": "block", "reason": f"Code Commander: this session's run "
                          f"is unknown, so it may not stop; the Architect may send STOP, or "
                          f"{recovery}."}))
    return 0


def _prompt_answer(event: HookEvent, recovery: str) -> str:
    """Keep the Architect's typed STOP as a permit; return what the human is told."""
    if not _architect_stop(event):
        return (f"Code Commander: this session's run is unknown; tool calls are denied and stops "
                f"blocked until you send STOP or {recovery}.{BINDING_PROMPT_LOST}")
    try:
        run_binding.grant_stop_permit(event.session_id)
    except OSError as error:  # the permit is what failed: say so, the prompt still passes
        return (f"Code Commander could not keep your STOP ({error}). To recover, "
                f"{recovery}.{BINDING_PROMPT_LOST}")
    return (f"Code Commander kept your STOP: the session may stop. To recover, "
            f"{recovery}.{BINDING_PROMPT_LOST}")


def _architect_stop(event: HookEvent) -> bool:
    return event.human_typed and event.human_text.strip().upper() == "STOP"


def _stop_permitted(event: HookEvent) -> bool:
    """Return whether the Architect's STOP is kept for the session (`run_binding` permit)."""
    try:
        return run_binding.has_stop_permit(event.session_id)
    except run_binding.BindingError:  # no project directory or no plain session id: no permit
        return False


def _unrecorded_prompt(event: HookEvent) -> str:
    """Keep the Architect's STOP as a stop permit when the hook cannot record it (ruling of
    2026-12-21 01:03 UTC: his STOP always gets the stop through); say what reached no run."""
    lost = (f"Code Commander could not record this prompt ({CANNOT_DECIDE}): send it again once "
            "the run's records are readable.")
    if not _architect_stop(event):
        return lost
    try:
        run_binding.grant_stop_permit(event.session_id)
    except (OSError, run_binding.BindingError) as error:  # say so; the prompt still passes
        return f"{lost} Your STOP could not be kept either ({error})."
    return f"{lost} Your STOP is kept: the session may stop."


def closed_response(event: HookEvent, fails_open: bool) -> dict | None:
    """Return the closed answer to an event the hook could not decide, or None if it can't block.
    A prompt passes and is said to be lost; a stop passes only on the Architect's kept STOP."""
    if event.name == "UserPromptSubmit":
        return {"systemMessage": _unrecorded_prompt(event)}
    if event.name in STOP_EVENTS and _stop_permitted(event):
        return {"systemMessage": "Code Commander lets this stop through on the Architect's STOP, "
                                 "which it could not record: send it again once recovered."}
    if event.name == "PreToolUse" and not fails_open:
        return deny(f"{CANNOT_DECIDE}, so the call is denied.")
    if event.name == "Stop":  # never released on `stop_hook_active` (§11.6)
        return {"decision": "block", "reason": f"Code Commander: {CANNOT_DECIDE}; continue."}
    return None


def _record(run: ActiveRun, event: HookEvent, error: Exception) -> None:
    try:
        append_ledger(run, ANOMALY_KIND, writer="hook",
                      evidence=f"{event.name}: {type(error).__name__}: {error}"[:300])
    except (OSError, RunStateError) as record_error:  # the ledger is what failed
        print(f"{ANOMALY}: not recorded: {record_error}", file=sys.stderr)
