"""Behaviour of the informed-recommendation run state, gate hook and closing rules (ir_run.py)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from ir_harness import (
    HUMAN,
    OTHER_SESSION,
    SESSION,
    as_session,
    awaiting_reply,
    cli,
    denied,
    hook,
    minutes_from_now,
    open_transcript,
    pointer,
    prompt_from,
    receive,
    report_file,
    started,
    state,
    write_call,
)

NO_REPLY = "refused: no reply from the user"
AUTOMATED_ORIGINS = {
    "background task": {"kind": "task-notification", "producer": "session-task"},
    "coordinator relay": {"kind": "task-notification", "subkind": "projects-relay"},
    "subagent": {"kind": "peer", "from": "a1", "name": "general-purpose"},
    "app event": None,
}


# ---------------------------------------------------------------- run lifecycle


def test_init_creates_an_evaluating_run(project):
    run_dir = started(project)
    assert run_dir.parent == project / ".informed_recommendation"
    assert state(project)["phase"] == "evaluating"


def test_second_init_is_refused_while_a_run_is_active(project):
    started(project)
    code, out = cli("init")
    assert code != 0
    assert "active" in out


def test_init_replace_starts_a_new_run(project):
    first = started(project)
    code, _ = cli("init", "--replace")
    assert code == 0
    assert state(project)["phase"] == "evaluating"
    assert json.loads(pointer(project).read_text())["run_dir"] != str(first)


def test_objective_is_recorded(project):
    started(project)
    assert cli("objective", "Ship the booking API")[0] == 0
    assert state(project)["objective"] == "Ship the booking API"


# ---------------------------------------------------------------- sessions


def test_init_without_a_session_id_is_refused(project, monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    code, out = cli("init")
    assert code == 1 and "CLAUDE_CODE_SESSION_ID" in out


def test_first_hook_event_records_the_sessions_transcript(project):
    cli("init")
    hook(project, "PreToolUse", tool_name="Bash", tool_input={"command": "ls"})
    assert json.loads(pointer(project).read_text())["transcript_path"] == str(project / "t.jsonl")


def test_other_session_is_never_gated_and_never_touches_the_run(project):
    started(project)
    code, decision = write_call(project, str(project / "src.py"), session=OTHER_SESSION)
    hook(project, "UserPromptSubmit", session=OTHER_SESSION, transcript=project / "other.jsonl")
    assert code == 0 and not denied(decision)
    assert json.loads(pointer(project).read_text())["transcript_path"] == str(project / "t.jsonl")


def test_two_sessions_run_side_by_side_in_one_folder(project, monkeypatch):
    first = started(project)
    as_session(monkeypatch, OTHER_SESSION)
    code, out = cli("init")
    assert code == 0, out
    open_transcript(project, OTHER_SESSION, "other.jsonl")
    second = Path(json.loads(pointer(project, OTHER_SESSION).read_text())["run_dir"])
    assert second != first
    cli("report", str(report_file(project, 20)), "--branch", "drift")
    receive(project, prompt_from(HUMAN))  # not OTHER_SESSION's reply
    assert cli("close", "--outcome", "approved")[1].startswith(NO_REPLY)
    receive(project, prompt_from(HUMAN), session=OTHER_SESSION, transcript="other.jsonl")
    assert cli("close", "--outcome", "approved")[0] == 0
    assert not denied(write_call(project, str(project / "src.py"), session=OTHER_SESSION)[1])
    assert denied(write_call(project, str(project / "src.py"), session=SESSION)[1])
    as_session(monkeypatch, SESSION)
    assert state(project)["phase"] == "evaluating"


def test_hook_without_active_run_does_nothing(project):
    code, decision = write_call(project, str(project / "src.py"))
    assert code == 0 and decision is None
    assert not (project / ".informed_recommendation").exists()


# ---------------------------------------------------------------- the gate


@pytest.mark.parametrize("tool", ["Edit", "Write", "MultiEdit", "NotebookEdit"])
def test_change_outside_the_run_folder_is_denied_while_evaluating(project, tool):
    started(project)
    assert denied(write_call(project, str(project / "src" / "app.py"), tool=tool)[1])


def test_relative_path_outside_the_run_folder_is_denied(project):
    started(project)
    assert denied(write_call(project, "src/app.py")[1])


def test_writes_inside_the_run_folder_are_allowed(project):
    run_dir = started(project)
    assert not denied(write_call(project, str(run_dir / "drift_1.md"))[1])


def test_lookalike_folder_name_is_not_the_run_folder(project):
    started(project)
    assert denied(write_call(project, str(project / ".informed_recommendation_x" / "a.md"))[1])


def test_bash_is_not_gated(project):
    started(project)
    _, decision = hook(project, "PreToolUse", tool_name="Bash", tool_input={"command": "ls"})
    assert not denied(decision)


def test_change_is_denied_while_awaiting_the_users_reply(project):
    started(project)
    cli("report", str(report_file(project, 20)), "--branch", "drift")
    assert denied(write_call(project, str(project / "src.py"))[1])


# ---------------------------------------------------------------- report and close


def test_report_over_150_words_is_refused(project):
    started(project)
    code, out = cli("report", str(report_file(project, 151)), "--branch", "drift")
    assert code != 0
    assert state(project)["phase"] == "evaluating"


def test_drift_report_waits_for_the_users_reply(project):
    run_dir = started(project)
    assert cli("report", str(report_file(project, 150)), "--branch", "drift")[0] == 0
    assert state(project)["phase"] == "awaiting_reply"
    assert (run_dir / "report.md").is_file()


@pytest.mark.parametrize("outcome", ["approved", "other_plan", "wait"])
def test_close_before_the_user_replied_is_refused(project, outcome):
    started(project)
    cli("report", str(report_file(project, 20)), "--branch", "drift")
    code, out = cli("close", "--outcome", outcome)
    assert code == 1 and out.startswith(NO_REPLY)
    assert denied(write_call(project, str(project / "src.py"))[1])


def test_prompt_before_the_report_does_not_count_as_a_reply(project):
    started(project)
    receive(project, prompt_from(HUMAN), minutes=-1)
    cli("report", str(report_file(project, 20)), "--branch", "drift")
    assert cli("close", "--outcome", "approved")[1].startswith(NO_REPLY)


def test_message_sent_before_the_report_and_delivered_after_it_is_not_a_reply(project):
    awaiting_reply(project)
    sent_at_ms = int(minutes_from_now(-1).timestamp() * 1000)
    receive(project, prompt_from(HUMAN, sentAtMs=sent_at_ms))
    assert cli("close", "--outcome", "approved")[1].startswith(NO_REPLY)


@pytest.mark.parametrize("origin", AUTOMATED_ORIGINS.values(), ids=AUTOMATED_ORIGINS.keys())
def test_automated_message_is_not_a_reply(project, origin):
    awaiting_reply(project)
    receive(project, prompt_from(origin))
    code, out = cli("close", "--outcome", "approved")
    assert code == 1 and out.startswith(NO_REPLY)
    assert denied(write_call(project, str(project / "src.py"))[1])


@pytest.mark.parametrize("outcome", ["approved", "other_plan", "wait"])
def test_close_after_the_users_reply_lifts_the_gate(project, outcome):
    run_dir = awaiting_reply(project)
    receive(project, prompt_from(HUMAN))
    assert cli("close", "--outcome", outcome)[0] == 0
    closed = json.loads((run_dir / "state.json").read_text())
    assert (closed["phase"], closed["outcome"]) == ("closed", outcome)
    assert not denied(write_call(project, str(project / "src.py"))[1])


def test_message_the_user_sends_while_claude_works_is_a_reply(project):
    awaiting_reply(project)
    receive(project, {"type": "attachment", "attachment": {
        "type": "queued_command", "prompt": "yes", "origin": HUMAN}})
    assert cli("close", "--outcome", "approved")[0] == 0


def test_reply_from_another_session_does_not_count(project):
    awaiting_reply(project)
    receive(project, prompt_from(HUMAN), session=OTHER_SESSION, transcript="other.jsonl")
    assert cli("close", "--outcome", "approved")[1].startswith(NO_REPLY)


# ---------------------------------------------------------------- audit fixes (CP1 findings)


def test_gate_holds_after_the_session_changes_directory(project):
    started(project)
    (project / "src").mkdir()
    payload = {"session_id": SESSION, "hook_event_name": "PreToolUse", "cwd": str(project / "src"),
               "transcript_path": str(project / "t.jsonl"), "tool_name": "Write",
               "tool_input": {"file_path": "app.py", "content": "x"}}
    _, out = cli("hook", stdin=json.dumps(payload))
    assert denied(json.loads(out))


def test_reply_counts_after_the_session_changes_directory(project, monkeypatch):
    awaiting_reply(project)
    (project / "src").mkdir()
    receive(project, prompt_from(HUMAN))
    monkeypatch.chdir(project / "src")
    assert cli("close", "--outcome", "approved")[0] == 0


def test_gated_call_is_denied_when_the_active_run_is_unreadable(project):
    run_dir = started(project)
    pointer(project).write_text("{not json", encoding="utf-8")
    assert denied(write_call(project, str(project / "src.py"))[1])
    assert denied(write_call(project, str(run_dir / "drift.md"))[1])


@pytest.mark.parametrize("broken", ["active.json", "state.json"])
def test_init_replace_recovers_from_an_unreadable_run(project, broken):
    run_dir = started(project)
    target = pointer(project) if broken == "active.json" else run_dir / broken
    target.write_text("{not json", encoding="utf-8")
    code, out = cli("init", "--replace")
    assert code == 0, out
    assert state(project)["phase"] == "evaluating"


def test_unreadable_run_is_refused_not_crashed(project):
    run_dir = started(project)
    (run_dir / "state.json").write_text("{not json", encoding="utf-8")
    code, out = cli("status")
    assert code == 1
    assert out.startswith("refused:") and "--replace" in out


def test_gated_call_without_a_session_id_is_denied(project):
    started(project)
    payload = {"hook_event_name": "PreToolUse", "cwd": str(project), "tool_name": "Edit",
               "tool_input": {"file_path": str(project / "src.py")}}
    _, out = cli("hook", stdin=json.dumps(payload))
    assert denied(json.loads(out))


def test_replaced_run_is_closed_as_replaced(project):
    first = started(project)
    cli("init", "--replace")
    closed = json.loads((first / "state.json").read_text())
    assert (closed["phase"], closed["outcome"]) == ("closed", "replaced")


@pytest.mark.parametrize("tool, tool_input", [
    ("PowerShell", {"command": "Get-ChildItem"}),
    ("Read", {"file_path": "src/app.py"}),
])
def test_tools_that_do_not_edit_files_are_not_gated(project, tool, tool_input):
    started(project)
    _, decision = hook(project, "PreToolUse", tool_name=tool, tool_input=tool_input)
    assert not denied(decision)
