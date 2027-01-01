"""Spec gaps under the improvement scope `all`: an `unspecified` survivor waits for the human's spec.

INTENT: Keep the bar "fix all mutants" from closing a surviving mutant because the spec is silent
    about the behaviour it changes: under `all` such an item is an open spec gap, the run stops
    for the human to amend the spec, and only a changed spec reopens the item for triage.
OWNS: Which items are open spec gaps (`open_spec_gaps`, `is_open_gap`); the spec digest
    (`spec_digest`); the stop at the end of an IMPROVEMENT pass with open gaps (`wait_for_spec`:
    `spec_gaps.json`, phase WAITING_SPEC); `resume` at WAITING_SPEC (`resume_after_spec`: state
    `spec_amendments`, or with the human's adjudication file state `adjudications`, the gap items'
    records dropped); the run-level check of a `permitted_by_spec` triage (`permitted_errors`, D24).
INPUTS: A run (ptm_run.Run) at the end of an IMPROVEMENT pass, in FINAL (its guard) or at
    WAITING_SPEC; state `improvement_scope` (through ptm_compare.improvement_scope),
    `improvement_items`, `improvement`; `mutants.json`; the audited triage files; the spec
    `contract.json` `component.spec` names, resolved against the project when relative.
OUTPUTS: `spec_gaps.json`; state phase WAITING_SPEC, or IMPROVEMENT after a resume, and
    `spec_amendments`, `adjudications`; next-action text; GateError on a refusal or a block; the
    errors of a `permitted_by_spec` triage.
INVARIANTS: Under `risk` (and a state without the scope, read as `risk`) nothing here takes a
    branch: no item is a gap. Under `all` an item whose audited triage is `unspecified` is an open
    gap whatever wrote the record. The digest is the sha256 of the spec's bytes with CRLF read as
    LF. A spec that cannot be read blocks the run at the stop (fail closed) and refuses `resume`.
    A refused `resume` (spec missing, or unchanged with no adjudication file) writes nothing and
    counts no refusal. A resume drops the records of exactly the items `spec_gaps.json` lists,
    plus every `permitted_by_spec` closure whose clause the spec no longer holds (checked on every
    resume; only an amendment can drop a clause). A `permitted_by_spec` triage is valid only when its `clause` occurs in the spec as it is
    now (whitespace runs read as one space) and its `approval` is the file of an `adjudications`
    record that lists this item and whose recorded sha256 the file still has: an agent alone can
    never close a mutant by it, one ruling never closes a later survivor, and an edited ruling is
    no approval (ruling R6: no automatic escape hatch). An adjudication resume needs an existing
    file, may leave the spec unchanged, and records only the gap items its ruling adjudicates.
EXCLUDES: The item loop and triage (ptm_improve.py), FINAL (ptm_final.py), the WAITING_SPEC
    next-action text (ptm_loop.py), the `resume` dispatch (ptm_run.py); pass 1's contract, which
    is never re-read.
DEPENDS_ON: ptm_compare.py (improvement_scope), ptm_loop.py (SPEC_GAPS, next_action); tf_loop.py
    (GateError, block, read_json) and tf_run.py (write_json) of the testing-forces skill. It
    imports no ptm_improve or ptm_final, which import it.
SOURCE_OF_TRUTH: references/schema.md D20 (the human's ruling of 2026-12-14: under the scope
    `all`, closing a survivor as `unspecified` would defeat the purpose of the mutant) and D24
    (the human's ruling R6 of 2026-12-16: a first-class `permitted_by_spec` verdict that needs
    explicit contract-based adjudication).
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import TYPE_CHECKING

from ptm_compare import improvement_scope
from ptm_loop import SPEC_GAPS, next_action
from tf_loop import GateError, block, read_json
from tf_run import write_json

if TYPE_CHECKING:
    from ptm_run import Run

SPEC_GAP = "unspecified"  # closes only under the scope `risk`; under `all` an open spec gap
PERMITTED = "permitted_by_spec"  # closes only on an adjudication recorded at WAITING_SPEC, so never under `risk` (D24)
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


def _spec_path(run: Run) -> tuple[str, Path]:
    """The spec as the contract names it and its path; GateError when it cannot be read."""
    named = run.contract.get("component", {}).get("spec")
    path = run.project / named if named else None
    if path is None or not path.is_file():
        raise GateError(f"the spec {named or '(no component.spec in the contract)'} is missing, "
                        "so no spec amendment could be detected")
    return named, path


def spec_digest(run: Run) -> tuple[str, str]:
    """The spec as the contract names it and the sha256 of its bytes with CRLF read as LF (git's
    line-ending rewrite is no amendment); GateError when it cannot be read."""
    named, path = _spec_path(run)
    return named, hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _same_file(given: str) -> str:
    return os.path.normcase(os.path.realpath(given))


def permitted_errors(run: Run, doc: dict) -> list[str]:
    """The run-level errors of a `permitted_by_spec` triage (D24): its clause must be in the spec as
    it is now, and its approval must be an adjudication file a resume recorded. [] for any other
    verdict or a triage whose fields are missing (check_triage reports those)."""
    if doc.get("verdict") != PERMITTED or not (doc.get("clause") and doc.get("approval")):
        return []
    return _clause_errors(run, doc["clause"]) + _approval_errors(run, doc["approval"], run.state.get("item"))


def _clause_errors(run: Run, clause: str) -> list[str]:
    """The clause, its whitespace runs read as one space, must occur in the spec as it is now."""
    named, path = _spec_path(run)
    if " ".join(clause.split()) in " ".join(path.read_text(encoding="utf-8").split()):
        return []
    return [f"clause: not found in the spec {named} as it is now; quote the clause that leaves the behaviour free"]


def _approval_errors(run: Run, approval: str, item: str | None) -> list[str]:
    """The approval must be the same file as an adjudication `resume --adjudication` recorded for
    this very item, and the file must still have the digest recorded then: one ruling never closes
    a later survivor, and an edited ruling is no approval (ruling R6)."""
    covering = [a for a in run.state.get("adjudications", [])
                if _same_file(a["adjudication"]) == _same_file(approval) and item in a["items"]]
    if not covering:
        return [f"approval: no adjudication this run recorded covers {item}; only `resume --adjudication <the "
                "human's ruling file>` at WAITING_SPEC records one, for the gaps it reopens"]
    if not any(_file_sha256(approval) == a["sha256"] for a in covering):
        return [f"approval: {approval} changed since `resume --adjudication` recorded it"]
    return []


def _file_sha256(path: str) -> str | None:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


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


def resume_after_spec(run: Run, adjudication: str | None = None) -> str:
    """Refused, the state untouched, while the spec is missing, or unchanged since the stop with no
    adjudication file; else the gap items and every permitted closure whose clause the spec dropped
    lose their records, so the item loop triages them again. An adjudication (the human's ruling
    file, D24) is recorded with its digest and the gap items only, so a `permitted_by_spec` triage
    may cite it for those gaps, never for a reopened closure."""
    stop = read_json(run.folder / SPEC_GAPS)
    named, digest = spec_digest(run)
    items = [g["item"] for g in stop["gaps"]]
    _require_adjudication_file(adjudication)
    if digest == stop["spec_sha256"] and adjudication is None:
        raise GateError(f"the spec {named} is unchanged since the run stopped on {len(items)} spec gaps; "
                        "amend it, or pass the human's ruling file with --adjudication, then run resume")
    reopened = items + _permitted_without_clause(run, items)
    for item in reopened:
        run.state["improvement"].pop(item, None)
    if digest != stop["spec_sha256"]:
        run.state.setdefault("spec_amendments", []).append({"from": stop["spec_sha256"], "to": digest, "items": reopened})
    if adjudication is not None:  # the ruling adjudicates the gaps only, never a reopened permitted closure
        run.state.setdefault("adjudications", []).append(_adjudication_record(adjudication, digest, items))
    run.state.update(phase="IMPROVEMENT", item=None, step=None, round=0)
    run.save()
    return f"Resumed: {reopened} are triaged again. Next:\n{next_action(run)}"


def _permitted_without_clause(run: Run, gaps: list[str]) -> list[str]:
    """The items closed `permitted_by_spec` whose clause the spec as it is now no longer holds: a
    resume reopens them with the gaps, so no closure cites a clause the spec dropped (D24)."""
    return [i for i, r in run.state.get("improvement", {}).items()
            if i not in gaps and r.get("verdict") == PERMITTED and _clause_errors(run, r["permitted"]["clause"])]


def _require_adjudication_file(adjudication: str | None) -> None:
    if adjudication is not None and not Path(adjudication).is_file():
        raise GateError(f"the adjudication file {adjudication} does not exist; pass the human's ruling file")


def _adjudication_record(adjudication: str, spec_sha256: str, items: list[str]) -> dict:
    """State `adjudications` entry: the ruling file's real path and digest, the spec digest it was
    recorded against, and the gap items it reopened."""
    return {"adjudication": Path(os.path.realpath(adjudication)).as_posix(),
            "sha256": _file_sha256(adjudication),
            "spec_sha256": spec_sha256, "items": items}
