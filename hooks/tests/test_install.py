"""install.py end to end, and the installed dispatcher fed captured hook events.

Every case installs into a throwaway folder (`--project <tmp>`, or HOME pointed at a temporary
folder for the user-level default), runs install.py as a separate process, and then runs the
installed `global_hooks.py` with `python -I`, as the generated settings block does.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1]
REPO = HOOKS.parent
FIXTURES = HOOKS / "tests" / "fixtures"
CODE_COMMANDER_HOOKS = ("code-commander", "code-commander --fails-open", "code-commander --fails-closed",
                        "plan-gate")
CONTRACT = Path("skills") / "code-commander" / "references" / "CODE_COMMANDER_CONTRACT_V3.2.md"


def install(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(REPO / "install.py"), *args], capture_output=True,
                          text=True, check=False, env=env)


def captured(owner: str, name: str, file: str = "claude_code_hook_events.json") -> dict:
    return copy.deepcopy(json.loads((FIXTURES / owner / file).read_text(encoding="utf-8"))["events"][name])


def run_hook(claude_dir: Path, name: str, project: Path, event: dict) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "MASTER_CODER_RUFF_VERSION")}
    env.update(CLAUDE_PROJECT_DIR=str(project), MASTER_CODER_STATE_DIR=str(project.parent / "mc-state"))
    dispatcher = claude_dir / "code_army" / "hooks" / "global_hooks.py"
    return subprocess.run([sys.executable, "-I", str(dispatcher), name], input=json.dumps(event),
                          capture_output=True, text=True, env=env, cwd=project, check=False)


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    git(root, "init", "-q")
    return root


def load_install_module():
    spec = importlib.util.spec_from_file_location("code_army_install_t", REPO / "install.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def installed_files(claude_dir: Path) -> set[str]:
    return {p.relative_to(claude_dir).as_posix() for p in claude_dir.rglob("*") if p.is_file()}


def test_project_install_copies_skills_agents_and_hooks_without_tests(project: Path) -> None:
    result = install("--project", str(project))
    assert result.returncode == 0, result.stderr
    claude = project / ".claude"
    files = installed_files(claude)
    assert "code_army/hooks/global_hooks.py" in files
    assert "code_army/hooks/tools/code_commander/claude_hook.py" in files
    assert "code_army/hooks/rules/master-coder-trigger.md" in files
    assert not any(f.startswith("code_army/hooks/tests/") for f in files)
    assert not any("__pycache__" in f for f in files)
    for skill in (REPO / "skills").iterdir():
        assert f"skills/{skill.name}/SKILL.md" in files
    for agent in (REPO / "agents").glob("*.md"):
        assert f"agents/{agent.name}" in files
    assert not (claude / "settings.json").exists()
    assert not (claude / "settings.local.json").exists()


def test_placeholders_are_filled_in_every_installed_markdown_file(project: Path) -> None:
    assert install("--project", str(project)).returncode == 0
    claude = project / ".claude"
    leftovers = [p for p in claude.rglob("*.md") if "{{" in p.read_text(encoding="utf-8")
                 and any(k in p.read_text(encoding="utf-8")
                         for k in ("{{CODE_ARMY_PYTHON}}", "{{CODE_ARMY_HOOKS}}", "{{CLAUDE_DIR}}"))]
    assert leftovers == []


def printed_block(stdout: str) -> dict:
    return json.loads(stdout.split("hooks block:\n", 1)[1].split("\n\n")[0])


def block_commands(block: dict) -> list[str]:
    return [item["command"] for groups in block["hooks"].values() for g in groups for item in g["hooks"]]


def frontmatter_command(claude: Path) -> str:
    text = (claude / "agents" / "cc-completion-auditor.md").read_text(encoding="utf-8")
    line = next(line for line in text.splitlines() if line.strip().startswith("command:"))
    return line.split("command:", 1)[1].strip().strip("'")


def test_project_install_names_its_hooks_through_the_project_dir(project: Path) -> None:
    result = install("--project", str(project))
    assert "settings.local.json hooks block:" in result.stdout
    block_text = result.stdout.split("hooks block:", 1)[1].split("\n\n")[0]
    commands = block_commands(printed_block(result.stdout))
    launcher = (f'"{Path(sys.executable).absolute().as_posix()}" -I '
                f'"$CLAUDE_PROJECT_DIR/.claude/code_army/hooks/global_hooks.py"')
    assert set(commands) == {f"{launcher} {name}" for name in CODE_COMMANDER_HOOKS}
    assert project.resolve().as_posix() not in block_text
    if (REPO / "agents" / "cc-completion-auditor.md").exists():
        assert frontmatter_command(project / ".claude") == f"{launcher} code-commander"


def test_user_install_names_absolute_paths_and_this_interpreter(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    result = install(env=dict(os.environ, HOME=str(home), USERPROFILE=str(home)))
    assert result.returncode == 0 and "settings.json hooks block:" in result.stdout
    commands = block_commands(printed_block(result.stdout))
    dispatcher = (home / ".claude" / "code_army" / "hooks" / "global_hooks.py").resolve().as_posix()
    assert commands and all(dispatcher in c and Path(sys.executable).as_posix() in c for c in commands)
    if (REPO / "agents" / "cc-completion-auditor.md").exists():
        assert frontmatter_command(home / ".claude") == commands[0]


def test_python_may_be_a_command_name_on_path(project: Path) -> None:
    name = Path(sys.executable).name
    env = dict(os.environ, PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""))
    result = install("--project", str(project), "--python", name, env=env)
    assert result.returncode == 0, result.stderr
    assert all(c.startswith(f'"{name}" -I ') for c in block_commands(printed_block(result.stdout)))
    assert install("--project", str(project), "--python", "no-such-python-xyz").returncode == 1


@pytest.mark.skipif(os.name != "nt", reason="the 260-character limit is a Windows limit")
def test_sources_and_targets_beyond_260_characters_are_installed(tmp_path: Path) -> None:
    module = load_install_module()
    deep = tmp_path / ("d" * 120) / ("e" * 120)
    folder = deep / "src"
    long_file = folder / ("f" * 40) / "leaf.txt"
    module.long_path(long_file.parent).mkdir(parents=True)
    module.long_path(long_file).write_text("x", encoding="utf-8")
    assert len(str(long_file)) > 260
    assert module.tree_files(folder) == [long_file]
    result = install("--project", str(deep / "proj"))
    assert result.returncode == 0, result.stderr
    for source in (REPO / "skills").rglob("*.parquet"):
        target = deep / "proj" / ".claude" / source.relative_to(REPO)
        assert module.long_path(target).is_file(), target


def test_master_coder_gate_is_wired_only_on_request(project: Path) -> None:
    result = install("--project", str(project), "--with-master-coder-gate")
    assert result.returncode == 0
    block = result.stdout.split("hooks block:\n", 1)[1]
    assert block.count("global_hooks.py\\\" master-coder") == 3
    assert block.count("global_hooks.py\\\" code-commander") == 8 and block.count("plan-gate") == 2


def test_dry_run_writes_nothing(project: Path) -> None:
    result = install("--project", str(project), "--dry-run", "--write-settings")
    assert result.returncode == 0
    assert "(dry run)" in result.stdout
    assert not (project / ".claude").exists()


def test_rerun_is_idempotent_and_a_differing_file_is_refused(project: Path) -> None:
    assert install("--project", str(project)).returncode == 0
    again = install("--project", str(project))
    assert again.returncode == 0 and " 0 new," in again.stdout and " 0 differ" in again.stdout
    edited = project / ".claude" / "code_army" / "hooks" / "global_hooks.py"
    edited.write_text("# local edit\n", encoding="utf-8")
    new_file = project / ".claude" / "skills" / "code-commander" / "SKILL.md"
    new_file.unlink()
    refused = install("--project", str(project))
    assert refused.returncode == 1 and "Refused" in refused.stderr
    assert edited.read_text(encoding="utf-8") == "# local edit\n"
    assert not new_file.exists()  # nothing at all is written when one file differs
    forced = install("--project", str(project), "--force")
    assert forced.returncode == 0
    assert edited.read_bytes() == (HOOKS / "global_hooks.py").read_bytes()
    backups = list((project / ".claude" / "code_army").glob("backup-*/code_army/hooks/global_hooks.py"))
    assert [b.read_text(encoding="utf-8") for b in backups] == ["# local edit\n"]


def test_write_settings_merges_backs_up_and_replaces_its_own_entries(project: Path) -> None:
    settings = project / ".claude" / "settings.local.json"
    settings.parent.mkdir(parents=True)
    own = {"type": "command", "command": "echo mine"}
    settings.write_text(json.dumps({"model": "x", "hooks": {"Stop": [{"hooks": [own]}]}}), encoding="utf-8")
    assert install("--project", str(project), "--write-settings", "--with-master-coder-gate").returncode == 0
    assert install("--project", str(project), "--write-settings").returncode == 0
    merged = json.loads(settings.read_text(encoding="utf-8"))
    assert merged["model"] == "x"
    assert merged["hooks"]["Stop"][0] == {"hooks": [own]}
    text = json.dumps(merged)
    assert text.count("code-commander") == 8 and text.count("plan-gate") == 2
    assert "master-coder" not in text
    backups = sorted(settings.parent.glob("settings.local.json.code_army-backup-*"))
    assert backups and json.loads(backups[0].read_text(encoding="utf-8"))["model"] == "x"


OLD_LIB = "C:/Users/someone/.claude/lib"
OLD_HOOK = f"C:/py/python.exe -I {OLD_LIB}/global_hooks.py"
OLD_PLAN_GATE = ('[ -f "$CLAUDE_PROJECT_DIR/.claude/hooks/code-commander.sh" ] || '
                 f"PYTHONPATH={OLD_LIB} C:/py/python.exe -P -m tools.code_commander.plan_gate")
NOT_OURS = ["echo mine", "python ~/.claude/lib/global_hooks.py my-own-hook",
            "python ~/.claude/lib/notes.py code-commander",
            'bash "$CLAUDE_PROJECT_DIR/.claude/hooks/code-commander.sh"']


@pytest.mark.parametrize("with_gate", [False, True])
def test_write_settings_replaces_the_older_entries_of_the_hooks_it_wires(project: Path, with_gate: bool) -> None:
    """Entries that run `~/.claude/lib` are an older install of these hooks: left beside the new ones,
    every gate would run twice. The older master-coder gate goes only when its replacement is wired."""
    def command(text: str) -> dict:
        return {"type": "command", "command": text}

    settings_file = project / ".claude" / "settings.local.json"
    settings_file.parent.mkdir()
    old = [f"{OLD_HOOK} code-commander", f'python -I "{OLD_LIB}/global_hooks.py" code-commander --fails-open',
           f"{OLD_HOOK.replace('/', chr(92))} code-commander", OLD_PLAN_GATE]
    settings_file.write_text(json.dumps({"hooks": {
        "PreToolUse": [{"matcher": "*", "hooks": [command(text) for text in [*old, *NOT_OURS]]},
                       {"matcher": "Edit", "hooks": [command(f"{OLD_HOOK} master-coder")]}],
        "Stop": [{"hooks": [command(f"{OLD_HOOK} code-commander")]}]}}), encoding="utf-8")

    flags = ["--with-master-coder-gate"] if with_gate else []
    assert install("--project", str(project), "--write-settings", *flags).returncode == 0

    hooks = json.loads(settings_file.read_text(encoding="utf-8"))["hooks"]
    commands = [item["command"] for groups in hooks.values() for group in groups for item in group["hooks"]]
    others = [text for text in commands if "code_army/hooks/global_hooks.py" not in text]
    assert others == NOT_OURS + ([] if with_gate else [f"{OLD_HOOK} master-coder"])
    assert len(hooks["Stop"]) == 1


def test_invalid_settings_json_is_left_alone(project: Path) -> None:
    settings = project / ".claude" / "settings.local.json"
    settings.parent.mkdir(parents=True)
    settings.write_text("{not json", encoding="utf-8")
    result = install("--project", str(project), "--write-settings")
    assert result.returncode == 1 and "not valid JSON" in result.stderr
    assert settings.read_text(encoding="utf-8") == "{not json"


def test_default_target_is_the_home_claude_folder(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    result = install("--dry-run", env=env)
    assert result.returncode == 0
    assert (home / ".claude").resolve().as_posix() in result.stdout
    assert not (home / ".claude").exists()


# --- The installed dispatcher, fed captured events --------------------------------------------


def test_installed_master_coder_gate_denies_until_master_coder_icaa_is_entered(project: Path) -> None:
    assert install("--project", str(project), "--with-master-coder-gate").returncode == 0
    claude = project / ".claude"
    write = captured("master_coder", "pre_write")
    write.update(cwd=str(project), session_id="s1")
    write["tool_input"]["file_path"] = str(project / "src" / "app.py")
    denied = run_hook(claude, "master-coder", project, write)
    assert json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    entry = captured("master_coder", "post_skill")
    entry.update(cwd=str(project), session_id="s1")
    entry["tool_input"]["skill"] = "master-coder-ICAA"
    assert run_hook(claude, "master-coder", project, entry).returncode == 0
    allowed = run_hook(claude, "master-coder", project, write)
    assert allowed.returncode == 0 and allowed.stdout.strip() == ""


def test_installed_master_coder_gate_injects_its_rule(project: Path) -> None:
    assert install("--project", str(project)).returncode == 0
    event = captured("master_coder", "session_start_compact")
    event.update(cwd=str(project), session_id="s1")
    result = run_hook(project / ".claude", "master-coder", project, event)
    context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "master-coder-ICAA" in context and "ANOMALY" not in context


def start_run(project: Path) -> Path:
    run_dir = project / ".code_commander" / "runs" / "run-1"
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(json.dumps({"run_id": "run-1", "phase": "CONVERGING",
                                                  "audit_partitions": ["all"]}), encoding="utf-8")
    (project / ".code_commander" / "current").write_text("run-1", encoding="utf-8")
    return run_dir


def test_installed_code_commander_gates_record_the_start_and_block_the_stop(project: Path) -> None:
    assert install("--project", str(project)).returncode == 0
    claude = project / ".claude"
    run_dir = start_run(project)
    call = captured("code_commander", "pre_skill")
    call["cwd"] = str(project)
    call["tool_input"]["skill"] = "some-skill"
    assert run_hook(claude, "code-commander", project, call).returncode == 0
    rows = (run_dir / "ledger.tsv").read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("ts\tkind") and rows[1].split("\t")[1] == "start"
    stop = captured("code_commander", "stop")
    stop["cwd"] = str(project)
    blocked = run_hook(claude, "code-commander", project, stop)
    assert json.loads(blocked.stdout)["decision"] == "block"
    assert list((claude / "code_army").rglob("__pycache__")) == []


def test_installed_session_start_names_the_installed_contract(project: Path) -> None:
    assert install("--project", str(project)).returncode == 0
    claude = project / ".claude"
    start_run(project)
    event = captured("code_commander", "session_start")
    event.update(cwd=str(project), source="compact")
    result = run_hook(claude, "code-commander", project, event)
    context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    assert (claude / CONTRACT).as_posix() in context
    assert "missing" not in context and ".specs" not in context


def test_user_install_stands_down_when_the_project_wires_its_own(project: Path, tmp_path: Path) -> None:
    user_claude = tmp_path / "home" / ".claude"
    assert install("--project", str(tmp_path / "home")).returncode == 0
    start_run(project)
    event = captured("code_commander", "session_start")
    event["cwd"] = str(project)
    assert "Phase: CONVERGING" in run_hook(user_claude, "code-commander", project, event).stdout
    assert install("--project", str(project), "--write-settings").returncode == 0
    stood_down = run_hook(user_claude, "code-commander", project, event)
    assert stood_down.returncode == 0 and stood_down.stdout.strip() == ""
    own = run_hook(project / ".claude", "code-commander", project, event)
    assert "Phase: CONVERGING" in own.stdout


OLDER_COPIES = {
    "code-commander": ('bash "$CLAUDE_PROJECT_DIR/.claude/hooks/code-commander.sh"',
                       ".claude/hooks/code-commander.sh"),
    "master-coder": ('bash "$CLAUDE_PROJECT_DIR/.claude/hooks/master-coder.sh"', ".claude/hooks/master-coder.sh"),
    "plan-gate": ('cd "$CLAUDE_PROJECT_DIR" && python3.12 -m tools.code_commander.plan_gate',
                  "tools/code_commander/plan_gate.py")}


@pytest.mark.parametrize("own", OLDER_COPIES)
def test_user_install_stands_down_only_for_the_older_hook_a_project_wires_and_has(
        project: Path, tmp_path: Path, own: str) -> None:
    """A project may run its own copies of the older kind. Wired without its file, or a file no settings
    wire, gates nothing, so the user's install still does; so it does for every other hook."""
    user_claude = tmp_path / "home" / ".claude"
    assert install("--project", str(tmp_path / "home")).returncode == 0
    start_run(project)
    events = {"code-commander": captured("code_commander", "session_start"),
              "master-coder": captured("master_coder", "session_start_compact"),
              "plan-gate": json.loads((FIXTURES / "code_commander" / "host_events"
                                       / "SubagentStop-cc-slice-auditor-auto.json").read_text(encoding="utf-8"))}

    def silent() -> list[str]:
        answers = {name: run_hook(user_claude, name, project, {**event, "cwd": str(project)})
                   for name, event in events.items()}
        assert {answer.returncode for answer in answers.values()} == {0}
        return [name for name, answer in answers.items() if not answer.stdout + answer.stderr]

    def wiring(text: str) -> str:
        return json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": text}]}]}})

    command, file_name = OLDER_COPIES[own]
    settings_file, own_file = project / ".claude" / "settings.json", project / file_name
    own_file.parent.mkdir(parents=True, exist_ok=True)
    settings_file.parent.mkdir(exist_ok=True)

    settings_file.write_text(wiring(command), encoding="utf-8")
    assert silent() == []
    own_file.write_text("", encoding="utf-8")
    assert silent() == [own]
    settings_file.write_text(wiring("echo mine"), encoding="utf-8")
    assert silent() == []


def test_dispatcher_refuses_to_run_without_isolation(project: Path) -> None:
    result = subprocess.run([sys.executable, str(HOOKS / "global_hooks.py"), "code-commander"],
                            input="{}", capture_output=True, text=True, check=False)
    assert result.returncode == 2 and "-I" in result.stderr


def test_an_interpreter_too_old_for_the_testing_forces_scripts_is_warned_about(monkeypatch) -> None:
    module = load_install_module()
    monkeypatch.setattr(module, "interpreter_version", lambda python: (3, 11))
    warning = module.script_python_warning("py-old")
    assert warning and "py-old" in warning and "3.11" in warning and "3.12" in warning
    assert all(skill in warning for skill in module.SCRIPT_SKILLS)
    assert "The hooks still work" in warning
    for version, found, fail in ((None, "could not be run", "may fail"), ((3, 9), "3.9", "will fail")):
        monkeypatch.setattr(module, "interpreter_version", lambda python, v=version: v)
        warning = module.script_python_warning("py-bad")
        assert found in warning and "still work" not in warning and fail in warning
    monkeypatch.setattr(module, "interpreter_version", lambda python: (3, 12))
    assert module.script_python_warning("py-new") is None


def test_the_running_interpreter_reports_its_version(project: Path) -> None:
    module = load_install_module()
    assert module.interpreter_version(sys.executable) == sys.version_info[:2]
    assert module.interpreter_version(str(project / "no-such-python.exe")) is None


def test_old_copies_of_renamed_skills_are_reported_and_kept(project: Path) -> None:
    old = project / ".claude" / "skills" / "writing-lean-tests"
    old.mkdir(parents=True)
    (old / "SKILL.md").write_text("old", encoding="utf-8")
    result = install("--project", str(project))
    assert result.returncode == 0, result.stderr
    assert "writing-lean-tests" in result.stderr and "deploy-testing-forces" in result.stderr
    assert "proving-tests-with-mutants" not in result.stderr
    assert (old / "SKILL.md").read_text(encoding="utf-8") == "old"
