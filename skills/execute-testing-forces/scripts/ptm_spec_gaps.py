"""Spec gaps under the improvement scope `all`: an `unspecified` survivor waits for the human's spec.

INTENT: Keep the bar "fix all mutants" from closing a surviving mutant because the spec is silent
    about the behaviour it changes: under `all` such an item is an open spec gap, the run stops
    for the human to amend the spec, and only a changed spec reopens the item for triage.
OWNS: Which items are open spec gaps (`open_spec_gaps`, `is_open_gap`); the spec digest
    (`spec_digest`); the stop at the end of an IMPROVEMENT pass with open gaps (`wait_for_spec`:
    `spec_gaps.json`, phase WAITING_SPEC); `resume` at WAITING_SPEC (`resume_after_spec`: state
    `spec_amendments`, the gap items' records dropped).
INPUTS: A run (ptm_run.Run) at the end of an IMPROVEMENT pass, in FINAL (its guard) or at
    WAITING_SPEC; state `improvement_scope` (through ptm_compare.improvement_scope),
    `improvement_items`, `improvement`; `mutants.json`; the audited triage files; the spec
    `contract.json` `component.spec` names, resolved against the project when relative.
OUTPUTS: `spec_gaps.json`; state phase WAITING_SPEC, or IMPROVEMENT after a resume, and
    `spec_amendments`; next-action text; GateError on a refusal or a block.
INVARIANTS: Under `risk` (and a state without the scope, read as `risk`) nothing here takes a
    branch: no item is a gap. Under `all` an item whose audited triage is `unspecified` is an open
    gap whatever wrote the record. The digest is the sha256 of the spec's bytes with CRLF read as
    LF. A spec that cannot be read blocks the run at the stop (fail closed) and refuses `resume`.
    A refused `resume` (spec missing or unchanged) writes nothing and counts no refusal. A resume
    drops the records of exactly the items `spec_gaps.json` lists.
EXCLUDES: The item loop and triage (ptm_improve.py), FINAL (ptm_final.py), the WAITING_SPEC
    next-action text (ptm_loop.py), the `resume` dispatch (ptm_run.py); pass 1's contract, which
    is never re-read.
DEPENDS_ON: ptm_compare.py (improvement_scope), ptm_loop.py (SPEC_GAPS, next_action); tf_loop.py
    (GateError, block, read_json) and tf_run.py (write_json) of the testing-forces skill. It
    imports no ptm_improve or ptm_final, which import it.
SOURCE_OF_TRUTH: references/schema.md D20 (the human's ruling of 2026-12-14: under "fix all
    mutants", closing a survivor as `unspecified` would defeat the purpose of the mutant).
"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from ptm_compare import improvement_scope
from ptm_loop import SPEC_GAPS, next_action
from tf_loop import GateError, block, read_json
from tf_run import write_json

if TYPE_CHECKING:
    from ptm_run import Run

SPEC_GAP = "unspecified"  # closes only under the scope `risk`; under `all` an open spec gap
MUTANT_KEYS = ("id", "file", "line", "operator", "description")


def is_open_gap(run: Run, verdict: str | None) -> bool:
    """An audited triage verdict that leaves its item an open spec gap: `unspecified` under `all`."""
    return verdict == SPEC_GAP and improvement_scope(run) == "all"


def open_spec_gaps(run: Run) -> list[str]:
    """The open spec gaps in item order (a record the code before D20 wrote reads the same way).
    The scope is read first, so a corrupt value refuses even with no `unspecified` record."""
    if improvement_scope(run) != "all":
        return []
    records = run.state.get("improvement", {})
    return [i for i in run.state["improvement_items"] if records.get(i, {}).get("verdict") == SPEC_GAP]


def spec_digest(run: Run) -> tuple[str, str]:
    """The spec as the contract names it and the sha256 of its bytes with CRLF read as LF (git's
    line-ending rewrite is no amendment); GateError when it cannot be read."""
    named = run.contract.get("component", {}).get("spec")
    path = run.project / named if named else None
    if path is None or not path.is_file():
        raise GateError(f"the spec {named or '(no component.spec in the contract)'} is missing, "
                        "so no spec amendment could be detected")
    return named, hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def wait_for_spec(run: Run, gaps: list[str]) -> str:
    """The end of a pass with open spec gaps: `spec_gaps.json` for the human, then WAITING_SPEC.
    A spec that cannot be read blocks the run (fail closed)."""
    try:
        named, digest = spec_digest(run)
    except GateError as exc:
        block(run, f"{len(gaps)} spec gaps wait for the spec, but {exc}")
        raise GateError(next_action(run)) from exc
    rows = {m["id"]: m for m in read_json(run.folder / "mutants.json")["mutants"]}
    entries = []
    for item in gaps:
        triage = run.state["improvement"][item]["triage"]
        doc, row = read_json(run.folder / triage), rows[item.partition("@")[0]]
        entries.append({"item": item, "mutant": {k: row[k] for k in MUTANT_KEYS},
                        "behaviour": doc["behaviour"], "reason": doc["reason"], "triage": triage})
    write_json(run.folder / SPEC_GAPS, {"spec": named, "spec_sha256": digest, "gaps": entries})
    run.state.update(phase="WAITING_SPEC", item=None, step=None, round=0)
    run.save()
    return f"The pass ends on {len(gaps)} spec gaps: {gaps}. Next:\n{next_action(run)}"


def resume_after_spec(run: Run) -> str:
    """Refused, the state untouched, while the spec is missing or unchanged since the stop; else
    exactly the gap items lose their records, so the item loop triages them again."""
    stop = read_json(run.folder / SPEC_GAPS)
    named, digest = spec_digest(run)
    items = [g["item"] for g in stop["gaps"]]
    if digest == stop["spec_sha256"]:
        raise GateError(f"the spec {named} is unchanged since the run stopped on {len(items)} spec gaps; "
                        "amend it, then run resume")
    for item in items:
        run.state["improvement"].pop(item, None)
    run.state.setdefault("spec_amendments", []).append({"from": stop["spec_sha256"], "to": digest, "items": items})
    run.state.update(phase="IMPROVEMENT", item=None, step=None, round=0)
    run.save()
    return f"Resumed after the spec amendment: {items} are triaged again. Next:\n{next_action(run)}"
