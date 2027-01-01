# ADR-CC-HOOK-HUMAN-ANSWER-AND-BUDGET-EVERY-PHASE — Code Commander hook: human answers and the budget in every phase

Status: ACCEPTED, 2026-12-07
Authority effect: Approved by the Architect, 2026-12-07. The approval covers the decision and the acceptance-test replacement below. It brings the Claude Code hook into line with existing text of `CODE_COMMANDER_CONTRACT_V3.2.md`, and it logs one acceptance-test replacement. The contract is not amended.

## Context

An evaluator-auditor drift check of a run (2026-12-07) found two defects in `tools/code_commander/claude_hook.py`:

1. The `UserPromptSubmit` handler recorded every prompt that arrived during `HUMAN_DECISION` as the human's `answer`. Subagent hand-backs, cross-session messages and the desktop app's notices also arrive as prompts. In that run, the ledger recorded a subagent's hand-back as the human's answer. Other run ledgers held `answer` rows that open with `<agent-message`, `<cross-session-message`, `<side-sessions-event>` and `<task-notification>`. One run also recorded a side session's task as an answer: another session's brief, which the app introduces with a reminder headed "## You are a session started from another session". Such a row also opened a fresh budget (`budget-extend`) or fresh repair rounds (`repair-extend`) when a pause was open.
2. The PreToolUse handler skipped the budget gate whenever the model-written phase was `COMPLETE`, `BLOCKED` or `HUMAN_DECISION`. While its run file showed `HUMAN_DECISION`, the run dispatched `cc-implementer`, and the implementer's tool calls escaped the budget.

## Decision

1. **Only the human's typed words answer.** `host_events` marks a prompt that opens with a host envelope tag (`agent-message`, `cross-session-message`, `task-notification`, `side-sessions-event`, `ci-monitor-event`) as not typed by the human. It does the same for a prompt whose app reminders carry that side-session heading. The hook records no `answer`, `approval`, `budget-extend` or `repair-extend` row for such a prompt. This follows §11.1: approval is recorded "on the human's next message". It also follows §11.8: the human's answer opens a fresh budget or fresh repair rounds.
2. **The budget gate is counted, not phase-exempt.** The budget gate runs before every tool call, in every phase, as §11.8 item 2 and the Appendix A row "Session time or spend budget" require. The run-file exception of §11.8 still holds. The other choice was to deny a production or proof dispatch during `HUMAN_DECISION`. It was rejected for two reasons. No clause assigns that denial to a hook. And it would rest on the model-written phase, which the integrity gates deliberately do not trust.

## Consequences

- Acceptance-test change logged by this decision: in `tests/unit/test_code_commander_claude_hook.py`, `test_spent_budget_stops_gating_once_the_run_stops_working` is replaced by `test_spent_budget_gates_every_phase_the_run_file_claims`. The old test encoded defect 2.
- A run whose budget is spent while its run file shows `HUMAN_DECISION`, `BLOCKED` or `COMPLETE` can still read and write its run file. Every other tool call is denied until the human answers the budget question.
