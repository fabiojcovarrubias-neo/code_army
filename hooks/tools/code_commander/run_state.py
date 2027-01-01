"""Persisted state of one Code Commander run, as the hooks read and append it.

INTENT: Give the Code Commander hooks one reader and appender for the run directory the
    contract defines, so every hook decision rests on the same files and the same state key.
OWNS: Run-directory layout (`.code_commander/current`, `runs/<id>/run.json`,
    `expectations.tsv`, `ledger.tsv`); TSV reading and hook-side ledger appends; the derived
    views the hooks enforce (current proof commands, the audit re-run command a testing-skills
    row records, registered proof files, approvals, audit verdicts, the run file's base commit,
    row times, idle time); the last-event marker; the ledger lock; the state key.
INPUTS: The project root; the run files written by Code Commander and the proof author.
OUTPUTS: Parsed rows and views; appended ledger and expectation rows; the state key (a git
    tree id) and file blob ids.
INVARIANTS: The ledger is append-only and written only here, one row at a time under an
    exclusive lock: parallel tool calls run hook processes at once, and an unlocked append on
    Windows is seek-then-write, so concurrent rows overwrote each other (a run that
    launched four auditors at once lost an audit-launch row). A counting gate holds the same lock across its read, decision
    and append (`ledger_locked`, re-entrant in one process), so tool calls made at once never
    decide on the same count (§11.8). The expectation log is only ever appended to, here under the
    same lock, with the rows a testing-skills run's hooks write (§11.1). The state key
    changes no ref, stash, branch or working file, and never covers the run directory, whether or
    not the project git-ignores it: the hooks write there on every event, so a key covering it
    would never match a recorded verdict. Only the
    latest claim row per claim, and the latest harness row per map entry, is current.
ASSUMES: The project is a git repository and git is on PATH (§11.3); outside one the state key
    raises RunStateError, so COMPLETE stays blocked.
PRESERVES: Run-file ownership by Code Commander; no hook writes `run.json`.
EXCLUDES: Hook event parsing and decisions (`claude_hook`); proof execution; contract semantics.
DEPENDS_ON: git (`rev-parse`, `add -A`, `write-tree`) with a temporary `GIT_INDEX_FILE`.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §3.6 (expectation log rows), §3.6.2 and §11.7
    (the audit re-run as a row's proof command), §11.1 (registered proof files), §11.2 (run
    directory, base commit and verification ledger), §11.3 (state key),
    §11.8 (run start and idle time for the active-time budget); pstack `ledger.tsv` practice.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

if os.name == "nt":
    import msvcrt

    def _lock(handle: BinaryIO) -> None:
        # LK_LOCK retries for about ten seconds, then raises OSError (the hook's anomaly path).
        msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)

    def _unlock(handle: BinaryIO) -> None:
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock(handle: BinaryIO) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)

    def _unlock(handle: BinaryIO) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

RUN_ROOT = Path(".code_commander")
CURRENT_POINTER = RUN_ROOT / "current"
RUNS_DIR = RUN_ROOT / "runs"
# `ladder` and `round` place a repair-cycle row (§11.8); older ledgers simply lack them.
LEDGER_COLUMNS = ("ts", "kind", "claim", "state_key", "verdict", "evidence", "writer",
                  "ladder", "round", "question")
EXPECTATION_COLUMNS = (
    "ts", "kind", "claim", "map_entry", "command", "expected", "supersedes", "blobs"
)
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
ACCEPTED = "ACCEPTED"
AUDIT_RERUN_MODULE = "tools.code_commander.completion_audit"
# The hooks folder: `<claude dir>/code_army/hooks` when installed, `<repository>/hooks` in a clone.
HOOKS_ROOT = Path(__file__).resolve().parents[2]
# The audit command names the project directory of the hook that records it: Bash commands get no
# `CLAUDE_PROJECT_DIR` (checked live 2026-12-21), and the session's binding lies under it.
AUDIT_PROJECT_FLAG = "--project-dir"
AUDIT_VERDICT_PREFIX = "AUDIT_RERUN: "  # the audit re-run's last stdout line starts with it


class RunStateError(ValueError):
    """The active run's files cannot be read."""


@dataclass(frozen=True)
class ActiveRun:
    """The run named by `.code_commander/current` under one project root."""

    root: Path
    directory: Path

    @property
    def run_file(self) -> Path:
        return self.directory / "run.json"

    @property
    def expectations(self) -> Path:
        return self.directory / "expectations.tsv"

    @property
    def ledger(self) -> Path:
        return self.directory / "ledger.tsv"

    @property
    def ledger_lock(self) -> Path:
        """Lock file serialising ledger appends; a separate file, because a Windows byte-range
        lock on the ledger itself would also block its readers."""
        return self.directory / "ledger.lock"

    @property
    def last_event(self) -> Path:
        """Hook-touched marker whose mtime is the time of the run's latest hook event."""
        return self.directory / "last_event"


def active_run(root: Path) -> ActiveRun | None:
    """Return the run the current pointer names, or None when no run is active; raise
    RunStateError when the pointer is not UTF-8 (a run may be active, so it is a fault)."""
    pointer = root / CURRENT_POINTER
    if not pointer.is_file():
        return None
    try:
        run_id = pointer.read_text(encoding="utf-8").strip()
    except UnicodeDecodeError as error:
        raise RunStateError(f"run pointer {pointer} is not UTF-8: {error}") from error
    if not run_id:
        return None
    return ActiveRun(root=root, directory=root / RUNS_DIR / run_id)


def load_run_file(run: ActiveRun) -> dict:
    """Return the run file as a mapping or raise RunStateError."""
    try:
        data = json.loads(run.run_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RunStateError(f"run file {run.run_file} is unreadable: {error}") from error
    if not isinstance(data, dict):
        raise RunStateError(f"run file {run.run_file} is not a JSON object")
    return data


def run_file_digest(run: ActiveRun) -> str:
    """Return the sha256 of the run file bytes, or an empty string when it is absent."""
    if not run.run_file.is_file():
        return ""
    return hashlib.sha256(run.run_file.read_bytes()).hexdigest()


def _read_tsv(path: Path, columns: tuple[str, ...]) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError as error:  # a log no hook wrote: an unreadable run record
        raise RunStateError(f"{path} is not UTF-8: {error}") from error
    return [dict(zip(columns, line.split("\t"))) for line in lines[1:] if line.strip()]


def ledger_rows(run: ActiveRun) -> list[dict[str, str]]:
    """Return the verification ledger rows in append order."""
    return _read_tsv(run.ledger, LEDGER_COLUMNS)


def expectation_rows(run: ActiveRun) -> list[dict[str, str]]:
    """Return the expectation log rows in append order."""
    return _read_tsv(run.expectations, EXPECTATION_COLUMNS)


def now_stamp() -> str:
    """Return the current UTC time in the ledger's timestamp format."""
    return time.strftime(TIME_FORMAT, time.gmtime())


def _clean(value: str) -> str:
    return " ".join(str(value).split())


# Lock files this hook process holds, with their hold depth: a counting gate holds the lock
# across its read, decision and append, and the appends inside it must not wait on it.
_held_locks: dict[Path, int] = {}


@contextmanager
def ledger_locked(run: ActiveRun) -> Iterator[None]:
    """Hold the run's exclusive ledger lock, waiting while another hook process holds it;
    re-entrant within one process, so a gate's read-decide-append is one hold (§11.8)."""
    key = run.ledger_lock.absolute()
    if _held_locks.get(key):
        _held_locks[key] += 1
        try:
            yield
        finally:
            _held_locks[key] -= 1
        return
    run.directory.mkdir(parents=True, exist_ok=True)
    with run.ledger_lock.open("a+b") as handle:
        handle.seek(0)
        _lock(handle)
        _held_locks[key] = 1
        try:
            yield
        finally:
            _held_locks.pop(key, None)
            handle.seek(0)
            _unlock(handle)


def append_ledger(run: ActiveRun, kind: str, **fields: str) -> None:
    """Append one ledger row; the ledger is created with its header on first use."""
    row = {"ts": now_stamp(), "kind": kind, "writer": "hook", **fields}
    line = "\t".join(_clean(row.get(column, "")) for column in LEDGER_COLUMNS) + "\n"
    with ledger_locked(run):
        if not run.ledger.is_file():
            line = "\t".join(LEDGER_COLUMNS) + "\n" + line
        with run.ledger.open("a", encoding="utf-8") as ledger:
            ledger.write(line)


def append_expectation(run: ActiveRun, **fields: str) -> dict[str, str]:
    """Append one expectation-log row and return it; the log keeps its header (§3.6.2)."""
    row = {"ts": now_stamp(), **fields}
    line = "\t".join(_clean(row.get(column, "")) for column in EXPECTATION_COLUMNS) + "\n"
    with ledger_locked(run):
        if not run.expectations.is_file():
            line = "\t".join(EXPECTATION_COLUMNS) + "\n" + line
        with run.expectations.open("a", encoding="utf-8") as log:
            log.write(line)
    return row


def rows_of_kind(run: ActiveRun, kind: str) -> list[dict[str, str]]:
    """Return the ledger rows of one kind in append order."""
    return [row for row in ledger_rows(run) if row.get("kind") == kind]


def row_epoch(row: dict[str, str]) -> float:
    """Return a ledger row's timestamp as epoch seconds."""
    try:
        return float(calendar.timegm(time.strptime(row.get("ts", ""), TIME_FORMAT)))
    except ValueError as error:
        raise RunStateError(f"ledger time is unreadable: {row.get('ts')}") from error


def seconds_since_last_event(run: ActiveRun) -> float | None:
    """Return how long ago the previous hook event of the run fired, or None before the first."""
    if not run.last_event.is_file():
        return None
    return time.time() - run.last_event.stat().st_mtime


def mark_event(run: ActiveRun) -> None:
    """Record that a hook event of the run fired now."""
    run.directory.mkdir(parents=True, exist_ok=True)
    run.last_event.touch()


def idle_seconds(rows: list[dict[str, str]]) -> float:
    """Return the total idle time the given ledger rows' `idle` rows record."""
    try:
        return sum(float(row["evidence"]) for row in rows if row.get("kind") == "idle")
    except (KeyError, ValueError) as error:
        raise RunStateError("an idle row of the ledger is unreadable") from error


def _latest(rows: list[dict[str, str]], key: str) -> dict[str, dict[str, str]]:
    latest: dict[str, dict[str, str]] = {}
    for row in rows:
        latest[row.get(key, "")] = row
    return latest


def current_claim_rows(run: ActiveRun) -> dict[str, dict[str, str]]:
    """Return the latest expectation row per claim; superseded rows are not current."""
    claims = [row for row in expectation_rows(run) if row.get("kind") == "claim"]
    return _latest(claims, "claim")


def current_commands(run: ActiveRun) -> set[str]:
    """Return the proof and harness commands an auditor may run."""
    harness = [row for row in expectation_rows(run) if row.get("kind") == "harness"]
    rows = [*current_claim_rows(run).values(), *_latest(harness, "map_entry").values()]
    commands = {row["command"].strip() for row in rows if row.get("command", "").strip()}
    return {command for command in commands if not _audits_another_project(command)}


def shipped_file(*parts: str) -> Path:
    """Return a file code_army ships with the hooks: in the `.claude` folder that holds
    `code_army/hooks`, else beside the hooks folder in a clone of the repository."""
    installed = HOOKS_ROOT.parent.parent.joinpath(*parts)
    cloned = HOOKS_ROOT.parent.joinpath(*parts)
    return cloned if cloned.is_file() and not installed.is_file() else installed


def module_command(module: str) -> str:
    """Return the command that runs one of this package's command modules from any project: its
    `tools` package is not importable there, so the dispatcher runs it."""
    parts = (Path(sys.executable).as_posix(), "-I", (HOOKS_ROOT / "global_hooks.py").as_posix(), module)
    return " ".join(shlex.quote(part) for part in parts)


def audit_rerun_command() -> str:
    """Return the proof command of every test a testing-skills run registers: the audit re-run
    (§3.6.2, §11.7), run by the hook's own interpreter so the auditor's Bash has the
    repository's environment, naming the hook's project directory, under which the session's
    binding names the run to audit (`run_binding`). Raise RunStateError without one."""
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR")
    if not project_dir:
        raise RunStateError("CLAUDE_PROJECT_DIR is not set: the audit command cannot name it")
    return (f"{module_command(AUDIT_RERUN_MODULE)} "
            f"{AUDIT_PROJECT_FLAG} {shlex.quote(Path(project_dir).as_posix())}")


def audit_project_argument(arguments: list[str]) -> str | None:
    """Return the project directory the audit's arguments name, or None unless they are
    exactly `--project-dir <directory>`."""
    if len(arguments) != 2 or arguments[0] != AUDIT_PROJECT_FLAG or not arguments[1]:
        return None
    return arguments[1]


def _audits_another_project(command: str) -> bool:
    """Return whether `command` runs the audit in any form but the exact one the hook builds now
    from its own project directory: an env assignment, an `env` prefix, an interpreter flag,
    an extra argument or another directory could point the audit at another project's or
    another session's binding (design decision, 2026-12-21)."""
    if AUDIT_RERUN_MODULE not in command:
        return False
    try:
        return command != audit_rerun_command()
    except RunStateError:  # no project directory to build it from: no audit may run
        return True


def base_commit(run: ActiveRun) -> str | None:
    """Return the run file's base commit, HEAD when the run started (§11.2), or None."""
    value = load_run_file(run).get("base_commit")
    return value.strip() if isinstance(value, str) and value.strip() else None


def registered_files(run: ActiveRun) -> set[str]:
    """Return the repository-relative proof files the current claim rows register."""
    files: set[str] = set()
    for row in current_claim_rows(run).values():
        for entry in filter(None, row.get("blobs", "").split(";")):
            files.add(entry.split("=", 1)[0].strip().replace("\\", "/"))
    return files


def approved_files(run: ActiveRun) -> set[str]:
    """Return the proof files the human approved for editing."""
    return {row.get("evidence", "") for row in rows_of_kind(run, "approval")}


def latest_verdicts(run: ActiveRun) -> dict[str, dict[str, str]]:
    """Return the latest audit verdict row per partition."""
    return _latest(rows_of_kind(run, "verdict"), "claim")


def _git(root: Path, args: list[str], env: dict[str, str] | None = None) -> str:
    result = subprocess.run(
        ["git", *args], cwd=root, env=env, check=False, capture_output=True,
        encoding="utf-8", errors="replace",  # git's text, whatever the system's encoding is
    )
    if result.returncode != 0:
        raise RunStateError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def blob_id(root: Path, path: Path) -> str:
    """Return the git blob id of one file's current bytes (`git hash-object`)."""
    return _git(root, ["hash-object", str(path)])


def state_key(root: Path) -> str:
    """Return the git tree id of the working tree, git-ignored paths and the run root excluded."""
    try:
        index = Path(_git(root, ["rev-parse", "--git-path", "index"]))
    except RunStateError as error:
        raise RunStateError(f"{root} is not a usable git repository; Code Commander needs one "
                            f"for its state key (§11.3): {error}") from error
    if not index.is_absolute():
        index = root / index
    with tempfile.TemporaryDirectory() as scratch:
        temporary_index = Path(scratch) / "index"
        if index.is_file():
            # copy2 keeps the index mtime; git compares file mtimes against it to detect
            # same-second ("racy") edits, so a fresh mtime would hide them.
            shutil.copy2(index, temporary_index)
        env = dict(os.environ, GIT_INDEX_FILE=str(temporary_index))
        run_root = RUN_ROOT.as_posix()
        _git(root, ["add", "-A"], env)
        # Drop the run directory from the scratch index: added just now when the project does not
        # ignore it, or already there when it was committed by mistake. (An `:(exclude)` pathspec
        # on `add` fails when the folder is ignored, so the removal is a separate step.)
        _git(root, ["rm", "-r", "-q", "-f", "--cached", "--ignore-unmatch", "--", run_root], env)
        return _git(root, ["write-tree"], env)
