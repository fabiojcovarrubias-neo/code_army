"""Persisted state of one Code Commander run, as the hooks read and append it.

INTENT: Give the Code Commander hooks one reader and appender for the run directory the
    contract defines, so every hook decision rests on the same files and the same state key.
OWNS: Run-directory layout (`.code_commander/current`, `runs/<id>/run.json`,
    `expectations.tsv`, `ledger.tsv`); TSV reading and hook-side ledger appends; the derived
    views the hooks enforce (current proof commands, registered proof files, approvals, audit
    verdicts, row times, idle time); the last-event marker; the ledger lock; the state key.
INPUTS: The project root; the run files written by Code Commander and the proof author.
OUTPUTS: Parsed rows and views; appended ledger rows; the state key (a git tree id).
INVARIANTS: The ledger is append-only and written only here, one row at a time under an
    exclusive lock: parallel tool calls run hook processes at once, and an unlocked append on
    Windows is seek-then-write, so concurrent rows overwrote each other (a run that launched
    four auditors at once lost an audit-launch row). The expectation log is read,
    never written, here. The state key changes no ref, stash, branch or working file, and never
    covers the run directory, whether or not the project git-ignores it: the hooks write there on
    every event, so a key covering it would never match a recorded verdict. Only the
    latest claim row per claim, and the latest harness row per map entry, is current.
ASSUMES: The project is a git repository and git is on PATH (§11.3); outside one the state key
    raises RunStateError, so COMPLETE stays blocked.
PRESERVES: Run-file ownership by Code Commander; no hook writes `run.json`.
EXCLUDES: Hook event parsing and decisions (`claude_hook`); proof execution; contract semantics.
DEPENDS_ON: git (`rev-parse`, `add -A`, `write-tree`) with a temporary `GIT_INDEX_FILE`.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §3.6 (expectation log rows), §11.1
    (registered proof files), §11.2 (run directory and verification ledger), §11.3 (state key),
    §11.8 (run start and idle time for the active-time budget); pstack `ledger.tsv` practice.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import os
import shutil
import subprocess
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
LEDGER_COLUMNS = ("ts", "kind", "claim", "state_key", "verdict", "evidence", "writer")
EXPECTATION_COLUMNS = (
    "ts", "kind", "claim", "map_entry", "command", "expected", "supersedes", "blobs"
)
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
ACCEPTED = "ACCEPTED"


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
    """Return the run the current pointer names, or None when no run is active."""
    pointer = root / CURRENT_POINTER
    if not pointer.is_file():
        return None
    run_id = pointer.read_text(encoding="utf-8").strip()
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
    lines = path.read_text(encoding="utf-8").splitlines()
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


@contextmanager
def _ledger_locked(run: ActiveRun) -> Iterator[None]:
    """Hold the run's exclusive ledger lock, waiting while another hook process holds it."""
    run.directory.mkdir(parents=True, exist_ok=True)
    with run.ledger_lock.open("a+b") as handle:
        handle.seek(0)
        _lock(handle)
        try:
            yield
        finally:
            handle.seek(0)
            _unlock(handle)


def append_ledger(run: ActiveRun, kind: str, **fields: str) -> None:
    """Append one ledger row; the ledger is created with its header on first use."""
    row = {"ts": now_stamp(), "kind": kind, "writer": "hook", **fields}
    line = "\t".join(_clean(row.get(column, "")) for column in LEDGER_COLUMNS) + "\n"
    with _ledger_locked(run):
        if not run.ledger.is_file():
            line = "\t".join(LEDGER_COLUMNS) + "\n" + line
        with run.ledger.open("a", encoding="utf-8") as ledger:
            ledger.write(line)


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
    return {row["command"].strip() for row in rows if row.get("command", "").strip()}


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
        ["git", *args], cwd=root, env=env, check=False, capture_output=True, text=True
    )
    if result.returncode != 0:
        raise RunStateError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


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
