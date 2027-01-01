"""A drift run judged and waiting, and the messages a rule is quoted from: for both rule suites."""

from __future__ import annotations

import json
import os
from html import escape
from pathlib import Path

from ir_harness import (
    HUMAN,
    cli,
    denied,
    minutes_from_now,
    prompt_from,
    report_file,
    started,
    state,
    write_call,
)

OLD_RULE = "Ask me before every fix that is not small."
OLD, NEW = "cmsg_old", "cmsg_new"
RULE = "Drift fixes may go ahead without my reply as long as they keep the contract"
WHY = "One local edit; no contract clause is touched."
WITHIN = "FIX: WITHIN_THE_CONTRACT"
CHANGES = "FIX: CHANGES_CONTRACT_OR_TRADEOFF"
FOUND = "SOLUTION: FOUND"
NOT_FOUND = "SOLUTION: NOT_FOUND"
PASS, REVISE = "VERDICT: PASS", "VERDICT: REVISE"


def judged(run_dir: Path, task: str, first_line: str, *verdicts: str) -> None:
    """Leave the task file and one audit per verdict, as the pair does."""
    (run_dir / f"{task}.md").write_text(f"{first_line}\n\n1. x\n", encoding="utf-8")
    for number, verdict in enumerate(verdicts, 1):
        (run_dir / f"{task}_audit_{number}.md").write_text(f"# Audit\n\n{verdict}\n",
                                                          encoding="utf-8")


def close_by_rule(*extra: str, rule: str = RULE, why: str = WHY) -> tuple[int, str]:
    source = () if "--message" in extra else ("--read-in", "project instructions")
    return cli("standing-rule", "--rule", rule, "--why", why, *source, *extra)


def closed_state(run_dir: Path) -> dict:
    return json.loads((run_dir / "state.json").read_text(encoding="utf-8"))


def assert_still_waiting(project: Path) -> None:
    assert state(project)["phase"] == "awaiting_reply"
    assert denied(write_call(project, str(project / "src.py"))[1])


def evaluated(project: Path) -> Path:
    """A run whose drift finding passed its audit; its report is not recorded yet."""
    run_dir = started(project)
    judged(run_dir, "drift", "DRIFT: CRITICAL_OR_MAJOR", PASS)
    return run_dir


def record_report(project: Path) -> None:
    """The report waits for the user, once the pairs it rests on have ended."""
    assert cli("report", str(report_file(project, 20)), "--branch", "drift")[0] == 0


def written_later(run_dir: Path, *names: str) -> None:
    """Make every other file older, so that none of these is later than the report."""
    others = [path for path in run_dir.glob("*.md") if path.name not in names]
    earlier = min(path.stat().st_mtime for path in others) - 5
    for path in others:
        os.utime(path, (earlier, earlier))


def ready_to_close(project: Path) -> Path:
    run_dir = evaluated(project)
    judged(run_dir, "correction", WITHIN, PASS)
    record_report(project)
    return run_dir


def source_of(run_dir: Path) -> dict:
    return closed_state(run_dir)["standing_rule"]["source"]


def wake_of(*messages: str) -> dict:
    """A project thread's wake: Claude Code marks it as the user's, whoever else it quotes."""
    body = "\n".join(f"    {message}" for message in messages)
    return prompt_from(HUMAN, uuid="u-wake", message={
        "role": "user", "content": f'<wake reason="mention">\n  <project>\n{body}\n  </project>\n'
                                   "</wake>\n"})


BY_USER = 'from="human" trust="principal"'
BY_AGENT = 'from="agent" trust="relay"'


def wake_message(message_id: str, text: str, minutes: int, sender: str = BY_USER) -> str:
    """The server escapes a message in a wake, and does not indent its later lines."""
    return (f'<message trigger="true" {sender} author-id="u" id="{message_id}" '
            f'sent-at="{minutes_from_now(minutes):%Y-%m-%dT%H:%M:%SZ}">{escape(text)}</message>')


def queued(message: dict) -> dict:
    """The same message as Claude Code records it when it arrives while Claude works."""
    return {"type": "attachment", "uuid": "u-queued", "attachment": {
        "type": "queued_command", "origin": message["origin"],
        "prompt": message["message"]["content"]}}
