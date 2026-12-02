"""Behaviour of the optional master-coder entry gate (`tools.master_coder`).

Events are Claude Code hook events captured verbatim (`fixtures/master_coder/`); only the target
path, skill name and session identity are substituted per case. Each case runs the hook module as
a separate process, as Claude Code does.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tools.master_coder.classify import is_governed_production_path

HOOKS = Path(__file__).resolve().parents[1]
EVENTS = json.loads(
    (HOOKS / "tests" / "fixtures" / "master_coder" / "claude_code_hook_events.json").read_text(
        encoding="utf-8"
    )
)["events"]
RULE = HOOKS / "rules" / "master-coder-trigger.md"
RUFF_PIN = "MASTER_CODER_RUFF_VERSION"
RUFF_CONFIG = '[tool.ruff.lint]\nselect = ["C901"]\n\n[tool.ruff.lint.mccabe]\nmax-complexity = 10\n'
COMPLEX_BODY = "def f(a):\n" + "".join(
    f"    if a == {i}:\n        return {i}\n" for i in range(12)
) + "    return -1\n"
needs_ruff = pytest.mark.skipif(shutil.which("ruff") is None, reason="ruff is not on PATH")


@pytest.mark.parametrize(
    "path",
    ["app/service.py", "src/pkg/core.py", "main.py", "new_root/unknown.ipynb", "stubs/x.pyi"],
)
def test_source_outside_exclusions_is_governed(path: str) -> None:
    assert is_governed_production_path(path) is True


@pytest.mark.parametrize(
    "path",
    [
        "tests/unit/test_x.py",
        "src/pkg/tests/helpers.py",
        "src/pkg/test_core.py",
        "src/pkg/core_test.py",
        "conftest.py",
        "docs/x.py",
        "README.md",
        ".claude/hooks/x.py",
        ".venv/Lib/site.py",
        "web/node_modules/x.py",
    ],
)
def test_non_production_paths_are_not_governed(path: str) -> None:
    assert is_governed_production_path(path) is False


def test_extra_roots_exclude_only_paths_inside_them() -> None:
    roots = frozenset({"scripts", "tools/dev"})
    assert is_governed_production_path("scripts/run.py", roots) is False
    assert is_governed_production_path("tools/dev/x.py", roots) is False
    assert is_governed_production_path("tools/x.py", roots) is True
    assert is_governed_production_path("scripts_old/run.py", roots) is True


def _checkout(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / ".git").mkdir(exist_ok=True)
    (root / "pyproject.toml").write_text(RUFF_CONFIG, encoding="utf-8")
    return root


def _event(name: str, *, target: Path | None = None, skill: str | None = None,
           session: str = "s-1", agent: str | None = None) -> dict:
    event = copy.deepcopy(EVENTS[name])
    event["session_id"] = session
    event.pop("agent_id", None)
    event.pop("agent_type", None)
    if agent is not None:
        event["agent_id"] = agent
        event["agent_type"] = "worker"
    if target is not None:
        event["cwd"] = str(target.parent)
        event["tool_input"]["file_path"] = str(target)
    if skill is not None:
        event["tool_input"]["skill"] = skill
        event["tool_response"]["commandName"] = skill
    return event


def _run(event: dict | str, state_dir: Path, **env: str) -> subprocess.CompletedProcess[str]:
    environment = {key: value for key, value in os.environ.items() if key != RUFF_PIN}
    environment.update(MASTER_CODER_STATE_DIR=str(state_dir), **env)
    payload = event if isinstance(event, str) else json.dumps(event)
    return subprocess.run(
        [sys.executable, "-m", "tools.master_coder.claude_hook"],
        cwd=HOOKS,
        input=payload,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )


def _decision(result: subprocess.CompletedProcess[str]) -> str | None:
    if not result.stdout.strip():
        return None
    return json.loads(result.stdout)["hookSpecificOutput"].get("permissionDecision")


def _context(result: subprocess.CompletedProcess[str]) -> str:
    return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]


def test_governed_edit_without_entry_is_denied_and_names_the_shipped_skill(tmp_path: Path) -> None:
    target = _checkout(tmp_path / "repo") / "pkg" / "a.py"
    result = _run(_event("pre_edit", target=target), tmp_path / "state")
    assert result.returncode == 0
    assert _decision(result) == "deny"
    reason = json.loads(result.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
    assert 'skill "master-coder-ICAA"' in reason


def test_governed_write_without_entry_is_denied(tmp_path: Path) -> None:
    target = _checkout(tmp_path / "repo") / "pkg" / "b.py"
    assert _decision(_run(_event("pre_write", target=target), tmp_path / "state")) == "deny"


@pytest.mark.parametrize("skill", ["master-coder-ICAA", "master-coder"])
def test_entry_through_an_entry_skill_lets_the_edit_reach_normal_permissions(
    tmp_path: Path, skill: str
) -> None:
    state = tmp_path / "state"
    target = _checkout(tmp_path / "repo") / "pkg" / "a.py"
    assert _run(_event("post_skill", skill=skill), state).returncode == 0
    result = _run(_event("pre_edit", target=target), state)
    assert result.returncode == 0
    assert result.stdout.strip() == ""


@pytest.mark.parametrize(
    "skill", ["test-driven-development", "master-coder-icaa", "master-coder-ICA"]
)
def test_other_skill_does_not_count_as_entry(tmp_path: Path, skill: str) -> None:
    state = tmp_path / "state"
    target = _checkout(tmp_path / "repo") / "pkg" / "a.py"
    _run(_event("post_skill", skill=skill), state)
    assert _decision(_run(_event("pre_edit", target=target), state)) == "deny"


def test_failed_skill_invocation_does_not_count_as_entry(tmp_path: Path) -> None:
    state = tmp_path / "state"
    target = _checkout(tmp_path / "repo") / "pkg" / "a.py"
    failed = _event("post_skill", skill="master-coder-ICAA")
    failed["tool_response"]["success"] = False
    _run(failed, state)
    assert _decision(_run(_event("pre_edit", target=target), state)) == "deny"


def test_entry_is_scoped_to_one_session(tmp_path: Path) -> None:
    state = tmp_path / "state"
    target = _checkout(tmp_path / "repo") / "pkg" / "a.py"
    _run(_event("post_skill", skill="master-coder-ICAA", session="s-1"), state)
    assert _decision(_run(_event("pre_edit", target=target, session="s-2"), state)) == "deny"


def test_subagent_must_enter_the_skill_itself(tmp_path: Path) -> None:
    state = tmp_path / "state"
    target = _checkout(tmp_path / "repo") / "pkg" / "a.py"
    _run(_event("post_skill", skill="master-coder-ICAA"), state)
    denied = _run(_event("pre_edit", target=target, agent="a-1"), state)
    assert _decision(denied) == "deny"
    _run(_event("post_skill", skill="master-coder-ICAA", agent="a-1"), state)
    assert _run(_event("pre_edit", target=target, agent="a-1"), state).stdout.strip() == ""


def test_compaction_requires_re_entry(tmp_path: Path) -> None:
    state = tmp_path / "state"
    target = _checkout(tmp_path / "repo") / "pkg" / "a.py"
    _run(_event("post_skill", skill="master-coder-ICAA"), state)
    _run(_event("session_start_compact"), state)
    assert _decision(_run(_event("pre_edit", target=target), state)) == "deny"


@pytest.mark.parametrize("source", ["startup", "resume", "clear", "compact"])
def test_session_start_delivers_the_bundled_rule(tmp_path: Path, source: str) -> None:
    event = _event("session_start_compact")
    event["source"] = source
    result = _run(event, tmp_path / "state")
    assert result.returncode == 0
    output = json.loads(result.stdout)["hookSpecificOutput"]
    assert output["hookEventName"] == "SessionStart"
    rule = RULE.read_text(encoding="utf-8").replace("\r\n", "\n").strip()
    assert rule in output["additionalContext"].replace("\r\n", "\n")
    assert "master-coder-ICAA" in rule and "ANOMALY" not in output["additionalContext"]


def test_non_production_edit_is_not_gated(tmp_path: Path) -> None:
    target = _checkout(tmp_path / "repo") / "docs" / "notes.py"
    result = _run(_event("pre_edit", target=target), tmp_path / "state")
    assert result.returncode == 0
    assert result.stdout.strip() == ""


def test_roots_listed_by_the_checkout_are_not_gated(tmp_path: Path) -> None:
    root = _checkout(tmp_path / "repo")
    (root / ".claude").mkdir()
    (root / ".claude" / "master-coder-non-production.txt").write_text(
        "# local tooling\nscripts/\n", encoding="utf-8"
    )
    state = tmp_path / "state"
    assert _run(_event("pre_edit", target=root / "scripts" / "x.py"), state).stdout.strip() == ""
    assert _decision(_run(_event("pre_edit", target=root / "pkg" / "x.py"), state)) == "deny"


def test_file_outside_any_checkout_is_not_gated(tmp_path: Path) -> None:
    target = tmp_path / "loose" / "a.py"
    assert _run(_event("pre_edit", target=target), tmp_path / "state").stdout.strip() == ""


def test_worktree_file_is_classified_against_its_own_checkout(tmp_path: Path) -> None:
    main = _checkout(tmp_path / "repo")
    worktree = main / ".claude" / "worktrees" / "w1"
    worktree.mkdir(parents=True)
    (worktree / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    target = worktree / "pkg" / "a.py"
    assert _decision(_run(_event("pre_edit", target=target), tmp_path / "state")) == "deny"


def test_notebook_edit_uses_notebook_path(tmp_path: Path) -> None:
    target = _checkout(tmp_path / "repo") / "pkg" / "n.ipynb"
    event = _event("pre_edit")
    event["tool_name"] = "NotebookEdit"
    event["tool_input"] = {"notebook_path": str(target), "new_source": "x = 1"}
    assert _decision(_run(event, tmp_path / "state")) == "deny"


def test_without_ruff_the_gate_says_so_once_per_session(tmp_path: Path) -> None:
    root = _checkout(tmp_path / "repo")
    target = root / "pkg" / "a.py"
    target.parent.mkdir(parents=True)
    target.write_text("VALUE = 1\n", encoding="utf-8")
    state = tmp_path / "state"
    no_ruff = {RUFF_PIN: "0.0.0-not-installed"}
    first = _run(_event("post_edit", target=target), state, **no_ruff)
    assert first.returncode == 0
    assert "not installed" in _context(first) and "VERIFIED_LOCAL" in _context(first)
    second = _run(_event("post_edit", target=target), state, **no_ruff)
    assert second.returncode == 0 and second.stdout.strip() == ""
    other_session = _run(_event("post_edit", target=target, session="s-2"), state, **no_ruff)
    assert "not installed" in _context(other_session)


@needs_ruff
def test_post_edit_runs_ruff_and_reports_findings(tmp_path: Path) -> None:
    target = _checkout(tmp_path / "repo") / "pkg" / "a.py"
    target.parent.mkdir(parents=True)
    target.write_text(COMPLEX_BODY, encoding="utf-8")
    result = _run(_event("post_edit", target=target), tmp_path / "state")
    assert result.returncode == 0
    context = _context(result)
    assert "C901" in context
    assert "INCOMPLETE" in context


@needs_ruff
def test_post_edit_reports_clean_ruff(tmp_path: Path) -> None:
    target = _checkout(tmp_path / "repo") / "pkg" / "a.py"
    target.parent.mkdir(parents=True)
    target.write_text("VALUE = 1\n", encoding="utf-8")
    context = _context(_run(_event("post_edit", target=target), tmp_path / "state"))
    assert "clean" in context


def test_post_edit_on_non_production_file_is_silent(tmp_path: Path) -> None:
    target = _checkout(tmp_path / "repo") / "tests" / "test_a.py"
    target.parent.mkdir(parents=True)
    target.write_text(COMPLEX_BODY, encoding="utf-8")
    assert _run(_event("post_edit", target=target), tmp_path / "state").stdout.strip() == ""


def test_malformed_event_fails_open_with_an_explicit_anomaly(tmp_path: Path) -> None:
    result = _run("not json", tmp_path / "state")
    assert result.returncode == 1
    assert result.stdout.strip() == ""
    assert "MASTER_CODER_HOOK_ANOMALY" in result.stderr
