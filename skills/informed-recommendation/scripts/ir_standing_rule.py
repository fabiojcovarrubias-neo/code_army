"""Whether a drift check may close without the user's reply, and the evidence of it.

INTENT: Let a check go on without the user where their rule already answers it, and never on an
    audit that did not pass or on words nobody can show to be theirs.
OWNS: What the last audit of a task says; which task file may go ahead (`settling_file`);
    whether advice may close a check; whether the plan is still the one reported; what of a
    rule's source was checked.
INPUTS: The run folder's task files (`ANSWERS`, `ADVICE_ANSWERS`) and their audits; the user's
    messages.
OUTPUTS: A reason to refuse, or the record the close keeps. Nothing is written.
INVARIANTS: Anything but a last line `VERDICT: PASS`, in an audit no older than its file, on a
    file no older than those it answers, is not a pass. What could not be checked is
    named in the record.
EXCLUDES: Judging whether the rule covers the fix, or whether a later message limits it: the
    session does, and the record says so.
DEPENDS_ON: The standard library; ir_messages.py beside it (which messages are the user's).
SOURCE_OF_TRUTH: SKILL.md "Flow" and "Standing rule": a fix a standing rule covers goes ahead unless
    it changes the contract or makes a critical trade-off; then a pair looks for a solution first,
    and only without one does the user decide.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ir_messages import OwnMessage

MAX_ROUNDS = 3  # of a pair (SKILL.md "Pairs")
WITHIN_CONTRACT = "FIX: WITHIN_THE_CONTRACT"  # first lines of the task files (tasks.md)
SOLUTION_FOUND = "SOLUTION: FOUND"
NO_MAJOR_DRIFT = "DRIFT: NONE_MAJOR"  # second lines of drift.md
MAJOR_DRIFT = "DRIFT: CRITICAL_OR_MAJOR"
VERDICTS = {"VERDICT: PASS": "PASS", "VERDICT: REVISE": "REVISE"}
ANSWERS = {"drift": (), "correction": ("drift",), "solution": ("drift", "correction")}
ADVICE_ANSWERS = {"next_step": ("drift",), "research": ("drift", "next_step"),
                  "reasoning": ("drift", "next_step", "research")}
START_AGAIN = ("a report is written once and comes after its pairs, so start again with "
               "`init --replace`, or wait for the user's reply")
AUTHOR, WORDS, NOT_LIMITED = "author", "exact words", "no later message limits it"


class RuleRefused(Exception):
    """The run cannot be closed as asked; the message says what is missing."""


@dataclass(frozen=True)
class Audit:
    """The last audit of a task: PASS and REVISE are its words, any other verdict is ours."""

    round: int
    verdict: str

    @property
    def passed(self) -> bool:
        return self.verdict == "PASS"

    @property
    def needs_another_round(self) -> bool:
        return not self.passed and self.round < MAX_ROUNDS


# ---------------------------------------------------------------- the fix


def last_audit(run_dir: Path, task: str) -> Audit:
    rounds = {int(path.stem.rsplit("_", 1)[1]): path
              for path in run_dir.glob(f"{task}_audit_*.md")
              if path.stem.rsplit("_", 1)[1].isdecimal()}
    if not rounds:
        return Audit(0, "MISSING")
    number = max(rounds)
    judged = run_dir / f"{task}.md"  # written by agents, so a wrong encoding must not stop a close
    if (not judged.is_file() or judged.stat().st_mtime > rounds[number].stat().st_mtime
            or answers_older_file(run_dir, task)):
        return Audit(number, "OUTDATED")
    lines = rounds[number].read_text(encoding="utf-8", errors="replace").split("\n")
    ending = next((line.strip() for line in reversed(lines) if line.strip()), "")
    return Audit(number, VERDICTS.get(ending, "UNREADABLE"))


def audit_results(run_dir: Path) -> dict[str, dict]:
    """The true last audit of each task that has one, for the close record."""
    audits = {task: last_audit(run_dir, task) for task in (*ANSWERS, *ADVICE_ANSWERS)}
    return {task: {"round": audit.round, "verdict": audit.verdict}
            for task, audit in audits.items() if audit.round}


def settling_file(run_dir: Path) -> str:
    """The task file whose course of action may go ahead; raises RuleRefused when none may."""
    drift = last_audit(run_dir, "drift")
    if drift.needs_another_round:
        raise RuleRefused(another_round("drift", drift))
    correction = last_audit(run_dir, "correction")
    if correction.needs_another_round:
        raise RuleRefused(another_round("correction", correction))
    within = correction.passed and header(run_dir, "correction")[0] == WITHIN_CONTRACT
    if within and drift.passed:
        return "correction.md"
    solution = last_audit(run_dir, "solution")
    if solution.round == 0:
        raise RuleRefused("the fix changes the contract or makes a critical trade-off, or it or "
                          "the drift finding never passed its audit, and the `solution` pair has "
                          f"not run; {START_AGAIN}")
    if solution.needs_another_round:
        raise RuleRefused(another_round("solution", solution))
    if solution.passed and header(run_dir, "solution")[0] == SOLUTION_FOUND:
        return "solution.md"
    raise RuleRefused("the `solution` pair has no acceptable solution that passed its audit; "
                      "this waits for the user")


def refuse_unaudited_advice(run_dir: Path) -> None:
    """Advice closes a check without the user, so only an audited `NONE_MAJOR` allows it."""
    drift = last_audit(run_dir, "drift")
    if not drift.passed:
        raise RuleRefused(f"the last audit of drift.md is {drift.verdict}, not PASS; "
                          f"run round {drift.round + 1} of the `drift` pair first")
    verdict = header(run_dir, "drift")[1:]
    if verdict == [MAJOR_DRIFT]:
        raise RuleRefused("drift.md found a major drift; report it with `--branch drift`")
    if verdict != [NO_MAJOR_DRIFT]:
        raise RuleRefused(f"the second line of drift.md is neither `{NO_MAJOR_DRIFT}` nor "
                          f"`{MAJOR_DRIFT}`; run round {drift.round + 1} of the `drift` pair "
                          "to correct it")


def answers_older_file(run_dir: Path, task: str) -> bool:
    """Whether a file this task answers was rewritten after the task's own file."""
    written = run_dir / f"{task}.md"
    answered = [run_dir / f"{name}.md" for name in {**ANSWERS, **ADVICE_ANSWERS}[task]]
    return written.is_file() and any(path.is_file() and path.stat().st_mtime
                                     > written.stat().st_mtime for path in answered)


def another_round(task: str, audit: Audit) -> str:
    return (f"the last audit of {task}.md is {audit.verdict}, not PASS, and round "
            f"{audit.round + 1} of the `{task}` pair has not run; {START_AGAIN}")


def written_since(run_dir: Path, moment: float) -> str:
    """The task files written after `moment`, for a refusal; empty when there are none."""
    return " and ".join(f"{task}.md" for task in ANSWERS if (run_dir / f"{task}.md").is_file()
                        and (run_dir / f"{task}.md").stat().st_mtime > moment)


def refuse_another_plan(run_dir: Path, reported_at: datetime) -> None:
    """Neither a rule nor a yes covers a plan the user was not told of."""
    if changed := written_since(run_dir, reported_at.timestamp()):
        raise RuleRefused(f"{changed} was written after the report, so the user was told of "
                          "another plan; start again with `init --replace` and report it")


def header(run_dir: Path, task: str) -> list[str]:
    """The first two lines of a task file, where its verdict stands."""
    text = (run_dir / f"{task}.md").read_text(encoding="utf-8", errors="replace")
    return [line.strip() for line in text.split("\n")[:2]]


# ---------------------------------------------------------------- the rule's source


def quoted_message(messages: list[OwnMessage], message_id: str) -> OwnMessage:
    """The user's message with that id as last delivered, when all its words are theirs."""
    message = next((message for message in reversed(messages) if message.id == message_id), None)
    if message is None:
        known = "\n".join(f"[{message.id}] {one_line(message.text)[:60]}" for message in messages)
        raise RuleRefused(f"no message of the user with the id {message_id} is in this session; "
                          f"theirs are:\n{known}")
    if message.mixed:
        raise RuleRefused(f"{message_id} also quotes other authors, so its words cannot be shown "
                          "to be the user's")
    return message


def ids_once_read(messages: list[OwnMessage], read_to: str | None) -> list[str]:
    """The ids of the user's messages that may limit the rule or answer the report, oldest first;
    refused until the session has read them up to the newest."""
    by_id = {message.id: message for message in messages}
    later = sorted(by_id.values(), key=lambda message: message.sent_at)
    if later and read_to != later[-1].id:
        shown = "\n".join(f"[{message.id}] {message.text.strip()}" for message in later)
        raise RuleRefused("the user wrote later messages. If one answers the report, use "
                          "`close --reply <its id>`; if none does or limits the rule, repeat this. "
                          f"Add --read-to {later[-1].id} :\n{shown}")
    return [message.id for message in later]


def message_source(messages: list[OwnMessage], since_report: list[OwnMessage], rule: str,
                   message_id: str, read_to: str | None) -> dict:
    """The source of a rule quoted from the user's message, with what was checked of it."""
    quoted = quoted_message(messages, message_id)
    if one_line(rule) not in one_line(quoted.text):
        raise RuleRefused(f"--rule is not in the exact words of the message {message_id}")
    after_rule = [message for message in messages if message.sent_at >= quoted.sent_at]
    later = ids_once_read([message for message in after_rule + since_report
                           if message.id != quoted.id], read_to)
    checked, not_checked = [AUTHOR, WORDS], []
    (not_checked if later else checked).append(NOT_LIMITED)
    return {"read_in": message_id, "message_text": quoted.text, "checked": checked,
            "not_checked": not_checked, "later_messages": later}


def unchecked_source(place: str, since_report: list[OwnMessage], read_to: str | None) -> dict:
    """The source of a rule read where no script can check it, such as the project instructions."""
    if not place.strip():
        raise RuleRefused("--read-in needs the place the rule was read in")
    return {"read_in": place, "checked": [], "not_checked": [AUTHOR, WORDS, NOT_LIMITED],
            "later_messages": ids_once_read(since_report, read_to)}


def one_line(text: str) -> str:
    return " ".join(text.split())
