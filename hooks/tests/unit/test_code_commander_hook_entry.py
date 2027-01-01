"""The Code Commander hook's process boundary fails closed, but for the competing-skills gate.

ADR-CCTF-CC-TEST-FLOW ruling 3 and CODE_COMMANDER_CONTRACT_V3.2.md Appendix A: every run hook
but the competing-skills hook fails closed. These tests run the real entry module, and
break the gates' code in a copy of the package to reach the import failures; the launcher's own
answers are in `test_global_hooks_fail_closed.py`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from code_commander_hook_harness import EVENTS, REPO_ROOT, installed_settings

ANOMALY = "CODE_COMMANDER_HOOK_ANOMALY"


def _event(name: str, root: Path, **tool_input) -> dict:
    event = json.loads(json.dumps(EVENTS[name]))
    event["cwd"] = str(root)
    event.pop("agent_id", None)
    event.pop("agent_type", None)
    event.setdefault("tool_input", {}).update(tool_input)
    return event


def _handback(root: Path) -> dict:
    event = _event("pre_skill", root)
    event["tool_name"] = "SubagentHandback"
    event["tool_input"] = {"message": "done"}
    event["agent_id"], event["agent_type"] = "id-cc-implementer", "cc-implementer"
    return event


def _project(tmp_path: Path) -> Path:
    """A checkout with an active run whose ledger the hook can write."""
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    run_dir = root / ".code_commander" / "runs" / "run-1"
    run_dir.mkdir(parents=True)
    (root / ".code_commander" / "current").write_text("run-1", encoding="utf-8")
    (run_dir / "run.json").write_text(json.dumps({
        "run_id": "run-1", "contract": "contract.md", "phase": "CONVERGING",
        "inventory": [], "audit_partitions": ["all"], "question": None, "blocker": None}),
        encoding="utf-8")
    return root


def _ledger_kinds(root: Path) -> list[str]:
    path = root / ".code_commander" / "runs" / "run-1" / "ledger.tsv"
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    return [line.split("\t")[1] for line in lines[1:] if line]


def _entry(event: dict, root: Path, *flags: str, package: Path = REPO_ROOT):
    """Run the entry module as the launcher does, from `package` (a checkout of the code)."""
    return subprocess.run([sys.executable, "-m", "tools.code_commander.hook_entry", *flags],
                          cwd=package, input=json.dumps(event), capture_output=True, text=True,
                          env=dict(os.environ, CLAUDE_PROJECT_DIR=str(root)), check=False)


def _decision(result) -> str | None:
    payload = json.loads(result.stdout) if result.stdout.strip() else {}
    return payload.get("hookSpecificOutput", {}).get("permissionDecision")


def _blocks_stop(result) -> bool:
    return bool(result.stdout.strip()) and json.loads(result.stdout).get("decision") == "block"


def _broken_package(tmp_path: Path, *modules: str) -> Path:
    """A copy of the code whose named modules no longer import (a SyntaxError)."""
    package = tmp_path / "package"
    shutil.copytree(REPO_ROOT / "tools", package / "tools",
                    ignore=shutil.ignore_patterns("__pycache__"))
    for module in modules:
        path = package / "tools" / "code_commander" / f"{module}.py"
        path.write_text(path.read_text(encoding="utf-8") + "\ndef broken(:\n", encoding="utf-8")
    return package


# --- Handlers: the Skill|SubagentHandback handler and every other call ----------------------


def test_each_handler_decides_only_its_own_calls(tmp_path: Path) -> None:
    root = _project(tmp_path)
    coding = _event("pre_skill", root, skill="master-coder-ICAA")  # the coordinator may not code
    assert _decision(_entry(coding, root, "--fails-open")) == "deny"
    skipped = _entry(coding, root, "--fails-closed")
    assert skipped.returncode == 0 and skipped.stdout.strip() == ""
    run_file = root / ".code_commander" / "runs" / "run-1" / "run.json"
    write = _event("pre_write", root, file_path=str(run_file.parent / "ledger.tsv"), content="x")
    assert _decision(_entry(write, root, "--fails-closed")) == "deny"
    assert _entry(write, root, "--fails-open").stdout.strip() == ""


def test_the_open_handler_serves_the_tools_its_matcher_names() -> None:
    from tools.code_commander import hook_entry
    from tools.code_commander.host_events import HANDBACK_TOOL

    settings = installed_settings()
    matchers = {entry["matcher"] for entry in settings["hooks"]["PreToolUse"]
                if "--fails-open" in json.dumps(entry)}
    assert {frozenset(m.split("|")) for m in matchers} == {hook_entry.OPEN_HANDLER_TOOLS}
    assert HANDBACK_TOOL in hook_entry.OPEN_HANDLER_TOOLS


# --- The gates' code does not load ------------------------------------------------------------


def test_a_stop_is_blocked_and_recorded_when_the_gates_cannot_load(tmp_path: Path) -> None:
    root, package = _project(tmp_path), _broken_package(tmp_path, "claude_hook")
    result = _entry(_event("stop", root), root, package=package)
    assert _blocks_stop(result) and ANOMALY in result.stderr
    assert _ledger_kinds(root) == ["hook-anomaly"]


def test_an_event_that_cannot_block_is_recorded_when_the_gates_cannot_load(
        tmp_path: Path) -> None:
    root, package = _project(tmp_path), _broken_package(tmp_path, "claude_hook")
    result = _entry(_event("post_agent_auditor", root), root, package=package)
    assert result.returncode == 0 and ANOMALY in result.stderr
    assert _ledger_kinds(root) == ["hook-anomaly"]


def test_only_competing_skills_and_hand_backs_pass_when_the_gates_cannot_load(
        tmp_path: Path) -> None:
    root, package = _project(tmp_path), _broken_package(tmp_path, "claude_hook")
    competing = _entry(_event("pre_skill", root, skill="test-driven-development"), root,
                       "--fails-open", package=package)
    assert competing.returncode == 0 and _decision(competing) is None
    handback = _entry(_handback(root), root, "--fails-open", package=package)
    assert handback.returncode == 0 and _decision(handback) is None
    coding = _entry(_event("pre_skill", root, skill="master-coder-ICAA"), root, "--fails-open",
                    package=package)
    assert _decision(coding) == "deny"
    bash = _entry(_event("pre_bash_auditor", root, command="ls"), root, "--fails-closed",
                  package=package)
    assert _decision(bash) == "deny"


@pytest.mark.parametrize("flag, competing_exit, stop_exit", [("--fails-open", 0, None),
                                                             ("--fails-closed", None, 2)])
def test_with_no_failure_path_either_the_exit_code_alone_answers(
        tmp_path: Path, flag: str, competing_exit: int | None, stop_exit: int | None) -> None:
    """The run's own modules break too: no ledger row is possible, the exit code still answers."""
    root = _project(tmp_path)
    package = _broken_package(tmp_path, "claude_hook", "run_state")
    if competing_exit is not None:
        event = _event("pre_skill", root, skill="test-driven-development")
        assert _entry(event, root, flag, package=package).returncode == competing_exit
    if stop_exit is not None:
        result = _entry(_event("stop", root), root, flag, package=package)
        assert result.returncode == stop_exit and ANOMALY in result.stderr


# --- Which calls a failed hook lets through ----------------------------------------------------


def test_only_a_skill_call_naming_a_competing_skill_passes_a_failed_hook() -> None:
    from tools.code_commander.hook_entry import passes_failed_hook

    assert passes_failed_hook("Skill", "test-driven-development")
    assert passes_failed_hook("SubagentHandback", "")
    assert not passes_failed_hook("Bash", "test-driven-development")
    assert not passes_failed_hook("Skill", "master-coder-ICAA")
