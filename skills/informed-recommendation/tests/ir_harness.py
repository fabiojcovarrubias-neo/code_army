"""Drives the real CLI entry point `ir_run.main` for the informed-recommendation tests.

Hook events are shaped as Claude Code sends them (session_id, transcript_path, cwd,
hook_event_name, tool_name, tool_input) on stdin, and messages as it writes them to transcripts.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import ir_run  # noqa: E402

SESSION = "session-a"
OTHER_SESSION = "session-b"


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


def open_transcript(project: Path, session: str = SESSION, transcript: str = "t.jsonl") -> None:
    """The user's earlier request, then the Bash call that lets the run record the transcript."""
    receive(project, prompt_from(HUMAN), session, transcript, minutes=-5)
    hook(project, "PreToolUse", session=session, transcript=project / transcript,
         tool_name="Bash", tool_input={"command": "ls"})


def started(project: Path) -> Path:
    code, out = cli("init")
    assert code == 0, out
    open_transcript(project)
    return Path(json.loads(pointer(project).read_text())["run_dir"])


HUMAN = {"kind": "human"}


def minutes_from_now(minutes: int) -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=minutes)


def receive(project: Path, message: dict, session: str = SESSION, transcript: str = "t.jsonl",
            minutes: int = 1) -> None:
    """Add a message to the session's transcript, as Claude Code writes the ones it delivers."""
    line = {"sessionId": session, "uuid": str(uuid4()),
            "timestamp": minutes_from_now(minutes).isoformat(), **message}
    with (project / transcript).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(line) + "\n")


def prompt_from(origin: dict | None, **fields) -> dict:
    return {"type": "user", "origin": origin, "message": {"role": "user", "content": "yes"},
            **fields}


def relay_of(*messages: tuple[str, str, int], author: str = "user", note: str = "Go on.") -> dict:
    """A coordinator's relay as the server writes it: each (id, text, minutes from now) quoted from
    `author`, then the coordinator's own note. The server indents every quoted line and escapes
    `<`, `>` and `&`; the note is left raw here, so that its indent alone must keep it apart."""
    def indented(text: str) -> str:
        return "\n".join(f"      {line}" for line in text.split("\n"))

    cited = [f'  <cited id="{message_id}" author="{author}" name="U" '
             f'at="{minutes_from_now(minutes):%Y-%m-%dT%H:%M:%SZ}" where="timeline">\n'
             f"{indented(escape(text, quote=False))}\n  </cited>"
             for message_id, text, minutes in messages]
    content = "\n".join(['<relay from="coordinator" session="s">', *cited,
                         f"  <note>\n{indented(note)}\n  </note>", "</relay>"])
    return {"type": "user", "origin": {"kind": "task-notification", "subkind": "projects-relay"},
            "message": {"role": "user", "content": content}}


def awaiting_reply(project: Path) -> Path:
    run_dir = started(project)
    assert cli("report", str(report_file(project, 20)), "--branch", "drift")[0] == 0
    return run_dir


def report_file(project: Path, words: int) -> Path:
    path = project / "draft.md"
    path.write_text(" ".join(["word"] * words), encoding="utf-8")
    return path
