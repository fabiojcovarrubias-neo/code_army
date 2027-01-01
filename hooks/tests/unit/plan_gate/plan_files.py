"""Projects with a contract, a slice plan and a slicing record, written by hand.

INTENT: Give each plan gate test a project on disk in one line, so that the test states only what
    it is about.
OWNS: The test's view of three formats: `slice_plan.json` (CS-4 §6), `slicing_record.json` and
    `build_contract.json` (CS-2 §6). The record files are written without the record keeper's
    functions, so a fault of theirs does not change what a test sets up.
OUTPUTS: `Project`, builders of plan and record parts, `triples` and `snapshot`.
EXCLUDES: What the plan gate must answer (the tests); hook events (audit_reports.py).
SOURCE_OF_TRUTH: cc-slicing/plan_gate.md §6;
    cc-slicing/slicing_record_keeper.md §6.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

PLAN_FILE = "slice_plan.json"
RECORD_FILE = "slicing_record.json"
BUILD_FILE = "build_contract.json"
CONTRACT = "docs/c.md"
CONTRACT_TEXT = "Add.\nPrint  the\nsum.\n"


def requirement(requirement_id: str, text: str) -> dict:
    """A requirement as the plan has it."""
    return {"id": requirement_id, "text": text}


def planned(slice_id: str, requirement_ids: list[str], what_to_build: str,
            depends_on: list[str] | None = None, lines: int = 100, risk: str = "low") -> dict:
    """A slice as the plan has it."""
    return {"id": slice_id, "requirement_ids": requirement_ids, "what_to_build": what_to_build,
            "depends_on": depends_on or [], "risk": risk, "estimated_production_lines": lines}


def plan_of(requirements: list[dict], slices: list[dict], reasons: list[str] | None = None,
            contract: str = CONTRACT) -> dict:
    return {"contract": contract, "requirements": requirements, "slices": slices,
            "replan_reasons": reasons or []}


def sound_plan(reasons: list[str] | None = None) -> dict:
    """Plan P of the contract's §9, whose texts stand in CONTRACT_TEXT."""
    return plan_of([requirement("FR-1", "Add."), requirement("FR-2", "Print the sum.")],
                   [planned("S1", ["FR-1"], "core"),
                    planned("S2", ["FR-2"], "print", ["S1"], lines=300)], reasons)


def recorded(slice_id: str, state: str, requirements: dict[str, str], what_to_build: str) -> dict:
    """A started slice as the plan history gives it; `requirements` is id to text."""
    return {"slice_id": slice_id, "state": state, "what_to_build": what_to_build,
            "requirements": [{"requirement_id": requirement_id, "text": text}
                             for requirement_id, text in requirements.items()]}


def verdict(plan_digest: str, word: str, defects: list[dict] | None = None) -> dict:
    return {"plan_digest": plan_digest, "verdict": word, "defects": defects or []}


def defect(kind: str, slice_id: str, item: str, detail: str) -> dict:
    return {"kind": kind, "slice": slice_id, "item": item, "detail": detail}


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def as_json(document: object) -> bytes:
    return json.dumps(document, indent=2, ensure_ascii=False).encode("utf-8")


class Project:
    """A project root with a contract and the folder of one slicing run."""

    def __init__(self, root: Path, run_name: str = "r1", contract_text: str = CONTRACT_TEXT):
        self.root = root
        self.run_folder = root / ".code_commander" / "slicing" / run_name
        self.run_folder.mkdir(parents=True)
        self.write_contract(contract_text)

    def write_contract(self, text: str) -> None:
        path = self.root / CONTRACT
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def write_plan(self, plan: dict | bytes) -> str:
        """Write the plan, given as a document or as the file's bytes; return its digest."""
        raw = plan if isinstance(plan, bytes) else as_json(plan)
        (self.run_folder / PLAN_FILE).write_bytes(raw)
        return sha256(raw)

    def write_record(self, *, audited: str | None = None, accepted: str | None = None,
                     reasons: list[str] | None = None, verdicts: list[dict] | None = None,
                     started: list[dict] | None = None) -> None:
        """Write both record files; `started` holds slices built by `recorded`."""
        slices = started or []
        record = {
            "audited_plan_digest": audited, "accepted_plan_digest": accepted,
            "accepted_replan_reasons": reasons or [], "verdicts": verdicts or [],
            "planning_rounds": 0,
            "slices": [{"slice_id": one["slice_id"], "state": one["state"],
                        "run_name": f"r1-{one['slice_id']}-1"} for one in slices]}
        phases = [{"slice_id": one["slice_id"], "requirements": one["requirements"],
                   "what_to_build": one["what_to_build"]} for one in slices]
        (self.run_folder / RECORD_FILE).write_bytes(as_json(record))
        (self.run_folder / BUILD_FILE).write_bytes(as_json({"phases": phases}))


def triples(defects: list[dict]) -> list[tuple[str, str, str]]:
    """Each defect of a check as (kind, slice, item), once its shape and detail are right."""
    assert type(defects) is list
    for one in defects:
        assert sorted(one) == ["detail", "item", "kind", "slice"], one
        assert all(type(value) is str for value in one.values()), one
        assert one["detail"].strip(), one
    return [(one["kind"], one["slice"], one["item"]) for one in defects]


def snapshot(folder: Path) -> dict[str, bytes | None]:
    """Every file under `folder` with its bytes, and every folder with None."""
    return {str(path.relative_to(folder)): path.read_bytes() if path.is_file() else None
            for path in sorted(folder.rglob("*"))}
