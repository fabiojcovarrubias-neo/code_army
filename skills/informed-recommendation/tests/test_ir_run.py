"""Behaviour of the informed-recommendation run state, gate hook and session digest (ir_run.py).

Every test drives the real CLI entry point `ir_run.main`, with hook events shaped as Claude Code
sends them (session_id, transcript_path, cwd, hook_event_name, tool_name, tool_input) on stdin.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import ir_run  # noqa: E402

SESSION = "session-a"
OTHER_SESSION = "session-b"


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION)
    return tmp_path


def pointer(project: Path, session: str = SESSION) -> Path:
    return project / ".informed_recommendation" / "active" / f"{session}.json"


def as_session(monkeypatch, session: str) -> None:
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", session)


def cli(*args: str, stdin: str = "") -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        old_stdin = sys.stdin
        sys.stdin = io.StringIO(stdin)
        try:
            code = ir_run.main(list(args))
        finally:
            sys.stdin = old_stdin
    return code, out.getvalue()


def hook(project: Path, event: str, session: str = SESSION, transcript: Path | None = None,
         **fields) -> tuple[int, dict | None]:
    payload = {"session_id": session, "hook_event_name": event, "cwd": str(project),
               "transcript_path": str(transcript or project / "t.jsonl"), **fields}
    code, out = cli("hook", stdin=json.dumps(payload))
    return code, (json.loads(out) if out.strip() else None)


def write_call(project: Path, path: str, session: str = SESSION, tool: str = "Write"):
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    return hook(project, "PreToolUse", session=session, tool_name=tool,
                tool_input={key: path, "content": "x"})


def denied(decision: dict | None) -> bool:
    if not decision:
        return False
    output = decision["hookSpecificOutput"]
    return output["hookEventName"] == "PreToolUse" and output["permissionDecision"] == "deny"


def state(project: Path) -> dict:
    active = json.loads(pointer(project).read_text())
    return json.loads((Path(active["run_dir"]) / "state.json").read_text())


def started(project: Path) -> Path:
    code, out = cli("init")
    assert code == 0, out
    hook(project, "UserPromptSubmit", prompt="")  # records SESSION's transcript path
    return Path(json.loads(pointer(project).read_text())["run_dir"])


def report_file(project: Path, words: int) -> Path:
    path = project / "draft.md"
    path.write_text(" ".join(["word"] * words), encoding="utf-8")
    return path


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
    hook(project, "UserPromptSubmit", session=OTHER_SESSION, prompt="")
    second = Path(json.loads(pointer(project, OTHER_SESSION).read_text())["run_dir"])
    assert second != first
    cli("report", str(report_file(project, 20)), "--branch", "drift")
    hook(project, "UserPromptSubmit", session=SESSION, prompt="yes")  # not OTHER_SESSION's reply
    assert cli("close", "--outcome", "approved")[0] != 0
    hook(project, "UserPromptSubmit", session=OTHER_SESSION, prompt="yes")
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


def test_advice_report_closes_the_run_and_lifts_the_gate(project):
    run_dir = started(project)
    assert cli("report", str(report_file(project, 30)), "--branch", "advice")[0] == 0
    assert not pointer(project).exists()
    assert json.loads((run_dir / "state.json").read_text())["phase"] == "closed"
    assert not denied(write_call(project, str(project / "src.py"))[1])


@pytest.mark.parametrize("outcome", ["approved", "other_plan", "wait"])
def test_close_before_the_user_replied_is_refused(project, outcome):
    started(project)
    cli("report", str(report_file(project, 20)), "--branch", "drift")
    code, _ = cli("close", "--outcome", outcome)
    assert code != 0
    assert denied(write_call(project, str(project / "src.py"))[1])


def test_prompt_before_the_report_does_not_count_as_a_reply(project):
    started(project)
    hook(project, "UserPromptSubmit", prompt="the objective is X")
    cli("report", str(report_file(project, 20)), "--branch", "drift")
    assert cli("close", "--outcome", "approved")[0] != 0


@pytest.mark.parametrize("outcome", ["approved", "other_plan", "wait"])
def test_close_after_the_users_reply_lifts_the_gate(project, outcome):
    run_dir = started(project)
    cli("report", str(report_file(project, 20)), "--branch", "drift")
    hook(project, "UserPromptSubmit", prompt="yes")
    assert cli("close", "--outcome", outcome)[0] == 0
    closed = json.loads((run_dir / "state.json").read_text())
    assert (closed["phase"], closed["outcome"]) == ("closed", outcome)
    assert not denied(write_call(project, str(project / "src.py"))[1])


def test_reply_from_another_session_does_not_count(project):
    started(project)
    cli("report", str(report_file(project, 20)), "--branch", "drift")
    hook(project, "UserPromptSubmit", session=OTHER_SESSION, prompt="yes")
    assert cli("close", "--outcome", "approved")[0] != 0


# ---------------------------------------------------------------- session digest


def entry(kind: str, content, **flags) -> dict:
    """One transcript line in the shape Claude Code writes (keys seen in real transcripts)."""
    return {"type": kind, "sessionId": SESSION, "uuid": "u", "parentUuid": None,
            "timestamp": "2026-12-07T10:00:00Z", "isSidechain": False,
            "message": {"role": kind, "content": content}, **flags}


TRANSCRIPT = [
    {"type": "attachment", "sessionId": SESSION, "attachment": {"x": 1}},
    entry("user", "Build the booking API<system-reminder>hidden context</system-reminder>"),
    entry("user", [{"type": "text", "text": "meta note"}], isMeta=True),
    entry("assistant", [{"type": "thinking", "thinking": "private reasoning"}]),
    entry("assistant", [{"type": "text", "text": "I will start with the schema."}]),
    entry("assistant", [{"type": "tool_use", "id": "t1", "name": "Edit",
                         "input": {"file_path": "src/schema.py", "old_string": "a",
                                   "new_string": "b"}}]),
    entry("user", [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]),
    entry("assistant", [{"type": "tool_use", "id": "t2", "name": "Bash",
                         "input": {"command": "pytest -q", "description": "Run tests"}}]),
    entry("user", [{"type": "tool_result", "tool_use_id": "t2", "is_error": True,
                    "content": [{"type": "text", "text": "3 failed"}]}]),
    entry("assistant", [{"type": "text", "text": "side quest"}], isSidechain=True),
    entry("user", "Summary of the earlier conversation", isCompactSummary=True),
    entry("assistant", [{"type": "tool_use", "id": "t3", "name": "AskUserQuestion",
                         "input": {"questions": [{"question": "Which API?"}]}}]),
    entry("user", [{"type": "tool_result", "tool_use_id": "t3",
                    "content": "User answered: the public REST API"}]),
]


def bound_run_with(project: Path, lines: list[dict]) -> tuple[Path, Path]:
    transcript = project / "session.jsonl"
    transcript.write_text("\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")
    cli("init")
    hook(project, "PreToolUse", transcript=transcript, tool_name="Bash",
         tool_input={"command": "ir_run.py digest"})
    return transcript, Path(json.loads(pointer(project).read_text())["run_dir"])


def digest_text(project: Path, lines: list[dict]) -> str:
    _, run_dir = bound_run_with(project, lines)
    code, out = cli("digest")
    assert code == 0, out
    return (run_dir / "session_digest.md").read_text(encoding="utf-8")


def test_digest_is_refused_before_the_run_is_bound(project):
    cli("init")
    code, out = cli("digest")
    assert code != 0
    assert "transcript" in out


def test_digest_keeps_what_the_session_said_and_did(project):
    text = digest_text(project, TRANSCRIPT)
    assert "Build the booking API" in text
    assert "I will start with the schema." in text
    assert "Edit" in text and "src/schema.py" in text
    assert "pytest -q" in text
    assert "3 failed" in text
    assert "Summary of the earlier conversation" in text
    assert "USER ANSWER: User answered: the public REST API" in text


def test_digest_leaves_out_noise(project):
    text = digest_text(project, TRANSCRIPT)
    for absent in ("hidden context", "meta note", "private reasoning", "side quest",
                   "new_string"):
        assert absent not in text, absent
    assert "\nok" not in text  # a successful tool result is not repeated


def test_digest_entries_are_numbered_in_order(project):
    text = digest_text(project, TRANSCRIPT)
    numbers = [int(line[1:line.index("]")]) for line in text.splitlines() if line.startswith("[")]
    assert numbers == list(range(1, len(numbers) + 1))
    assert len(numbers) == 8


def test_digest_truncates_a_long_entry(project):
    long_text = "x" * (ir_run.ENTRY_MAX_CHARS + 500)
    text = digest_text(project, [entry("user", long_text)])
    assert "x" * ir_run.ENTRY_MAX_CHARS in text
    assert "x" * (ir_run.ENTRY_MAX_CHARS + 1) not in text
    assert "truncated 500" in text


def test_digest_never_changes_the_transcript(project):
    transcript, _ = bound_run_with(project, TRANSCRIPT)
    before = transcript.read_bytes()
    cli("digest")
    assert transcript.read_bytes() == before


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
    started(project)
    cli("report", str(report_file(project, 20)), "--branch", "drift")
    (project / "src").mkdir()
    hook(project / "src", "UserPromptSubmit", prompt="yes")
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


def test_digest_refuses_an_unreadable_transcript_line(project):
    bound_run_with(project, [entry("user", "hello")])
    transcript = project / "session.jsonl"
    transcript.write_text(transcript.read_text(encoding="utf-8") + '{"type": "us',
                          encoding="utf-8")
    code, out = cli("digest")
    assert code == 1 and out.startswith("refused:")
