"""use-code-army's only hook: the interview comes before the design.

INTENT: Keep the two skills in order. designing-c4-architecture is loaded with the Skill tool only
    after the capturing-architecture-intent run is DONE, so the design always starts from a
    finished interview.
OWNS: The order of the two skills (a PreToolUse hook on the Skill tool).
INPUTS: The PreToolUse event on stdin; the interview's current run, named by
    `<project>/.specs/architecture/.intent_current`, and its `state.json` phase (the project is
    `CLAUDE_PROJECT_DIR`, else the working directory, as the interview skill takes it).
OUTPUTS: A PreToolUse deny with the reason on stdout when the design skill is loaded too early;
    nothing otherwise.
INVARIANTS: Refuses only the design skill's load. Fails closed: a design load whose interview
    state it cannot read is refused. Every other skill and tool passes untouched.
EXCLUDES: Every hook, gate and check of the skills it calls (each skill owns its own); importing
    their code.
SOURCE_OF_TRUTH: use-code-army SKILL.md, Run steps 1-2; the owner's rule of 2026-12-06 that this
    skill's only hooks enforce the order of the skills it calls.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

DESIGN_SKILL = "designing-c4-architecture"
INTERVIEW_RUNS = Path(".specs/architecture")
CURRENT_RUN = ".intent_current"


def loads_the_design(event: dict) -> bool:
    """Whether the event is the Skill tool loading designing-c4-architecture."""
    tool_input = event.get("tool_input")
    skill = str(tool_input.get("skill", "")) if isinstance(tool_input, dict) else ""
    return event.get("tool_name") == "Skill" and skill.rsplit(":", 1)[-1] == DESIGN_SKILL


def interview_phase() -> tuple[str, str] | None:
    """The interview's current run id and phase; None when no interview has started."""
    runs = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()) / INTERVIEW_RUNS
    if not (runs / CURRENT_RUN).is_file():
        return None
    run_id = (runs / CURRENT_RUN).read_text(encoding="utf-8").strip()
    state = json.loads((runs / run_id / "state.json").read_text(encoding="utf-8"))
    return run_id, state["phase"]


def too_early() -> str | None:
    """Why the design may not start yet; None when the interview run is DONE."""
    try:
        current = interview_phase()
    except (OSError, ValueError, KeyError, TypeError):  # unreadable pointer or state: fail closed
        return "the interview run's state cannot be read; the design starts only after it is DONE"
    if current is None:
        return "no interview run yet; run capturing-architecture-intent to DONE first"
    run_id, phase = current
    if phase != "DONE":
        return f"interview run {run_id} is in phase {phase}; the design starts only after it is DONE"
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except ValueError:  # an unreadable event cannot be shown not to load the design
        event = {"tool_name": "Skill", "tool_input": {"skill": DESIGN_SKILL}}
    reason = too_early() if loads_the_design(event) else None
    if reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": f"use-code-army: {reason}"}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
