"""Claude Code hook adapter for the optional master-coder entry gate and its lint feedback.

INTENT: Make every Claude Code edit of governed production code pass through a master-coder
    skill (`master-coder-ICAA`, or a skill named `master-coder` where one is installed), keep the
    gate's Rule in every session, and report ruff's result after each governed Python edit.
OWNS: Translation of Claude Code hook events (SessionStart, PreToolUse, PostToolUse) into
    deny / additional-context responses; the ephemeral per-session entry markers; delivery of the
    bundled Rule (`rules/master-coder-trigger.md` next to this package) at every session start and
    after compaction.
INPUTS: One Claude Code hook event as JSON on stdin; `MASTER_CODER_STATE_DIR` (optional override
    of the marker directory); `MASTER_CODER_RUFF_VERSION` (optional ruff version pin);
    `CLAUDE_PROJECT_DIR` (optional ruff location).
OUTPUTS: A JSON hook response on stdout, or nothing when the event needs no response.
    Exit 0 on every handled event; exit 1 with `MASTER_CODER_HOOK_ANOMALY` on stderr when the
    event cannot be read, which Claude Code treats as a non-blocking error.
INVARIANTS: Never emits `allow`, so ordinary permission rules and prompts still apply. Entry
    counts only for a successful `Skill` call naming exactly one of `ENTRY_SKILL_NAMES`, scoped to
    one session and one agent (main conversation or a single subagent). Compaction clears the
    session's entries. Markers live outside the repository and are never acceptance evidence.
    Without ruff the gate still gates; it says once per session that no lint feedback follows.
ASSUMES: Claude Code event shapes captured in `tests/fixtures/master_coder/`.
EXCLUDES: Mode classification, design certificates, semantic review, and edits made through
    Bash or other non-file tools, which this adapter cannot observe.
DEPENDS_ON: `tools.master_coder.classify`.
SOURCE_OF_TRUTH: master-coder skill contract, Authority boundary (enter the skill for every
    production edit), §6.1 (the repository's linter on touched files), §25 (ephemeral
    diagnostics), §29 (fail open with an explicit anomaly).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from tools.master_coder.classify import configured_roots, is_governed_production_path

SHIPPED_SKILL = "master-coder-ICAA"
ENTRY_SKILL_NAMES = frozenset({SHIPPED_SKILL, "master-coder"})
GATED_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
STATE_DIR_ENV = "MASTER_CODER_STATE_DIR"
RUFF_PIN_ENV = "MASTER_CODER_RUFF_VERSION"
MAIN_AGENT = "main"
ANOMALY = "MASTER_CODER_HOOK_ANOMALY"
RULE = Path(__file__).resolve().parents[2] / "rules" / "master-coder-trigger.md"
NO_RUFF_MARKER = "no-ruff.noted"


class HookEventError(ValueError):
    """The hook input is not a readable Claude Code event."""


def read_event(raw: str) -> dict:
    """Return the decoded hook event or raise HookEventError."""
    try:
        event = json.loads(raw)
    except json.JSONDecodeError as error:
        raise HookEventError(f"stdin is not JSON: {error}") from error
    if not isinstance(event, dict) or "hook_event_name" not in event:
        raise HookEventError("event has no hook_event_name")
    return event


def _safe_component(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", value) or "_"


def state_dir() -> Path:
    """Return the ephemeral marker directory, outside every repository by default."""
    override = os.environ.get(STATE_DIR_ENV)
    if override:
        return Path(override)
    return Path(tempfile.gettempdir()) / "master-coder"


def session_dir(event: dict) -> Path:
    """Return the marker directory of the event's session."""
    return state_dir() / _safe_component(str(event["session_id"]))


def entry_marker(event: dict) -> Path:
    """Return the marker proving that this session agent entered a master-coder skill."""
    agent = str(event.get("agent_id") or MAIN_AGENT)
    return session_dir(event) / f"{_safe_component(agent)}.entered"


def is_master_coder_entry(event: dict) -> bool:
    """Return whether a PostToolUse event is a successful entry-skill call."""
    if event.get("tool_name") != "Skill":
        return False
    if event.get("tool_input", {}).get("skill") not in ENTRY_SKILL_NAMES:
        return False
    return event.get("tool_response", {}).get("success") is True


def record_entry(event: dict) -> None:
    """Persist the entry marker for this session agent."""
    marker = entry_marker(event)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(str(event.get("tool_use_id", "")), encoding="utf-8")


def clear_session(event: dict) -> None:
    """Forget every entry of the session so compaction forces re-entry."""
    shutil.rmtree(session_dir(event), ignore_errors=True)


def rule_context() -> str:
    """Return the bundled master-coder Rule text, or an anomaly when it is missing."""
    if not RULE.is_file():
        return f"{ANOMALY}: the master-coder Rule {RULE.as_posix()} is missing; reinstall code_army."
    return "master-coder gate Rule:\n" + RULE.read_text(encoding="utf-8")


def session_start_response() -> dict:
    """Return the SessionStart response that injects the Rule."""
    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": rule_context(),
        }
    }


def target_path(event: dict) -> Path | None:
    """Return the absolute file a file-tool event targets, if it names one."""
    tool_input = event.get("tool_input", {})
    raw = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        path = Path(event.get("cwd") or os.getcwd()) / path
    return path


def checkout_root(path: Path) -> Path | None:
    """Return the nearest enclosing checkout (main repository or worktree) of a path."""
    for candidate in path.parents:
        if (candidate / ".git").exists():
            return candidate
    return None


def governed_target(event: dict) -> tuple[Path, str] | None:
    """Return (checkout root, relative path) when the event edits governed production code."""
    path = target_path(event)
    if path is None:
        return None
    root = checkout_root(path)
    if root is None:
        return None
    relative = path.relative_to(root).as_posix()
    if not is_governed_production_path(relative, configured_roots(root)):
        return None
    return root, relative


def deny_response(event: dict, relative: str) -> dict:
    """Return the PreToolUse response that blocks an un-entered governed edit."""
    who = "subagent" if event.get("agent_id") else "session"
    reason = (
        f"master-coder gate: {relative} is governed production code and this {who} has not "
        f"entered a master-coder skill since its start or last compaction. Invoke the Skill "
        f'(Skill tool, skill "{SHIPPED_SKILL}"), follow it, then retry the edit. '
        "Tests, docs and the roots listed in .claude/master-coder-non-production.txt are not gated."
    )
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def gate_edit(event: dict) -> dict | None:
    """Return a deny response for a governed edit made before entering a master-coder skill."""
    governed = governed_target(event)
    if governed is None or entry_marker(event).exists():
        return None
    return deny_response(event, governed[1])


def ruff_candidates(root: Path) -> list[Path]:
    """Return ruff locations in preference order: checkout venv, project venv, interpreter, PATH."""
    roots = [root]
    project = os.environ.get("CLAUDE_PROJECT_DIR")
    if project:
        roots.append(Path(project))
    candidates = [r / ".venv" / sub for r in roots for sub in ("Scripts/ruff.exe", "bin/ruff")]
    interpreter_dir = Path(sys.executable).resolve().parent
    candidates += [interpreter_dir / "ruff.exe", interpreter_dir / "ruff"]
    found = shutil.which("ruff")
    if found:
        candidates.append(Path(found))
    return candidates


def ruff_version(candidate: Path) -> str:
    """Return the version a ruff executable reports, or an empty string when it does not run."""
    try:
        words = subprocess.run(
            [str(candidate), "--version"], check=False, capture_output=True, text=True
        ).stdout.split()
    except OSError:
        return ""
    return words[-1] if words else ""


def usable_ruff(root: Path) -> tuple[Path, str] | None:
    """Return the first ruff and its version that meets the optional pin, or None."""
    pin = os.environ.get(RUFF_PIN_ENV, "").strip()
    for candidate in ruff_candidates(root):
        if not candidate.is_file():
            continue
        version = ruff_version(candidate)
        if version and (not pin or version == pin):
            return candidate, version
    return None


def missing_ruff_context(event: dict, relative: str) -> str | None:
    """Say once per session that no lint feedback follows; None after the first time."""
    marker = session_dir(event) / NO_RUFF_MARKER
    if marker.exists():
        return None
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(relative, encoding="utf-8")
    pin = os.environ.get(RUFF_PIN_ENV, "").strip()
    wanted = f"ruff {pin}" if pin else "ruff"
    return (
        f"master-coder §6.1: {wanted} is not installed, so this gate gives no lint feedback this "
        f"session (first noticed on {relative}). Run the repository's configured linter on the "
        "touched files yourself before claiming VERIFIED_LOCAL."
    )


def lint_context(root: Path, relative: str, ruff: Path, version: str) -> str:
    """Run ruff on one touched file and describe the §6.1 consequence."""
    result = subprocess.run(
        [str(ruff), "check", "--output-format", "concise", relative],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        return (
            f"master-coder §6.1: ruff {version} is clean on {relative}. Still state each "
            "touched function's one responsibility and separate combined checks before "
            "VERIFIED_LOCAL."
        )
    return (
        f"master-coder §6.1: ruff {version} reported findings on {relative}:\n"
        f"{result.stdout.strip()}\nResolve them without changing a configured threshold; an "
        "unresolved finding makes the outcome INCOMPLETE, not VERIFIED_LOCAL."
    )


def lint_response(event: dict) -> dict | None:
    """Return the PostToolUse lint feedback for a governed Python edit."""
    governed = governed_target(event)
    if governed is None or not governed[1].endswith((".py", ".pyi")):
        return None
    root, relative = governed
    ruff = usable_ruff(root)
    text = lint_context(root, relative, *ruff) if ruff else missing_ruff_context(event, relative)
    if text is None:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}


def respond(event: dict) -> dict | None:
    """Route one hook event to its handler and return the hook response, if any."""
    name = event["hook_event_name"]
    tool = event.get("tool_name")
    if name == "SessionStart" and event.get("source") == "compact":
        clear_session(event)
    if name == "SessionStart":
        return session_start_response()
    if name == "PreToolUse" and tool in GATED_TOOLS:
        return gate_edit(event)
    elif name == "PostToolUse" and is_master_coder_entry(event):
        record_entry(event)
    elif name == "PostToolUse" and tool in GATED_TOOLS:
        return lint_response(event)
    return None


def main() -> int:
    try:
        response = respond(read_event(sys.stdin.read()))
    except (HookEventError, KeyError, OSError) as error:
        print(f"{ANOMALY}: {error}", file=sys.stderr)
        return 1
    if response is not None:
        print(json.dumps(response))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
