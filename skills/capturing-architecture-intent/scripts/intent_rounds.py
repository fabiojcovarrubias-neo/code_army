"""The rounds of a run's review loops, their cap, and going past it under a standing instruction.

INTENT: Stop a review loop that does not settle, unless the human has already said, in their own
    standing instructions, that work of this kind goes on without asking them.
OWNS: Where a round's review file lies and the latest round with one; the reopening of a closed
    description (state `reopen`, `reopened_after`); ROUND_CAP; the
    `standing-rule` command's arguments; each loop's limit (state `rounds_allowed`); what a loop at
    its limit is told; and the record of every limit continued (state `standing_rules`: loop, round
    reached, the rule's words, why it covers the case, when).
INPUTS: The run folder; the run's state as a dict, a loop's name (`description` or `gchs`) and its
    round.
OUTPUTS: A path, a round, a limit, the text for a loop at it, or the state changed for the caller
    to write.
INVARIANTS: Continuing a limit adds one more ROUND_CAP to that loop alone and closes nothing: the
    latest round's findings stay open. A new GCHS cycle starts from ROUND_CAP again.
EXCLUDES: Deciding whether a loop is at its limit with findings open, and writing the state
    (intent_run.py); checking that the quoted rule exists or covers the case (the coordinator does,
    and reports it); questions put to the human, which no standing rule answers.
SOURCE_OF_TRUTH: the skill's SKILL.md, "Review loops stop at 10 rounds".
"""

from __future__ import annotations

import re
from argparse import _SubParsersAction
from datetime import datetime, timezone
from pathlib import Path

ROUND_CAP = 10  # author-auditor and evaluator-auditor rounds


def review_path(run: Path, name: str, rnd: int) -> Path:
    if name == "description":
        return run / "audits" / f"description.r{rnd}.json"
    return run / "reviews" / f"{name}.r{rnd}.json"


def latest_file(run: Path, name: str, spawned: int) -> int:
    """The latest round of `name` with a review file, up to its round `spawned`; 0 when none."""
    pattern = re.compile(re.escape(name) + r"\.r(\d+)\.json")
    files = review_path(run, name, 1).parent.glob(f"{name}.r*.json")
    rounds = [int(found.group(1)) for p in files if (found := pattern.fullmatch(p.name))]
    return max((r for r in rounds if r <= spawned), default=0)


def add_parser(sub: _SubParsersAction) -> None:
    rule = sub.add_parser("standing-rule", help="continue a review loop at its round cap")
    rule.add_argument("--rule", required=True, help="the human's standing instruction, verbatim")
    rule.add_argument("--why", required=True, help="why it covers this cap")


def round_limit(data: dict, loop: str) -> int:
    return data.get("rounds_allowed", {}).get(loop, ROUND_CAP)


def reopen(data: dict, reviews: str, rnd: int) -> None:
    """Send the description back for the findings in `reviews`, after its round `rnd` closed it; the
    next gchs loop has its first cap again."""
    data.update(reopen=reviews, reopened_after=rnd)
    data.get("rounds_allowed", {}).pop("gchs", None)


def reopening_gaps(data: dict, rnd: int) -> list[str]:
    """A reopened description needs an audit newer than the one that missed the finding."""
    if data.get("reopen") and data.get("reopened_after") == rnd:
        return [f"description: reopened for {data['reopen']}; fix it, then audit it again"]
    return []


def at_limit(data: dict, loop: str, rnd: int) -> list[str]:
    """What `loop` is told when its round `rnd` was its last; empty while it has rounds left."""
    if rnd < round_limit(data, loop):
        return []
    return [f"{loop}: the round cap of {round_limit(data, loop)} is reached; run `standing-rule` "
            "if the human's standing instructions cover it, else `intent_run.py block "
            '"<reason>"` and report to the human']


def with_limit(data: dict, loop: str, rnd: int, gaps: list[str]) -> list[str]:
    """Everything that holds `loop` open after round `rnd`: its reviews' `gaps`, a reopening not yet
    audited, and, when any of them does, the limit it has reached."""
    held = gaps + (reopening_gaps(data, rnd) if loop == "description" else [])
    return held + (at_limit(data, loop, rnd) if held else [])


def continue_loop(data: dict, loop: str, rnd: int, rule: str, why: str) -> str:
    """Allow `loop` one more cap of rounds and record why; the refusal text, or empty when done."""
    if not rule.strip() or not why.strip():
        return "give the human's exact words (--rule) and why they cover this cap (--why)"
    data.setdefault("rounds_allowed", {})[loop] = rnd + ROUND_CAP
    data.setdefault("standing_rules", []).append(
        {"loop": loop, "round": rnd, "rule": rule, "why": why,
         "applied_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return ""
