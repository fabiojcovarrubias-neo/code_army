"""use-code-army's only hook: designing-c4-architecture loads only after the interview run is DONE.

The interview run is the trial-grocery-list fixture, a real capturing-architecture-intent run left
at DONE; tests move its phase back to show the hook refusing.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shutil
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
RUN_ID = "trial-grocery-list"


def _load_hook():
    spec = importlib.util.spec_from_file_location("code_army_hook", SKILL / "scripts" / "code_army_hook.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


hook = _load_hook()


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A project whose current interview run is the finished fixture run."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    runs = tmp_path / ".specs" / "architecture"
    shutil.copytree(HERE / "fixtures" / RUN_ID, runs / RUN_ID)
    (runs / ".intent_current").write_text(RUN_ID + "\n", encoding="utf-8")
    return tmp_path


def state_file(project: Path) -> Path:
    return project / ".specs" / "architecture" / RUN_ID / "state.json"


def set_phase(project: Path, phase: str) -> None:
    data = json.loads(state_file(project).read_text(encoding="utf-8"))
    data["phase"] = phase
    state_file(project).write_text(json.dumps(data), encoding="utf-8")


def run_hook(event_text: str, monkeypatch) -> dict | None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(event_text))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert hook.main() == 0
    text = out.getvalue().strip()
    return json.loads(text) if text else None


def skill_call(skill: str) -> str:
    return json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Skill", "tool_input": {"skill": skill}})


def refused(reply: dict | None) -> bool:
    return bool(reply) and reply["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_the_fixture_is_a_finished_interview(project):
    assert json.loads(state_file(project).read_text(encoding="utf-8"))["phase"] == "DONE"


@pytest.mark.parametrize("skill", ["designing-c4-architecture", "plugin:designing-c4-architecture"])
def test_the_design_loads_once_the_interview_is_done(project, monkeypatch, skill):
    assert run_hook(skill_call(skill), monkeypatch) is None


@pytest.mark.parametrize("phase", ["INTAKE", "GRILLING", "GCHS", "CONFIRMATION", "BLOCKED"])
def test_the_design_waits_for_an_unfinished_interview(project, monkeypatch, phase):
    set_phase(project, phase)
    reply = run_hook(skill_call("designing-c4-architecture"), monkeypatch)
    assert refused(reply)
    assert phase in reply["hookSpecificOutput"]["permissionDecisionReason"]


def test_the_design_waits_when_no_interview_has_run(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert refused(run_hook(skill_call("designing-c4-architecture"), monkeypatch))


@pytest.mark.parametrize("state", ["not json", "[]", "null", '{"run_id": "trial-grocery-list"}'])
def test_the_design_waits_when_the_interview_state_cannot_be_read(project, monkeypatch, state):
    state_file(project).write_text(state, encoding="utf-8")
    assert refused(run_hook(skill_call("designing-c4-architecture"), monkeypatch))


def test_the_design_waits_when_the_current_run_pointer_cannot_be_read(project, monkeypatch):
    (project / ".specs" / "architecture" / ".intent_current").write_bytes(b"\xff\xfe\xfa")
    assert refused(run_hook(skill_call("designing-c4-architecture"), monkeypatch))


def test_an_unreadable_event_is_treated_as_a_design_load(project, monkeypatch):
    set_phase(project, "GRILLING")
    assert refused(run_hook("not json", monkeypatch))


@pytest.mark.parametrize("event", [
    skill_call("capturing-architecture-intent"), skill_call("distilling-goals"),
    json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {"file_path": "x.md"}}),
    json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Skill", "tool_input": "designing-c4-architecture"}),
])
def test_every_other_skill_and_tool_passes(project, monkeypatch, event):
    set_phase(project, "GRILLING")
    assert run_hook(event, monkeypatch) is None


def test_the_order_hook_is_the_only_hook_use_code_army_declares():
    front = (SKILL / "SKILL.md").read_text(encoding="utf-8").split("\n---", 1)[0]
    lines = front.split("hooks:", 1)[1].splitlines()
    events = [ln.strip()[:-1] for ln in lines if ln.startswith("  ") and not ln.startswith("   ")]
    assert events == ["PreToolUse"]
    assert '- matcher: "Skill"' in front and front.count("command:") == 1
    assert "scripts/code_army_hook.py" in front


def test_the_hook_imports_no_other_skill():
    source = (SKILL / "scripts" / "code_army_hook.py").read_text(encoding="utf-8")
    imports = [ln for ln in source.splitlines() if ln.startswith(("import ", "from "))]
    assert {ln.split()[1] for ln in imports} <= {"__future__", "json", "os", "sys", "pathlib"}
