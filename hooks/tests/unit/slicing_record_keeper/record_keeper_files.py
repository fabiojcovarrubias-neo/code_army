"""The two files of a slicing run, as the tests put them on disk and read them back.

INTENT: Let each test state the files before a call and look at the disk after it.
OWNS: The file locations and formats of contract §3 and §6 as the tests see them, one pair of files
    in which every field is filled, valid arguments for each of the seven calls, and the log of
    `os.replace`.
INVARIANTS: Nothing here calls the component except the entries of `CALLS`; every document is built
    anew, so no test can change another's.
EXCLUDES: What a call must do: each test states its own expected values.
DEPENDS_ON: The component's public functions, pytest and the standard library.
SOURCE_OF_TRUTH: cc-slicing/slicing_record_keeper.md §3, §6 and §9.
"""

from __future__ import annotations

import errno
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import pytest

from tools.code_commander.slicing_record import (
    plan_history,
    record_audit_request,
    record_finished_slice,
    record_plan_verdict,
    record_planning_rounds,
    record_started_slices,
    slice_progress,
)

RUN = "r1"
RECORD = "slicing_record.json"
CONTRACT = "build_contract.json"

A = {"requirement_id": "FR-1", "text": "Add."}
B = {"requirement_id": "FR-2", "text": "Print."}
B2 = {"requirement_id": "FR-2", "text": "Print twice."}
C = {"requirement_id": "FR-3", "text": "Save."}
D = {"kind": "size", "slice": "S1", "item": "", "detail": "600 lines"}


def entry(slice_id: str, state: str, run_name: str) -> dict:
    """Return a slice of the slicing record."""
    return {"slice_id": slice_id, "state": state, "run_name": run_name}


def phase(slice_id: str, requirements: list[dict], what_to_build: str) -> dict:
    """Return a phase of the build contract."""
    return {
        "slice_id": slice_id,
        "requirements": requirements,
        "what_to_build": what_to_build,
    }


def given_slice(slice_id: str, run_name: str, requirements: list[dict], what: str) -> dict:
    """Return a slice as the Step Sequencer gives it."""
    return {
        "slice_id": slice_id,
        "run_name": run_name,
        "requirements": requirements,
        "what_to_build": what,
    }


def empty_record() -> dict:
    """Return the empty form of the slicing record."""
    return {
        "audited_plan_digest": None,
        "accepted_plan_digest": None,
        "accepted_replan_reasons": [],
        "verdicts": [],
        "planning_rounds": 0,
        "slices": [],
    }


def filled_record() -> dict:
    """Return a record with every field filled: S1 is done, S2 and S3 are started."""
    return {
        "audited_plan_digest": "a1",
        "accepted_plan_digest": "aa",
        "accepted_replan_reasons": ["x"],
        "verdicts": [
            {"plan_digest": "aa", "verdict": "ACCEPTED", "defects": []},
            {"plan_digest": "b0", "verdict": "REJECTED", "defects": [dict(D)]},
        ],
        "planning_rounds": 3,
        "slices": [
            entry("S1", "done", "r1-S1-1"),
            entry("S2", "started", "r1-S2-1"),
            entry("S3", "started", "r1-S3-1"),
        ],
    }


def filled_contract() -> dict:
    """Return the build contract that goes with `filled_record`."""
    return {
        "phases": [
            phase("S1", [dict(A), dict(B)], "core"),
            phase("S2", [dict(B)], "print"),
            phase("S3", [dict(C)], "save"),
        ]
    }


def filled_given() -> list[dict]:
    """Return the slices of the filled files as given again, with nothing changed."""
    return [
        given_slice("S1", "r1-S1-1", [dict(A), dict(B)], "core"),
        given_slice("S2", "r1-S2-1", [dict(B)], "print"),
        given_slice("S3", "r1-S3-1", [dict(C)], "save"),
    ]


def filled_history() -> dict:
    """Return the plan history the filled files hold."""
    return {
        "audited_plan_digest": "a1",
        "accepted_plan_digest": "aa",
        "verdicts": [
            {"plan_digest": "aa", "verdict": "ACCEPTED", "defects": []},
            {"plan_digest": "b0", "verdict": "REJECTED", "defects": [dict(D)]},
        ],
        "accepted_replan_reasons": ["x"],
        "started_slices": [
            {
                "slice_id": "S1",
                "state": "done",
                "requirements": [dict(A), dict(B)],
                "what_to_build": "core",
            },
            {
                "slice_id": "S2",
                "state": "started",
                "requirements": [dict(B)],
                "what_to_build": "print",
            },
            {
                "slice_id": "S3",
                "state": "started",
                "requirements": [dict(C)],
                "what_to_build": "save",
            },
        ],
    }


def filled_progress() -> dict:
    """Return the slice progress the filled files hold."""
    return {
        "slices": filled_record()["slices"],
        "planning_rounds": 3,
        "audit_without_verdict": True,
    }


def run_folder(root: Path, run_name: str = RUN) -> Path:
    """Return the run folder's path."""
    return root / ".code_commander" / "slicing" / run_name


def write_files(
    root: Path, record: dict | None, contract: dict | None, run_name: str = RUN
) -> Path:
    """Put the given documents in the run folder, None for a file that is absent."""
    folder = run_folder(root, run_name)
    folder.mkdir(parents=True, exist_ok=True)
    for name, document in ((RECORD, record), (CONTRACT, contract)):
        if document is not None:
            text = json.dumps(document, indent=2, ensure_ascii=False)
            (folder / name).write_bytes(text.encode("utf-8"))
    return folder


def write_filled_files(root: Path, run_name: str = RUN) -> Path:
    """Put the filled pair of files in the run folder."""
    return write_files(root, filled_record(), filled_contract(), run_name)


def read_record(root: Path, run_name: str = RUN) -> dict:
    """Return the slicing record on disk."""
    return json.loads((run_folder(root, run_name) / RECORD).read_bytes().decode("utf-8"))


def read_contract(root: Path, run_name: str = RUN) -> dict:
    """Return the build contract on disk."""
    return json.loads((run_folder(root, run_name) / CONTRACT).read_bytes().decode("utf-8"))


def disk(root: Path) -> dict[str, bytes | None]:
    """Return everything under `root`: each file with its bytes, each folder with None."""
    return {
        path.relative_to(root).as_posix(): None if path.is_dir() else path.read_bytes()
        for path in root.rglob("*")
    }


class Replacement(NamedTuple):
    """One call of `os.replace`, with what stood on disk when it was made."""

    source: Path
    target: Path
    new_bytes: bytes
    old_bytes: bytes | None


def watch_replace(
    monkeypatch: pytest.MonkeyPatch, failing: int = 0, code: int = errno.EACCES
) -> list[Replacement]:
    """Log each `os.replace` and fail only the `failing`-th one, counted from 1, with `code`."""
    replace = os.replace
    log: list[Replacement] = []

    def logged_replace(src: str | Path, dst: str | Path) -> None:
        source, target = Path(src), Path(dst)
        old_bytes = target.read_bytes() if target.exists() else None
        log.append(Replacement(source, target, source.read_bytes(), old_bytes))
        if len(log) == failing:
            raise OSError(code, os.strerror(code), str(dst))  # EACCES makes a PermissionError.
        replace(src, dst)

    monkeypatch.setattr(os, "replace", logged_replace)
    return log


# Each public function with arguments that are valid on the filled files; those that record change
# them.
RECORD_ONLY_CALLS: dict[str, Callable[[Path], object]] = {
    "audit request": lambda root: record_audit_request(root, RUN, "a2"),
    "rejected verdict": lambda root: record_plan_verdict(
        root, RUN, "a1", "REJECTED", [dict(D)], ["y"]
    ),
    "accepted verdict": lambda root: record_plan_verdict(root, RUN, "a1", "ACCEPTED", [], ["y"]),
    "planning rounds": lambda root: record_planning_rounds(root, RUN, 5),
    "finished slice": lambda root: record_finished_slice(root, RUN, "S2"),
}
RECORDING_CALLS: dict[str, Callable[[Path], object]] = {
    **RECORD_ONLY_CALLS,
    "started slices": lambda root: record_started_slices(
        root, RUN, [*filled_given(), given_slice("S4", "r1-S4-1", [dict(A)], "load")]
    ),
}
CALLS: dict[str, Callable[[Path], object]] = {
    "plan history": lambda root: plan_history(root, RUN),
    "slice progress": lambda root: slice_progress(root, RUN),
    **RECORDING_CALLS,
}
