"""The AMEND phase of a deploy-testing-forces run: upgrade a DONE contract made before seams carried
`resources` so pass 2 can run its tests in parallel.

INTENT: Let a DONE run's PARALLEL determination be recorded, audited and re-projected onto the
    contract on disk without reopening the test loop, so the run's tests, red checks and digests
    stay exactly as they were, and every failure leaves the contract's bytes alone.
OWNS: The `amend-parallel` command and its entry refusals; `check amendment`
    (`amendment_errors`); AMEND's transitions (the next round, the accepted and the blocked
    ending) and its cap AMEND_ROUNDS; the rewrite of `test_contract.json` at an accepted
    amendment; `amend/test_contract.before.json` (BEFORE); the record `state.amendment` (round,
    attempt, last refusal; then the accepted and audit files, the contract sha256 before and
    after and the widened ids, or the block reason); the DONE status notes naming the
    amendment and the caps a standing rule continued.
INPUTS: An lt_run `Run`; the amendment file and its audit in `amend/`; `test_contract.json`.
OUTPUTS: CLI text; GateError on a refusal or a block (exit 1 through lt_run).
INVARIANTS: `test_contract.json` changes only after a CLEAN audit and a passed drift check
    (lt_contract.amend_contract), and only through `_commit_amendment`; a contract that is gone,
    not UTF-8 JSON, not contract-shaped or drifted blocks the amendment; BEFORE is written once,
    atomically, with the bytes the drift check read, and never overwritten; every ending,
    accepted or blocked, returns the run to DONE; a blocked amendment is never opened again,
    and only one blocked by a cap may be continued (lt_continue).
ASSUMES: One writer per run folder (lt_run's rule); the run reached DONE through lt_run.
PRESERVES: The test loop's `state.round`, `attempt`, `evaluation`, `ended` and `cut` (AMEND counts
    in `state.amendment`, through `Run.counter`); the evaluation, write, audit, red and gate
    files; the DONE tests digest.
EXCLUDES: The amendment file's format (lt_formats.check_amendment); the merge, drift check and
    PARALLEL re-projection (lt_contract); the paths, hand-out order (AUDITED_WORK), refusals,
    the ledger and the other phases (lt_run); judging resources (lt-evaluator, lt-auditor).
DEPENDS_ON: lt_run's `Run`, duck-typed (`state`, `folder`, `file`, `evaluation`, `audited`,
    `block`, `save`; its `block` hands an AMEND block back to `block_amendment`, so the two
    modules know each other); lt_continue (`limit`, `note_cap`), lt_contract, lt_formats, lt_gate
    (`text_sha256`); testing-forces tf_evidence (`write_json_atomic`) and tf_loop (`GateError`,
    `blocked_text`, `read_json`, `rules_note`).
SOURCE_OF_TRUTH: references/schema.md "Parallel amendment" and "States, caps and ledger" (its
    "Blocked amendment" rule); WP-amend spec_1 §3.1-§3.6 (decisions D1-D4).
"""

from __future__ import annotations

import json
import os
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

from lt_continue import limit, note_cap
from lt_contract import CONTRACT_FILE, ContractDrift, amend_contract
from lt_formats import check_amendment, holding
from lt_gate import text_sha256
from tf_evidence import write_json_atomic
from tf_loop import GateError, blocked_text, read_json, rules_note

if TYPE_CHECKING:
    from lt_run import Run

AMEND_ROUNDS = 10  # the amendment's own round cap; it blocks the amendment, never the run
BEFORE = "amend/test_contract.before.json"  # the contract's bytes before an accepted amendment


def accepted_rows(run: Run) -> list[dict]:
    """The rows of the test loop's last write round, the ones the DONE contract projects."""
    return read_json(run.file("write", run.state["round"]))["tests"]


def undetermined(run: Run) -> bool:
    """Whether the DONE contract has a test pass 2 must run serially for want of `determined_by`."""
    tests = read_json(run.folder / CONTRACT_FILE)["tests"]
    return any(not t.get("forces", {}).get("parallel", {}).get("determined_by") for t in tests)


# ---------------------------------------------------------------- status and check


def done_note(run: Run) -> str:
    """What DONE's status adds: the amendment's state and the caps a standing rule continued;
    empty when there is nothing to say."""
    return (_blocked_note(run) or _undetermined_note(run)) + rules_note(run.state)


def _blocked_note(run: Run) -> str:
    amendment = run.state.get("amendment", {})
    if "blocked" not in amendment:
        return ""
    return f"\nThe parallel amendment is {blocked_text(amendment)}"


def _undetermined_note(run: Run) -> str:
    if not undetermined(run):
        return ""
    return ("\nIts tests carry no parallel determination, so pass 2 runs them serially; "
            "`amend-parallel` lets it run them in parallel.")


def amendment_errors(run: Run, doc: dict) -> list[str]:
    """`check amendment`: the file against the accepted evaluation and rows; a refusal, never a
    KeyError, before an evaluation is accepted."""
    if "evaluation" not in run.state:
        raise GateError("check amendment needs the run's accepted evaluation; it has none")
    return check_amendment(doc, run.evaluation(), accepted_rows(run))


# ---------------------------------------------------------------- entry


def cmd_amend_parallel(run: Run) -> str:
    """Open AMEND at round 1, attempt 1, unless one of the entry refusals applies."""
    for refusal in (_not_done, _no_contract, _blocked_before, _already_determined):
        if reason := refusal(run):
            raise GateError(reason)
    run.state.update(phase="AMEND", amendment={"round": 1, "attempt": 1})
    run.save()
    return "The parallel amendment is open. Next: run status."


def _not_done(run: Run) -> str:
    phase = run.state["phase"]
    return "" if phase == "DONE" else f"amend-parallel runs on a DONE run; the run is in {phase}"


def _no_contract(run: Run) -> str:
    present = (run.folder / CONTRACT_FILE).is_file()
    return "" if present else f"the DONE run has no {CONTRACT_FILE}"


def _blocked_before(run: Run) -> str:
    """A blocked amendment is never opened again; one at a cap may be continued (lt_continue)."""
    blocked = run.state.get("amendment", {}).get("blocked")
    return f"an earlier amendment ended blocked: {blocked}" if blocked else ""


def _already_determined(run: Run) -> str:
    determined = not undetermined(run)
    return "every contract test already carries a parallel determination" if determined else ""


# ---------------------------------------------------------------- transitions


def block_amendment(run: Run, reason: str, cap: str | None = None) -> NoReturn:
    """End the amendment blocked, by `cap` if one did it: the run back to DONE, the contract
    untouched (D2)."""
    note_cap(run, run.state["amendment"], cap, reason)
    run.state["amendment"]["blocked"] = reason
    run.state["phase"] = "DONE"
    run.save()
    raise GateError(f"BLOCKED (the amendment; the contract is unchanged): {reason}")


def advance_amendment(run: Run) -> str:
    """Accept, refuse or route one amendment round."""
    work, audit = run.file("amendment"), run.file("amendment-audit")
    if not work.exists() or not audit.exists():
        return "Nothing to accept yet. Next: run status."
    evaluation, rows = run.evaluation(), accepted_rows(run)
    doc, audit_doc = run.audited(work, audit, partial(check_amendment, evaluation=evaluation,
                                                      rows=rows))
    if holding(audit_doc):
        return _next_amendment_round(run)
    old, new, widened = _rebuilt_contract(run, evaluation, rows, doc)
    _commit_amendment(run, old, new, work, audit, widened)
    free = sum(1 for t in new["tests"] if not t["forces"]["parallel"]["resources"])
    return (f"Amended: {(run.folder / CONTRACT_FILE).as_posix()}; {free} of {len(new['tests'])} "
            "tests name no shared resource.")


def _next_amendment_round(run: Run) -> str:
    """A holding audit: the next amendment round, or the amendment blocked at AMEND_ROUNDS."""
    amendment = run.state["amendment"]
    if amendment["round"] >= limit(run, "rounds", AMEND_ROUNDS):
        block_amendment(run, "the amendment still has holding findings after "
                        f"{amendment['round']} rounds", "rounds")
    amendment.update(round=amendment["round"] + 1, attempt=1)
    amendment.pop("last_refusal", None)
    run.save()
    return "The amendment audit holds findings; a new amendment round. Next: run status."


def _rebuilt_contract(run: Run, evaluation: dict, rows: list[dict],
                      doc: dict) -> tuple[bytes, dict, list[str]]:
    """The disk contract's bytes, read once, and their re-projection with the widened ids; the
    amendment blocks when the file is unreadable or gone, or its bytes are not UTF-8 JSON or not
    this run's DONE contract."""
    try:
        old = (run.folder / CONTRACT_FILE).read_bytes()
        disk = json.loads(old.decode("utf-8"))
        new, widened = amend_contract(run.state, evaluation, rows, disk, doc)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ContractDrift) as exc:
        block_amendment(run, f"the contract on disk is not this run's DONE contract: {exc}")
    return old, new, widened


def _commit_amendment(run: Run, old: bytes, new: dict, accepted: Path, audit: Path,
                      widened: list[str]) -> None:
    """The replaced bytes to BEFORE (D3), the rebuilt contract, the record, back to DONE."""
    _keep_before(run.folder / BEFORE, old)
    write_json_atomic(run.folder / CONTRACT_FILE, new)
    amendment = run.state["amendment"]
    amendment.pop("last_refusal", None)
    amendment.update(accepted=accepted.relative_to(run.folder).as_posix(),
                     audit=audit.relative_to(run.folder).as_posix(), widened=widened,
                     contract_before_sha256=text_sha256(run.folder / BEFORE),
                     contract_sha256=text_sha256(run.folder / CONTRACT_FILE))
    run.state["phase"] = "DONE"
    run.save()


def _keep_before(path: Path, old: bytes) -> None:
    """Write BEFORE atomically, once. Why: a crash after the contract rewrite leaves AMEND open,
    and a second `advance` then reads the already-amended contract; the first copy is the one
    the red records match."""
    if path.exists():
        return
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_bytes(old)
    os.replace(temporary, path)
