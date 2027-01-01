"""Translate Claude Code hook events into the facts the Code Commander gates read.

INTENT: Keep every assumption about how Claude Code shapes its hook events in one place, so a
    host change is absorbed here and the gates in `claude_hook` read only plain facts: who acts,
    which tool and target, what a spawned agent was asked, what an agent result reports, and
    what the prompt says and whether a human typed it.
OWNS: Decoding stdin, the event field names, the hand-back tool, the Agent result's
    finished / launched forms, the edit count, the app's prompt prefix, the shapes of prompts
    the host delivers on no human's behalf, and a Stop event's
    running background tasks, a Bash or Write outcome, a SubagentStop's agent, a subagent's final
    report (`final_report`), the session id,
    and the project root: the root of the run the session is bound to (`run_binding`), else the
    git checkout (main or linked worktree) around the event's `cwd`, else
    `CLAUDE_PROJECT_DIR`, else the process directory.
INPUTS: One hook event as UTF-8 JSON bytes; `CLAUDE_PROJECT_DIR` (the bindings' place and the
    root's fallback).
OUTPUTS: A `HookEvent`, or from `final_report` a report's agent type, text and checkouts; or
    `HookEventError` when the bytes are not a readable event: a
    `RunRootError` when the governing run is unknown, a `RunRecordFaultError` (with the event's
    facts and the recovery) when the session's binding is corrupt or forged or a run's ledger
    cannot be read.
INVARIANTS: Reads only; holds no run state and no Code Commander rule. Missing fields become
    empty values, never guesses about intent.
ASSUMES: Claude Code 2.1.293 shapes (`tests/fixtures/code_commander/claude_code_hook_events.json`)
    and the desktop app's background subagents
    (`tests/fixtures/code_commander/claude_code_async_auditor_events.json`): the Agent result
    then arrives once, at launch, with status `async_launched`, and the subagent's report only
    in its own `SubagentHandback` call. On 2.1.295 a finished result may carry a stub instead
    of the report. The desktop app prepends `<system-reminder>` blocks to user prompts. A Stop
    event lists background work as `background_tasks` entries with `id` and `status`
    (`running` while unfinished; captured Stop events of the desktop app, 2026-11-19). In a
    session working in a git worktree the desktop app sets `CLAUDE_PROJECT_DIR` to the main
    checkout while the event's `cwd` is the worktree (observed 2026-11-29). The host delivers
    messages no human typed as user prompts. Most open with an envelope tag: a subagent's
    hand-back (`<agent-message>`), another session's message (`<cross-session-message>`), and
    the desktop app's task and side-session notices (`<task-notification>`,
    `<side-sessions-event>`). A side session's task is untagged text after an app reminder
    headed "## You are a session started from another session". All five appear as `answer`
    rows in this repository's run ledgers (scanned 2026-12-07). `<ci-monitor-event>`, the app's
    pull-request notice, is described in its session instructions but not yet seen in a ledger.
    Captured live on Claude Code 2.1.345 (2026-12-20, tests/fixtures/code_commander/
    host_events/): PostToolUse on Bash and PowerShell carries the PreToolUse fields
    (`command`, `description`) plus `tool_response` {stdout, stderr, interrupted, isImage[,
    noOutputExpected]} with no exit code; PostToolUseFailure carries the PreToolUse fields,
    `error` whose first line is `Exit code N`, `is_interrupt` and `duration_ms`, and no
    `tool_response`, read here as a failed command's PostToolUse (a skill's BLOCK exits 1). Any
    other command response is read as not succeeded. A file tool's PostToolUse is not captured
    (read from the hooks documentation: it fires only on success). SubagentStop carries
    `agent_id` and `agent_type`.
EXCLUDES: Every gate, ledger write and run-file read (`claude_hook`, `run_state`); writing a
    session's binding and deciding whether a run is over (`run_binding`); the
    Code Commander prompt conventions (`CLAIM:`, `PARTITION:`, verdict lines).
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md Appendix A (host mechanism map) and the
    captured events named above.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path

from tools.code_commander.run_binding import BindingError, binding_file, bound_run, run_over
from tools.code_commander.run_state import RunStateError, active_run

HANDBACK_TOOL = "SubagentHandback"
COMMAND_TOOLS = frozenset({"Bash", "PowerShell"})
# A command's success response as captured on Claude Code 2.1.345 (2026-12-20,
# tests/fixtures/code_commander/host_events/): these keys, `noOutputExpected` optional, no exit
# code. Any other shape is not a success (fail closed).
SUCCESS_KEYS = frozenset({"stdout", "stderr", "interrupted", "isImage"})
OPTIONAL_SUCCESS_KEYS = frozenset({"noOutputExpected"})
EXIT_CODE_LINE = re.compile(r"Exit code (-?\d+)(?:\n|$)")  # a failure's `error` first line
FILE_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
FINISHED_STATUS = "completed"
LAUNCHED_STATUS = "async_launched"
RUNNING_STATUS = "running"
POST_TOOL_FAILURE = "PostToolUseFailure"
APP_REMINDER_PREFIX = re.compile(r"\A(?:\s*<system-reminder>.*?</system-reminder>)+\s*", re.DOTALL)
HOST_MESSAGE_ENVELOPE = re.compile(
    r"\A<(?:agent-message|cross-session-message|task-notification|side-sessions-event"
    r"|ci-monitor-event)[\s>]"
)
SIDE_SESSION_TASK_REMINDER = "## You are a session started from another session"


class HookEventError(ValueError):
    """The hook input is not a readable Claude Code event."""


class RunRecordFaultError(HookEventError):
    """The session's run cannot be established from its records: its binding is corrupt or names
    a run it was never bound to, or a run's ledger cannot be read or decoded (RECHECK6 F-3).
    `event` holds the facts of the event that met it, its project unknown; `recovery` tells the
    human what to repair."""

    def __init__(self, message: str, event: HookEvent, recovery: str) -> None:
        super().__init__(message)
        self.event = event
        self.recovery = recovery


class RunRootError(HookEventError):
    """The governing run is unknown: two runs are live, or a farther checkout's live run would
    govern over the nearer checkout's ended one; `event_name` is the event that met it."""

    def __init__(self, message: str, event_name: str = "") -> None:
        super().__init__(message)
        self.event_name = event_name


@dataclass(frozen=True)
class Actor:
    """The context making a tool call: the coordinating session or one subagent."""

    agent_id: str
    agent_type: str

    @property
    def is_coordinator(self) -> bool:
        return not self.agent_id


@dataclass(frozen=True)
class Spawn:
    """An Agent tool call: the agent type asked for and its prompt."""

    agent_type: str
    prompt: str
    background: bool


@dataclass(frozen=True)
class ToolCall:
    """A PreToolUse event: one tool about to run."""

    tool: str
    actor: Actor
    target: Path | None
    command: str
    skill: str
    written_text: str
    spawn: Spawn | None
    report: str | None
    background: bool = False  # `run_in_background: true`: the call reports no exit

    @property
    def edits_a_file(self) -> bool:
        return self.tool in FILE_TOOLS

    @property
    def opens_a_file(self) -> bool:
        """Reads or edits one file, the only tools a session needs to record its run file."""
        return self.edits_a_file or self.tool == "Read"

    @property
    def replaces_whole_file(self) -> bool:
        """Writes the file's complete new text (Write), not a patch of it."""
        return self.tool == "Write"

    @property
    def runs_command(self) -> bool:
        # PowerShell's input carries `command` as Bash's does (captured, Claude Code 2.1.345).
        return self.tool in COMMAND_TOOLS

    @property
    def enters_skill(self) -> bool:
        return self.tool == "Skill"

    @property
    def is_handback(self) -> bool:
        """A subagent's final report to the session that spawned it."""
        return self.report is not None


@dataclass(frozen=True)
class AgentResult:
    """A PostToolUse event on the Agent tool: a spawned agent launched or finished."""

    agent_id: str
    agent_type: str
    prompt: str
    finished: bool
    launched: bool
    report: str
    edited_files: int


@dataclass(frozen=True)
class ToolOutcome:
    """A PostToolUse event on a tool other than Agent: a command run or a file written."""

    tool: str
    actor: Actor
    command: str
    target: Path | None
    succeeded: bool
    # 0 for a command's captured success; N from a failure's `Exit code N` line; else None
    exit_code: int | None = None


@dataclass(frozen=True)
class HookEvent:
    """One hook event reduced to the facts the gates use."""

    name: str
    project: Path
    call: ToolCall | None = None
    result: AgentResult | None = None
    outcome: ToolOutcome | None = None
    # The subagent a SubagentStop event reports finished.
    stopped_agent: Actor | None = None
    human_text: str = ""
    # False for a prompt the host delivered on no human's behalf (see HOST_MESSAGE_ENVELOPE).
    human_typed: bool = False
    running_tasks: tuple[str, ...] = ()
    session_id: str = ""  # binds the session to the run that answers it (`run_binding`)


def _decode(raw: bytes) -> dict:
    """Decode Claude Code's UTF-8 stdin; the locale code page (cp1252 on Windows) mangles it."""
    try:
        event = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as error:
        raise HookEventError(f"stdin is not UTF-8: {error}") from error
    except json.JSONDecodeError as error:
        raise HookEventError(f"stdin is not JSON: {error}") from error
    if not isinstance(event, dict) or "hook_event_name" not in event:
        raise HookEventError("event has no hook_event_name")
    return event


def _target(tool_input: dict, cwd: str) -> Path | None:
    raw = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not raw:
        return None
    path = Path(raw)
    return (path if path.is_absolute() else Path(cwd) / path).resolve()


def _spawn(tool: str, tool_input: dict) -> Spawn | None:
    if tool != "Agent":
        return None
    return Spawn(str(tool_input.get("subagent_type") or ""), str(tool_input.get("prompt", "")),
                 tool_input.get("run_in_background") is True)


def _tool_call(event: dict, cwd: str) -> ToolCall:
    tool = str(event.get("tool_name") or "")
    tool_input = event.get("tool_input") or {}
    actor = _actor(event)
    report = str(tool_input.get("message", "")) if tool == HANDBACK_TOOL else None
    command = str(tool_input.get("command", "")).strip()
    return ToolCall(tool, actor, _target(tool_input, cwd), command,
                    str(tool_input.get("skill") or ""), str(tool_input.get("content", "")),
                    _spawn(tool, tool_input), report, tool_input.get("run_in_background") is True)


def _report_text(response: dict) -> str:
    content = response.get("content") or []
    return "\n".join(str(part.get("text", "")) for part in content if isinstance(part, dict))


def _agent_result(event: dict) -> AgentResult | None:
    if event.get("tool_name") != "Agent":
        return None
    response = event.get("tool_response") or {}
    tool_input = event.get("tool_input") or {}
    stats = response.get("toolStats") or {}
    return AgentResult(
        str(response.get("agentId") or ""),
        str(response.get("agentType") or tool_input.get("subagent_type") or ""),
        str(tool_input.get("prompt", "")),
        response.get("status") == FINISHED_STATUS,
        response.get("status") == LAUNCHED_STATUS,
        _report_text(response),
        int(stats.get("editFileCount") or 0),
    )


def _actor(event: dict) -> Actor:
    return Actor(str(event.get("agent_id") or ""), str(event.get("agent_type") or ""))


def _command_succeeded(response: object) -> bool:
    """Return whether a command's PostToolUse response has the captured success shape."""
    if not (isinstance(response, dict)
            and SUCCESS_KEYS <= response.keys() <= SUCCESS_KEYS | OPTIONAL_SUCCESS_KEYS):
        return False
    return (isinstance(response["stdout"], str) and isinstance(response["stderr"], str)
            and response["interrupted"] is False and isinstance(response["isImage"], bool))


def _failure_exit_code(error: object) -> int | None:
    match = EXIT_CODE_LINE.match(error) if isinstance(error, str) else None
    return int(match.group(1)) if match else None


def _tool_outcome(event: dict, cwd: str) -> ToolOutcome | None:
    """Return a finished tool's facts: a command succeeded only on a PostToolUse with the
    captured success response; a failure reports its exit code from `error`. A file tool's
    PostToolUse fires only when it succeeded."""
    tool = str(event.get("tool_name") or "")
    if tool == "Agent":
        return None
    tool_input = event.get("tool_input") or {}
    if event.get("hook_event_name") == POST_TOOL_FAILURE:
        succeeded, code = False, _failure_exit_code(event.get("error"))
    elif tool in COMMAND_TOOLS:
        succeeded = _command_succeeded(event.get("tool_response"))
        code = 0 if succeeded else None
    else:
        succeeded, code = True, None
    return ToolOutcome(tool, _actor(event), str(tool_input.get("command", "")).strip(),
                       _target(tool_input, cwd), succeeded, code)


def _running_tasks(event: dict) -> tuple[str, ...]:
    """Return the ids of the background tasks a Stop event lists as still running."""
    tasks = event.get("background_tasks") or []
    return tuple(str(task.get("id", "")) for task in tasks
                 if isinstance(task, dict) and task.get("status") == RUNNING_STATUS)


def _checkouts(directory: Path) -> list[Path]:
    """Return the git working trees (checkouts, worktrees, nested clones) around `directory`,
    innermost first."""
    return [candidate for candidate in (directory, *directory.parents)
            if (candidate / ".git").exists()]


def project_root(cwd: str, session_id: str = "") -> Path:
    """Return the checkout whose run governs a session working in `cwd`; the hook resolves it
    here (the completion audit reads the binding alone: `completion_audit.session_run`).

    The live run the session is bound to (`run_binding`) governs it wherever it works, before
    every rule below, so a bound session never meets a run conflict; a corrupt or forged binding
    raises `run_binding.BindingError`, which is no conflict. Otherwise, the active run
    of a checkout around `cwd` wins over `CLAUDE_PROJECT_DIR`: the desktop app sets the
    variable to the main checkout even when the session works in a linked worktree, whose
    `.code_commander/` holds the session's run. A checkout with no active run never turns
    the gates off: an enclosing checkout's run (the session works in a submodule or a vendored
    clone), else the variable's, governs then. A run that is over (`run_over`: closed, or
    stopped by the Architect) governs only when no live run exists, so a stopped run's file
    gates still hold. The governing run is unknown, so the caller fails closed (RunRootError),
    when two different runs are live, or when a farther checkout's live run would govern over
    the nearer checkout's ended one: a session never writes into another session's run. With
    no run, the innermost checkout around `cwd`, else the variable, else the process
    directory, is the root.
    """
    variable = os.environ.get("CLAUDE_PROJECT_DIR")
    bound = bound_run(variable, session_id)  # a corrupt or forged binding raises BindingError
    if bound is not None:
        return bound.root
    checkouts = _checkouts(Path(cwd)) if cwd else []
    candidates = [*checkouts, Path(variable)] if variable else checkouts
    runs = {run.directory.resolve(): run for run in map(active_run, candidates) if run}
    nearest_first = list(runs.values())
    live = [run for run in nearest_first if not run_over(run)]
    if len(live) > 1 or (live and live[0] is not nearest_first[0]):
        raise RunRootError(f"the checkouts around {cwd} and CLAUDE_PROJECT_DIR {variable} name "
                           f"runs {[str(run.directory) for run in nearest_first]}, of which "
                           f"{[str(run.directory) for run in live]} are live")
    if nearest_first:
        return nearest_first[0].root
    return (candidates or [Path(os.getcwd())])[0]


def _recovery(error: Exception, session_id: str) -> str:
    if isinstance(error, RunStateError):
        return f"repair or move away the unreadable run record ({error})"
    try:
        binding = binding_file(os.environ.get("CLAUDE_PROJECT_DIR"), session_id)
    except BindingError:  # no project directory or no plain session id to name the file by
        return f"repair the session binding ({error})"
    return f"delete the corrupt or forged session binding {binding}"


def read_event(raw: bytes) -> HookEvent:
    """Return the facts of one hook event, or raise HookEventError for unreadable input."""
    event = _decode(raw)
    name = str(event["hook_event_name"])
    event_cwd = str(event.get("cwd") or "")
    session_id = str(event.get("session_id") or "")
    cwd = event_cwd or os.getcwd()
    try:
        project = project_root(event_cwd, session_id)
    except RunRootError as error:  # the failure answer depends on the event (`hook_failures`)
        raise RunRootError(str(error), event_name=name) from error
    except (BindingError, RunStateError) as error:  # answered closed for the session
        facts = replace(_event_facts(event, name, Path(cwd), cwd), session_id=session_id)
        raise RunRecordFaultError(str(error), facts, _recovery(error, session_id)) from error
    return replace(_event_facts(event, name, project, cwd), session_id=session_id)


def _event_facts(event: dict, name: str, project: Path, cwd: str) -> HookEvent:
    if name == "PreToolUse":
        return HookEvent(name, project, call=_tool_call(event, cwd))
    if name == "PostToolUse":
        return HookEvent(name, project, result=_agent_result(event),
                         outcome=_tool_outcome(event, cwd))
    if name == POST_TOOL_FAILURE:  # read as the PostToolUse of a command that failed
        outcome = _tool_outcome(event, cwd)
        is_command = outcome is not None and outcome.tool in COMMAND_TOOLS
        return HookEvent("PostToolUse", project, outcome=outcome if is_command else None)
    if name == "SubagentStop":
        return HookEvent(name, project, stopped_agent=_actor(event))
    if name == "Stop":
        return HookEvent(name, project, running_tasks=_running_tasks(event))
    prompt = str(event.get("prompt", ""))
    reminders = APP_REMINDER_PREFIX.match(prompt)
    prefix = reminders.group(0) if reminders else ""
    text = prompt[len(prefix):]
    return HookEvent(name, project, human_text=text,
                     human_typed=not _host_delivered(prefix, text))


def _host_delivered(reminders: str, text: str) -> bool:
    """Return whether the host delivered this prompt on no human's behalf: an envelope-tagged
    message, or a side session's task, which the app introduces with its own reminder."""
    return SIDE_SESSION_TASK_REMINDER in reminders or HOST_MESSAGE_ENVELOPE.match(text) is not None


def final_report(raw: bytes) -> tuple[str, str, tuple[Path, ...]] | None:
    """Return a subagent's final report: its agent type, the text and the checkouts around the
    event's `cwd`, innermost first; None for an event that brings no final report
    (cc-slicing/plan_gate.md PG-23)."""
    try:
        event = _decode(raw)
    except (ValueError, RecursionError) as error:  # also a too long number, too deep a nesting
        raise HookEventError(f"stdin is not a readable event: {error}") from error
    name = event["hook_event_name"]
    if not isinstance(name, str):
        raise HookEventError("hook_event_name is not text")
    if name == "PreToolUse" and event.get("tool_name") == HANDBACK_TOOL:
        tool_input = event.get("tool_input")
        report = tool_input.get("message") if isinstance(tool_input, dict) else None
    elif name == "SubagentStop":
        report = event.get("last_assistant_message")
    else:
        return None
    cwd = Path(_text_or_empty(event.get("cwd")))
    # Resolved, since the parents of an unresolved `a/../b` would name `a`, which is not around it.
    checkouts = _checkouts(cwd.resolve()) if cwd.is_absolute() else []
    return _text_or_empty(event.get("agent_type")), _text_or_empty(report), tuple(checkouts)


def _text_or_empty(value: object) -> str:
    return value if isinstance(value, str) else ""
