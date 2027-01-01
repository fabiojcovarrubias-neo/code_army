# ADR-CC-REPAIR-CAP-PAUSE — Code Commander repair cap, BLOCKED explanation and ledger appends

Status: ACCEPTED
Authority effect: Architect directives, 2026-11-20, approving three items. Item 1: when the repair-round cap is reached, pause and ask one question of at most 150 words that gives the root cause, as the time budget does, instead of ending `BLOCKED`. Item 2: fold that into item 1, so that every `BLOCKED` carries a short explanation to the Architect. Item 3: fix the lost audit-launch row.

## Context

`CODE_COMMANDER_CONTRACT_V3.2.md` §11.8 ended a run as `BLOCKED` when a claim reached its repair-round cap. A `BLOCKED` stop needed no explanation, so the Architect could be left with a stopped run and no root cause.

In one run, four completion auditors were launched in one message, but the ledger got only three audit-launch rows. On Windows, a Python append seeks to the end of the file and then writes, so it is not atomic. A reproduction ran four processes with 50 appends each, and 3 to 11 rows were lost in every trial.

## Decision

1. **A reached cap pauses the run.** The hook records a `repair-cap` row for the claim and denies further repairs of that claim. The session then asks one question with `question.kind` `"repair-cap"`. The question has at most 150 words, is conceptual and states the root cause. Like the budget question (ADR-CC-BUDGET-PAUSE-AND-WAITING), it needs no contract screen. Until the question is asked, the session may stop only to ask it, or to wait for background work. The hook records any answer as a `repair-extend` row for each claim at its cap, and those claims' repair counts start again. The run then follows the answer.
2. **Every `BLOCKED` explains itself.** A `BLOCKED` stop is allowed only when the run file's `blocker` explains what is blocked, its root cause, and the smallest decision or action the Architect can take. The explanation has at most 150 words and is conceptual.
3. **Ledger appends are serialised.** Each append holds an exclusive OS lock on `ledger.lock`, a separate file in the run directory. The lock is not taken on the ledger itself, because a Windows byte-range lock would also block readers.

## Consequences

- Contract v3.2 §11.2, §11.6, §11.8, both state-model diagrams and the §11.8 row of the acceptance checklist are amended to match.
- Acceptance-test change logged by this decision: in `tests/unit/test_code_commander_claude_hook.py`, `test_stop_is_allowed_in_a_waiting_terminal_phase` now gives its `BLOCKED` case a `blocker`, because a `BLOCKED` stop without an explanation is now blocked.
- `BLOCKED` stays reachable for other blockers, such as an environment failure or an `INCONCLUSIVE` audit. Only its explanation is now required.
