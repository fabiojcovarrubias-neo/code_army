"""Continue a run, or its parallel amendment, stopped at a cap under the user's standing rule.

INTENT: Let a person who has already said "keep going, do not ask me" be taken at their word at a
    round or refusal cap of a deploy-testing-forces run, without that word accepting any work.
OWNS: What each looping phase works on (LOOPS); noting at a block which cap did it (`capped`, beside
    the `blocked` it explains); how far a continued cap reaches (`limit`); lifting a cap (state
    `standing_rules`); the run's minutes, less the time stopped at a lifted cap (`paused`).
INPUTS: A run (lt_run.Run); the rule's words and the reason, as the coordinator gives them.
OUTPUTS: The run back in the phase that hit the cap; GateError on a refusal, with nothing written.
INVARIANTS: Only a cap is lifted, never another block. Round and attempt numbers go on, never back,
    so no round file, refused file or ledger line is reused: a lifted cap reaches one cap further,
    a refusal cap only in its own round. Lifting accepts nothing: `advance` reads the same files.
EXCLUDES: The caps' values and when one is hit (lt_run, lt_amend); the command's arguments, its
    refusals and the record's shape (testing-forces tf_standing_rule); REPAIR, which has no cap.
DEPENDS_ON: lt_run's `Run`, duck-typed (`state`, `counter`, `project`, `save`); testing-forces
    tf_loop (GateError) and tf_standing_rule (record, refusal).
SOURCE_OF_TRUTH: references/schema.md "States, caps and ledger" (its "Continued cap" rule);
    SKILL.md "Standing rules at a cap"; CODE_COMMANDER_CONTRACT_V3.2 §3.6.1 (the pause).
"""

from __future__ import annotations

import time
from argparse import Namespace
from typing import TYPE_CHECKING

from tf_loop import GateError
from tf_standing_rule import record, refusal

if TYPE_CHECKING:
    from lt_run import Run

LOOPS = {"EVALUATE": "evaluation", "WRITE": "tests", "AUDIT": "tests", "AMEND": "parallel"}


def limit(run: Run, cap: str, base: int) -> int:
    """Where `cap` ("rounds" or "refusals") stops the current loop: `base`, and `base` more for
    each time a standing rule continued it."""
    loop, round_no = (cap, LOOPS[run.state["phase"]]), run.counter()["round"]
    continued = [e for e in run.state.get("standing_rules", [])
                 if (e["cap"], e["item"]) == loop and (cap == "rounds" or e["round"] == round_no)]
    return base * (1 + len(continued))


def note_cap(run: Run, home: dict, cap: str | None, reason: str) -> None:
    """Before a block: keep in `home`, where its reason goes, the cap that did it, if one did."""
    home.pop("capped", None)
    if cap:
        phase = run.state["phase"]
        home["capped"] = {"cap": cap, "phase": phase, "item": LOOPS[phase],
                          "round": run.counter()["round"], "reason": reason}


def elapsed(state: dict) -> float:
    """Minutes of work from init to DONE or BLOCKED, or to now while the run is live."""
    seconds = state.get("ended", time.time()) - state["started"] - state.get("paused", 0)
    return round(seconds / 60, 1)


def resume_clock(state: dict) -> None:
    state["paused"] = state.get("paused", 0) + time.time() - state.pop("ended")


def apply_standing_rule(run: Run, args: Namespace) -> str:
    """Lift the cap that stopped the run, or the amendment of a DONE run, and record it."""
    home = run.state.get("amendment", {}) if run.state["phase"] == "DONE" else run.state
    if error := refusal(home.get("capped"), run.project, args.rule, args.why):
        raise GateError(error)
    capped = home.pop("capped")
    del home["blocked"]
    if home is run.state:
        resume_clock(home)  # an amended run's clock stopped at DONE and stays there
    if capped["cap"] == "refusals":
        home["attempt"] += 1
    run.state["phase"] = capped["phase"]
    record(run.state, capped, args.rule, args.why)
    run.save()
    return (f"The {capped['cap']} cap of the {capped['item']} work is recorded as reached and "
            "continued under a standing rule. Nothing was accepted. Next: run status.")
