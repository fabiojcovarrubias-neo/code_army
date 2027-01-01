"""The 8-round repair cycle of each claim and each test, as the hooks count and enforce it.

INTENT: Make the persistent-failure cycle of §4.3 hold whatever the model remembers: number
    every repair round and test-fix round from hook-observed events, require the
    evaluator-auditor pair's hook-recorded fix in rounds 5-7, bound the pair evaluator's starts,
    pause the run at round 8 until the Architect's reply is recorded, and then start a new
    cycle, with no cap; a success ends the count, so the next red round is round 1.
OWNS: Round numbering per claim and ladder (`repair`, `test-fix`); the round-5-7 pair-fix
    check; the round-8 pause record and its release; the pair evaluator and auditor start
    rules; recording the pair auditor's accepted-fix and no-fix files, and its end without
    either; the round-8 question rule.
INPUTS: The active run's ledger; the claim, ladder, round and digest lines of handoffs, pair
    prompts and pair files; the pair auditor's finished or launched result and SubagentStop.
OUTPUTS: A denial reason or None per checked round; ledger rows `repair`, `test-fix`,
    `undecided`, `pair-start`, `pair-fix`, `pair-no-fix`, `pair-no-file`, `pair-audit-launch`,
    `round-8`, and the success rows `green` and `test-fix-ok` that void the round they end.
INVARIANTS: A round counts when it ends with the claim still red (§4.3): a handoff or
    repair-one-test call the hook allowed is a pending round, voided by the success row that
    follows it (the claim seen green, an accepted repair-one-test round recorded at its deploy
    DONE) before the claim's next round; a no-fix file, an auditor's end without a pair file
    and an undecided verdict are failed rounds outright. A success row, written whenever the
    claim goes green with rounds counted, ends the claim's count on its ladder: rounds are
    numbered from 1 after the claim's last success row, and every record of a round counts
    only after it. A round's place in its cycle is ((round - 1) mod 8) + 1. A pair file counts
    only when the pair auditor's own agent wrote it into the run directory's `pair/` folder,
    only on the ladder it names, only for the claim's current round in places 5-7, and only
    once a round; an auditor's end without one after the evaluator's fourth start counts the
    same way, for the round its prompt names (§11.8 item 1; before it, a rejection lets the
    evaluator restart). A success ends every open round-8 pause of its claim's ladder. No
    round count ends the run. Every function that reads a count and appends on it does both
    under one hold of the ledger lock, so tool calls made at once never share a count (§11.8).
ASSUMES: The success rows are written by `testing_run` from the coordinator's own skill runs;
    a fallback run has none, so its rounds count at the handoff. The Architect's reply to the
    round-8 question is an `answer` row, recorded after the round-8 row, whose `question` is
    `round-8` (§11.1) and whose `claim` lists the question's `claims`; a reply releases only
    the pauses of the claims it names, so one grouped question names every paused claim.
    `claude_hook` passes every Agent result to `record_pair_auditor_result` and every
    SubagentStop to `record_pair_auditor_stop`; a pair auditor's start is gated by
    `auditor_prompt_denial` (through `testing_run`), so its prompt names its round.
EXCLUDES: Which handoffs are repair handoffs and which claims are registered (`testing_run`,
    `claude_hook`); when a claim is green.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §4.3 "Repair rounds", "The 8-round cycle",
    "The pair", "Fixing a test found wrong"; §11.8 item 1; CC3-19, CC3-39; §10 rows
    "Operational budgets" and "Pair record"; Appendix A row "Pair record" (the SubagentStop
    record); ADR-CCTF-CC-TEST-FLOW ruling of 2026-12-20 17:47 items 1 and 2.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from tools.code_commander.host_events import AgentResult
from tools.code_commander.run_state import ActiveRun, append_ledger, ledger_locked, ledger_rows

REPAIR = "repair"
TEST_FIX = "test-fix"
LADDERS = (REPAIR, TEST_FIX)
CYCLE_ROUNDS = 8
PAIR_PLACES = frozenset({5, 6, 7})
ROUND_EIGHT = 8
MAX_EVALUATOR_STARTS = 4
ANSWERED_EARLY = "answered before the pause was recorded"
PAIR_AUDITOR = "cc-pair-auditor"
PAIR_FOLDER = "pair"
ROUND_EIGHT_KIND = "round-8"
ACCEPTED_FIX = "ACCEPTED-FIX"
NO_FIX = "NO-FIX"
PAIR_KINDS = {ACCEPTED_FIX: "pair-fix", NO_FIX: "pair-no-fix"}
# The pair auditor's end without either file: a failed round, like a no-fix file (§4.3).
PAIR_NO_FILE = "pair-no-file"
FAILED_PAIR_KINDS = frozenset({PAIR_KINDS[NO_FIX], PAIR_NO_FILE})
AUDIT_LAUNCH = "pair-audit-launch"
UNDECIDED = "undecided"
# The ledger rows that spend one round of a ladder; the success row of each ladder.
ROUND_KINDS = {REPAIR: frozenset({"repair", UNDECIDED}) | FAILED_PAIR_KINDS,
               TEST_FIX: frozenset({"test-fix"}) | FAILED_PAIR_KINDS}
SUCCESS_KINDS = {REPAIR: "green", TEST_FIX: "test-fix-ok"}
FIELD_LINE = re.compile(r"^(TEST|CLAIM|LADDER|ROUND|OUTCOME|FIX-DIGEST):[ \t]*(\S.*?)[ \t]*$",
                        re.MULTILINE)
ROUND_EIGHT_RULE = (
    "Run informed-recommendation on the failure, then write phase HUMAN_DECISION with a "
    'question whose "kind": "round-8", whose "claims" lists every paused claim, whose text '
    "explains the situation to the Architect conceptually in at most 150 words (what the claim "
    "needs, what the rounds tried, any pair note that suspected the test, the root cause) with "
    "that recommendation, and a "
    "`stop_option`; end the message with the stop line of §1.3. Then stop; the reply resumes "
    "the run and is carried out as round 8's fix."
)


def lines(text: str, field: str) -> list[str]:
    """Return the values of every `FIELD: value` line of a prompt or pair file."""
    return [value for name, value in FIELD_LINE.findall(text) if name == field]


def place(round_no: int) -> int:
    """Return a round's place, 1 to 8, in its repeating cycle."""
    return (round_no - 1) % CYCLE_ROUNDS + 1


def _on_ladder(row: dict[str, str], claim: str, ladder: str) -> bool:
    return row.get("claim") == claim and (row.get("ladder") or REPAIR) == ladder


def _ladder_rows(rows: list[dict[str, str]], claim: str, ladder: str) -> list[tuple[int, str]]:
    kinds = ROUND_KINDS[ladder] | {SUCCESS_KINDS[ladder]}
    return [(index, row["kind"]) for index, row in enumerate(rows)
            if row.get("kind") in kinds and row.get("claim") == claim
            and (row.get("ladder") or ladder) == ladder]


def rounds_spent(rows: list[dict[str, str]], claim: str, ladder: str) -> int:
    """Return how many rounds of one claim's ladder ended red since its last success, which
    voids its pending round and ends the count (§4.3, ruled 2026-12-20 17:47)."""
    spent = 0
    for _, kind in _ladder_rows(rows, claim, ladder):
        spent = 0 if kind == SUCCESS_KINDS[ladder] else spent + 1
    return spent


def _since_success(rows: list[dict[str, str]], claim: str, ladder: str) -> int:
    """Return the ledger index after the claim's last success row on a ladder."""
    successes = [index for index, kind in _ladder_rows(rows, claim, ladder)
                 if kind == SUCCESS_KINDS[ladder]]
    return successes[-1] + 1 if successes else 0


def current_round(run: ActiveRun, claim: str, ladder: str) -> int:
    """Return the number of the claim's next round on a ladder."""
    return rounds_spent(ledger_rows(run), claim, ladder) + 1


def _round_rows(rows: list[dict[str, str]], kind: str, claim: str, ladder: str,
                round_no: int) -> list[int]:
    """Return the ledger indexes of one round's rows of a kind since the claim's last success."""
    start = _since_success(rows, claim, ladder)
    return [index for index, row in enumerate(rows)
            if index >= start and row.get("kind") == kind and _on_ladder(row, claim, ladder)
            and row.get("round") == str(round_no)]


def _answers_claim(row: dict[str, str], claim: str) -> bool:
    """Return whether a row is the Architect's reply to a round-8 question naming `claim`."""
    named = {name.strip() for name in row.get("claim", "").split(",")}
    return row.get("kind") == "answer" and row.get("question") == ROUND_EIGHT_KIND and (
        claim in named)


def _answered_after(rows: list[dict[str, str]], index: int) -> bool:
    claim = rows[index].get("claim", "")
    return any(_answers_claim(row, claim) for row in rows[index + 1:])


def _round_denial(run: ActiveRun, claim: str, ladder: str, digests: list[str]) -> str | None:
    """Return why the claim's next round may not be spent now, or None when it may.

    Places 5-7 need the pair fix the hook recorded for that round, carried by digest; place 8
    waits for the Architect's reply to the round-8 question, recording the pause first.
    """
    rows = ledger_rows(run)
    round_no = rounds_spent(rows, claim, ladder) + 1
    if place(round_no) in PAIR_PLACES:
        return _pair_fix_denial(rows, claim, ladder, round_no, digests)
    if place(round_no) == ROUND_EIGHT:
        return round_eight_denial(run, rows, claim, ladder, round_no)
    return None


def _pair_fix_denial(rows: list[dict[str, str]], claim: str, ladder: str, round_no: int,
                     digests: list[str]) -> str | None:
    fixes = {rows[index].get("evidence") for index in
             _round_rows(rows, PAIR_KINDS[ACCEPTED_FIX], claim, ladder, round_no)}
    if fixes & set(digests):
        return None
    return (f"{claim} is in round {round_no} of its {ladder} cycle (place {place(round_no)}); "
            "only the evaluator-auditor pair's accepted fix that the hook recorded for this "
            "round may be handed on, carried on a `FIX-DIGEST: <sha256>` line or `--fix-digest` "
            "(§4.3, CC3-39).")


def _answered_early(rows: list[dict[str, str]], claim: str, ladder: str, round_no: int) -> bool:
    """Return whether a round-8 question naming the claim was answered during its round 7."""
    start = _since_success(rows, claim, ladder)
    ends = [index for index, row in enumerate(rows) if index >= start
            and _on_ladder(row, claim, ladder) and row.get("round") == str(round_no - 1)]
    return bool(ends) and any(_answers_claim(row, claim) for row in rows[ends[-1] + 1:])


def _round_eight_answered(rows: list[dict[str, str]], pause: int) -> bool:
    return rows[pause].get("evidence") == ANSWERED_EARLY or _answered_after(rows, pause)


def round_eight_denial(run: ActiveRun, rows: list[dict[str, str]], claim: str, ladder: str,
                       round_no: int) -> str | None:
    """Record the claim's round-8 pause once, and deny its round until the reply is recorded.

    Only a reply to a question whose `claims` names the claim counts, also one given during
    its round 7 before the pause was recorded (§11.1)."""
    pauses = _round_rows(rows, ROUND_EIGHT_KIND, claim, ladder, round_no)
    if pauses:
        return None if _round_eight_answered(rows, pauses[0]) else _round_eight_reason(
            claim, ladder, round_no)
    early = _answered_early(rows, claim, ladder, round_no)
    append_ledger(run, ROUND_EIGHT_KIND, claim=claim, ladder=ladder, round=str(round_no),
                  evidence=ANSWERED_EARLY if early else "round 7 of the cycle has failed")
    return None if early else _round_eight_reason(claim, ladder, round_no)


def _round_eight_reason(claim: str, ladder: str, round_no: int) -> str:
    return (f"{claim} reached round 8 of its {ladder} cycle (round {round_no}); the run pauses, "
            f"it does not end. {ROUND_EIGHT_RULE}")


def spend_rounds(run: ActiveRun, claims: list[str], ladder: str, digests: list[str],
                 writer: str) -> str | None:
    """Spend one round of each claim on a ladder, or none and return why one may not be spent;
    decided and recorded under one hold of the ledger lock, so calls made at once never spend
    the same round (§11.8 item 1)."""
    with ledger_locked(run):
        for claim in claims:
            if (reason := _round_denial(run, claim, ladder, digests)) is not None:
                return reason
        for claim in claims:
            _spend_round(run, claim, ladder, writer)
    return None


def _spend_round(run: ActiveRun, claim: str, ladder: str, writer: str) -> None:
    kind = REPAIR if ladder == REPAIR else TEST_FIX
    append_ledger(run, kind, claim=claim, ladder=ladder, writer=writer,
                  round=str(current_round(run, claim, ladder)))


def record_success(run: ActiveRun, claim: str, ladder: str) -> None:
    """End the claim's count on a ladder: its tests went green, which also voids a pending
    round (§4.3, ruled 2026-12-20 17:47); nothing is written when there is no count to end."""
    with ledger_locked(run):
        if rounds_spent(ledger_rows(run), claim, ladder):
            append_ledger(run, SUCCESS_KINDS[ladder], claim=claim, ladder=ladder)


def undecided_denial(run: ActiveRun, claim: str, hold: str) -> str | None:
    """Count an undecided wrong-test verdict, identified by its `hold`, as one failed repair
    round of the claim (§4.3), unless the claim is at round 8, whose reply must come first."""
    with ledger_locked(run):
        rows = ledger_rows(run)
        counted = [row for row in rows
                   if row.get("kind") == UNDECIDED and row.get("claim") == claim]
        if counted and counted[-1].get("evidence") == hold:
            return None
        round_no = rounds_spent(rows, claim, REPAIR) + 1
        if place(round_no) == ROUND_EIGHT:
            reason = round_eight_denial(run, rows, claim, REPAIR, round_no)
            if reason is not None:
                return reason
        append_ledger(run, UNDECIDED, claim=claim, ladder=REPAIR, round=str(round_no),
                      evidence=hold)
        if place(round_no + 1) == ROUND_EIGHT:
            round_eight_denial(run, ledger_rows(run), claim, REPAIR, round_no + 1)
        return None


def _open_pauses(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Return the round-8 pause rows still open: unanswered, and not ended by a later success
    of their claim on their ladder (§4.3: a green ends the count)."""
    return [row for index, row in enumerate(rows) if row.get("kind") == ROUND_EIGHT_KIND
            and index >= _since_success(rows, row.get("claim", ""), row.get("ladder") or REPAIR)
            and not _round_eight_answered(rows, index)]


def paused_rounds(run: ActiveRun) -> list[str]:
    """Return `claim (ladder)` for every open round-8 pause."""
    return [f"{row.get('claim')} ({row.get('ladder')})" for row in _open_pauses(ledger_rows(run))]


def unnamed_paused_claims(run: ActiveRun, question: dict) -> set[str]:
    """Return the claims with an open round-8 pause that a round-8 question omits."""
    claims = question.get("claims")
    named = set(map(str, claims)) if isinstance(claims, list) else set()
    return {row.get("claim", "") for row in _open_pauses(ledger_rows(run))} - named


def evaluator_denial(run: ActiveRun, prompt: str, known_claims: set[str]) -> str | None:
    """Return why a `cc-pair-evaluator` start is refused, or None and record the start."""
    named = (lines(prompt, "CLAIM"), lines(prompt, "LADDER"), lines(prompt, "ROUND"))
    if any(len(values) != 1 for values in named):
        return ("a cc-pair-evaluator prompt names its claim, ladder and round on one "
                "`CLAIM:`, `LADDER:` and `ROUND:` line each (§11.8).")
    claim, ladder, round_text = (values[0] for values in named)
    return (_start_target_denial(claim, ladder, known_claims)
            or _start_round_denial(run, claim, ladder, round_text))


def _start_target_denial(claim: str, ladder: str, known_claims: set[str]) -> str | None:
    if claim not in known_claims:
        return f"{claim} is not a registered claim of this run."
    if ladder not in LADDERS:
        return f"ladder {ladder} is neither `repair` nor `test-fix`."
    return None


def _start_round_denial(run: ActiveRun, claim: str, ladder: str, round_text: str) -> str | None:
    with ledger_locked(run):
        rows = ledger_rows(run)
        round_no = rounds_spent(rows, claim, ladder) + 1
        if round_text != str(round_no):
            return f"{claim}'s current {ladder} round is {round_no}, not {round_text}."
        if place(round_no) not in PAIR_PLACES:
            return (f"round {round_no} is place {place(round_no)} of its cycle; the pair works "
                    "only in places 5-7 (§4.3).")
        if len(_round_rows(rows, "pair-start", claim, ladder, round_no)) >= MAX_EVALUATOR_STARTS:
            return (f"the pair evaluator has started {MAX_EVALUATOR_STARTS} times in round "
                    f"{round_no}; the auditor now writes its no-fix file (§4.3).")
        append_ledger(run, "pair-start", claim=claim, ladder=ladder, round=str(round_no))
        return None


def record_pair_file(run: ActiveRun, writer: str, target: Path | None) -> None:
    """Record a pair file the pair auditor's own agent wrote, for the claim's current round."""
    if writer != PAIR_AUDITOR or target is None or not target.is_file():
        return
    if target.parent != (run.directory / PAIR_FOLDER).resolve():
        return
    body = target.read_bytes()
    text = body.decode("utf-8", "replace")
    fields = [lines(text, name) for name in ("CLAIM", "LADDER", "ROUND", "OUTCOME")]
    if any(len(values) != 1 for values in fields):
        return
    claim, ladder, round_text, outcome = (values[0] for values in fields)
    if ladder in LADDERS and outcome in PAIR_KINDS:
        _record_current_pair_file(run, claim, ladder, round_text, PAIR_KINDS[outcome],
                                  hashlib.sha256(body).hexdigest())


def _record_current_pair_file(run: ActiveRun, claim: str, ladder: str, round_text: str,
                              kind: str, evidence: str) -> None:
    """Record how the pair's current round of a claim ended, once, if `round_text` names it."""
    with ledger_locked(run):
        rows = ledger_rows(run)
        round_no = rounds_spent(rows, claim, ladder) + 1
        if round_text != str(round_no) or place(round_no) not in PAIR_PLACES:
            return
        if any(_round_rows(rows, pair_kind, claim, ladder, round_no)
               for pair_kind in PAIR_KINDS.values()):
            return
        starts = len(_round_rows(rows, "pair-start", claim, ladder, round_no))
        if not starts:
            return  # a pair file without the round's evaluator is no pair's work (CC3-19)
        if kind == PAIR_NO_FILE and starts < MAX_EVALUATOR_STARTS:
            return  # a rejection with revisions left: the evaluator restarts (§4.3, §11.8 item 1)
        append_ledger(run, kind, claim=claim, ladder=ladder, round=str(round_no), evidence=evidence,
                      writer=PAIR_AUDITOR)
        if kind in FAILED_PAIR_KINDS and place(round_no + 1) == ROUND_EIGHT:
            round_eight_denial(run, ledger_rows(run), claim, ladder, round_no + 1)


def _audited_round(prompt: str) -> tuple[str, str, str] | None:
    """Return the claim, ladder and round a pair auditor's prompt names, one line each."""
    named = (lines(prompt, "CLAIM"), lines(prompt, "LADDER"), lines(prompt, "ROUND"))
    if any(len(values) != 1 for values in named) or named[1][0] not in LADDERS:
        return None
    return named[0][0], named[1][0], named[2][0]


def record_pair_auditor_result(result: AgentResult, run: ActiveRun) -> None:
    """Count a finished pair auditor's round failed when it wrote no pair file after the
    evaluator's last start; remember a launched one's round by agent id until its SubagentStop
    (§4.3, §11.8 item 1, Appendix A "Pair record")."""
    if result.agent_type != PAIR_AUDITOR or (audited := _audited_round(result.prompt)) is None:
        return
    claim, ladder, round_text = audited
    if result.finished:
        _record_current_pair_file(run, claim, ladder, round_text, PAIR_NO_FILE,
                                  "the pair auditor ended without a pair file")
    elif result.launched and result.agent_id:
        append_ledger(run, AUDIT_LAUNCH, claim=claim, ladder=ladder, round=round_text,
                      evidence=result.agent_id)


def auditor_prompt_denial(prompt: str) -> str | None:
    """Return why a `cc-pair-auditor` start is refused: its prompt must name the round it
    audits, so its end without a file can be counted (§11.8 item 1), or None."""
    if _audited_round(prompt) is not None:
        return None
    return ("a cc-pair-auditor prompt names its claim, ladder (`repair` or `test-fix`) and round "
            "on one `CLAIM:`, `LADDER:` and `ROUND:` line each (§11.8 item 1).")


def record_pair_auditor_stop(agent_id: str, agent_type: str, run: ActiveRun) -> None:
    """Count a background pair auditor's round failed at its SubagentStop when it wrote no
    pair file (§4.3, Appendix A "Pair record")."""
    launches = [row for row in ledger_rows(run)
                if row.get("kind") == AUDIT_LAUNCH and row.get("evidence") == agent_id]
    if agent_type == PAIR_AUDITOR and agent_id and launches:
        row = launches[-1]
        _record_current_pair_file(run, row["claim"], row["ladder"], row["round"], PAIR_NO_FILE,
                                  "the pair auditor stopped without a pair file")
