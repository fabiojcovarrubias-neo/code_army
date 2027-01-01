"""Run one code_army hook (the master-coder gate or the Code Commander gates) for Claude Code.

INTENT: Be the single command every code_army hook entry in `settings.json` (and the completion
    auditor's frontmatter hook) runs, from wherever install.py put the hooks folder:
    `python -I <claude dir>/code_army/hooks/global_hooks.py <hook>`.
OWNS: The module each hook name runs; putting this folder's `tools` package first on the import
    path; the decision to stand down when a user-level install meets a project that wires its own
    install of the same hook, a code_army one or one of the older kind (OLDER_COPIES),
    so no gate fires (and writes ledger rows) twice.
INPUTS: argv[1] = `master-coder`, `plan-gate` or `code-commander` (then its handler flag, if any:
    hook_entry), or a module name in COMMANDS and its arguments; the hook event on stdin (read by the module);
    CLAUDE_PROJECT_DIR (else the working directory).
OUTPUTS: The module's response and exit code, a Code Commander hook that cannot decide answered
    closed unless `--fails-open`; exit 0 with no output when standing down; exit 2 with
    a message on stderr for an unknown hook name or a run without `-I`.
INVARIANTS: Runs under `python -I`, so PYTHONPATH, the user site and the working directory never put
    another `tools` package before this one. A project install wins over a user install. Writes
    no bytecode.
EXCLUDES: Hook behaviour (tools.master_coder.claude_hook, tools.code_commander.hook_entry, .plan_gate);
    installing files and registering the hooks (install.py).
SOURCE_OF_TRUTH: Claude Code hooks documentation: user and project hooks with different commands
    both run, so the stand-down is the only guard against double execution.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parent
CODE_COMMANDER, PLAN_GATE = "code-commander", "plan-gate"
MODULES = {"master-coder": "tools.master_coder.claude_hook", CODE_COMMANDER: "tools.code_commander.hook_entry",
           PLAN_GATE: "tools.code_commander.plan_gate"}
# Code Commander's commands, run from any project under their module names; they never stand down.
COMMANDS = ("tools.code_commander.completion_audit", "tools.code_commander.slicing_step")
# hook_entry owns both; repeated here because it may be the module that cannot load.
FAILS_OPEN_FLAG, BLOCKING_EXIT = "--fails-open", 2
DISPATCHER_MARK = "code_army/hooks/global_hooks.py"
# The older kind of project install, by hook: what its settings command names, and the project file
# that command runs. Without the file it gates nothing, so this install keeps gating.
OLDER_COPIES = {"master-coder": (".claude/hooks/master-coder.sh", ".claude/hooks/master-coder.sh"),
                CODE_COMMANDER: (".claude/hooks/code-commander.sh", ".claude/hooks/code-commander.sh"),
                PLAN_GATE: ("-m tools.code_commander.plan_gate", "tools/code_commander/plan_gate.py")}
PROJECT_SETTINGS = ("settings.json", "settings.local.json")


def is_project_install(project: Path) -> bool:
    """Return whether this dispatcher is the one installed inside the project's own `.claude`."""
    try:
        HOOKS.relative_to((project / ".claude").resolve())
    except ValueError:
        return False
    return True


def wired_commands(settings_file: Path) -> list[str]:
    """Return every hook command a settings file registers; none when it is absent or unreadable."""
    try:
        hooks = json.loads(settings_file.read_text(encoding="utf-8")).get("hooks") or {}
    except (OSError, ValueError, AttributeError):
        return []
    return [
        str(item.get("command", ""))
        for groups in hooks.values() if isinstance(groups, list)
        for group in groups if isinstance(group, dict)
        for item in group.get("hooks") or [] if isinstance(item, dict)
    ]


def project_wires_own_copy(project: Path, name: str) -> bool:
    """Return whether the project's settings run its own copy of this hook, of either kind."""
    older_mark, older_file = OLDER_COPIES[name]
    has_older_file = (project / older_file).is_file()
    for settings_name in PROJECT_SETTINGS:
        for wired in wired_commands(project / ".claude" / settings_name):
            command = wired.replace("\\", "/")
            if DISPATCHER_MARK in command and name in command.split():
                return True
            if has_older_file and older_mark in command:
                return True
    return False


def stands_down(project: Path, name: str) -> bool:
    """Return whether a project install of this hook takes over from this (user-level) one."""
    return not is_project_install(project) and project_wires_own_copy(project, name)


def load(module: str):
    """Return the module named `module`, imported from this folder's `tools` package.

    Bytecode is never written: a project install sits inside the user's checkout, where
    `__pycache__` folders would show up as untracked files. Set here rather than with `-B`, so
    the settings command and the agent frontmatter command stay the same short form.
    """
    sys.dont_write_bytecode = True
    if str(HOOKS) not in sys.path:
        sys.path.insert(0, str(HOOKS))
    return importlib.import_module(module)


def run_code_commander(arguments: list[str]) -> int:
    """Answer an entry that crashes or exits oddly closed (exit 2), but for `--fails-open`."""
    try:
        code = load(MODULES[CODE_COMMANDER]).main(arguments)
        failure = "" if code in (0, BLOCKING_EXIT) else f"the hook exited {code}"
    except Exception as error:  # noqa: BLE001 - any failure to decide is answered closed
        failure = f"{type(error).__name__}: {error}"
    if not failure:
        return code
    print(f"CODE_COMMANDER_HOOK_ANOMALY: {failure}", file=sys.stderr)
    return 0 if FAILS_OPEN_FLAG in arguments else BLOCKING_EXIT


def main(argv: list[str]) -> int:
    name = argv[0] if argv else ""
    if name not in MODULES and name not in COMMANDS:
        print(f"global_hooks: unknown hook {name!r}; expected one of {sorted([*MODULES, *COMMANDS])}", file=sys.stderr)
        return 2
    if not sys.flags.isolated:
        print("global_hooks: run it as `python -I global_hooks.py <hook>`", file=sys.stderr)
        return 2
    if name in COMMANDS:
        return load(name).main(argv[1:])
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    if stands_down(project, name):
        return 0
    if name == CODE_COMMANDER:
        return run_code_commander(argv[1:])
    if name == PLAN_GATE:
        return load(MODULES[name]).record_audit_report(sys.stdin.buffer.read())
    return load(MODULES[name]).main()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
