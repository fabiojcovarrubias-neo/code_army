"""Behaviour of the informed-recommendation session digest (`ir_run.py digest`)."""

from __future__ import annotations

import json
from pathlib import Path

import ir_run
from ir_harness import (
    SESSION,
    cli,
    hook,
    pointer,
)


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


def test_digest_refuses_an_unreadable_transcript_line(project):
    bound_run_with(project, [entry("user", "hello")])
    transcript = project / "session.jsonl"
    transcript.write_text(transcript.read_text(encoding="utf-8") + '{"type": "us',
                          encoding="utf-8")
    code, out = cli("digest")
    assert code == 1 and out.startswith("refused:")
