"""Continue a run blocked at a cap when the user's own standing instructions cover the case.

INTENT: Let a person who has already said "keep going, do not ask me" be taken at their word at a
    round or refusal cap, without letting that word settle anything a person must decide.
OWNS: The `standing-rule` command of testing-forces, execute-testing-forces and
    deploy-testing-forces: its arguments (`add_parser`), when it is refused (`refusal`) and the
    record it leaves (`record`); for the first two also lifting the capped block
    (state `standing_rules`: the cap reached, where, why the run stopped, the rule's words, why it
    covers the case, when).
INPUTS: A run (tf_run.Run or ptm_run.Run) whose state `capped` says which cap blocked it; the
    rule's words and the reason, as the coordinator gives them.
OUTPUTS: The run back in the phase that hit the cap, with one more cap of rounds or refusals;
    GateError on a refusal, with nothing written.
INVARIANTS: Only a round or refusal cap is lifted, never another block or a waiting phase. Lifting
    one accepts no work: the findings or errors that led to it still stand, and `advance` reads
    them again. The cap stays recorded as reached. Inside a Code Commander run nothing is lifted.
EXCLUDES: Status text at the block and at DONE (tf_loop.py); checking that the quoted rule exists
    or covers the case (the coordinator does, and reports it); the caps and noting one
    (tf_loop.block); an undecided verdict's `resume` (ptm_continue.py); lifting a cap of
    deploy-testing-forces (its lt_continue.py, with this module's arguments and checks).
DEPENDS_ON: tf_loop.py (GateError).
SOURCE_OF_TRUTH: the skill's SKILL.md "Standing rules at a cap"; the pause inside Code Commander:
    CODE_COMMANDER_CONTRACT_V3.2 §3.6.1.
"""

from __future__ import annotations

import time
from argparse import Namespace, _SubParsersAction
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from tf_loop import GateError

if TYPE_CHECKING:
    from tf_run import Run

COMMAND = "standing-rule"
CODE_COMMANDER_POINTER = ".code_commander/current"  # names the active run; empty once it ended


def add_parser(sub: _SubParsersAction) -> None:
    parser = sub.add_parser(COMMAND, help="continue a run blocked at a round or refusal cap")
    parser.add_argument("--rule", required=True, help="the user's standing instruction, verbatim")
    parser.add_argument("--why", required=True, help="why it covers this cap")


def apply_standing_rule(run: Run, args: Namespace, restart_rounds: Callable[[Run], None]) -> str:
    """Lift the cap that blocked the run and record it; `restart_rounds` counts rounds from here."""
    capped = run.state.get("capped") if run.state["phase"] == "BLOCKED" else None
    if error := refusal(capped, run.project, args.rule, args.why):
        raise GateError(error)
    capped = run.state.pop("capped")
    run.state.pop("blocked")
    run.state["phase"] = capped["phase"]
    if capped["cap"] == "refusals":
        run.state["failures"][capped["item"]] = 0
    else:
        restart_rounds(run)
    record(run.state, capped, args.rule, args.why)
    run.save()
    return (f"The {capped['cap']} cap of {capped['item']} is recorded as reached and continued "
            "under a standing rule. Nothing was accepted. Next: run `advance`.")


def record(state: dict, capped: dict, rule: str, why: str) -> None:
    """Keep a continued cap in the run's state: as reached, with the rule and why it covers it."""
    state.setdefault("standing_rules", []).append(
        capped | {"rule": rule, "why": why, "applied_at": time.time()})


def refusal(capped: dict | None, project: Path, rule: str, why: str) -> str:
    """Why the rule cannot continue the stop `capped` (None: not a cap); empty when it can."""
    if not capped:
        return "a standing rule continues only a round or refusal cap; anything else is the human's"
    if not rule.strip() or not why.strip():
        return "give the user's exact words (--rule) and why they cover this cap (--why)"
    pointer = project / CODE_COMMANDER_POINTER
    if pointer.is_file() and pointer.read_text(encoding="utf-8").strip():
        return "inside a Code Commander run this cap pauses for the Architect (contract §3.6.1)"
    return ""
