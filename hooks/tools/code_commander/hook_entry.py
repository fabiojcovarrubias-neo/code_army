"""The Code Commander hook's process entry: the gates load inside its failure path.

INTENT: Make a hook that cannot even load its gates answer as ruling 3 says, so no import or
    syntax error lets a gated call through or a gated session stop unrecorded, while the
    competing-skills gate and a hand-back still fail open.
OWNS: The two PreToolUse handlers' split (`--fails-open` serves the Skill and hand-back calls,
    `--fails-closed` every other call; no flag serves every event); the competing upstream
    skills (§3.7) and which calls pass a hook that cannot decide (`passes_failed_hook`).
INPUTS: The handler flag; one hook event on stdin.
OUTPUTS: The hook's exit code and response, from `claude_hook` when the gates load, else from
    `hook_failures`, else from the exit code alone: 0 for a call that passes a failed hook, 2
    for any other (which blocks a tool call or a stop).
INVARIANTS: Imports only the standard library before the gates; each PreToolUse call is decided
    by exactly one handler; the gates' failure to load is never answered more openly than a
    gate's own failure would be.
ASSUMES: settings.json registers `Skill|SubagentHandback` with `--fails-open` and no
    `onFailure`, and `^(?!(?:Skill|SubagentHandback)$)` (every other tool) with `--fails-closed`
    and `onFailure: "block"`. The hooks reference (code.claude.com/docs/en/hooks, read
    2026-12-20) runs every matching handler, so the two matchers must not overlap: an exact
    list is compared by name, and a matcher with other characters is an unanchored JavaScript
    regular expression.
EXCLUDES: Every gate (`claude_hook`); the closed answer and the anomaly row (`hook_failures`);
    the launcher's own failures (`.claude/hooks/code-commander.sh`).
DEPENDS_ON: `claude_hook`, `hook_failures` and `host_events`, each imported only inside the
    failure path.
SOURCE_OF_TRUTH: ADR-CCTF-CC-TEST-FLOW ruling 3; CODE_COMMANDER_CONTRACT_V3.2.md Appendix A rows
    "Competing user-level skills" and "Fail-closed run hooks".
"""

from __future__ import annotations

import json
import sys

FAILS_OPEN_FLAG = "--fails-open"
FAILS_CLOSED_FLAG = "--fails-closed"
# The tools the `--fails-open` handler serves; its settings.json matcher names the same tools.
OPEN_HANDLER_TOOLS = frozenset({"Skill", "SubagentHandback"})
# Upstream superpowers skills that would compete with the run's own control (§3.7). Gated by
# `claude_hook` during a run only, so they stay available to ordinary sessions; see Appendix A.
COMPETING_SKILLS = frozenset({
    "systematic-debugging",
    "test-driven-development",
    "executing-plans",
    "subagent-driven-development",
    "writing-plans",
    "using-superpowers",
})
ANOMALY = "CODE_COMMANDER_HOOK_ANOMALY"
BLOCKING_EXIT = 2  # blocks PreToolUse and Stop; Claude Code ignores any other non-zero exit


def passes_failed_hook(tool: str, skill: str) -> bool:
    """A hand-back (never stranded) and a competing skill pass a hook that cannot decide."""
    return tool == "SubagentHandback" or (tool == "Skill" and skill in COMPETING_SKILLS)


def main(argv: list[str]) -> int:
    raw = sys.stdin.buffer.read()
    facts = _call_facts(raw)
    if not _served(argv, facts):
        return 0
    try:
        from tools.code_commander import claude_hook  # the gates load inside the failure path
    except Exception as error:  # noqa: BLE001 - any load failure is answered closed (ruling 3)
        return _unloaded(raw, facts, error)
    return claude_hook.main(raw)


def _call_facts(raw: bytes) -> tuple[str, str, str] | None:
    """Return the event name, tool and skill, or None for an event that is not readable."""
    try:
        event = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(event, dict):
        return None
    tool_input = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    return (str(event.get("hook_event_name") or ""), str(event.get("tool_name") or ""),
            str(tool_input.get("skill") or ""))


def _served(argv: list[str], facts: tuple[str, str, str] | None) -> bool:
    """Return whether this handler decides the event: each PreToolUse call has one handler."""
    open_call = facts is not None and facts[0] == "PreToolUse" and facts[1] in OPEN_HANDLER_TOOLS
    if FAILS_OPEN_FLAG in argv:
        return open_call
    if FAILS_CLOSED_FLAG in argv:
        return not open_call
    return True


def _unloaded(raw: bytes, facts: tuple[str, str, str] | None, error: Exception) -> int:
    """Answer an event whose gates cannot load, through `hook_failures` when it loads."""
    passes = facts is not None and passes_failed_hook(facts[1], facts[2])
    try:
        from tools.code_commander import hook_failures
        from tools.code_commander.host_events import read_event

        event = read_event(raw)
    except Exception as failure:  # noqa: BLE001 - the failure path itself cannot load
        print(f"{ANOMALY}: {type(error).__name__}: {error}; then {type(failure).__name__}: "
              f"{failure}", file=sys.stderr)
        return 0 if passes else BLOCKING_EXIT
    return hook_failures.fail(event, error, fails_open=passes)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
