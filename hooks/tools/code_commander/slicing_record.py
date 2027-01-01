"""What a slicing run remembers between calls: its plan's verdicts and how far its slices are.

INTENT: Slicing puts the slices of a contract through cc-testing one after another. This module
    keeps the accepted plan and the state of every slice on disk, so an interrupted run goes on.
OWNS: `slicing_record.json` and `build_contract.json` in
    `<project root>/.code_commander/slicing/<run name>/`; it is their only writer.
INPUTS: The project root, the slicing run's name, and what the Step Sequencer and Plan Gate give.
OUTPUTS: The plan history, the slice progress, and the two files.
INVARIANTS: Each file is at every moment the whole old or the whole new text (RK-22); a damaged
    file is refused, never treated as empty (RK-25); the build contract is put in place before the
    record (RK-15).
ASSUMES: The calls for one run come one after another; the callers check what they give.
EXCLUDES: Judging a plan or its digest, who may start a slice, the limit on rounds, naming runs,
    git, and `slice_plan.json` in the same folder.
DEPENDS_ON: The standard library only.
SOURCE_OF_TRUTH: cc-slicing/slicing_record_keeper.md §5 to §8.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Literal, TypedDict, TypeGuard

_SLICING_ROOT = Path(".code_commander") / "slicing"
_RECORD_FILE = "slicing_record.json"
_BUILD_CONTRACT_FILE = "build_contract.json"
_RUN_NAME = re.compile(r"[A-Za-z0-9-]+")

Defect = dict[str, str]


class SlicingRecordError(RuntimeError):
    """The two files cannot be used or changed as the call asks (contract §8, RK-30)."""


class Requirement(TypedDict):
    """One requirement of a slice, matched by its id."""

    requirement_id: str
    text: str


class GivenSlice(TypedDict):
    """A slice as the Step Sequencer gives it, with its cc-testing run."""

    slice_id: str
    run_name: str
    requirements: list[Requirement]
    what_to_build: str


class PlanVerdict(TypedDict):
    """One recorded verdict of the plan audit."""

    plan_digest: str
    verdict: Literal["ACCEPTED", "REJECTED"]
    defects: list[Defect]


class StartedSlice(TypedDict):
    """A slice of the record with the content of its phase."""

    slice_id: str
    state: Literal["started", "done"]
    requirements: list[Requirement]
    what_to_build: str


class SliceRun(TypedDict):
    """A slice of the record with its cc-testing run."""

    slice_id: str
    state: Literal["started", "done"]
    run_name: str


class PlanHistory(TypedDict):
    """The answer of `plan_history`."""

    audited_plan_digest: str | None
    accepted_plan_digest: str | None
    verdicts: list[PlanVerdict]
    accepted_replan_reasons: list[str]
    started_slices: list[StartedSlice]


class SliceProgress(TypedDict):
    """The answer of `slice_progress`."""

    slices: list[SliceRun]
    planning_rounds: int
    audit_without_verdict: bool


class _SlicingRecord(TypedDict):
    """The content of `slicing_record.json` (contract §6)."""

    audited_plan_digest: str | None
    accepted_plan_digest: str | None
    accepted_replan_reasons: list[str]
    verdicts: list[PlanVerdict]
    planning_rounds: int
    slices: list[SliceRun]


class _Phase(TypedDict):
    """What one slice builds, as the build contract holds it."""

    slice_id: str
    requirements: list[Requirement]
    what_to_build: str


class _BuildContract(TypedDict):
    """The content of `build_contract.json` (contract §6)."""

    phases: list[_Phase]


def plan_history(root: Path, run_name: str) -> PlanHistory:
    """Return the digests, verdicts, accepted reasons and slices with phases (RK-17, RK-18)."""
    record, build_contract = _read_files(_run_folder(root, run_name))
    phases = _phases_by_slice(build_contract)
    return {
        "audited_plan_digest": record["audited_plan_digest"],
        "accepted_plan_digest": record["accepted_plan_digest"],
        "verdicts": record["verdicts"],
        "accepted_replan_reasons": record["accepted_replan_reasons"],
        "started_slices": [
            _started_slice(run, phases.get(run["slice_id"])) for run in record["slices"]
        ],
    }


def slice_progress(root: Path, run_name: str) -> SliceProgress:
    """Return the slices, the rounds and whether an audit still lacks a verdict (RK-19, RK-20)."""
    record, _ = _read_files(_run_folder(root, run_name))
    audited = record["audited_plan_digest"]
    judged = [verdict["plan_digest"] for verdict in record["verdicts"]]
    return {
        "slices": record["slices"],
        "planning_rounds": record["planning_rounds"],
        "audit_without_verdict": audited is not None and audited not in judged,
    }


def record_audit_request(root: Path, run_name: str, plan_digest: str) -> None:
    """Record which plan is under audit (RK-4)."""
    folder = _run_folder(root, run_name)
    record, _ = _read_files(folder)
    record["audited_plan_digest"] = plan_digest
    _put_in_place(folder / _RECORD_FILE, record)


def record_plan_verdict(
    root: Path,
    run_name: str,
    plan_digest: str,
    verdict: Literal["ACCEPTED", "REJECTED"],
    defects: list[Defect],
    replan_reasons: list[str],
) -> None:
    """Add a verdict; an ACCEPTED one also makes its plan the accepted one (RK-6, RK-7)."""
    folder = _run_folder(root, run_name)
    record, _ = _read_files(folder)
    record["verdicts"].append({"plan_digest": plan_digest, "verdict": verdict, "defects": defects})
    if verdict == "ACCEPTED":
        record["accepted_plan_digest"] = plan_digest
        record["accepted_replan_reasons"] = replan_reasons
        record["planning_rounds"] = 0
    _put_in_place(folder / _RECORD_FILE, record)


def record_planning_rounds(root: Path, run_name: str, planning_rounds: int) -> None:
    """Record the number of planning rounds (RK-5)."""
    folder = _run_folder(root, run_name)
    record, _ = _read_files(folder)
    record["planning_rounds"] = planning_rounds
    _put_in_place(folder / _RECORD_FILE, record)


def record_started_slices(root: Path, run_name: str, slices: list[GivenSlice]) -> None:
    """Bring both files in line with every slice started so far (RK-9 to RK-15, RK-21, RK-29,
    RK-30)."""
    folder = _run_folder(root, run_name)
    record, build_contract = _read_files(folder)
    given = {given_slice["slice_id"]: given_slice for given_slice in slices}
    _refuse_a_missing_done_slice(record["slices"], given)
    phases = _phases_by_slice(build_contract)
    record["slices"] = _slices_after_start(record["slices"], given)
    build_contract["phases"] = [
        _phase_after_start(run, given[run["slice_id"]], phases.get(run["slice_id"]))
        for run in record["slices"]
    ]
    # In this order the next call makes good one that stopped in between (RK-15, RK-24).
    _put_in_place(folder / _BUILD_CONTRACT_FILE, build_contract)
    _put_in_place(folder / _RECORD_FILE, record)


def record_finished_slice(root: Path, run_name: str, slice_id: str) -> None:
    """Record that a slice's work is committed (RK-16, RK-27)."""
    folder = _run_folder(root, run_name)
    record, _ = _read_files(folder)
    finished = [run for run in record["slices"] if run["slice_id"] == slice_id]
    if not finished:
        raise SlicingRecordError(f"slice {slice_id!r} is not in the slicing record of {run_name}")
    finished[0]["state"] = "done"
    _put_in_place(folder / _RECORD_FILE, record)


def _started_slice(run: SliceRun, phase: _Phase | None) -> StartedSlice:
    """Join a slice with its phase; one without a phase has no content (RK-18)."""
    return {
        "slice_id": run["slice_id"],
        "state": run["state"],
        "requirements": phase["requirements"] if phase else [],
        "what_to_build": phase["what_to_build"] if phase else "",
    }


def _phases_by_slice(build_contract: _BuildContract) -> dict[str, _Phase]:
    return {phase["slice_id"]: phase for phase in build_contract["phases"]}


def _refuse_a_missing_done_slice(recorded: list[SliceRun], given: Mapping[str, GivenSlice]) -> None:
    """Raise when a done slice is not given: committed work never leaves the files (RK-30)."""
    missing = [
        run["slice_id"]
        for run in recorded
        if run["state"] == "done" and run["slice_id"] not in given
    ]
    if missing:
        raise SlicingRecordError(f"done slices are not given: {missing}")


def _slices_after_start(
    recorded: list[SliceRun], given: Mapping[str, GivenSlice]
) -> list[SliceRun]:
    """Return the recorded slices that are still given, then the new ones (RK-9, 10, 12, 14)."""
    recorded_ids = {run["slice_id"] for run in recorded}
    still_given = [
        _run_after_start(run, given[run["slice_id"]])
        for run in recorded
        if run["slice_id"] in given
    ]
    new = [
        _started_run(given_slice)
        for slice_id, given_slice in given.items()
        if slice_id not in recorded_ids
    ]
    return still_given + new


def _run_after_start(recorded: SliceRun, given: GivenSlice) -> SliceRun:
    """Return a recorded slice's entry: a done one stays as it is (RK-10, RK-12)."""
    return recorded if recorded["state"] == "done" else _started_run(given)


def _started_run(given: GivenSlice) -> SliceRun:
    return {"slice_id": given["slice_id"], "state": "started", "run_name": given["run_name"]}


def _phase_after_start(run: SliceRun, given: GivenSlice, recorded: _Phase | None) -> _Phase:
    """Return a slice's phase: as given, unless it is done and has one (RK-11, 13, 29)."""
    if run["state"] == "done" and recorded is not None:
        return _without_dropped_requirements(recorded, given)
    return {
        "slice_id": given["slice_id"],
        "requirements": given["requirements"],
        "what_to_build": given["what_to_build"],
    }


def _without_dropped_requirements(recorded: _Phase, given: GivenSlice) -> _Phase:
    """Return a done slice's phase less the requirements no longer given for it (RK-13)."""
    given_ids = {requirement["requirement_id"] for requirement in given["requirements"]}
    return {
        "slice_id": recorded["slice_id"],
        "requirements": [
            requirement
            for requirement in recorded["requirements"]
            if requirement["requirement_id"] in given_ids
        ],
        "what_to_build": recorded["what_to_build"],
    }


def _run_folder(root: Path, run_name: str) -> Path:
    """Return the run folder; refuse a name that could lead out of the slicing folder (RK-28)."""
    if not _RUN_NAME.fullmatch(run_name):
        raise SlicingRecordError(f"{run_name!r} is not a run name: letters, digits and hyphens")
    return root / _SLICING_ROOT / run_name


def _read_files(folder: Path) -> tuple[_SlicingRecord, _BuildContract]:
    """Return both files of a run; every call reads both, so damage to either stops it (RK-25)."""
    return _read_record(folder / _RECORD_FILE), _read_build_contract(folder / _BUILD_CONTRACT_FILE)


def _read_record(path: Path) -> _SlicingRecord:
    """Return the slicing record, its empty form when there is none (RK-1)."""
    content = _file_content(path)
    if content is None:
        return {
            "audited_plan_digest": None,
            "accepted_plan_digest": None,
            "accepted_replan_reasons": [],
            "verdicts": [],
            "planning_rounds": 0,
            "slices": [],
        }
    record = _json_value(path, content)
    if not _is_slicing_record(record):
        raise SlicingRecordError(f"{path} is not in the format of a slicing record")
    return record


def _read_build_contract(path: Path) -> _BuildContract:
    """Return the build contract, its empty form when there is none (RK-1)."""
    content = _file_content(path)
    if content is None:
        return {"phases": []}
    build_contract = _json_value(path, content)
    if not _is_build_contract(build_contract):
        raise SlicingRecordError(f"{path} is not in the format of a build contract")
    return build_contract


def _file_content(path: Path) -> bytes | None:
    """Return the file's bytes, or None when nothing stands at the path."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise SlicingRecordError(f"{path} cannot be read: {error}") from error


def _json_value(path: Path, content: bytes) -> object:
    """Return what the bytes say as UTF-8 JSON; `json.loads` alone would also take UTF-16."""
    try:
        return json.loads(content.decode("utf-8"))
    except (ValueError, RecursionError) as error:
        raise SlicingRecordError(f"{path} is not UTF-8 JSON: {error}") from error


def _put_in_place(path: Path, document: _SlicingRecord | _BuildContract) -> None:
    """Replace the file by the document's text in one step, making the run folder (RK-3, 22, 31).

    A failure leaves the old file whole and is not tried again (RK-26); a text that UTF-8 cannot
    hold, such as a lone surrogate, is one (`ValueError`).
    """
    staged = path.with_name(f"{path.name}.tmp")
    try:
        content = json.dumps(document, indent=2, ensure_ascii=False).encode("utf-8")
        path.parent.mkdir(parents=True, exist_ok=True)
        staged.write_bytes(content)
        os.replace(staged, path)
    except (OSError, ValueError) as error:
        raise SlicingRecordError(f"{path} cannot be written: {error}") from error


def _is_slicing_record(value: object) -> TypeGuard[_SlicingRecord]:
    return _has_fields(
        value,
        {
            "audited_plan_digest": _is_digest,
            "accepted_plan_digest": _is_digest,
            "accepted_replan_reasons": lambda reasons: _is_list_of(_is_text, reasons),
            "verdicts": lambda verdicts: _is_list_of(_is_verdict, verdicts),
            "planning_rounds": _is_integer,
            "slices": lambda slices: _is_list_of(_is_slice_run, slices) and _ids_differ(slices),
        },
    )


def _is_build_contract(value: object) -> TypeGuard[_BuildContract]:
    return _has_fields(
        value, {"phases": lambda phases: _is_list_of(_is_phase, phases) and _ids_differ(phases)}
    )


def _is_verdict(value: object) -> bool:
    return _has_fields(
        value,
        {
            "plan_digest": _is_text,
            "verdict": lambda verdict: verdict in ("ACCEPTED", "REJECTED"),
            "defects": lambda defects: _is_list_of(_is_defect, defects),
        },
    )


def _is_slice_run(value: object) -> bool:
    return _has_fields(
        value,
        {
            "slice_id": _is_text,
            "state": lambda state: state in ("started", "done"),
            "run_name": _is_text,
        },
    )


def _is_phase(value: object) -> bool:
    return _has_fields(
        value,
        {
            "slice_id": _is_text,
            "requirements": lambda requirements: _is_list_of(_is_requirement, requirements),
            "what_to_build": _is_text,
        },
    )


def _is_requirement(value: object) -> bool:
    return _has_fields(value, {"requirement_id": _is_text, "text": _is_text})


def _is_defect(value: object) -> bool:
    """Return whether it is an object of texts; the Plan Gate's contract states its fields."""
    return isinstance(value, dict) and all(_is_text(text) for text in value.values())


def _has_fields(value: object, fields: Mapping[str, Callable[[Any], bool]]) -> bool:
    """Return whether it is an object of exactly these fields, each of its own form."""
    return (
        isinstance(value, dict)
        and value.keys() == fields.keys()
        and all(fits(value[name]) for name, fits in fields.items())
    )


def _is_list_of(fits: Callable[[object], bool], value: object) -> bool:
    return isinstance(value, list) and all(fits(item) for item in value)


def _ids_differ(items: list[SliceRun] | list[_Phase]) -> bool:
    """Return whether each `slice_id` stands at most once; the items are already of their form."""
    return len({item["slice_id"] for item in items}) == len(items)


def _is_digest(value: object) -> bool:
    return value is None or _is_text(value)


def _is_text(value: object) -> bool:
    return isinstance(value, str)


def _is_integer(value: object) -> bool:
    """Return whether it is a whole number; in Python a JSON `true` is an `int` too."""
    return isinstance(value, int) and not isinstance(value, bool)
