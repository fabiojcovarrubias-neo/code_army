"""The finished tests a slice's run starts over, and why it may not start over them.

INTENT: Tell the hooks which finished deploy run a slice's run (a run a slicing record names while
    that record holds a done slice) may scope, its tests as the run's base commit holds them, and
    whether they are still as the last done slice left them, so that no test weakened between two
    slices becomes the recorded one.
OWNS: Finding the run in the slicing records; the decision on a deploy `init` before the run's
    `deploy-done` row and the order of its rules (`first_deploy_denial`); reading the carried
    tests from the base commit; the checks of a scoped start's finished tests; the open questions
    the earlier slices answered; the word `new` of `--entries` (NEW) and its denial.
INPUTS: The active run; every `.code_commander/slicing/*/slicing_record.json`; the ledger and
    expectation log of the last done slice's run; git; the caller's check of the Architect's
    approval (`first_deploy_denial`).
OUTPUTS: `FinishedTests`, `CarriedTest`, a denial's reason, the earlier questions.
INVARIANTS: Reads only: the working tree is compared through an index file of its own, which leaves
    at most unreferenced blobs in git's object store. A damaged record never counts as naming no
    run: `finished_tests` raises for it. What the base commit does not give is an error, never an
    empty list of tests.
EXCLUDES: Denying a tool call and probing the skills (`testing_run`); ledger and expectation rows
    (`skill_records`), neither of which this module imports; writing the record (CS-2).
DEPENDS_ON: git; `run_state`.
SOURCE_OF_TRUTH: cc-slicing/slice_run_start.md §5 SS-1 to SS-13, SS-15, SS-23,
    §6; the record's format, slicing_record_keeper.md §6.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from tools.code_commander.run_state import (
    RUN_ROOT,
    ActiveRun,
    base_commit,
    current_claim_rows,
    ledger_rows,
    rows_of_kind,
)

RECORDS = f"{RUN_ROOT.as_posix()}/slicing/*/slicing_record.json"
STARTED, DONE = "started", "done"  # the states of a slice in the record
NEW = "new"  # the word of `--entries` for tests whose ids the scoped run's write rounds give
NEW_OUTSIDE = ("--entries new belongs to a slice's scoped start: the first deploy, with `--scope`, "
               "of a run a slicing record names (§11.1).")


class SliceStartError(RuntimeError):
    """A deploy `init` of the run is denied; its text is the reason of the denial."""


class FinishedTests(NamedTuple):
    """The last done slice's run, the contract its last deploy registered, the accepted plan."""

    finished_run: ActiveRun
    contract: Path
    plan_digest: str | None


class CarriedTest(NamedTuple):
    """A test of the finished contract in the base commit, with the blobs an expectation row
    records: `<test file>=<blob>;<finished contract>=<blob>`."""

    entry: dict
    blobs: str


class _BaseCommit(NamedTuple):
    """The run's base commit: its id and the blob of each file it holds under the project root."""

    root: Path
    commit: str
    blobs: dict[str, str]


# --- The slicing records (SS-1 to SS-5) ---------------------------------------------------------


def finished_tests(run: ActiveRun) -> FinishedTests | None:
    """Return what the run may start over; None when it is no slice's run (SS-4). Raise
    SliceStartError for SS-2, SS-3 and SS-5."""
    named = _naming_slice(run)
    if named is None:
        return None
    record, entry = named
    if entry["state"] == DONE:
        raise SliceStartError("the slicing records name this run for a slice that is done.")
    done = [other["run_name"] for other in record["slices"] if other["state"] == DONE]
    if not done:
        return None
    finished_run = ActiveRun(run.root, run.directory.parent / done[-1])
    deployed = rows_of_kind(finished_run, "deploy-done")
    if not deployed:
        raise SliceStartError(f"the last done slice's run {done[-1]} has no deploy-done row, so "
                              "no finished tests are known to start over.")
    return FinishedTests(finished_run, (run.root / deployed[-1]["evidence"]).absolute(),
                         record["accepted_plan_digest"])


def _naming_slice(run: ActiveRun) -> tuple[dict, dict] | None:
    """The one slice that names the run, with its record; SliceStartError for SS-2 and for a run
    named more than once (SS-3)."""
    named = []
    for path, record in _slicing_records(run):
        if record is None:
            raise SliceStartError(f"the slicing record {path} is damaged: it is no UTF-8 JSON in "
                                  "a slicing record's format.")
        named += [(record, entry) for entry in _slices_of(record, run)]
    if len(named) > 1:
        raise SliceStartError("the slicing records name this run for more than one slice.")
    return named[0] if named else None


def is_scoped_start(run: ActiveRun, scope: str | None) -> bool:
    """Return whether a deploy `init` with this `--scope` is a slice's scoped start (§3). Judged by
    the readable records alone, since the probe answers before SS-2 to SS-5 do."""
    if not scope or rows_of_kind(run, "deploy-done"):
        return False
    return any(entry["state"] == STARTED and any(s["state"] == DONE for s in record["slices"])
               for _, record in _slicing_records(run) if record is not None
               for entry in _slices_of(record, run))


def _slicing_records(run: ActiveRun) -> list[tuple[str, dict | None]]:
    """Every slicing record by its path from the project root; None for a damaged one."""
    return [(path.relative_to(run.root).as_posix(), _slicing_record(path))
            for path in sorted(run.root.glob(RECORDS))]


def _slicing_record(path: Path) -> dict | None:
    """The record, or None unless it is UTF-8 JSON with the fields SS-2 names as CS-2 §6 says."""
    try:
        record = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or not isinstance(record.get("slices"), list) \
            or not isinstance(record.get("accepted_plan_digest", 0), str | None) \
            or not all(map(_is_slice, record["slices"])):
        return None
    ids = [entry["slice_id"] for entry in record["slices"]]
    return record if len(set(ids)) == len(ids) else None


def _is_slice(entry: object) -> bool:
    return isinstance(entry, dict) and entry.get("state") in (STARTED, DONE) and all(
        isinstance(entry.get(field), str) for field in ("slice_id", "run_name"))


def _slices_of(record: dict, run: ActiveRun) -> list[dict]:
    return [entry for entry in record["slices"] if entry["run_name"] == run.directory.name]


# --- The decision on a deploy `init` before `deploy-done` (§6, the order of the rules) ----------


def first_deploy_denial(run: ActiveRun, scope: str | None, entries: set[str],
                        approval_denial: Callable[[ActiveRun, set[str]], str | None]
                        ) -> str | None:
    """Return why a deploy `init` before the run's `deploy-done` row is denied, or None: the whole
    scope of a run without slicing or of a first slice, or a slice's scoped start (SS-2 to SS-13).
    `approval_denial` answers for the carried tests among `entries` (SS-8)."""
    try:
        finished = finished_tests(run)
    except SliceStartError as fault:
        return str(fault)
    if finished is None:
        return _whole_scope_denial(scope, entries)
    folder = finished.contract.parent
    if not scope or (run.root / scope).resolve() != folder.resolve():
        return ("this slice's run starts with a scoped deploy run over "
                f"{_relative(run, folder)} (`--scope`, `--entries`) (§11.1).")
    if finished.plan_digest is None:
        return "the slicing record holds no accepted plan, which this start needs (§11.1)."
    return (approval_denial(run, entries & _known_carried(run, finished))
            or start_fault(run, finished))


def _whole_scope_denial(scope: str | None, entries: set[str]) -> str | None:
    if scope:
        return ("a scoped deploy run scopes the run's own whole-scope deploy, so it starts only "
                "after that deploy is DONE (§3.6.1).")
    return NEW_OUTSIDE if NEW in entries else None


def _known_carried(run: ActiveRun, finished: FinishedTests) -> set[str]:
    """The carried ids the base commit gives; when it gives none, `start_fault` denies the start."""
    try:
        return set(carried_ids(run, finished.contract))
    except SliceStartError:
        return set()


# --- The finished tests in the base commit (SS-9, SS-10, SS-12, SS-15, SS-23) -------------------


def carried_ids(run: ActiveRun, contract: Path) -> tuple[str, ...]:
    """Return the test ids the finished contract holds in the run's base commit, in its order,
    whatever else that commit lacks. Raise SliceStartError when it does not give them."""
    committed = _readable_contract(_base(run), _relative(run, contract))
    return tuple(str(entry.get("id")) for entry in committed["tests"])


def carried_tests(run: ActiveRun, finished: FinishedTests) -> list[CarriedTest]:
    """Return the finished contract's tests in its order, all read from the run's base commit.
    Raise SliceStartError for SS-9 and SS-10."""
    return _carried(_base(run), _relative(run, finished.contract))


def _carried(base: _BaseCommit, contract: str) -> list[CarriedTest]:
    committed = _committed_contract(base, contract)
    files = [_test_file(entry) for entry in committed["tests"]] if committed else []
    needed = {contract, f"{PurePosixPath(contract).parent}/state.json", *files}
    if missing := sorted(needed - base.blobs.keys()):
        raise SliceStartError(f"not in the base commit: {', '.join(missing)}")
    entries = _readable_contract(base, contract)["tests"]
    return [CarriedTest(entry, f"{file}={base.blobs[file]};{contract}={base.blobs[contract]}")
            for entry, file in zip(entries, files, strict=True)]


def start_fault(run: ActiveRun, finished: FinishedTests) -> str | None:
    """Return why the finished tests do not allow a scoped start (SS-9 to SS-12), or None."""
    contract = _relative(run, finished.contract)
    try:
        base = _base(run)
        carried = _carried(base, contract)
        changed = _changed_since(base, f"{PurePosixPath(contract).parent}/",
                                 {_test_file(test.entry) for test in carried})
    except SliceStartError as fault:
        return str(fault)
    if changed:
        return f"changed since the base commit: {', '.join(changed)}"
    left = current_claim_rows(finished.finished_run)
    weakened = sorted(str(test.entry.get("id")) for test in carried if left.get(
        str(test.entry.get("id")), {}).get("blobs") != test.blobs)
    return f"not as the last done slice left them: {', '.join(weakened)}" if weakened else None


def earlier_questions(run: ActiveRun) -> tuple[str, ...]:
    """Return the open questions the finished contract listed in the base commit (SS-23); none when
    no scope-start row stands before the deploy-done row, or git cannot tell."""
    rows = [row for row in ledger_rows(run) if row.get("kind") in ("scope-start", "deploy-done")]
    done = next((at for at, row in enumerate(rows) if row["kind"] == "deploy-done"), 0)
    if not done:  # no deploy-done row, or it comes first
        return ()
    try:
        contract = _readable_contract(_base(run), _relative(run, run.root / rows[done]["evidence"]))
    except SliceStartError:
        return ()
    questions = contract.get("open_questions")
    return tuple(map(str, questions)) if isinstance(questions, list) else ()


def _test_file(entry: dict) -> str:
    return str(entry.get("test_file", ""))


def _relative(run: ActiveRun, path: Path) -> str:
    return path.resolve().relative_to(run.root.resolve()).as_posix()


def _base(run: ActiveRun) -> _BaseCommit:
    """The run's base commit; SliceStartError when there is none that git knows (SS-9)."""
    try:
        commit = _git(run.root, "rev-parse", "--verify", "--quiet",
                      f"{base_commit(run) or ''}^{{commit}}").decode().strip()
    except SliceStartError as error:
        raise SliceStartError("the run file names no base commit that git knows") from error
    files = (line.split("\t", 1) for line in _names(_git(run.root, "ls-tree", "-rz", commit)))
    return _BaseCommit(run.root, commit, {path: entry.split()[2] for entry, path in files})


def _committed_contract(base: _BaseCommit, path: str) -> dict | None:
    """The test contract at `path` in the base commit; None when it is missing there or is no
    UTF-8 JSON of a contract with its tests."""
    if path not in base.blobs:
        return None
    try:
        contract = json.loads(_git(base.root, "cat-file", "blob", base.blobs[path]).decode("utf-8"))
    except ValueError:
        return None
    tests = contract.get("tests") if isinstance(contract, dict) else None
    whole = isinstance(tests, list) and all(isinstance(entry, dict) for entry in tests)
    return contract if whole else None


def _readable_contract(base: _BaseCommit, path: str) -> dict:
    contract = _committed_contract(base, path)
    if contract is None:
        raise SliceStartError(f"cannot be read in the base commit: {path}")
    return contract


# --- The working tree against the base commit (SS-11) -------------------------------------------


def _changed_since(base: _BaseCommit, folder: str, test_files: set[str]) -> list[str]:
    """The files the finished tests rest on that differ between the base commit and the working
    tree, as git would store them: those in the finished run's `folder`, `test_files` and every
    `conftest.py`. An index of the base commit takes the working tree's content, so the project's
    own index and HEAD never decide, and a file hidden in that index is still compared."""
    listed = _names(_git(base.root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"))
    compared = sorted(path for path in {*base.blobs, *listed} if path.startswith(folder)
                      or path in test_files or PurePosixPath(path).name == "conftest.py")
    with tempfile.TemporaryDirectory() as scratch:
        index = Path(scratch) / "index"
        _git(base.root, "read-tree", base.commit, index=index)
        _git(base.root, "update-index", "--add", "--remove", "-z", "--stdin", index=index,
             stdin="".join(f"{path}\0" for path in compared).encode("utf-8", "surrogateescape"))
        return sorted(_names(_git(base.root, "diff-index", "--cached", "--name-only",
                                  "--no-renames", "--relative", "-z", base.commit, index=index)))


def _names(listing: bytes) -> list[str]:
    return [name for name in listing.decode("utf-8", "surrogateescape").split("\0") if name]


def _git(root: Path, *arguments: str, index: Path | None = None, stdin: bytes = b"") -> bytes:
    """Run git in the project root, with an index file of its own when one is given."""
    environment = {**os.environ, "GIT_INDEX_FILE": str(index)} if index else None
    try:
        return subprocess.run(["git", *arguments], cwd=root, env=environment, input=stdin,
                              capture_output=True, check=True).stdout
    except OSError as error:
        raise SliceStartError(f"git cannot be run: {error}") from error
    except subprocess.CalledProcessError as error:
        raise SliceStartError(f"git {arguments[0]} failed: "
                              f"{error.stderr.decode('utf-8', 'replace').strip()}") from error
