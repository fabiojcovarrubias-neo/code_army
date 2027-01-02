"""Run state, session digest and hook of the informed-recommendation skill.

INTENT: Give the skill's coordinator a run folder, a readable digest of the session it judges,
    and one gate: no change outside the run folder until the user has answered the report or
    a standing rule of theirs lets the fix go ahead.
OWNS: `<project>/.informed_recommendation/` (`active/<session id>.json` and each run's
    state.json, session_digest.md and report.md); the 150-word report limit; the rule that a
    drift run closes only after the user's own message that came after the report, or under a
    standing rule recorded with its words.
INPUTS: CLI arguments and `CLAUDE_CODE_SESSION_ID` from the coordinator's Bash call; hook
    events (PreToolUse) as JSON on stdin; the session transcript (JSONL) named by the hook's
    `transcript_path`.
OUTPUTS: run files; one-line CLI results; PreToolUse deny decisions.
INVARIANTS: at most one active run per session and project folder, so sessions run side by
    side; a command or hook acts only on its own session's run; while a run is active a gated
    call is denied when its state cannot be read (fail closed); the transcript is only read;
    an automated message is never taken for the user's reply, and a standing rule never
    overrides a reply; every run closed on a report keeps the true result of its last audits.
EXCLUDES: judging drift or recommending (the ir-evaluator and ir-auditor agents do that);
    executing the approved course of action; gating Bash or PowerShell edits; judging whether a
    rule's words cover the fix (SKILL.md "Standing rule" tells the coordinator how).
DEPENDS_ON: Python 3.12 standard library; beside it ir_messages.py (which messages are the
    user's) and ir_standing_rule.py (what may close without a reply).
SOURCE_OF_TRUTH: SKILL.md "Flow", "Standing rule" and "The gate"; the owner's diagram
    informed-recommendation.drawio, except the standing rule (ir_standing_rule.py).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = str(Path(__file__).resolve().parent)
if SCRIPTS not in sys.path:  # `python -I`, as the hook runs, leaves it out
    sys.path.insert(0, SCRIPTS)

from ir_messages import SYSTEM_REMINDER, OwnMessage, own_messages  # noqa: E402  (needs SCRIPTS)
from ir_standing_rule import (  # noqa: E402
    RuleRefused,
    audit_results,
    ids_once_read,
    message_source,
    refuse_another_plan,
    refuse_unaudited_advice,
    settling_file,
    unchecked_source,
    written_since,
)

RUNS_DIR = ".informed_recommendation"
ACTIVE_DIR = "active"
SESSION_ENV = "CLAUDE_CODE_SESSION_ID"  # Claude Code sets it in Bash calls; hooks get session_id
STATE_FILE = "state.json"
REPORT_FILE = "report.md"
DIGEST_FILE = "session_digest.md"
REPORT_MAX_WORDS = 150
ENTRY_MAX_CHARS = 4000
TOOL_ARG_MAX_CHARS = 200
TOOL_ERROR_MAX_CHARS = 500
GATED_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
REPLY_OUTCOMES = ("approved", "other_plan", "wait")
ANSWER_TOOLS = ("AskUserQuestion", "ExitPlanMode")  # their results are the user's own words
TOOL_ARG_KEYS = ("file_path", "notebook_path", "command", "skill", "subagent_type", "pattern",
                 "url", "query", "description")
UNREADABLE_STATE = (KeyError, OSError, json.JSONDecodeError)


class RunError(Exception):
    """A command the run's current state does not allow; reported, never retried."""


# ---------------------------------------------------------------- files


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict) -> None:
    """Replace the file whole, so a hook never reads a half-written state."""
    handle, temp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2)
    os.replace(temp, path)


@dataclass(frozen=True)
class SessionRun:
    """One session's place in a project: its active run is recorded at `pointer`."""

    project: Path
    session: str

    @property
    def pointer(self) -> Path:
        return self.project / RUNS_DIR / ACTIVE_DIR / f"{self.session}.json"


def find_session_run(start: Path, session: str) -> SessionRun:
    """The session's run in the nearest folder at or above `start` that has one, else at `start`.

    The session's working directory follows a Bash `cd`; the run stays where `init` made it.
    """
    for folder in (start, *start.parents):
        if SessionRun(folder, session).pointer.is_file():
            return SessionRun(folder, session)
    return SessionRun(start, session)


def load_active(where: SessionRun) -> dict | None:
    return read_json(where.pointer) if where.pointer.is_file() else None


def require_active(where: SessionRun) -> tuple[dict, Path, dict]:
    active = load_active(where)
    if active is None:
        raise RunError("no active run; start one with `init`")
    run_dir = Path(active["run_dir"])
    return active, run_dir, read_json(run_dir / STATE_FILE)


def close_run(where: SessionRun, run_dir: Path, run_state: dict, outcome: str) -> None:
    write_json(run_dir / STATE_FILE, {**run_state, "phase": "closed", "outcome": outcome})
    where.pointer.unlink()


# ---------------------------------------------------------------- commands


def new_run_dir(project: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir, suffix = project / RUNS_DIR / stamp, 1
    while run_dir.exists():
        suffix += 1
        run_dir = project / RUNS_DIR / f"{stamp}-{suffix}"
    return run_dir


def abandon_active(where: SessionRun) -> None:
    """Close the active run as replaced; an unreadable one is only detached, never repaired."""
    try:
        _, old_dir, old_state = require_active(where)
    except UNREADABLE_STATE:
        where.pointer.unlink()
        return
    close_run(where, old_dir, old_state, "replaced")


def cmd_init(where: SessionRun, args: argparse.Namespace) -> str:
    if where.pointer.is_file():
        if not args.replace:
            raise RunError("this session already has an active run; finish it or pass --replace")
        abandon_active(where)
    run_dir = new_run_dir(where.project)
    run_dir.mkdir(parents=True)
    where.pointer.parent.mkdir(exist_ok=True)
    write_json(run_dir / STATE_FILE, {"phase": "evaluating", "objective": args.objective,
                                      "objective_assumed": False})
    write_json(where.pointer, {"run_dir": str(run_dir), "transcript_path": None})
    return f"run {run_dir}"


def cmd_objective(where: SessionRun, args: argparse.Namespace) -> str:
    _, run_dir, run_state = require_active(where)
    write_json(run_dir / STATE_FILE, {**run_state, "objective": args.text,
                                      "objective_assumed": args.assumed})
    return "objective recorded"


def accepted_draft(run_dir: Path, args: argparse.Namespace) -> str:
    """The draft's text; refuses one that is too long or, for a drift report, out of date."""
    draft = Path(args.file)
    changed = written_since(run_dir, draft.stat().st_mtime)
    if args.branch == "drift" and changed:
        raise RunError(f"{changed} was written after the draft; write the draft again from it")
    text = draft.read_text(encoding="utf-8")
    words = len(text.split())
    if words > REPORT_MAX_WORDS:
        raise RunError(f"report has {words} words; the limit is {REPORT_MAX_WORDS}")
    return text


def cmd_report(where: SessionRun, args: argparse.Namespace) -> str:
    _, run_dir, run_state = require_active(where)
    if run_state["phase"] != "evaluating":
        raise RunError(f"the run is {run_state['phase']}; a report is written once")
    if args.branch == "advice":
        refuse_unaudited_advice(run_dir)
    text = accepted_draft(run_dir, args)
    (run_dir / REPORT_FILE).write_text(text, encoding="utf-8")
    if args.branch == "advice":
        close_run(where, run_dir, {**run_state, "audits": audit_results(run_dir)}, "advice")
        return "report recorded; run closed (advice)"
    write_json(run_dir / STATE_FILE, {**run_state, "phase": "awaiting_reply",
                                      "reported_at": datetime.now(timezone.utc).isoformat()})
    return "report recorded; waiting for the user's reply"


def refuse_after_reply(since_report: list[OwnMessage]) -> None:
    """A relayed message may be about something else; one typed here answers the report."""
    if any(not message.relayed for message in since_report):
        raise RunError("the user has replied to the report; their reply decides, use `close`")


def require_reported(where: SessionRun) -> tuple[dict, Path, dict]:
    active, run_dir, run_state = require_active(where)
    if run_state["phase"] != "awaiting_reply":
        raise RunError(f"the run is {run_state['phase']}; record its drift report first")
    return active, run_dir, run_state


def accepted_replies(since_report: list[OwnMessage], args: argparse.Namespace) -> list[str]:
    """The ids of what the user typed here, or of the relayed message the session names as their
    answer; either way once every relayed message since the report has been read."""
    ids_once_read([message for message in since_report if message.relayed], args.read_to)
    if args.reply is None:
        typed = [message.id for message in since_report if not message.relayed]
        if not typed:
            raise RunError("name the relayed message that answers the report with --reply <id>")
        return typed
    if args.reply not in {message.id for message in since_report}:
        raise RunError(f"no message of the user since the report has the id {args.reply}")
    return [args.reply]


def cmd_close(where: SessionRun, args: argparse.Namespace) -> str:
    active, run_dir, run_state = require_reported(where)
    replies = messages_since_report(active, run_state)
    if not replies:
        raise RunError("no reply from the user to the report yet; automated messages never count")
    accepted = accepted_replies(replies, args)
    if args.outcome == "approved":
        refuse_another_plan(run_dir, reported_at(run_state))
    close_run(where, run_dir, {**run_state, "audits": audit_results(run_dir),
                               "replies": accepted}, args.outcome)
    return f"run closed ({args.outcome})"


def rule_source(active: dict, since_report: list[OwnMessage], args: argparse.Namespace) -> dict:
    if args.message is None:
        return unchecked_source(args.read_in, since_report, args.read_to)
    return message_source(users_messages(active), since_report, args.rule, args.message,
                          args.read_to)


def cmd_standing_rule(where: SessionRun, args: argparse.Namespace) -> str:
    """Close without a reply, keeping the rule's words, their source and why they cover the fix."""
    active, run_dir, run_state = require_reported(where)
    since_report = messages_since_report(active, run_state)
    refuse_after_reply(since_report)
    if not args.rule.strip() or not args.why.strip():
        raise RunError("--rule needs the rule's exact words and --why the reason it applies")
    source = rule_source(active, since_report, args)  # first: it shows an answer to the report
    refuse_another_plan(run_dir, reported_at(run_state))
    settled_by = settling_file(run_dir)
    applied = {"rule": args.rule, "why": args.why, "source": source, "settled_by": settled_by,
               "applied_at": datetime.now().astimezone().isoformat(timespec="seconds")}
    audits = audit_results(run_dir)
    close_run(where, run_dir, {**run_state, "standing_rule": applied, "audits": audits},
              "standing_rule")
    return (f"run closed (standing_rule, {settled_by}); audits {json.dumps(audits)}; "
            f"not checked: {', '.join(source['not_checked']) or 'nothing'}")


def cmd_status(where: SessionRun, args: argparse.Namespace) -> str:
    active, run_dir, run_state = require_active(where)
    return json.dumps({"run_dir": str(run_dir), "session": where.session, **run_state,
                       "transcript_path": active["transcript_path"]})


# ---------------------------------------------------------------- session transcript


def transcript_record(raw: str, number: int) -> dict:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as error:
        raise RunError(f"transcript line {number} is unreadable ({error}); "
                       "it may still be being written, run the command again") from error


def transcript_records(active: dict) -> Iterator[dict]:
    if not active["transcript_path"]:
        raise RunError("the session's transcript is not known yet; the next tool call records it")
    with Path(active["transcript_path"]).open(encoding="utf-8") as stream:
        for number, raw in enumerate(stream, 1):
            if raw.strip():
                yield transcript_record(raw, number)


def users_messages(active: dict) -> list[OwnMessage]:
    try:
        return list(own_messages(transcript_records(active)))
    except ValueError as error:
        raise RunError(f"a message in the transcript has an unreadable time ({error})") from error


def reported_at(run_state: dict) -> datetime:
    return datetime.fromisoformat(run_state["reported_at"])


def messages_since_report(active: dict, run_state: dict) -> list[OwnMessage]:
    return [message for message in users_messages(active)
            if message.sent_at > reported_at(run_state)]


# ---------------------------------------------------------------- session digest


def clipped(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]} … [truncated {len(text) - limit} chars]"


def tool_call_line(block: dict) -> str:
    tool_input = block.get("input") or {}
    args = [f"{key}={tool_input[key]}" for key in TOOL_ARG_KEYS if tool_input.get(key)]
    return f"TOOL {block.get('name')}: " + clipped("; ".join(args), TOOL_ARG_MAX_CHARS)


def result_text(block: dict) -> str:
    content = block.get("content")
    if isinstance(content, list):
        content = " ".join(part.get("text", "") for part in content)
    return str(content or "")


def block_line(role: str, block: dict, answer_ids: set[str]) -> str | None:
    """What one content block contributes to the digest.

    Thinking and ordinary tool output are left out; a tool error and the user's answer to an
    AskUserQuestion or plan approval are kept, since they bear on the objective.
    """
    kind = block.get("type")
    if kind == "text":
        text = SYSTEM_REMINDER.sub("", block.get("text", "")).strip()
        return f"{role}: {clipped(text, ENTRY_MAX_CHARS)}" if text else None
    if kind == "tool_use":
        if block.get("name") in ANSWER_TOOLS:
            answer_ids.add(block.get("id"))
        return tool_call_line(block)
    if kind != "tool_result":
        return None
    if block.get("tool_use_id") in answer_ids:
        return "USER ANSWER: " + clipped(result_text(block), ENTRY_MAX_CHARS)
    if block.get("is_error"):
        return "TOOL ERROR: " + clipped(result_text(block), TOOL_ERROR_MAX_CHARS)
    return None


def entry_lines(record: dict, answer_ids: set[str]) -> list[str]:
    """Digest lines of one transcript line: main-thread user and assistant messages only."""
    if record.get("type") not in ("user", "assistant") or record.get("isMeta") \
            or record.get("isSidechain"):
        return []
    content = (record.get("message") or {}).get("content")
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    role = "COMPACTION SUMMARY" if record.get("isCompactSummary") else record["type"].upper()
    lines = (block_line(role, block, answer_ids) for block in content or [])
    return [line for line in lines if line]


def cmd_digest(where: SessionRun, args: argparse.Namespace) -> str:
    active, run_dir, _ = require_active(where)
    lines, answer_ids = [f"# Session digest\n\ntranscript: {active['transcript_path']}\n"], set()
    for record in transcript_records(active):
        lines += entry_lines(record, answer_ids)
    numbered = [lines[0], *(f"[{n}] {line}" for n, line in enumerate(lines[1:], 1))]
    (run_dir / DIGEST_FILE).write_text("\n".join(numbered) + "\n", encoding="utf-8")
    return f"digest {run_dir / DIGEST_FILE} ({len(numbered) - 1} entries)"


# ---------------------------------------------------------------- hook


def is_inside(path: Path, folder: Path) -> bool:
    return path.resolve().is_relative_to(folder.resolve())


def deny(reason: str) -> dict:
    output = {"hookEventName": "PreToolUse", "permissionDecision": "deny",
              "permissionDecisionReason": f"informed-recommendation: {reason}"}
    return {"hookSpecificOutput": output}


def gate_decision(where: SessionRun, cwd: Path, event: dict) -> dict | None:
    """Deny a file change outside the runs folder while a run is active (SKILL.md "The gate")."""
    if event.get("tool_name") not in GATED_TOOLS:
        return None
    tool_input = event.get("tool_input") or {}
    target = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    if is_inside(cwd / target, where.project / RUNS_DIR):
        return None
    return deny("no change outside .informed_recommendation/ until the user has answered the "
                "report, or a standing rule covers the fix, and the run is closed")


def record_transcript(where: SessionRun, active: dict, event: dict) -> None:
    """Record the session's transcript path, which only hook events carry."""
    if active["transcript_path"] is None:
        write_json(where.pointer, {**active, "transcript_path": event.get("transcript_path")})


def run_hook(event: dict) -> dict | None:
    cwd = Path(event.get("cwd") or ".")
    where = find_session_run(cwd, event["session_id"])
    active = load_active(where)
    if active is None:
        return None
    record_transcript(where, active, event)
    return gate_decision(where, cwd, event)


def cmd_hook() -> str:
    """Fail closed: a gated call is denied when the active run's state cannot be read."""
    event = json.loads(sys.stdin.read())
    try:
        decision = run_hook(event)
    except UNREADABLE_STATE as error:
        if event.get("tool_name") not in GATED_TOOLS:
            raise
        decision = deny(f"the run state could not be read ({error!r}); fix or `init --replace`")
    return json.dumps(decision) if decision else ""


# ---------------------------------------------------------------- entry point


def add_read_to(command: argparse.ArgumentParser) -> None:
    command.add_argument("--read-to", help="id of the user's newest message you have read")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="ir_run.py")
    commands = root.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init")
    init.add_argument("--objective", default=None)
    init.add_argument("--replace", action="store_true")
    init.set_defaults(run=cmd_init)
    objective = commands.add_parser("objective")
    objective.add_argument("text")
    objective.add_argument("--assumed", action="store_true")
    objective.set_defaults(run=cmd_objective)
    report = commands.add_parser("report")
    report.add_argument("file")
    report.add_argument("--branch", choices=("drift", "advice"), required=True)
    report.set_defaults(run=cmd_report)
    close = commands.add_parser("close")
    close.add_argument("--outcome", choices=REPLY_OUTCOMES, required=True)
    close.add_argument("--reply", help="id of the relayed message that answers the report")
    add_read_to(close)
    close.set_defaults(run=cmd_close)
    rule = commands.add_parser("standing-rule")
    rule.add_argument("--rule", required=True)
    rule.add_argument("--why", required=True)
    source = rule.add_mutually_exclusive_group(required=True)
    source.add_argument("--message", help="id of the user's message the rule is quoted from")
    source.add_argument("--read-in", help="any other place the rule was read in")
    add_read_to(rule)
    rule.set_defaults(run=cmd_standing_rule)
    for name, run in (("digest", cmd_digest), ("status", cmd_status)):
        commands.add_parser(name).set_defaults(run=run)
    commands.add_parser("hook").set_defaults(run=None)
    return root


def coordinator_run(args: argparse.Namespace) -> str:
    session = os.environ.get(SESSION_ENV)
    if not session:
        raise RunError(f"{SESSION_ENV} is not set; run IR from a Claude Code Bash call")
    return args.run(find_session_run(Path.cwd(), session), args)


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        result = cmd_hook() if args.command == "hook" else coordinator_run(args)
    except (RunError, RuleRefused) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1
    except UNREADABLE_STATE as error:
        print(f"refused: the run files cannot be read ({error!r}); start over with "
              "`init --replace`", file=sys.stderr)
        return 1
    if result:
        print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
