"""The slice auditor's final report as Claude Code's two hooks bring it, and one call of the hook.

INTENT: Give each verdict reader test a report, the event that carries it and the hook's whole
    answer, so that the test states only what must be recorded and said.
OWNS: The events built on the recorded ones (`tests/fixtures/code_commander/host_events/`, taken
    from a live cc-slice-auditor; their `cwd`, session and agent id were left out when they were
    stored, and their message is a draft's, so each test gives its own); the run under audit.
EXCLUDES: Plans and records as such (plan_files.py); what must be recorded (the tests).
SOURCE_OF_TRUTH: cc-slicing/plan_gate.md §6 (the report), PG-23 to 31.
"""

from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from plan_files import RECORD_FILE, Project, sound_plan

from tools.code_commander.plan_gate import record_audit_report

EVENTS = Path(__file__).resolve().parents[2] / "fixtures" / "code_commander" / "host_events"
HOOKS = {"handback": "PreToolUse-SubagentHandback-cc-slice-auditor-auto.json",
         "stop": "SubagentStop-cc-slice-auditor-default.json",
         "stop-auto-mode": "SubagentStop-cc-slice-auditor-auto.json"}
AUDITOR = "cc-slice-auditor"
ACCEPTED = "RUN: r1\nVERDICT: ACCEPTED\n"
REJECTED = "RUN: r1\nVERDICT: REJECTED\nDEFECT: size | S2 | FR-2 | 600 lines\n"
REASONS = ["y", " x\n", "", "y"]  # recorded as they are: order, spacing, blank and repeated ones
MISSING = "<missing>"  # in place of a field's value: the event lacks the field


def recorded_event(hook: str) -> dict:
    """The event as it was recorded from the live auditor."""
    return json.loads((EVENTS / HOOKS[hook]).read_text(encoding="utf-8"))


def report_event(hook: str, report: object, cwd: object, agent_type: object = AUDITOR) -> dict:
    """The recorded event of `hook` with this report, folder and agent type."""
    event = {**recorded_event(hook), "session_id": "s-1", "agent_id": "a-1",
             "cwd": str(cwd) if isinstance(cwd, Path) else cwd, "agent_type": agent_type}
    if hook == "handback":
        event["tool_input"] = {"message": report}
    else:
        event["last_assistant_message"] = report
    return event


def changed(event: dict, field: str, value: object) -> dict:
    """The event with one field changed or missing; the field `report` is the report's text."""
    place = event
    if field == "report" and "tool_input" in event:
        place, field = event["tool_input"], "message"
    elif field == "report":
        field = "last_assistant_message"
    place[field] = value
    if value == MISSING:
        del place[field]
    return event


def under_audit(root: Path, run_name: str = "r1") -> tuple[Project, str]:
    """A checkout whose run has a plan under audit, and that plan's digest."""
    if not (root / ".git").exists():  # a linked worktree has a file there
        (root / ".git").mkdir(parents=True)
    project = Project(root, run_name)
    digest = project.write_plan(sound_plan(REASONS))
    project.write_record(audited=digest)
    return project, digest


def record_of(project: Project) -> dict:
    return json.loads((project.run_folder / RECORD_FILE).read_text(encoding="utf-8"))


def answer_to(raw: bytes) -> tuple[int, str, str]:
    """The hook's return value, what it wrote on standard output and on standard error."""
    out, err = (io.TextIOWrapper(io.BytesIO(), encoding="utf-8", newline="") for _ in "oe")
    with redirect_stdout(out), redirect_stderr(err):
        code = record_audit_report(raw)
    written = []
    for stream in (out, err):
        stream.flush()
        written.append(stream.buffer.getvalue().decode("utf-8"))
    return code, written[0], written[1]


def is_one_line(text: str) -> bool:
    """`text` is one line that says something."""
    return bool(text.strip()) and "\n" not in text.removesuffix("\n").removesuffix("\r")
