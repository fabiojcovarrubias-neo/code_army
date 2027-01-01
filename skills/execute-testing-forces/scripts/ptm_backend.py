"""The test runner's fixed interface and its local backend: run items for one source, keyed results.

INTENT: Give execute-testing-forces one interface for running test and mutant commands that does not
    care where they run. The caller names a source (a git tree id, or what the caller's own
    `identify` gives the project) and a list of items; it gets back
    one result per item, keyed by (source, item id, seed). The local backend runs on this machine; a
    remote backend (a larger test VM) can later implement the same `Backend` protocol.
OWNS: `Item` and `Result`; the `Backend` protocol; the result store under `<store>/<source>/`, one
    JSON file per key, written atomically (temporary file, then `os.replace`), so a stopped run
    leaves only whole results and a resumed run reruns only the missing keys; `source_id`, the tree
    id of a working tree with its uncommitted and untracked files, written through a throwaway
    index so the repository's own index, refs and stash are untouched, and never copying a secret
    file (`.env*`, `*.env`) into the repository's objects; `LocalBackend`, which runs
    the parallel items concurrently within a worker budget, no two that conflict at once, then each
    serial item alone; `refuse_if_blocked`, whether a store may be run at all; `durations`,
    the past run times the store holds, for the scale-up decision (ptm_scale.py).
INPUTS: The project folder; a source id; items, each an argv run in the project with its changes to
    the environment, its timeout and the ids it may not overlap; the store folder, outside the
    project's working tree or git-ignored
    (a store inside the tree would change the source id it files under); the worker budget.
OUTPUTS: `Result` per item, in item order; one JSON file per key under the store.
INVARIANTS: Items run only when the project's source id equals the requested one, checked before the
    run, every CONFIRM_EVERY_S seconds and after it. A result waits in this call's own `pending-*`
    folder, which no run reads, until a check made after it finished confirms the source; then it is
    filed under its key. A check that finds another source, or cannot be made, confirms nothing.
    During the run that only leaves the results waiting, since a running item may hold a passing
    file in the tree; after it, the results still waiting are never filed and the call fails naming
    the changed paths (when the run itself raised, its own exception is the one raised); that
    SourceMismatch alone carries the results, for a caller that judges a changed tree itself. So a run
    stopped hard loses at most the results since its last successful check, never files one from
    another source, and leaves its `pending-*` folder behind. An item it left running is ended by
    Windows; on Linux every later run refuses, naming its processes, until they have ended
    (ptm_item_tree.py). Secret files are outside the source id: a change to one is not seen. Items
    must leave the tree as they found it: a by-product they write (a cache, a report, `__pycache__`)
    must be git-ignored, or the item must run in a copy of the project (as ptm_concurrent.py's
    mirrors do). A change undone between two checks is not seen. A key already in the store is never
    run again. Two items with the same key in one request are refused. A result file is either
    absent or complete. Serial items never overlap any other item of their run, and two items never
    overlap when either names the other in `conflicts`: a waiting item is passed over, never waited
    for, while a later one fits. A timeout or a
    command that can never start (missing, or not a program) is a result (`timeout`,
    `launch_error`), never an exception; any other refusal to start one (no memory, a locked file)
    may pass, so it fails the run and files nothing for that item. A timed-out item is ended with
    its whole process tree, within the limits ptm_item_tree.py states. A tree that outlives its
    kill, or a kill that cannot be made, fails the run (ptm_gremlins.SessionKillFailure), files no
    result for that item, no further item starts (nor after any other failure or an interrupt; an
    item still running then is ended with its process tree and files no result, and on Windows a
    console interrupt never reaches an item directly), and the store is blocked (one
    `blocked-*.json` per such item, with its process id): every later run refuses, naming them all,
    until `clear_block`, so the item is never rerun beside a tree still running (ptm_mutation.py's
    policy for a session). Parallel items start longest first by their expected durations over the
    whole request (`longest_first`), the values ptm_scale.decide estimates with when given the same
    request.
    The key holds no argv, env or timeout: a stored result is reused after its command changes.
EXCLUDES: Building pytest or Gremlins commands and deciding what an exit code means (callers such
    as ptm_baseline.py and ptm_gremlins.py); choosing the machine (ptm_scale.py); the remote backend.
DEPENDS_ON: git on PATH; ptm_item_tree.py (an item's process tree); ptm_gremlins.py
    (`SessionKillFailure`), and so ptm_kill_guard.py and testing-forces' tf_loop.py; the standard library.
SOURCE_OF_TRUTH: burst-scaling design (the Architect, 2026-12-21): results keyed by (commit, test or mutant
    id, seed), written atomically, a resumed run reruns only missing keys; the runner sits under
    execute-testing-forces, which stays the only thing that runs tests and mutants.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

from ptm_gremlins import SessionKillFailure
from ptm_item_tree import ItemTree, leftovers


@dataclass(frozen=True)
class Item:
    """One command to run: a test or a mutant, with the seed that fixes its order (None for none).
    `env` changes this process's environment, None removing a variable; `conflicts` holds item ids."""

    id: str
    kind: str
    argv: tuple[str, ...]
    seed: int | None = None
    env: dict[str, str | None] = field(default_factory=dict)
    timeout_s: float = 600.0
    serial: bool = False
    conflicts: frozenset[str] = frozenset()

    def key(self) -> tuple[str, int | None]:
        return (self.id, self.seed)


@dataclass(frozen=True)
class Result:
    """What running one item did. `returncode` is None unless `status` is `exited`."""

    source: str
    id: str
    kind: str
    seed: int | None
    status: str
    returncode: int | None
    duration_s: float
    output: str


class Backend(Protocol):
    def run(self, source: str, items: list[Item]) -> list[Result]: ...


BLOCK_FILES = "blocked-*.json"
WAIT_SLICE_S = 0.1
CONFIRM_EVERY_S = 60.0  # one check rehashes the tree, so not per item; a hard stop loses at most this much
SECRET_NAMES = ("**/.env*", "**/.env*/**", "**/*.env", "**/*.env/**")


class SourceMismatch(RuntimeError):
    """The project's working tree is not the source the caller asked to run. `results` holds every
    item's result, none of them filed, when the tree was seen to differ only after the run."""

    results: list[Result] | None = None


def source_id(project: Path) -> str:
    """The git tree id of `project`'s working tree, uncommitted and untracked files included, secret
    files left as HEAD has them: `git add` would copy their text into the repository's objects."""
    paths = [":(top)", *(f":(top,exclude,glob,icase){name}" for name in SECRET_NAMES)]
    with tempfile.TemporaryDirectory() as scratch:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(scratch) / "index"))
        for args in (("read-tree", "HEAD"), ("add", "-A", "--", *paths)):
            subprocess.run(["git", *args], cwd=project, env=env, check=True, capture_output=True)
        done = subprocess.run(["git", "write-tree"], cwd=project, env=env, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def _changed_paths(project: Path, before: str, after: str) -> list[str]:
    """The paths that differ between two tree ids; empty when `before` is not a tree here."""
    done = subprocess.run(["git", "diff-tree", "-r", "-z", "--name-only", before, after], cwd=project,
                          capture_output=True, encoding="utf-8", errors="replace", check=False)
    return [path for path in done.stdout.split("\0") if path] if done.returncode == 0 else []


def _key_file(store: Path, source: str, key: tuple[str, int | None]) -> Path:
    digest = hashlib.sha256(json.dumps(list(key)).encode()).hexdigest()[:32]
    return store / source / f"{digest}.json"


def load_result(store: Path, source: str, key: tuple[str, int | None]) -> Result | None:
    path = _key_file(store, source, key)
    if not path.is_file():
        return None
    return Result(**json.loads(path.read_text(encoding="utf-8")))


def save_result(store: Path, result: Result) -> None:
    """File `result` under its key; a reader sees the old state or the whole new file, never a part."""
    path = _key_file(store, result.source, (result.id, result.seed))
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as sink:
            json.dump(asdict(result), sink)
            sink.flush()
            os.fsync(sink.fileno())  # else a power loss can keep the rename and lose the text
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def drop_result(store: Path, source: str, key: tuple[str, int | None]) -> None:
    """Forget a stored result, so the next run of its key runs it again."""
    _key_file(store, source, key).unlink(missing_ok=True)


def durations(store: Path) -> dict[str, float]:
    """Each item id's mean duration over every result the store holds, any source and seed; a command
    that never started has no run time."""
    totals: dict[str, list[float]] = {}
    for path in store.glob("*/*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        if record["status"] != "launch_error":
            totals.setdefault(record["id"], []).append(record["duration_s"])
    return {item: sum(times) / len(times) for item, times in totals.items()}


def expected_durations(items: list[Item], past: dict[str, float], default_s: float) -> list[float]:
    """Each item's expected duration, in item order: its past mean, else the median of the known
    items' means, else `default_s`. The local backend orders by it and ptm_scale estimates with it."""
    known = [past[item.id] for item in items if item.id in past]
    fallback = statistics.median(known) if known else default_s
    return [past.get(item.id, fallback) for item in items]


def longest_first(subset: list[Item], request: list[Item], past: dict[str, float]) -> list[Item]:
    """`subset` by expected duration over the whole `request` (as ptm_scale.decide computes it),
    longest first; equal ones keep their order."""
    seconds = dict(zip((item.key() for item in request), expected_durations(request, past, 0.0)))
    return sorted(subset, key=lambda item: -seconds[item.key()])


def _wait_or_stop(tree: ItemTree, timeout_s: float, stop: threading.Event) -> str:
    """Wait for the tree's first process: `exited`, or `timeout` or `stopped` once the tree is ended."""
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            tree.process.wait(timeout=WAIT_SLICE_S)
            return "exited"
        except subprocess.TimeoutExpired:
            if stop.is_set() or time.monotonic() >= deadline:
                tree.end()
                return "stopped" if stop.is_set() else "timeout"


def _never_starts(exc: OSError) -> bool:
    """Whether the command itself is unusable. The lasting errors are the ones listed: Windows reports
    memory exhaustion as EINVAL and a briefly locked file as PermissionError, so neither tells there;
    elsewhere PermissionError is a file that is not executable."""
    lasting = (FileNotFoundError, NotADirectoryError, *(() if sys.platform == "win32" else (PermissionError,)))
    return isinstance(exc, lasting) or exc.errno == errno.ENOEXEC


def _execute(project: Path, source: str, item: Item, stop: threading.Event, record: Path) -> Result:
    """Run one item; its output goes to a file, not a pipe, so a child it leaves behind cannot hold
    the call open. Its status is `stopped`, never filed, when `stop` was set while it ran."""
    started = time.monotonic()
    env = {name: value for name, value in (os.environ | item.env).items() if value is not None}
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as sink:
        try:
            tree = ItemTree(list(item.argv), record, cwd=project, env=env, stdout=sink,
                            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        except OSError as exc:
            if not _never_starts(exc):
                raise
            return Result(source, item.id, item.kind, item.seed, "launch_error", None, 0.0, str(exc))
        with tree:
            status = _wait_or_stop(tree, item.timeout_s, stop)
        code = tree.process.returncode if status == "exited" else None
        sink.seek(0)
        output = sink.read()
    return Result(source, item.id, item.kind, item.seed, status, code, time.monotonic() - started, output)


def _refuse_duplicates(items: list[Item]) -> None:
    keys = [item.key() for item in items]
    repeated = sorted({key for key in keys if keys.count(key) > 1}, key=str)
    if repeated:
        raise ValueError(f"duplicate keys in one request: {repeated}")


def stored_keys(store: Path, source: str, items: list[Item]) -> set[tuple[str, int | None]]:
    """The keys of `items` that already have a result under `source`: what a run of them skips."""
    return {item.key() for item in items if load_result(store, source, item.key()) is not None}


def refuse_if_blocked(store: Path) -> None:
    """SessionKillFailure while a process of an earlier run of `store` may still be running."""
    blocks = [marker.read_text() for marker in sorted(store.glob(BLOCK_FILES))]
    if blocks:
        raise SessionKillFailure(f"blocked by earlier items whose trees outlived their kills: {', '.join(blocks)}"
                                 f" (end those trees, then call clear_block)")
    if alive := leftovers(store):
        raise SessionKillFailure(f"items of an earlier run are still running: {'; '.join(alive)} (end them first)")


def clear_block(store: Path) -> None:
    """Lift the block unkillable items left, once the caller has ended every process tree it names."""
    for marker in store.glob(BLOCK_FILES):
        marker.unlink(missing_ok=True)


def _startable(waiting: list[Item], running: list[Item], workers: int) -> list[Item]:
    """The waiting items to start now, in order: each conflicts with no running item and none chosen
    before it. With nothing running the first waiting item always fits, so every item runs."""
    chosen: list[Item] = []
    for item in waiting:
        if len(running) + len(chosen) == workers:
            break
        if not any(other.id in item.conflicts or item.id in other.conflicts for other in running + chosen):
            chosen.append(item)
    return chosen


@dataclass
class _Pending:
    """One call's results waiting for a source check: their folder, and when the last check was made."""

    source: str
    folder: Path
    checked_at: float


class LocalBackend:
    """Runs items on this machine: parallel items `workers` at a time, then serial items one by one."""

    def __init__(self, project: Path, store: Path, workers: int,
                 identify: Callable[[Path], str] | None = None) -> None:
        """`workers` is the caller's: it sizes them by CPU and free memory (ptm_baseline.worker_count).
        `identify` gives the project's source id; None is the git tree id (`source_id`)."""
        self.project = project
        self.store = store
        self.workers = max(1, workers)
        self.identify = identify

    def run(self, source: str, items: list[Item]) -> list[Result]:
        _refuse_duplicates(items)
        refuse_if_blocked(self.store)
        self._require_source(source)
        missing = [item for item in items if load_result(self.store, source, item.key()) is None]
        parallel = longest_first([item for item in missing if not item.serial], items, durations(self.store))
        self.store.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="pending-", dir=self.store) as folder:
            pending = _Pending(source, Path(folder), time.monotonic())
            try:
                self._run_pool(parallel, self.workers, pending)
                self._run_pool([item for item in missing if item.serial], 1, pending)
            except BaseException:
                with contextlib.suppress(Exception):  # the run's own exception is the one raised
                    self._confirm(pending)
                raise
            try:
                self._confirm(pending)
            except SourceMismatch as exc:
                exc.results = [load_result(self.store, source, item.key())
                               or load_result(pending.folder, source, item.key()) for item in items]
                raise
        return [load_result(self.store, source, item.key()) for item in items]

    def _marker(self, prefix: str, source: str, item: Item) -> Path:
        return self.store / f"{prefix}-{_key_file(self.store, source, item.key()).name}"

    def _block(self, source: str, item: Item, failure: SessionKillFailure) -> None:
        """One file per item: several workers can fail their kills in the same run."""
        self._marker("blocked", source, item).write_text(
            json.dumps({"source": source, "id": item.id, "seed": item.seed, "reason": str(failure)}))

    def _require_source(self, source: str) -> None:
        actual = (self.identify or source_id)(self.project)
        if actual != source:
            paths = [] if self.identify else _changed_paths(self.project, source, actual)
            changed = ", ".join(paths) or "unknown"
            raise SourceMismatch(f"asked to run {source}, the working tree is {actual}; changed: {changed}")

    def _confirm(self, pending: _Pending) -> None:
        """File the waiting results once the tree is seen to be their source still. They are listed
        before the check, so one that finishes during it waits for the next."""
        finished = list((pending.folder / pending.source).glob("*.json"))
        self._require_source(pending.source)
        if finished:
            (self.store / pending.source).mkdir(parents=True, exist_ok=True)
        for path in finished:
            os.replace(path, self.store / pending.source / path.name)

    def _confirm_if_due(self, pending: _Pending) -> None:
        """The check during a run: one that fails leaves the results waiting, and the last decides."""
        if time.monotonic() - pending.checked_at < CONFIRM_EVERY_S:
            return
        with contextlib.suppress(SourceMismatch, subprocess.CalledProcessError, OSError):
            self._confirm(pending)
        pending.checked_at = time.monotonic()

    def _run_pool(self, items: list[Item], workers: int, pending: _Pending) -> None:
        """Run `items` in order, `workers` at a time and no two that conflict; after the first failure
        no further item starts."""
        stop = threading.Event()
        pool = ThreadPoolExecutor(max_workers=workers)
        waiting, running = list(items), {}
        try:
            while waiting or running:
                for item in _startable(waiting, list(running.values()), workers):
                    waiting.remove(item)
                    running[pool.submit(self._run_one, item, stop, pending)] = item
                self._wait_for_one(running, pending)
        except BaseException:
            stop.set()
            pool.shutdown(wait=True, cancel_futures=True)
            raise
        pool.shutdown(wait=True)

    def _wait_for_one(self, running: dict[Future, Item], pending: _Pending) -> None:
        """Take the finished items out of `running`, at least one. Waits in short slices, so an interrupt
        reaches this thread while workers run; a source check is made when due after every slice and
        every finished item."""
        while not (done := wait(running, timeout=WAIT_SLICE_S, return_when=FIRST_COMPLETED).done):
            self._confirm_if_due(pending)
        for future in done:
            del running[future]
            future.result()
            self._confirm_if_due(pending)

    def _run_one(self, item: Item, stop: threading.Event, pending: _Pending) -> None:
        if stop.is_set():
            return
        try:
            result = _execute(self.project, pending.source, item, stop,
                              self._marker("running", pending.source, item))
            if not stop.is_set():
                save_result(pending.folder, result)
        except SessionKillFailure as exc:
            stop.set()
            self._block(pending.source, item, exc)
            raise
        except BaseException:
            stop.set()
            raise
