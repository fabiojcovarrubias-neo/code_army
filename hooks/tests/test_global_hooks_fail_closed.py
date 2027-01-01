"""The installed dispatcher answers a Code Commander hook that cannot decide closed.

CODE_COMMANDER_CONTRACT_V3.2.md Appendix A "Fail-closed run hooks": exit 2 blocks. The settings block's
`onFailure: "block"` covers only a hook that does not run; this covers one that runs and fails.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest
from test_install import captured, install

CRASH = "raise RuntimeError('planted')\n"
ODD_EXIT = "def main(arguments):\n    return 1\n"


@pytest.fixture
def installed(tmp_path):
    """Install into a throwaway project; return its installed hooks folder."""
    assert install("--project", str(tmp_path / "home")).returncode == 0
    return tmp_path / "home" / ".claude" / "code_army" / "hooks"


def foreign(tmp_path):
    project = tmp_path / "other-repo"
    (project / ".git").mkdir(parents=True)
    return project


def hook_answer(installed, project, event_name, *arguments):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(CLAUDE_PROJECT_DIR=str(project))
    event = dict(captured("code_commander", event_name), cwd=str(project))
    done = subprocess.run([sys.executable, "-I", str(installed / "global_hooks.py"), "code-commander", *arguments],
                          input=json.dumps(event), capture_output=True, text=True, env=env, cwd=project,
                          check=False)
    return done.returncode, done.stdout, done.stderr


def replace_module(installed, module, text):
    (installed / "tools" / "code_commander" / f"{module}.py").write_text(text, encoding="utf-8")


def with_active_run(project):
    run_dir = project / ".code_commander" / "runs" / "r1"
    run_dir.mkdir(parents=True)
    (project / ".code_commander" / "current").write_text("r1", encoding="utf-8")
    (run_dir / "run.json").write_text(json.dumps({"run_id": "r1", "phase": "CONVERGING", "blocker": None}),
                                      encoding="utf-8")
    return project


@pytest.mark.parametrize("entry", [CRASH, ODD_EXIT], ids=["crash", "odd-exit"])
@pytest.mark.parametrize("event_name", ["pre_bash_auditor", "stop"])
def test_an_entry_that_fails_blocks_the_call(installed, tmp_path, entry, event_name):
    replace_module(installed, "hook_entry", entry)
    code, out, err = hook_answer(installed, foreign(tmp_path), event_name)
    assert (code, out) == (2, "") and "CODE_COMMANDER_HOOK_ANOMALY" in err


def test_the_fails_open_handler_lets_its_call_pass_when_the_entry_fails(installed, tmp_path):
    replace_module(installed, "hook_entry", CRASH)
    code, out, err = hook_answer(installed, foreign(tmp_path), "pre_skill", "--fails-open")
    assert (code, out) == (0, "") and "CODE_COMMANDER_HOOK_ANOMALY" in err


def test_gates_that_cannot_load_deny_the_call_during_a_run(installed, tmp_path):
    replace_module(installed, "claude_hook", CRASH)
    code, out, err = hook_answer(installed, with_active_run(foreign(tmp_path)), "pre_bash_auditor")
    assert code == 0 and json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny", err


def test_gates_that_cannot_load_hold_nothing_without_a_run(installed, tmp_path):
    replace_module(installed, "claude_hook", CRASH)
    code, out, err = hook_answer(installed, foreign(tmp_path), "pre_bash_auditor")
    assert (code, out) == (0, "") and "planted" in err


@pytest.mark.parametrize("module, arguments, code", [
    ("tools.code_commander.slicing_step", ("--unknown",), 2),
    ("tools.code_commander.completion_audit", (), 3)])
def test_the_commands_run_from_any_project_through_the_dispatcher(installed, tmp_path, module, arguments, code):
    """The session and the auditor run these in a project that holds no `tools` package."""
    project = foreign(tmp_path)
    done = subprocess.run([sys.executable, "-I", str(installed / "global_hooks.py"), module, *arguments],
                          capture_output=True, text=True, cwd=project, check=False)
    assert done.returncode == code and "Traceback" not in done.stderr, done.stderr
