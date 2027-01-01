"""Continuing a test after Code Commander's pause: the Architect's round-8 reply, or an undecided verdict.

INTENT: Let `resume` carry a test on through Code Commander's 8-round cycle instead of the run ending
    there: the Architect's recorded reply to a test's round-8 question becomes that round's fix, and a
    test whose wrong-test verdict the pair could not decide gets its next round.
OWNS: The undecided-verdict block (`block_undecided`: state `blocked_on`, kind `undecided`, with the
    test and the phase it stopped in); `resume` of that block (`resume_undecided`: the stopped step
    again from a new round, its round cap counted from that round); the round-8 reply file (`{test,
    reply}`) and its validation against the test the run waits on (`reply_errors`); the state
    `replies` (each reply's test, real path, sha256 and the phase it was given in); the direction a
    reply gives a pending FIX- or IMPROVE- phase (`fixes[T].reply`, `improvement[item].reply`, which
    cc_contract.md renders).
INPUTS: A run (ptm_run.Run) at BLOCKED, WAITING_BUILDER, or DIAGNOSIS or IMPROVEMENT waiting for a
    test fix; the reply file Code Commander writes from the Architect's recorded answer.
OUTPUTS: State changes saved through the run; cc_contract.md re-rendered; GateError on a refusal.
INVARIANTS: A refused resume writes nothing. Only a block this module recorded resumes; every other
    BLOCKED stays the Architect's (an entry that contradicts the contract, a cap of a writer-auditor
    item, FAILURE_CAP). A reply is accepted only for the test the run waits on. A reply never changes a test's expected values: it only directs the next
    fix, which the FIX- or IMPROVE- gate still checks (§3.6.1).
EXCLUDES: The `resume` dispatch, WAITING_BUILDER's return count and the INIT gate (ptm_run.py); the
    DIAGNOSIS and IMPROVEMENT steps (ptm_diagnosis.py, ptm_improve.py); the round cap itself and
    `next_round` (ptm_loop.py); rendering cc_contract.md (ptm_cc_contract.py); counting the cycle's
    rounds, which Code Commander's hook owns.
DEPENDS_ON: ptm_cc_contract.py (render_cc_contract), ptm_loop.py (next_action); tf_loop.py (GateError,
    block, read_json) of the testing-forces skill.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 4; §3.6.1 "What the skills' stops mean" (an
    undecided verdict is the test's next round); §4.3 "The 8-round cycle" (carrying out the round-8
    reply is round 8's fix).
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

from ptm_cc_contract import render_cc_contract
from ptm_loop import next_action
from tf_loop import GateError, block

if TYPE_CHECKING:
    from ptm_run import Run

UNDECIDED = "undecided"


def block_undecided(run: Run, test_id: str, reason: str) -> None:
    """The pair reached no accepted verdict on `test_id` within the round cap: a block `resume` continues."""
    run.state["blocked_on"] = {"kind": UNDECIDED, "test": test_id, "phase": run.state["phase"]}
    block(run, reason)


def undecided_test(run: Run) -> str | None:
    """The test of the undecided-verdict block the run is in, else None."""
    held = run.state.get("blocked_on") or {}
    return held.get("test") if run.state["phase"] == "BLOCKED" and held.get("kind") == UNDECIDED else None


def resume_undecided(run: Run) -> str:
    """The stopped step again from a new round: its round files are kept, its cap counts from here."""
    held = run.state.pop("blocked_on")
    run.state.pop("blocked", None)
    run.state["round"] += 1
    run.state.update(phase=held["phase"], round_base=run.state["round"])
    run.save()
    return f"{held['test']}: its next round, round {run.state['round']}. Next:\n{next_action(run)}"


def read_reply(path: str) -> dict:
    """The reply file's `{test, reply}`, or GateError naming what is wrong with it."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GateError(f"the reply file {path} cannot be read as JSON ({exc})") from exc
    errors = [] if isinstance(doc, dict) else ["the reply file must hold a JSON object"]
    if not errors and not isinstance(doc.get("test"), str):
        errors.append("test: the id of the test the reply is about")
    if not errors and not (isinstance(doc.get("reply"), str) and doc["reply"].strip()):
        errors.append("reply: the Architect's reply, a non-empty string")
    if errors:
        raise GateError(f"the reply file {path} is invalid:\n" + "\n".join(errors))
    return doc


def reply_errors(run: Run, doc: dict, waiting: list[str]) -> list[str]:
    """The reply must be about a test the run waits on."""
    if doc["test"] in waiting:
        return []
    return [f"the reply is about {doc['test']}, but the run waits on {', '.join(waiting) or 'no test'}"]


def record_reply(run: Run, path: str, doc: dict) -> dict:
    """State `replies` gains this reply; the caller saves the state."""
    entry = {"test": doc["test"], "reply_file": Path(os.path.realpath(path)).as_posix(),
             "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(), "phase": run.state["phase"]}
    run.state.setdefault("replies", []).append(entry)
    return entry


def direct_pending_fix(run: Run, path: str, doc: dict, record: dict) -> str:
    """At a pending FIX- or IMPROVE- phase: the reply is that round's direction, rendered into the phase."""
    entry = record_reply(run, path, doc)
    record["reply"] = {"text": doc["reply"], "file": entry["reply_file"]}
    run.save()
    render_cc_contract(run)
    return f"{doc['test']}: the Architect's round-8 reply directs its pending fix. Next:\n{next_action(run)}"


def resume_paused(run: Run, reply: str | None) -> str:
    """`resume` at BLOCKED (an undecided verdict only, with or without a reply) or, given a reply, at a
    DIAGNOSIS FIX- or IMPROVEMENT IMPROVE- phase waiting for its test fix; refused otherwise, nothing written."""
    doc = read_reply(reply) if reply is not None else None
    if run.state["phase"] == "BLOCKED":
        test_id = undecided_test(run)
        if test_id is None:
            raise GateError(f"resume continues only an undecided verdict; this block is the Architect's: "
                            f"{run.state.get('blocked')}")
        if doc is not None:
            _require_waiting(run, doc, [test_id])
            record_reply(run, reply, doc)
        return resume_undecided(run)
    record, waiting = _pending_fix(run)
    if doc is None or record is None:
        raise GateError(f"resume at {run.state['phase']} takes only the Architect's round-8 reply (--reply) "
                        "while a FIX- or IMPROVE- phase waits for its test fix")
    _require_waiting(run, doc, waiting)
    return direct_pending_fix(run, reply, doc, record)


def _pending_fix(run: Run) -> tuple[dict | None, list[str]]:
    """The record of the FIX- or IMPROVE- phase the run waits on, with its test's id; (None, []) if none."""
    phase, step, item = run.state["phase"], run.state.get("step"), run.state.get("item")
    if phase == "DIAGNOSIS" and step == "fix":
        return run.state["fixes"][item], [item]
    if phase == "IMPROVEMENT" and step == "write":
        record = run.state["improvement"][item]
        return record, [record["test"]]
    return None, []


def _require_waiting(run: Run, doc: dict, waiting: list[str]) -> None:
    if errors := reply_errors(run, doc, waiting):
        raise GateError("\n".join(errors))
