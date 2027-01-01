"""Host event facts read from real Claude Code captures (2.1.345, 2026-12-20).

The fixtures in `tests/fixtures/code_commander/host_events/` are hook stdin captured live with
session ids and paths removed. A command counts as succeeded only on a PostToolUse whose
response has the captured success shape; every other shape is not succeeded (fail closed).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.code_commander.host_events import read_event

CAPTURES = Path(__file__).resolve().parents[1] / "fixtures" / "code_commander" / "host_events"


def captured(name: str) -> dict:
    return json.loads((CAPTURES / f"{name}.json").read_text(encoding="utf-8"))


def outcome_of(event: dict):
    return read_event(json.dumps(event).encode("utf-8")).outcome


@pytest.mark.parametrize("name, command", [
    ("PostToolUse-Bash-echo-probe", "echo probe"),
    ("PostToolUse-PowerShell-Write-Output-probe", "Write-Output probe")])
def test_a_captured_successful_command_succeeded(name: str, command: str) -> None:
    outcome = outcome_of(captured(name))
    assert outcome.succeeded and outcome.command == command and outcome.exit_code == 0


@pytest.mark.parametrize("name, code", [("PostToolUseFailure-Bash-exit-3", 3),
                                        ("PostToolUseFailure-PowerShell-Write-Output-probe", 4)])
def test_a_captured_failure_did_not_succeed_and_reports_its_exit_code(name: str, code: int) -> None:
    outcome = outcome_of(captured(name))
    assert not outcome.succeeded and outcome.exit_code == code


def test_a_failure_whose_error_names_no_exit_code_did_not_succeed() -> None:
    event = captured("PostToolUseFailure-Bash-exit-3")
    event["error"] = "Command could not be started"
    outcome = outcome_of(event)
    assert not outcome.succeeded and outcome.exit_code is None


@pytest.mark.parametrize("response", [
    "Exit code 1\nfailed",  # the docs' one sentence on a failed call's string response
    {"backgroundTaskId": "x"},  # a background launch: nothing has run yet
    {"stdout": "probe", "stderr": "", "interrupted": True, "isImage": False},
    {"stdout": "probe", "stderr": "", "interrupted": False},  # isImage missing
    {"stdout": "probe", "stderr": "", "interrupted": False, "isImage": False, "exit_code": 0},
    {"stdout": 1, "stderr": "", "interrupted": False, "isImage": False},
    None, [], {}])
def test_any_other_post_tool_use_shape_did_not_succeed(response) -> None:
    event = captured("PostToolUse-Bash-echo-probe")
    event["tool_response"] = response
    assert not outcome_of(event).succeeded


def test_a_powershell_call_runs_a_command_as_bash_does() -> None:
    event = captured("PreToolUse-PowerShell-Write-Output-probe")
    call = read_event(json.dumps(event).encode("utf-8")).call
    assert call.runs_command and call.command == "Write-Output probe"
