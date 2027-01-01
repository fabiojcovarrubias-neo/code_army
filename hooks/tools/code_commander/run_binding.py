"""Which run a Claude Code session belongs to, and whether a run is over.

INTENT: The hook's `cwd` follows the session's `cd` (hooks reference, 2026-12-21), so a run
    resolved from the cwd alone is lost when the session leaves its checkout. The first event a
    live run answers binds the session to that run; from then on the run governs the session
    wherever it works, until the run is over or its pointer no longer names it.
OWNS: The binding file `<CLAUDE_PROJECT_DIR>/.code_commander/sessions/<session_id>`, holding the
    bound run's directory; the bound run's mark for the session
    (`runs/<id>/sessions/<session_id>`); the stop permit (`sessions/<session_id>.stop`) that
    keeps the Architect's STOP while a binding is corrupt; the ledger kinds that end a run
    (`closed`, the Architect's `stop`, the hook's `released`) and the tests of an ended run
    (`run_over`, `stopped`, `released`).
INPUTS: The session id from the hook input or, in a Bash command, `CLAUDE_CODE_SESSION_ID`;
    `CLAUDE_PROJECT_DIR`, the directory the session started in (in the completion audit, the
    directory its recorded command names: `run_state.audit_rerun_command`).
OUTPUTS: The bound run, or None; one binding file and one run mark written per session and
    run; a stop permit, written on the Architect's STOP and removed at the next binding.
INVARIANTS: A binding governs only while it is valid: the bound run's checkout still has a
    pointer naming that run and `run_over` is False. The run mark is written before the binding,
    and a binding naming a live run without the session's mark is forged. A binding the hook
    cannot write raises
    `BindingError`, and the hook answers closed (`hook_failures`): no `CLAUDE_PROJECT_DIR`, no
    session id, or one that is not a plain identifier (it names the file, which must never
    leave the sessions folder). A binding file that names no absolute run directory, cannot be
    read, or is forged raises `BindingError` too; the hook answers it closed, never as a run
    conflict, and only the Architect's STOP (its permit) lets the session stop.
ASSUMES: `CLAUDE_PROJECT_DIR` stays the directory the session started in, even after the
    session enters a worktree; a subagent's events carry its parent's `session_id` (captured,
    Claude Code 2.1.293 and the 2026-11 desktop app; the reference does not say);
    `CLAUDE_CODE_SESSION_ID` matches the hook's `session_id` in Bash and PowerShell and is
    updated on `/clear` (environment variable reference, read 2026-12-21), so a subagent's
    Bash command carries its parent's id as its events do. Bash and PowerShell commands get no
    `CLAUDE_PROJECT_DIR` (checked live, 2026-12-21), which is why the audit's command names
    the directory instead.
PRESERVES: `host_events.project_root`'s cwd rules for a session no valid binding names.
EXCLUDES: Choosing the run from the cwd (`host_events.project_root`); protecting the binding
    files, marks and permits from the session's own tools (`run_guard`, best-effort for
    commands); the answer to a corrupt binding (`hook_failures.run_record_fault`); removing stale
    bindings, which expire by the run's state and are left in place. After `/clear` the
    session has a new id and so no binding until a live run answers it again. After
    `--continue`, or `--resume` without an id, `CLAUDE_CODE_SESSION_ID` may hold the startup
    id instead (reference); the reference says nothing of the hook's `session_id` across a
    resume or a compaction, and nothing here assumes either way.
DEPENDS_ON: `run_state` (the run layout and its ledger).
SOURCE_OF_TRUTH: ADR-CCTF-CC-TEST-FLOW section "Ruling of 2026-12-21 03:25 UTC"; contract
    Appendix A row "Fail-closed run hooks".
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from tools.code_commander.run_state import RUN_ROOT, RUNS_DIR, ActiveRun, active_run, rows_of_kind

# The ledger rows that end a run: the hook's close at an accepted COMPLETE, the Architect's
# recorded stop (§11.2), and the hook's release of a BLOCKED run whose pointer the session
# empties (Code Commander step 10), which ends it as a stop does.
CLOSED_KIND = "closed"
ARCHITECT_STOP_KIND = "stop"
RELEASED_KIND = "released"
SESSIONS_DIR = RUN_ROOT / "sessions"
SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
# A bound run keeps a mark for each session bound to it, so a binding that names any other live
# run is forged; a permit is the Architect's STOP kept while a session's binding is corrupt.
RUN_MARKS = SESSIONS_DIR.name
STOP_PERMIT_SUFFIX = ".stop"


class BindingError(RuntimeError):
    """A session's binding cannot be written, or a binding file cannot be read."""


def run_over(run: ActiveRun) -> bool:
    """Return whether the run ended: closed at COMPLETE, stopped, or released while BLOCKED."""
    return bool(rows_of_kind(run, CLOSED_KIND) or stopped(run))


def released(run: ActiveRun) -> bool:
    """Return whether the hook released the run when its BLOCKED pointer was to be emptied
    (Code Commander step 10): only its hook-owned files stay gated (`claude_hook.file_gate`)."""
    return bool(rows_of_kind(run, RELEASED_KIND))


def stopped(run: ActiveRun) -> bool:
    """Return whether the run ended unclosed, never to resume: the Architect stopped it, or the
    hook released it when its BLOCKED pointer was emptied."""
    return bool(rows_of_kind(run, ARCHITECT_STOP_KIND) or rows_of_kind(run, RELEASED_KIND))


def binding_file(project_dir: str | None, session_id: str) -> Path:
    """Return the session's binding file; raise BindingError when the session has none."""
    if not project_dir:
        raise BindingError("CLAUDE_PROJECT_DIR is not set: the session cannot be bound")
    if not SESSION_ID.fullmatch(session_id):
        raise BindingError(f"session id {session_id!r} is not a plain identifier")
    return Path(project_dir) / SESSIONS_DIR / session_id


def bound_run(project_dir: str | None, session_id: str) -> ActiveRun | None:
    """Return the live run the session is bound to, or None when no valid binding names one."""
    if not project_dir or not SESSION_ID.fullmatch(session_id):
        return None  # `bind` refuses such a session, so no binding can name it
    path = binding_file(project_dir, session_id)
    if not path.is_file():
        return None
    directory = _bound_directory(path)
    run = active_run(directory.parents[2])
    if run is None or not _same_directory(run.directory, directory) or run_over(run):
        return None  # the bound run ended or its pointer moved on: the binding expired
    if not (run.directory / RUN_MARKS / session_id).is_file():
        raise BindingError(f"session binding {path} names a run this session was never bound to")
    return run


def bind(session_id: str, run: ActiveRun) -> None:
    """Bind the session to the live run answering it, unless that binding is already in place."""
    path = binding_file(os.environ.get("CLAUDE_PROJECT_DIR"), session_id)
    _permit_file(path).unlink(missing_ok=True)  # a permit answers one corrupt binding only
    mark = run.directory / RUN_MARKS / session_id
    if not mark.is_file():  # written first: a reader never sees a binding its run disowns
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text("", encoding="utf-8")
    if path.is_file() and _same_directory(_bound_directory(path), run.directory):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_name(f"{path.name}.tmp")
    staged.write_text(str(run.directory.resolve()), encoding="utf-8")
    os.replace(staged, path)  # a reader never sees a half-written binding


def grant_stop_permit(session_id: str) -> None:
    """Keep the Architect's STOP for a session whose run cannot be established (a corrupt
    binding, an unreadable ledger), so its next stop passes; the session may never have been
    bound, so the bindings folder is made."""
    path = _permit_file(binding_file(os.environ.get("CLAUDE_PROJECT_DIR"), session_id))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("STOP", encoding="utf-8")


def has_stop_permit(session_id: str) -> bool:
    """Return whether the Architect's STOP is kept for the session (`grant_stop_permit`)."""
    return _permit_file(binding_file(os.environ.get("CLAUDE_PROJECT_DIR"), session_id)).is_file()


def _permit_file(binding: Path) -> Path:
    return binding.with_name(f"{binding.name}{STOP_PERMIT_SUFFIX}")


def _bound_directory(path: Path) -> Path:
    """Return the run directory a binding file names; raise BindingError if it names none."""
    try:
        directory = Path(path.read_text(encoding="utf-8").strip())
    except (OSError, UnicodeDecodeError) as error:
        raise BindingError(f"session binding {path} cannot be read: {error}") from error
    if not directory.is_absolute() or len(directory.parents) < 3:
        raise BindingError(f"session binding {path} names no run directory")
    if directory.parent.name != RUNS_DIR.name or directory.parents[1].name != RUN_ROOT.name:
        raise BindingError(f"session binding {path} names no run directory")
    return directory


def _same_directory(left: Path, right: Path) -> bool:
    return os.path.normcase(str(left.resolve())) == os.path.normcase(str(right.resolve()))
