"""What one hook event brings of a subagent's final report.

SOURCE_OF_TRUTH: cc-slicing/plan_gate.md PG-23.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from audit_reports import AUDITOR, EVENTS, MISSING, changed, recorded_event, report_event

from tools.code_commander.host_events import HookEventError, final_report

TEXT = " \nRUN: r1\nVERDICT: ACCEPTED \n§ done\n"
WORKTREE = ["main/tree", "main"]


def _checkouts(root: Path) -> None:
    """A main checkout, a linked worktree in it, and a checkout nested in the worktree."""
    (root / "main" / ".git").mkdir(parents=True)
    (root / "main" / "tree" / "src").mkdir(parents=True)
    (root / "main" / "tree" / ".git").write_text("gitdir: ../.git/worktrees/tree\n", "utf-8")
    (root / "main" / "tree" / "nested" / ".git").mkdir(parents=True)
    (root / "outside").mkdir()


@pytest.mark.parametrize("hook", ["handback", "stop"])
@pytest.mark.parametrize(("folder", "field", "value", "expected"), [
    pytest.param("main/tree/src", "session_id", MISSING, (AUDITOR, TEXT, WORKTREE), id="in-tree"),
    pytest.param("main", "session_id", "s-2", (AUDITOR, TEXT, ["main"]), id="at-a-checkout"),
    pytest.param("main/tree/nested", "session_id", "s-2",
                 (AUDITOR, TEXT, ["main/tree/nested", *WORKTREE]), id="nested"),
    pytest.param("main/tree/gone/too", "session_id", "s-2", (AUDITOR, TEXT, WORKTREE),
                 id="cwd-does-not-exist"),
    pytest.param("outside", "session_id", "s-2", (AUDITOR, TEXT, []), id="in-no-checkout"),
    pytest.param("main", "agent_type", "general-purpose", ("general-purpose", TEXT, ["main"]),
                 id="another-agent"),
    pytest.param("main", "agent_type", " cc-slice-auditor\n",
                 (" cc-slice-auditor\n", TEXT, ["main"]), id="agent-with-white-space"),
    pytest.param("main", "agent_type", MISSING, ("", TEXT, ["main"]), id="agent-missing"),
    pytest.param("main", "agent_type", 7, ("", TEXT, ["main"]), id="agent-not-text"),
    pytest.param("main", "report", MISSING, (AUDITOR, "", ["main"]), id="report-missing"),
    pytest.param("main", "report", ["RUN"], (AUDITOR, "", ["main"]), id="report-not-text"),
    pytest.param("main", "cwd", MISSING, (AUDITOR, TEXT, []), id="cwd-missing"),
    pytest.param("main", "cwd", 7, (AUDITOR, TEXT, []), id="cwd-not-text"),
    pytest.param("main", "cwd", "", (AUDITOR, TEXT, []), id="cwd-empty"),
    pytest.param("main", "cwd", "tests", (AUDITOR, TEXT, []), id="cwd-not-absolute"),
    pytest.param("main", "hook_event_name", "PostToolUse", None, id="another-event"),
    pytest.param("main", "hook_event_name", "Stop", None, id="stop-of-the-main-agent"),
    pytest.param("main", "hook_event_name", "subagentstop", None, id="stop-in-another-case"),
    pytest.param("main", "hook_event_name", "pretooluse", None, id="tool-use-in-another-case"),
    pytest.param("main", "hook_event_name", " SubagentStop ", None, id="event-with-white-space"),
])
def test_a_final_report_is_read(tmp_path: Path, hook: str, folder: str, field: str,
                                value: object, expected: tuple | None) -> None:
    _checkouts(tmp_path)
    event = changed(report_event(hook, TEXT, tmp_path / folder), field, value)

    answer = final_report(json.dumps(event).encode("utf-8"))

    if expected is None:
        assert answer is None
    else:
        agent_type, text, checkouts = expected
        assert answer == (agent_type, text, tuple(tmp_path / name for name in checkouts))
        assert type(answer) is tuple


BASH = (EVENTS / "PreToolUse-Bash-echo-probe.json").read_bytes()
AS_RECORDED = [pytest.param(json.dumps(recorded_event(hook)).encode("utf-8"),
                            (AUDITOR, recorded_event("stop")["last_assistant_message"], ()),
                            id=f"recorded-{hook}") for hook in ("handback", "stop")]


def _handback(field: str, value: object) -> bytes:
    return json.dumps(changed(report_event("handback", TEXT, 7), field, value)).encode("utf-8")


def _text_of_the_other_hook(hook: str, other_hook: str) -> bytes:
    """The event of `hook` without its report, but with the field that has the other's."""
    event = changed(report_event(hook, TEXT, 7), "report", MISSING)
    field = "last_assistant_message" if other_hook == "stop" else "tool_input"
    return json.dumps({**event, field: report_event(other_hook, TEXT, 7)[field]}).encode("utf-8")


@pytest.mark.parametrize(("raw", "expected"), [
    *AS_RECORDED,
    pytest.param(BASH, None, id="another-tool"),
    pytest.param(_handback("tool_name", MISSING), None, id="tool-missing"),
    pytest.param(_handback("tool_name", "SubagentHandback2"), None, id="tool-with-more-after"),
    pytest.param(_handback("tool_name", "mcp__x__SubagentHandback"), None,
                 id="tool-with-more-before"),
    pytest.param(_handback("tool_name", "subagenthandback"), None, id="tool-in-another-case"),
    pytest.param(_handback("tool_name", " SubagentHandback "), None, id="tool-with-white-space"),
    pytest.param(_text_of_the_other_hook("stop", "handback"), (AUDITOR, "", ()),
                 id="stop-with-a-handbacks-text"),
    pytest.param(_text_of_the_other_hook("handback", "stop"), (AUDITOR, "", ()),
                 id="handback-with-a-stops-text"),
    pytest.param(_handback("tool_input", MISSING), (AUDITOR, "", ()), id="input-missing"),
    pytest.param(_handback("tool_input", "text"), (AUDITOR, "", ()), id="input-not-an-object"),
    pytest.param(_handback("hook_event_name", ""), None, id="event-name-empty"),
    pytest.param(b"", HookEventError, id="empty"),
    pytest.param(b"{}", HookEventError, id="an-empty-object"),
    pytest.param(b"null", HookEventError, id="null"),
    pytest.param(b"{", HookEventError, id="not-json"),
    pytest.param(b"[" * 100_000, HookEventError, id="nested-too-deep"),  # RecursionError
    pytest.param(b'{"hook_event_name": ' + b"1" * 5000 + b"}", HookEventError,
                 id="event-name-a-very-long-number"),  # ValueError
    pytest.param(BASH.replace(b"PreToolUse", b"PreToolUse\xff", 1), HookEventError,
                 id="not-utf-8"),
    pytest.param(BASH.decode("utf-8").encode("utf-16"), HookEventError, id="utf-16"),
    pytest.param(b'["hook_event_name"]', HookEventError, id="not-an-object"),
    pytest.param(_handback("hook_event_name", MISSING), HookEventError, id="no-event-name"),
    pytest.param(_handback("hook_event_name", None), HookEventError, id="event-name-null"),
    pytest.param(_handback("hook_event_name", 7), HookEventError, id="event-name-not-text"),
])
def test_only_a_readable_event_has_an_answer(raw: bytes, expected: object) -> None:
    if expected is HookEventError:
        with pytest.raises(HookEventError):
            final_report(raw)
    else:
        assert final_report(raw) == expected
