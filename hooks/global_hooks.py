"""Run one code_army hook (the master-coder gate or the Code Commander gates) for Claude Code.

INTENT: Be the single command every code_army hook entry in `settings.json` (and the completion
    auditor's frontmatter hook) runs, from wherever install.py put the hooks folder:
    `python -I <claude dir>/code_army/hooks/global_hooks.py <hook>`.
OWNS: The module each hook name runs; putting this folder's `tools` package first on the import
    path; the decision to stand down when a user-level install meets a project that wires its own
    code_army install of the same hook, so no gate fires (and writes ledger rows) twice.
INPUTS: argv[1] = `master-coder` or `code-commander`; the hook event on stdin (read by the module);
    CLAUDE_PROJECT_DIR (else the working directory).
OUTPUTS: The module's response and exit code; exit 0 with no output when standing down; exit 2 with
    a message on stderr for an unknown hook name or a run without `-I`.
INVARIANTS: Runs under `python -I`, so PYTHONPATH, the user site and the working directory never put
    another `tools` package before this one. A project install wins over a user install. Writes
    no bytecode.
EXCLUDES: Hook behaviour (tools.master_coder.claude_hook, tools.code_commander.claude_hook);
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
MODULES = {"master-coder": "tools.master_coder.claude_hook", "code-commander": "tools.code_commander.claude_hook"}
DISPATCHER_MARK = "code_army/hooks/global_hooks.py"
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
    """Return whether the project's settings run its own code_army dispatcher for this hook."""
    for settings_name in PROJECT_SETTINGS:
        for command in wired_commands(project / ".claude" / settings_name):
            if DISPATCHER_MARK in command.replace("\\", "/") and command.rstrip().endswith(name):
                return True
    return False


def stands_down(project: Path, name: str) -> bool:
    """Return whether a project install of this hook takes over from this (user-level) one."""
    return not is_project_install(project) and project_wires_own_copy(project, name)


def load(name: str):
    """Return the hook module for `name`, imported from this folder's `tools` package.

    Bytecode is never written: a project install sits inside the user's checkout, where
    `__pycache__` folders would show up as untracked files. Set here rather than with `-B`, so
    the settings command and the agent frontmatter command stay the same short form.
    """
    sys.dont_write_bytecode = True
    if str(HOOKS) not in sys.path:
        sys.path.insert(0, str(HOOKS))
    return importlib.import_module(MODULES[name])


def main(argv: list[str]) -> int:
    name = argv[0] if argv else ""
    if name not in MODULES:
        print(f"global_hooks: unknown hook {name!r}; expected one of {sorted(MODULES)}", file=sys.stderr)
        return 2
    if not sys.flags.isolated:
        print("global_hooks: run it as `python -I global_hooks.py <hook>`", file=sys.stderr)
        return 2
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    if stands_down(project, name):
        return 0
    return load(name).main()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
