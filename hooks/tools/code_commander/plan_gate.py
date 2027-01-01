"""Say whether the current slice plan may be built from, and tie the auditor's verdict to it.

INTENT: Check what a script can check in `slice_plan.json`, and have the slice auditor's verdict
    recorded only for the exact plan it judged.
OWNS: The formats of the plan, of the auditor's report and of a defect; the plan check, the
    re-plan check, the plan's standing, and the reader of the auditor's final report.
INPUTS: The project root and a slicing run's name; one hook event as bytes on standard input.
OUTPUTS: A `PlanStanding`; an exit code, with one line on standard error when a report of the
    slice auditor is not recorded, or when the event cannot be read or anything fails.
INVARIANTS: Writes no file itself. The hook never blocks: it answers 0 or 1.
EXCLUDES: What only a reader can judge (cc-slice-auditor), storing verdicts (`slicing_record`),
    making a plan, the limit on rounds, git.
DEPENDS_ON: `slicing_record` (the plan history and the recording of a verdict); `host_events`
    (the final report a hook event brings).
SOURCE_OF_TRUTH: cc-slicing/plan_gate.md §5 to §8.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import Counter
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypedDict, TypeGuard

from tools.code_commander.host_events import final_report
from tools.code_commander.slicing_record import plan_history, record_plan_verdict

if TYPE_CHECKING:
    from tools.code_commander.slicing_record import (
        Defect,
        PlanHistory,
        PlanVerdict,
        Requirement,
        StartedSlice,
    )

_SLICING_ROOT = Path(".code_commander") / "slicing"
_PLAN_FILE = "slice_plan.json"
_SLICE_ID = re.compile(r"S[1-9][0-9]*")
_MOST_LINES = 500
_AUDITOR = "cc-slice-auditor"
_RUN_NAME = re.compile(r"[A-Za-z0-9-]+")


class PlannedSlice(TypedDict):
    """One slice of the plan with its requirements' texts."""

    slice_id: str
    requirements: list[Requirement]
    what_to_build: str


class PlanStanding(TypedDict):
    """Whether the plan may be built from, what is wrong in it, and what it holds."""

    standing: Literal["to be corrected", "not audited", "accepted"]
    defects: list[Defect]
    plan_digest: str
    contract: str
    slices: list[PlannedSlice]


class _PlanRequirement(TypedDict):
    """A requirement as `slice_plan.json` holds it (contract §6)."""

    id: str
    text: str


class _PlanSlice(TypedDict):
    """A slice as `slice_plan.json` holds it (contract §6)."""

    id: str
    requirement_ids: list[str]
    what_to_build: str
    depends_on: list[str]
    risk: Literal["high", "medium", "low"]
    estimated_production_lines: int


class _Plan(TypedDict):
    """The content of `slice_plan.json` (contract §6)."""

    contract: str
    requirements: list[_PlanRequirement]
    slices: list[_PlanSlice]
    replan_reasons: list[str]


def plan_standing(root: Path, run_name: str) -> PlanStanding:
    """Return the standing of the run's current plan (PG-1 to 22)."""
    history = plan_history(root, run_name)
    raw = _plan_bytes(root, run_name)
    digest = "" if raw is None else hashlib.sha256(raw).hexdigest()
    plan = None if raw is None else _read_plan(raw)
    slices = [] if plan is None else _planned_slices(plan)
    found = _check_defects(root, plan, slices, digest, history)
    verdicts = [one for one in history["verdicts"] if one["plan_digest"] == digest]
    last = verdicts[-1] if verdicts else None
    rejected = last["defects"] if last and last["verdict"] == "REJECTED" else []
    return {
        "standing": _standing(found, last),
        "defects": found + rejected,
        "plan_digest": digest,
        "contract": "" if plan is None else plan["contract"],
        "slices": slices,
    }


def record_audit_report(raw: bytes) -> int:
    """Have the verdict of one final report recorded; return the hook's exit code (PG-24 to 31)."""
    try:
        code, reason = 0, _record_report(raw)
    except Exception as error:  # whatever fails, the hook must not block the auditor (PG-29, 30)
        code, reason = 1, f"{type(error).__name__}: {error}"
    if reason:
        print("plan gate: verdict not recorded:", _one_spaced(reason), file=sys.stderr)
    return code


def _record_report(raw: bytes) -> str:
    """Have a report of the slice auditor recorded; return why it was not, or "" (PG-24, 25)."""
    report = final_report(raw)
    if report is None or report[0] != _AUDITOR:
        return ""
    _, text, checkouts = report
    judgement = _read_report(text)
    if judgement is None:
        return "the report is not in the format"
    return _record_judgement(checkouts, *judgement)


def _record_judgement(
    checkouts: tuple[Path, ...],
    run_name: str,
    verdict: Literal["ACCEPTED", "REJECTED"],
    defects: list[Defect],
) -> str:
    """Record it for the plan it judged; return why that was not done, or "" (PG-26, 27)."""
    root = next((one for one in checkouts if (one / _SLICING_ROOT / run_name).is_dir()), None)
    if root is None:
        return f"no checkout around the event's folder holds the run {run_name}"
    raw = _plan_bytes(root, run_name) or b""
    plan = _read_plan(raw)
    if plan is None:
        return f"the plan of {run_name} is missing or not in its format"
    digest = hashlib.sha256(raw).hexdigest()
    if plan_history(root, run_name)["audited_plan_digest"] != digest:
        return f"the plan of {run_name} is not the one under audit"
    record_plan_verdict(root, run_name, digest, verdict, defects, plan["replan_reasons"])
    return ""


def _read_report(
    text: str,
) -> tuple[str, Literal["ACCEPTED", "REJECTED"], list[Defect]] | None:
    """Return the report's run name, verdict and defects, or None when it is unusable (PG-25)."""
    lines = [line.strip() for line in text.split("\n")]
    runs, verdicts, found = (
        [line.removeprefix(label).strip() for line in lines if line.startswith(label)]
        for label in ("RUN:", "VERDICT:", "DEFECT:")
    )
    parts = [[part.strip() for part in one.split("|", 3)] for one in found]
    # A usable report has defects exactly when it rejects, so they tell the one word that fits.
    verdict: Literal["ACCEPTED", "REJECTED"] = "REJECTED" if found else "ACCEPTED"
    usable = (
        len(runs) == 1
        and _RUN_NAME.fullmatch(runs[0])
        and verdicts == [verdict]
        and all(len(one) == 4 and one[0] and one[3] for one in parts)
    )
    return (runs[0], verdict, [_defect(*one) for one in parts]) if usable else None


def _standing(
    found: list[Defect], last: PlanVerdict | None
) -> Literal["to be corrected", "not audited", "accepted"]:
    """Return the first standing that fits (PG-19)."""
    if found or (last is not None and last["verdict"] == "REJECTED"):
        return "to be corrected"
    return "not audited" if last is None else "accepted"


def _check_defects(
    root: Path, plan: _Plan | None, slices: list[PlannedSlice], digest: str, history: PlanHistory
) -> list[Defect]:
    """Return the defects of both checks, sorted (PG-3, 4, 11, 12, 20)."""
    if plan is None:
        return [_defect("plan-unreadable", "", _PLAN_FILE, "missing, or not in the plan's format")]
    contract = _contract_text(root, plan["contract"])
    found = _plan_defects(plan, slices, contract)
    if contract is None:
        found.append(_defect("contract-unreadable", "", plan["contract"],
                             "not a readable UTF-8 file inside the project root"))
    if history["accepted_plan_digest"] not in (None, digest):
        found += _replan_defects(plan, slices, history, contract)
    return sorted(found, key=lambda one: (one["kind"], one["slice"], one["item"]))


def _plan_defects(
    plan: _Plan, slices: list[PlannedSlice], contract: str | None
) -> list[Defect]:
    """Return the defects of the plan check (PG-5 to 10)."""
    return [
        *([] if contract is None else _unquoted_requirements(plan, contract)),
        *_misplaced_requirements(plan, slices),
        *_unknown_requirements(plan),
        *_late_dependencies(plan),
        *[_defect("nothing-to-build", one["id"], "", "what_to_build is blank")
          for one in plan["slices"] if _is_blank(one["what_to_build"])],
        *[_defect("estimate-out-of-range", one["id"], "",
                  f"the estimate is not from 1 to {_MOST_LINES} lines")
          for one in plan["slices"] if not 1 <= one["estimated_production_lines"] <= _MOST_LINES],
    ]


def _unquoted_requirements(plan: _Plan, contract: str) -> list[Defect]:
    """Return a defect for each text that is blank or not in the contract (PG-5)."""
    return [
        _defect("requirement-not-quoted", "", one["id"], "the text is not in the contract")
        for one in plan["requirements"]
        if _is_blank(one["text"]) or not _stands_in(one["text"], contract)
    ]


def _misplaced_requirements(plan: _Plan, slices: list[PlannedSlice]) -> list[Defect]:
    """Return a defect for each requirement that is not in exactly one slice (PG-6)."""
    places = Counter(item for one in slices for item in _texts(one["requirements"]))
    return [
        _defect("requirement-repeated", "", one["id"], "it is in more than one slice")
        if places[one["id"]] else
        _defect("requirement-unplaced", "", one["id"], "it is in no slice")
        for one in plan["requirements"]
        if places[one["id"]] != 1
    ]


def _unknown_requirements(plan: _Plan) -> list[Defect]:
    """Return a defect for each id in a slice that `requirements` lacks (PG-7)."""
    known = {one["id"] for one in plan["requirements"]}
    return [
        _defect("requirement-unknown", one["id"], item, "`requirements` lacks this id")
        for one in plan["slices"]
        for item in one["requirement_ids"]
        if item not in known
    ]


def _late_dependencies(plan: _Plan) -> list[Defect]:
    """Return a defect for each dependency that is no earlier slice (PG-9)."""
    place = {one["id"]: number for number, one in enumerate(plan["slices"])}
    return [
        _defect("dependency-not-earlier", one["id"], item, "it names no earlier slice")
        for number, one in enumerate(plan["slices"])
        for item in one["depends_on"]
        if place.get(item, number) >= number
    ]


def _replan_defects(
    plan: _Plan, slices: list[PlannedSlice], history: PlanHistory, contract: str | None
) -> list[Defect]:
    """Return the defects of the re-plan check (PG-13 to 18)."""
    found = []
    if not _has_new_reason(plan["replan_reasons"], history["accepted_replan_reasons"]):
        found.append(_defect("replan-without-new-reason", "", "", "no reason is new"))
    known = {one["id"] for one in plan["requirements"]}
    planned = {one["slice_id"]: one for one in slices}
    movable = _only_in_unstarted(slices, {one["slice_id"] for one in history["started_slices"]})
    for started in history["started_slices"]:
        # A recorded requirement that was removed binds the plan no more.
        recorded = {
            item: text
            for item, text in _texts(started["requirements"]).items()
            if item in known or _stands_in(text, contract)
        }
        found += _started_slice_defects(
            started, recorded, planned.get(started["slice_id"]), movable
        )
    return found


def _has_new_reason(reasons: list[str], accepted: list[str]) -> bool:
    """Return whether a reason is neither blank nor the same as an accepted one (PG-13)."""
    return bool({_one_spaced(one) for one in reasons} - {_one_spaced(one) for one in accepted}
                - {""})


def _only_in_unstarted(slices: list[PlannedSlice], started_ids: set[str]) -> dict[str, str]:
    """Return the requirements, id to text, that stand only in slices not started (PG-18)."""
    unstarted: dict[str, str] = {}
    started: dict[str, str] = {}
    for one in slices:
        (started if one["slice_id"] in started_ids else unstarted).update(
            _texts(one["requirements"]))
    return {item: text for item, text in unstarted.items() if item not in started}


def _started_slice_defects(
    started: StartedSlice,
    recorded: Mapping[str, str],
    planned: PlannedSlice | None,
    movable: Mapping[str, str],
) -> list[Defect]:
    """Return what the plan may not change in one started slice (PG-14 to 18).

    `recorded` holds its recorded requirements less the removed ones.
    """
    slice_id, done = started["slice_id"], started["state"] == "done"
    if planned is None:
        gone = _defect("started-slice-gone", slice_id, "", "the plan lacks this started slice")
        return [gone] if done or recorded else []
    texts = _texts(planned["requirements"])
    # Only a done slice may give a requirement away: with a new text, to slices not started.
    given_away = {
        item for item, text in recorded.items()
        if done and item in movable and not _same(text, movable[item])
    }
    return [
        *[_defect("requirement-added", slice_id, item, "the started slice did not have it")
          for item in texts if item not in recorded],
        *[_defect("requirement-missing", slice_id, item, "the started slice had it")
          for item in recorded if item not in texts and item not in given_away],
        *(_done_slice_changes(started, recorded, planned) if done else []),
    ]


def _done_slice_changes(
    started: StartedSlice, recorded: Mapping[str, str], planned: PlannedSlice
) -> list[Defect]:
    """Return a defect for each text of a done slice that is not the recorded one (PG-15, 17)."""
    slice_id, texts = started["slice_id"], _texts(planned["requirements"])
    found = [
        _defect("requirement-changed", slice_id, item, "the slice is done with another text")
        for item, text in recorded.items()
        if item in texts and not _same(text, texts[item])
    ]
    if not _same(started["what_to_build"], planned["what_to_build"]):
        found.append(_defect("what-to-build-changed", slice_id, "",
                             "the slice is done with another what_to_build"))
    return found


def _planned_slices(plan: _Plan) -> list[PlannedSlice]:
    """Return the plan's slices without the ids that `requirements` lacks (PG-7, PG-21)."""
    texts = {one["id"]: one["text"] for one in plan["requirements"]}
    return [
        {
            "slice_id": one["id"],
            "requirements": [
                {"requirement_id": item, "text": texts[item]}
                for item in one["requirement_ids"]
                if item in texts
            ],
            "what_to_build": one["what_to_build"],
        }
        for one in plan["slices"]
    ]


def _texts(requirements: list[Requirement]) -> dict[str, str]:
    return {one["requirement_id"]: one["text"] for one in requirements}


def _defect(kind: str, slice_id: str, item: str, detail: str) -> Defect:
    return {"kind": kind, "slice": slice_id, "item": item, "detail": detail}


def _one_spaced(text: str) -> str:
    """Return the text as contract §5 compares it: each run of white space one space."""
    return " ".join(text.split())


def _same(text: str, other: str) -> bool:
    return _one_spaced(text) == _one_spaced(other)


def _is_blank(text: str) -> bool:
    return not text.strip()


def _stands_in(text: str, contract: str | None) -> bool:
    """Return whether the `_contract_text` holds the text; one not read holds none (PG-4)."""
    return contract is not None and _one_spaced(text) in contract


def _contract_text(root: Path, contract: str) -> str | None:
    """Return the contract, one-spaced, or None when PG-4 calls it unreadable."""
    try:
        path = (root / contract).resolve()
        # An anchor makes a path absolute, or on Windows relative to a drive instead of `root`.
        if Path(contract).anchor or not path.is_relative_to(root.resolve()):
            return None
        return _one_spaced(path.read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError, RuntimeError):  # RuntimeError: links that form a loop
        return None


def _plan_bytes(root: Path, run_name: str) -> bytes | None:
    """Return the plan file's bytes, or None when they cannot be read (PG-2)."""
    try:
        return (root / _SLICING_ROOT / run_name / _PLAN_FILE).read_bytes()
    except OSError:
        return None


def _read_plan(raw: bytes) -> _Plan | None:
    """Return the plan the bytes hold, or None when they are not in its format (PG-3)."""
    try:
        plan = json.loads(raw.decode("utf-8"), object_pairs_hook=_object_without_repeats)
    except (ValueError, RecursionError):
        return None
    return plan if _is_plan(plan) else None


def _object_without_repeats(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Return the JSON object; `json.loads` alone would keep the last of two equal keys."""
    if not _differ([key for key, _ in pairs]):
        raise ValueError("a key stands twice")
    return dict(pairs)


def _is_plan(value: object) -> TypeGuard[_Plan]:
    return _has_fields(
        value,
        {
            "contract": _is_text,
            "requirements": lambda items: _is_list_with_ids(_is_requirement, items),
            "slices": lambda items: _is_list_with_ids(_is_slice, items),
            "replan_reasons": lambda reasons: _is_list_of(_is_text, reasons),
        },
    )


def _is_requirement(value: object) -> bool:
    return _has_fields(
        value, {"id": lambda item: _is_text(item) and not _is_blank(item), "text": _is_text}
    )


def _is_slice(value: object) -> bool:
    return _has_fields(
        value,
        {
            "id": lambda item: _is_text(item) and _SLICE_ID.fullmatch(item) is not None,
            "requirement_ids": _is_list_of_ids,
            "what_to_build": _is_text,
            "depends_on": _is_list_of_ids,
            "risk": lambda risk: risk in ("high", "medium", "low"),
            "estimated_production_lines": lambda lines: type(lines) is int,  # `True` is no number
        },
    )


def _has_fields(value: object, fields: Mapping[str, Callable[[Any], bool]]) -> bool:
    """Return whether it is an object of exactly these fields, each of its own form."""
    return (
        isinstance(value, dict)
        and value.keys() == fields.keys()
        and all(fits(value[name]) for name, fits in fields.items())
    )


def _is_list_of(fits: Callable[[object], bool], value: object) -> bool:
    return isinstance(value, list) and all(fits(item) for item in value)


def _is_list_with_ids(fits: Callable[[object], bool], value: Any) -> bool:
    return _is_list_of(fits, value) and _differ([item["id"] for item in value])


def _is_list_of_ids(value: Any) -> bool:
    return _is_list_of(_is_text, value) and _differ(value)


def _differ(texts: list[str]) -> bool:
    return len(set(texts)) == len(texts)


def _is_text(value: object) -> bool:
    return isinstance(value, str)


if __name__ == "__main__":
    sys.exit(record_audit_report(sys.stdin.buffer.read()))
