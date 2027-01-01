# ADR-CC-BUDGET-PAUSE-AND-WAITING — Code Commander time budget and stop gate

Status: ACCEPTED
Authority effect: Architect directives, 2026-11-20: count active time only; raise the budget per run; a run stopped by its time budget must be able to continue; the stop gate must let a session wait for background work.

## Context

`CODE_COMMANDER_CONTRACT_V3.2.md` §11.8 counted the time budget from the run's first hook event in wall-clock time, including nights and waits for the Architect. Reaching it ended the run as `BLOCKED`, and the hook treated any budget-stop row as permanent, so that run id could never continue. §11.6 blocked every stop while work remained, even when background subagents were still running and would report later. That produced hundreds of block and no-progress rows.

## Decision

1. **Active time.** The budget counts active time only. A gap of more than 15 minutes between hook events is recorded as an `idle` ledger row and is not counted. `CODE_COMMANDER_RUN_MINUTES` stays the per-run override for heavy contracts.
2. **A spent budget pauses the run.** The run asks the Architect one budget question (`question.kind` `"budget"`, at most 150 words, conceptual). The question says what the run was doing, what is done and left, and the root cause of the time spent. It needs no contract screen. While the budget is spent, the session may stop only to ask that question. Any answer is recorded by the hook as `budget-extend` and opens a fresh budget. The run then follows the answer.
3. **Stop gate waits for background work.** When the host's Stop event lists background tasks still running, the gate lets the session stop. It records a `waiting` row instead of a block.

## Consequences

- Contract v3.2 §11.6 and §11.8 are amended to match.
- Acceptance-test change logged by this decision: `test_budget_stop_lets_the_session_stop_and_is_reported_on_resume` is replaced by the budget-question tests in `tests/unit/test_code_commander_claude_hook.py`, because a spent budget no longer lets the session stop without asking.
- The repair-round cap still ends a run as `BLOCKED`. Superseded by ADR-CC-REPAIR-CAP-PAUSE, under which a reached cap pauses the run in the same way.
