"""Translate Claude Code hook events into the facts the Code Commander gates read.

INTENT: Keep every assumption about how Claude Code shapes its hook events in one place, so a
    host change is absorbed here and the gates in `claude_hook` read only plain facts: who acts,
    which tool and target, what a spawned agent was asked, what an agent result reports, and
    what the human typed.
OWNS: Decoding stdin, the event field names, the hand-back tool, the Agent result's
    finished / launched forms, the edit count, the app's prompt prefix, and a Stop event's
    running background tasks, and the project root: the git checkout (main or linked worktree)
    around the event's `cwd`, else `CLAUDE_PROJECT_DIR`, else the process directory.
INPUTS: One hook event as UTF-8 JSON bytes; `CLAUDE_PROJECT_DIR` (fallback only).
OUTPUTS: A `HookEvent`, or `HookEventError` when the bytes are not a readable event.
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
    checkout while the event's `cwd` is the worktree (observed 2026-11-29).
EXCLUDES: Every gate, ledger write and run-file read (`claude_hook`, `run_state`); the
    Code Commander prompt conventions (`CLAIM:`, `PARTITION:`, verdict lines).
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md Appendix A (host mechanism map) and the
    captured events named above.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

HANDBACK_TOOL = "SubagentHandback"
FILE_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
FINISHED_STATUS = "completed"
LAUNCHED_STATUS = "async_launched"
RUNNING_STATUS = "running"
APP_REMINDER_PREFIX = re.compile(r"\A(?:\s*<system-reminder>.*?</system-reminder>)+\s*", re.DOTALL)


class HookEventError(ValueError):
    """The hook input is not a readable Claude Code event."""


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
        return self.tool == "Bash"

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
class HookEvent:
    """One hook event reduced to the facts the gates use."""

    name: str
    project: Path
    call: ToolCall | None = None
    result: AgentResult | None = None
    human_text: str = ""
    running_tasks: tuple[str, ...] = ()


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
    actor = Actor(str(event.get("agent_id") or ""), str(event.get("agent_type") or ""))
    report = str(tool_input.get("message", "")) if tool == HANDBACK_TOOL else None
    command = str(tool_input.get("command", "")).strip()
    return ToolCall(tool, actor, _target(tool_input, cwd), command,
                    str(tool_input.get("skill") or ""), str(tool_input.get("content", "")),
                    _spawn(tool, tool_input), report)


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


def _running_tasks(event: dict) -> tuple[str, ...]:
    """Return the ids of the background tasks a Stop event lists as still running."""
    tasks = event.get("background_tasks") or []
    return tuple(str(task.get("id", "")) for task in tasks
                 if isinstance(task, dict) and task.get("status") == RUNNING_STATUS)


def _checkout_root(directory: Path) -> Path | None:
    """Return the top level of the git working tree (main checkout or worktree) holding it."""
    for candidate in (directory, *directory.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _project_root(event_cwd: str) -> Path:
    """Return the checkout the session works in, where its run lives.

    The event's `cwd` wins over `CLAUDE_PROJECT_DIR`: the desktop app sets the variable to the
    main checkout even when the session works in a linked worktree, whose `.code_commander/`
    holds the session's run. Without a checkout around `cwd` the variable, then the process
    directory, keep the earlier meaning.
    """
    root = _checkout_root(Path(event_cwd)) if event_cwd else None
    return root or Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())


def read_event(raw: bytes) -> HookEvent:
    """Return the facts of one hook event, or raise HookEventError for unreadable input."""
    event = _decode(raw)
    name = str(event["hook_event_name"])
    event_cwd = str(event.get("cwd") or "")
    cwd = event_cwd or os.getcwd()
    project = _project_root(event_cwd)
    if name == "PreToolUse":
        return HookEvent(name, project, call=_tool_call(event, cwd))
    if name == "PostToolUse":
        return HookEvent(name, project, result=_agent_result(event))
    if name == "Stop":
        return HookEvent(name, project, running_tasks=_running_tasks(event))
    prompt = str(event.get("prompt", ""))
    return HookEvent(name, project, human_text=APP_REMINDER_PREFIX.sub("", prompt, count=1))
