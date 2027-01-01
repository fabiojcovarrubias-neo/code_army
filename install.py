"""Install code_army's skills, named subagents and hooks into a Claude Code `.claude` folder.

Usage:
    python install.py [--project DIR] [--with-master-coder-gate] [--dry-run] [--force]
                      [--write-settings] [--python PATH_OR_COMMAND]

INTENT: Give anyone who clones code_army one standard-library command that copies `skills/*`,
    `agents/*.md` and `hooks/` into `~/.claude` (or `<DIR>/.claude` with --project), fills in the
    paths the copies need, and shows the settings hooks block that wires the gates.
OWNS: The install plan (which file goes where), placeholder substitution in installed `.md`
    files, the refusal to overwrite a file that differs, the check that every planned file landed,
    the hooks block, and its merge into the target settings file when asked. The warnings that the
    hooks interpreter cannot run or is too old for the hooks or for the testing-forces skills'
    scripts, which run with it, and that the target still holds an old copy of a renamed skill.
INPUTS: This repository's `skills/`, `agents/` and `hooks/`; the command-line flags.
OUTPUTS: Files under the target `.claude` folder; the hooks block on stdout; with
    --write-settings, the merged settings file plus a timestamped backup of the old one. The
    settings file is `~/.claude/settings.json` for a user install and
    `<DIR>/.claude/settings.local.json` (per machine, not committed) for a project install.
    Warnings go to stderr and never change the exit code. Exit 0 on success; 1 when a differing file blocks the install, a planned file is missing or
    different after the copy, or settings cannot be merged.
INVARIANTS: Nothing is written when any target file differs and --force is absent, and nothing
    at all with --dry-run. Settings are written only with --write-settings, after a backup.
    Re-running is idempotent: identical files are left alone and earlier code_army hook entries
    are replaced, not duplicated; so are the entries of an older install (`~/.claude/lib`) for a
    hook this install wires. Every other hook is kept. The master-coder gate is wired only with
    --with-master-coder-gate; the Code Commander gates always are. The settings hook command and
    the agent frontmatter hook command are rendered from the same placeholder values, so they are
    identical strings. A project install names its hooks folder through `$CLAUDE_PROJECT_DIR`, so
    only the interpreter can be machine-specific. Every file operation is Windows long-path safe.
EXCLUDES: Hook behaviour (`hooks/`); uninstalling; installing third-party tools such as ruff.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent
MIN_PYTHON = (3, 10)
# The skills whose scripts run with the hooks interpreter, and the Python they were verified on.
SCRIPT_SKILLS = ("testing-forces", "deploy-testing-forces", "execute-testing-forces")
SCRIPT_PYTHON = (3, 12)
VERSION_PROBE_SECONDS = 30
# Former skill names -> current names; install.py never deletes, so an old copy can linger.
RENAMED_SKILLS = {"writing-lean-tests": "deploy-testing-forces",
                  "proving-tests-with-mutants": "execute-testing-forces"}
SKIPPED_NAMES = frozenset(
    {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".venv", "venv", ".git"}
)
SKIPPED_HOOK_ENTRIES = frozenset({"tests", ".gitignore"})
HOOKS_SUBDIR = Path("code_army") / "hooks"
PROJECT_HOOKS = "$CLAUDE_PROJECT_DIR/.claude/code_army/hooks"
DISPATCHER = "global_hooks.py"
DISPATCHER_MARK = "code_army/hooks/global_hooks.py"
# What the entries of an older install of these hooks run from `~/.claude/lib`, as it wrote them.
OLDER_DISPATCHER = re.compile(r"""/\.claude/lib/global_hooks\.py["']?\s+(?P<hook>[\w-]+)""")
OLDER_PLAN_GATE = re.compile(r"""/\.claude/lib["']?\s.*-m tools\.code_commander\.plan_gate\b""")
PYTHON_KEY = "{{CODE_ARMY_PYTHON}}"
HOOKS_KEY = "{{CODE_ARMY_HOOKS}}"
CLAUDE_KEY = "{{CLAUDE_DIR}}"
SESSION_MATCHER = "startup|resume|clear|compact"
FILE_TOOLS = "Edit|Write|MultiEdit|NotebookEdit"
# Each PreToolUse call has one Code Commander handler, so these two matchers must not overlap
# (hooks/tools/code_commander/hook_entry.py).
OPEN_TOOLS = "Skill|SubagentHandback"
CLOSED_TOOLS = f"^(?!(?:{OPEN_TOOLS})$)"
# (event, matcher, hook name and its flag, timeout seconds); None means the entry has no matcher.
CODE_COMMANDER_ENTRIES = (
    ("SessionStart", SESSION_MATCHER, "code-commander", 60),
    ("PreToolUse", OPEN_TOOLS, "code-commander --fails-open", 60),
    ("PreToolUse", CLOSED_TOOLS, "code-commander --fails-closed", 60),
    ("PreToolUse", "SubagentHandback", "plan-gate", 60),
    ("PostToolUse", "Agent|Bash|Write", "code-commander", 60),
    ("PostToolUseFailure", "Bash", "code-commander", 60),
    ("UserPromptSubmit", None, "code-commander", 60),
    ("SubagentStop", None, "code-commander", 60),
    ("SubagentStop", "cc-slice-auditor", "plan-gate", 60),
    ("Stop", None, "code-commander", 60),
)
# The entries whose failure to run must block the event instead of letting it through.
BLOCKING_HOOKS = frozenset({"code-commander", "code-commander --fails-closed"})
MASTER_CODER_ENTRIES = (
    ("SessionStart", SESSION_MATCHER, "master-coder", 30),
    ("PreToolUse", FILE_TOOLS, "master-coder", 30),
    ("PostToolUse", f"Skill|{FILE_TOOLS}", "master-coder", 60),
)


def long_path(path: Path) -> Path:
    """Return a path Windows can use beyond its 260-character limit; unchanged elsewhere.

    Skill folders nest deeply (select-algorithm's snapshot files), so a clone or `.claude` folder
    under a long path would otherwise lose files: without the prefix, `is_file()` on such a path
    is simply False on Windows when long paths are not enabled.
    """
    if os.name != "nt":
        return path
    text = str(path.absolute())
    prefix = "\\\\?\\"
    return path if text.startswith(prefix) else Path(prefix + text)


class InstallError(RuntimeError):
    """The install cannot proceed; the message says why and what to do."""


@dataclass(frozen=True)
class Placement:
    """One file to install: its source, its destination and the exact bytes to write there."""

    source: Path
    target: Path
    content: bytes

    @property
    def status(self) -> str:
        target = long_path(self.target)
        if not target.is_file():
            return "new"
        return "unchanged" if target.read_bytes() == self.content else "differs"


def posix(path: Path) -> str:
    return path.as_posix()


def placeholders(claude_dir: Path, python: str, project: bool) -> dict[str, str]:
    """Return the install placeholders and their values for this target.

    The interpreter is always double-quoted, so the settings command and the agent frontmatter
    command come out identical. Agent frontmatter holds the values inside single-quoted YAML, so
    no value may contain `'`.
    """
    values = {
        PYTHON_KEY: f'"{python}"',
        HOOKS_KEY: PROJECT_HOOKS if project else posix(claude_dir / HOOKS_SUBDIR),
        CLAUDE_KEY: posix(claude_dir),
    }
    quoted = [value for value in values.values() if "'" in value]
    if quoted:
        raise InstallError(f"these paths contain a single quote, which the installed agent "
                           f"frontmatter cannot hold: {quoted}; install from another location")
    return values


def rendered(source: Path, values: dict[str, str]) -> bytes:
    """Return a file's bytes to install: `.md` files get their placeholders filled in."""
    try:
        data = long_path(source).read_bytes()
    except OSError as error:
        raise InstallError(f"cannot read {posix(source)}: {error}") from error
    if source.suffix != ".md":
        return data
    text = data.decode("utf-8")
    for key, value in values.items():
        text = text.replace(key, value)
    return text.encode("utf-8")


def tree_files(folder: Path, skipped_top: frozenset[str] = frozenset()) -> list[Path]:
    """Return the files under a folder, without caches, virtual environments and skipped entries.

    The walk runs on the long-path form, so no file is skipped for the length of its path.
    """
    base = long_path(folder)
    files = []
    for path in sorted(base.rglob("*")):
        parts = path.relative_to(base).parts
        if parts[0] in skipped_top or SKIPPED_NAMES.intersection(parts) or not path.is_file():
            continue
        files.append(folder.joinpath(*parts))
    return files


def source_pairs(claude_dir: Path) -> list[tuple[Path, Path]]:
    """Return (source, destination) for every file the install copies."""
    pairs = [(path, claude_dir / path.relative_to(REPO)) for path in tree_files(REPO / "skills")]
    agents = REPO / "agents"
    pairs += [(path, claude_dir / "agents" / path.name) for path in tree_files(agents)
              if path.parent == agents and path.suffix == ".md"]
    hooks = REPO / "hooks"
    pairs += [(path, claude_dir / HOOKS_SUBDIR / path.relative_to(hooks))
              for path in tree_files(hooks, SKIPPED_HOOK_ENTRIES)]
    return pairs


def plan(claude_dir: Path, values: dict[str, str]) -> list[Placement]:
    """Return every file placement of this install."""
    return [Placement(source, target, rendered(source, values))
            for source, target in source_pairs(claude_dir)]


def hook_command(values: dict[str, str], name: str) -> str:
    """Return the command one hook entry runs; the same text the agent frontmatter receives."""
    return f'{values[PYTHON_KEY]} -I "{values[HOOKS_KEY]}/{DISPATCHER}" {name}'


def hooks_block(values: dict[str, str], with_master_coder: bool) -> dict:
    """Return the `hooks` mapping that wires the gates, in settings form."""
    entries = list(CODE_COMMANDER_ENTRIES)
    if with_master_coder:
        entries = list(MASTER_CODER_ENTRIES) + entries
    block: dict[str, list] = {}
    for event, matcher, name, timeout in entries:
        group: dict = {"matcher": matcher} if matcher else {}
        hook = {"type": "command", "command": hook_command(values, name), "timeout": timeout}
        group["hooks"] = [{**hook, "onFailure": "block"} if name in BLOCKING_HOOKS else hook]
        block.setdefault(event, []).append(group)
    return block


def command_text(item: object) -> str:
    """Return a hook entry's command with forward slashes; empty when it has none."""
    command = item.get("command", "") if isinstance(item, dict) else ""
    return str(command).replace("\\", "/")


def older_hook(command: str) -> str | None:
    """Return the name of the hook an older install's entry runs; None for any other command."""
    if OLDER_PLAN_GATE.search(command):
        return "plan-gate"
    dispatched = OLDER_DISPATCHER.search(command)
    return dispatched["hook"] if dispatched else None


def wired_hooks(block: dict) -> set[str]:
    """Return the names of the hooks a hooks block runs, without their flags."""
    commands = [command_text(item) for groups in block.values() for group in groups for item in group["hooks"]]
    return {command.split(f'{DISPATCHER_MARK}" ', 1)[1].split()[0] for command in commands}


def is_replaced(item: object, wired: set[str]) -> bool:
    """Return whether a new block takes this entry's place: an earlier code_army one, or an older
    install's entry for a hook the block wires."""
    command = command_text(item)
    return DISPATCHER_MARK in command or older_hook(command) in wired


def without_replaced(groups: list, wired: set[str]) -> list:
    """Return an event's hook groups without the entries the new block replaces."""
    kept = []
    for group in groups:
        if not isinstance(group, dict):
            kept.append(group)
            continue
        items = [item for item in group.get("hooks") or [] if not is_replaced(item, wired)]
        if items:
            kept.append({**group, "hooks": items})
    return kept


def merged_settings(settings: dict, block: dict) -> dict:
    """Return settings whose code_army hook entries are exactly `block`; other hooks are kept."""
    wired = wired_hooks(block)
    hooks = settings.get("hooks") or {}
    if not isinstance(hooks, dict):
        raise InstallError("the settings file has a `hooks` value that is not an object; fix it first")
    merged = {event: without_replaced(groups, wired) for event, groups in hooks.items()}
    for event, groups in block.items():
        merged[event] = merged.get(event, []) + groups
    return {**settings, "hooks": {event: groups for event, groups in merged.items() if groups}}


def read_settings(settings_file: Path) -> dict:
    if not settings_file.exists():
        return {}
    try:
        settings = json.loads(settings_file.read_text(encoding="utf-8"))
    except ValueError as error:
        raise InstallError(f"{settings_file} is not valid JSON ({error}); fix it first") from error
    if not isinstance(settings, dict):
        raise InstallError(f"{settings_file} is not a JSON object; fix it first")
    return settings


def write_settings(settings_file: Path, block: dict, stamp: str) -> Path | None:
    """Merge the block into the settings file, backing up the old one; return the backup path."""
    settings = read_settings(settings_file)
    backup = None
    if settings_file.exists():
        backup = settings_file.with_name(f"{settings_file.name}.code_army-backup-{stamp}")
        shutil.copy2(settings_file, backup)
    settings_file.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(merged_settings(settings, block), indent=2) + "\n"
    settings_file.write_text(text, encoding="utf-8")
    return backup


def install_files(placements: list[Placement], claude_dir: Path, stamp: str) -> None:
    """Write new and differing files; differing ones are backed up first (only with --force)."""
    backup_root = claude_dir / "code_army" / f"backup-{stamp}"
    for placement in placements:
        status = placement.status
        if status == "unchanged":
            continue
        try:
            if status == "differs":
                backup = long_path(backup_root / placement.target.relative_to(claude_dir))
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(long_path(placement.target), backup)
            target = long_path(placement.target)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(placement.content)
        except OSError as error:
            raise InstallError(f"cannot write {posix(placement.target)}: {error}") from error


def not_installed(placements: list[Placement]) -> list[Placement]:
    """Return the placements whose target is missing or differs after the copy."""
    return [placement for placement in placements if placement.status != "unchanged"]


def report(placements: list[Placement], claude_dir: Path) -> dict[str, int]:
    """Print one line per new or differing file and return the count of each status."""
    counts = {"new": 0, "unchanged": 0, "differs": 0}
    for placement in placements:
        status = placement.status
        counts[status] += 1
        if status != "unchanged":
            print(f"  {status:9} {posix(placement.target.relative_to(claude_dir))}")
    return counts


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Install code_army into a Claude Code .claude folder.")
    parser.add_argument("--project", type=Path,
                        help="install into DIR/.claude instead of ~/.claude")
    parser.add_argument("--with-master-coder-gate", action="store_true",
                        help="also wire the optional master-coder entry gate")
    parser.add_argument("--dry-run", action="store_true", help="show what would happen; write nothing")
    parser.add_argument("--force", action="store_true",
                        help="overwrite files that differ (old copies go to code_army/backup-<time>/)")
    parser.add_argument("--write-settings", action="store_true",
                        help="merge the hooks block into the target settings file (after a backup)")
    parser.add_argument("--python", default=sys.executable,
                        help="interpreter the hooks run with: a file path (default: the one running "
                             "this script) or a command name on PATH, such as python3, written "
                             "as given so the installed files stay machine-independent")
    return parser.parse_args(argv)


def target_dir(args: argparse.Namespace) -> Path:
    base = args.project.expanduser() if args.project else Path.home()
    return (base / ".claude").resolve()


def settings_path(claude_dir: Path, project: bool) -> Path:
    """Return the settings file the block belongs in: per machine for a project install."""
    return claude_dir / ("settings.local.json" if project else "settings.json")


def interpreter(requested: str) -> str:
    """Return the interpreter as the hooks will name it: an absolute path, or a bare command."""
    if Path(requested).is_file():
        return posix(Path(requested).absolute())
    if os.sep not in requested and "/" not in requested and shutil.which(requested):
        return requested
    raise InstallError(f"--python {requested} is neither a file nor a command on PATH")


def interpreter_version(python: str) -> tuple[int, int] | None:
    """Return the interpreter's (major, minor) version, or None when it cannot be run."""
    probe = [python, "-I", "-c", "import sys; print(*sys.version_info[:2])"]
    try:
        result = subprocess.run(probe, capture_output=True, text=True, errors="replace",
                                check=False, timeout=VERSION_PROBE_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return None
    parts = result.stdout.split()
    if result.returncode != 0 or len(parts) != 2 or not all(part.isdigit() for part in parts):
        return None
    return int(parts[0]), int(parts[1])


def script_python_warning(python: str) -> str | None:
    """Return the warning for an interpreter the testing-forces scripts cannot rely on, else None."""
    version = interpreter_version(python)
    if version is not None and version >= SCRIPT_PYTHON:
        return None
    found = "could not be run" if version is None else f"is Python {version[0]}.{version[1]}"
    needed = f"{SCRIPT_PYTHON[0]}.{SCRIPT_PYTHON[1]}"
    return (f"warning: the interpreter {python} {found}; {', '.join(SCRIPT_SKILLS)} run their "
            f"scripts with it and need Python {needed} or later. {hooks_scope(version)} "
            f"Re-run with --python <a Python {needed}+ interpreter>.")


def hooks_scope(version: tuple[int, int] | None) -> str:
    """Return the sentence saying whether the hooks still run with an interpreter of this version."""
    if version is None:
        return "The hooks run with it too, so they may fail as well."
    if version < MIN_PYTHON:
        return "The hooks run with it too, so they will fail as well."
    return "The hooks still work with it."


def renamed_skill_warnings(claude_dir: Path) -> list[str]:
    """Return one warning per old copy of a renamed skill that is still in the target folder."""
    return [f"warning: {posix(claude_dir / 'skills' / old)} is an old copy of {new} under its "
            f"former name; remove that folder (install.py never deletes files)"
            for old, new in RENAMED_SKILLS.items()
            if long_path(claude_dir / "skills" / old).is_dir()]


def print_warnings(python: str, claude_dir: Path) -> None:
    """Print the interpreter and renamed-skill warnings to stderr; they never stop the install."""
    for warning in filter(None, [script_python_warning(python), *renamed_skill_warnings(claude_dir)]):
        print(warning, file=sys.stderr)


def check_environment() -> None:
    if sys.version_info < MIN_PYTHON:
        raise InstallError(f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ is required")
    if shutil.which("git") is None:
        print("warning: git is not on PATH; the Code Commander gates need it", file=sys.stderr)


def run(args: argparse.Namespace) -> int:
    check_environment()
    python = interpreter(args.python)
    project = args.project is not None
    claude_dir = target_dir(args)
    values = placeholders(claude_dir, python, project)
    print_warnings(python, claude_dir)
    placements = plan(claude_dir, values)
    print(f"code_army -> {posix(claude_dir)}" + (" (dry run)" if args.dry_run else ""))
    counts = report(placements, claude_dir)
    print(f"  {counts['new']} new, {counts['unchanged']} unchanged, {counts['differs']} differ")
    if counts["differs"] and not args.force:
        print("Refused: the files marked `differs` are not code_army's current copies. Nothing was "
              "written. Re-run with --force to overwrite them (the old copies are backed up).",
              file=sys.stderr)
        return 1
    block = hooks_block(values, args.with_master_coder_gate)
    settings_file = settings_path(claude_dir, project)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    if not args.dry_run:
        install_files(placements, claude_dir, stamp)
        missing = not_installed(placements)
        if missing:
            for placement in missing:
                print(f"  not installed: {posix(placement.target)}", file=sys.stderr)
            print(f"Failed: {len(missing)} files did not land intact; see the list above.",
                  file=sys.stderr)
            return 1
    print(f"\n{settings_file.name} hooks block:")
    print(json.dumps({"hooks": block}, indent=2))
    if args.write_settings and not args.dry_run:
        backup = write_settings(settings_file, block, stamp)
        print(f"\nMerged into {posix(settings_file)}"
              + (f" (backup: {backup.name})" if backup else " (new file)"))
    else:
        print(f"\nAdd this block to {posix(settings_file)} (merge with any hooks already there), "
              "or re-run with --write-settings to merge it for you.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        return run(args)
    except InstallError as error:
        print(f"install.py: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
