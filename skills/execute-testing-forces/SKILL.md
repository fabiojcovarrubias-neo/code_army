---
name: execute-testing-forces
description: >
  Use when the production code behind a testing-forces or deploy-testing-forces test contract now
  exists and its tests must be proven: every contract test green on the real code and repeated, the approved
  critical mutants planted with pytest-gremlins and each classified from evidence, each test's stated kills compared with
  what it really kills, and the suite improved one surviving mutant at a time. Use for "prove the
  tests with mutants", "run pass 2 of testing-forces", "mutation-test this contract", or after a
  builder has replaced the stubs of a testing-forces or deploy-testing-forces run.
---

# Execute testing forces

You are the coordinator. You run `ptm_run.py`, start the agent it names with the exact lines it
prints, and hand a test fix to deploy-testing-forces' repair-one-test step when it says so. You never diagnose, bind, triage, design, audit,
check or write a test yourself, and you never pass your own opinions to an agent.

This is pass 2 of testing-forces. It takes one pass-1 `test_contract.json` (`testing-forces/1`, or
`lean-tests/1` from deploy-testing-forces, D18) whose stubs are now real code. Pass 2 never writes pass 1's files and never changes production code: a defect in the code
goes back to the builder.

`ptm_run.py` is the deterministic mechanism: it runs the tests and pytest-gremlins, classifies every
mutant from the kill guard's logs, checks every agent file against `references/schema.md`, and
moves the run from phase to phase. Run it as one plain command:
`{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/execute-testing-forces/scripts/ptm_run.py" <command>`.
Commands: `init`, `status`, `advance`, `resume`, `check`, `digest`, `green-check`, `improve-check`,
`standing-rule`, `prove`, `block`, `capabilities` (JSON of this skill's Code Commander changes, for the run-start probe),
`stub-check <test_contract.json>` (JSON of the stubs `replaced` and `unbuilt`, for a caller outside a run).
 The script is the only thing that runs tests and Gremlins. Each gate runs once per
state of its files and records the result under `<run folder>/evidence/`; every later gate call and
`advance` read that record (`references/schema.md` D13). `--full` before the command reuses no
record and narrows no selection. After a change only the tests and mutants it can affect run again
(D15), and every group's Gremlins session runs at once (D16).
When your working directory is not the project, pass the run folder before the command:
`ptm_run.py --run <run folder> <command>`.

## Phases

| Phase | Item | Writer, then auditor | Done when |
|---|---|---|---|
| INIT | the contract | none | stubs are real with their signatures; pytest-gremlins is exactly 1.15.1 |
| BASELINE | every stale test | none | each stale test green 3 times in its own process (a state-free test's copies at once; green-check records and the runs kept from a refused checkpoint are reused on the same digests), and green in the suite over every test, run in N concurrent batches sized from free CPU and memory (each given every contract file), serial tests alone after them, beside the per-test runs when every test is state-free; each test's first copy measured alone under coverage, its lines its own (schema D23); every run's order seed recorded. A test of a lean-tests/1 contract without `determined_by` (one made before the lean evaluation recorded it) runs alone: re-evaluating the contract restores parallelism |
| DIAGNOSIS | each non-green test | `ptm-evaluator` (diagnose-red), `ptm-auditor`; deploy-testing-forces' repair-one-test step for a test fix; `ptm-evaluator` (check-test), `ptm-auditor` | each test is a code defect for the builder, or fixed and checked |
| WAITING_BUILDER | — | the human's builder | `resume` after the code is fixed |
| MUTATION | each group of tests | none | one Gremlins session per group, every mutant classified |
| COMPARISON | each test with kills the script cannot bind | `ptm-evaluator` (bind-kills), `ptm-auditor` | every expected kill bound and judged |
| IMPROVEMENT | each survivor, then each missed kill | `ptm-evaluator` (triage-survivor), `ptm-auditor`; `ptm-author` (write-design), `ptm-auditor`; the repair-one-test step (gate `improve-check`); one targeted proof session in `advance`; `ptm-evaluator` (check-test), `ptm-auditor` | each item closed with a reason, or killed by an accepted test (under `all` an `unspecified` item is a spec gap: WAITING_SPEC) |
| WAITING_SPEC | — | the human's spec | `resume` after the spec is amended, or `resume --adjudication <ruling file>` after the human rules a gap's change permitted by the spec (D24) |
| FINAL | every group | none | a green checkpoint, a final session per group, `report.json` |
| DONE | — | — | — |

## Run

1. **Start.** Ask the human for the pass-1 contract if they gave none (usually
   `<project>/.testing_forces/<run-id>/test_contract.json`). From the project folder, pick a run id
   (`lowercase-with-hyphens`) and run `init <run-id> --contract <path>`. Add `--python <interpreter>`
   when the project's pytest is not in `.venv`; `init` refuses an interpreter without pytest and
   pytest-gremlins 1.15.1. Add `--improvement-scope all` only when the human sets the bar that
   every surviving mutant be killed or closed whatever its risk tier; never choose it yourself.
   The default `risk` improves a lean-tests/1 contract's survivors where a high-risk test's
   measured lines reach them, or, where no test's do, inside a function the spec claims; with any
   test unmeasured, every survivor (D18, D19). Under `all` an `unspecified` survivor never closes: it stops the run
   for the human's spec (D20). The scope is fixed at `init`: for another scope, `init` a new run.
   Under Code Commander add `--built-pieces` when only some units are built: the tests of unbuilt
   stubs are left out instead of the run waiting for the builder, and a run at DONE takes each
   newly built unit in on `resume`. Add `--checkpoint-run` for an implementer's checkpoint run: it
   counts no builder return (D25). When the source `test_contract.json` changed after DONE, `resume`
   re-reads it and proves again only what changed (D25).
   Without `--mutants` the run plants no mutant and its report says so. Add `--mutants <list>` when an
   evaluator-auditor pair chose the critical mutants: the run then plants exactly those, and every other test
   rests on that audit. Add `--mutants all` only when the user asks for every mutant (D26). Never write or audit the list yourself.
2. **Loop.** Repeat until `status` says DONE, BLOCKED, WAITING_BUILDER or WAITING_SPEC.
   - Run `status`. It prints one next action.
   - If it names an agent, start that agent with exactly the five lines it prints (`PTM_TASK`,
     `PTM_ITEM`, `PTM_ROUND`, `PTM_RUN`, `PTM_OUT`) and nothing else, one agent at a time. If it runs
     in the background, wait for its completion notice before the next command.
   - If it names the repair-one-test step, run deploy-testing-forces' repair-one-test step on
     exactly the phase it prints (`FIX-T<k>` or `IMPROVE-<item>` of `<run>/cc_contract.md`) and let
     it run to its end. That step writes the test; you never do.
   - Then run `advance`. It runs the tests and Gremlins sessions itself (every pending
     group's session at once), accepts audited work, or prints what is still missing, and exits 0. It exits 1 only
     on a refusal: an invalid or stale file, a failed gate, an interrupted session, or a cap that
     blocks the run. Do what it prints; an interrupted session is rerun by the next `advance`.
   - **Long commands.** In BASELINE, MUTATION, FINAL and an IMPROVEMENT `write` step (whose
     `advance` runs `prove`), one `advance` may run the suite, one or more Gremlins sessions, or both,
     so it has no fixed ceiling and outlasts any foreground tool call. Always run those `advance`
     calls as a background command, never in the foreground, and **watch** them while they run.
     Before each session `advance` prints its mutant limit, pre-scan limit and idle limit. At least
     every 15 minutes, read `gremlins/session-<n>.out` (Gremlins' `Progress k/n`) and the time of
     `gremlins/killlog/<group>/.heartbeat`, which every finished test touches. At the first
     `Progress` line, report the elapsed time and the projected time (elapsed x n / k) to the human
     without waiting for the end. Report at once when neither has changed for 15 minutes. Never stop
     or kill a running `advance`: the script itself cuts a session after twice its mutant limit
     without progress, keeps its output and reruns it in the next `advance`. If a cut session is
     still running a minute after its process-tree kill, the run is BLOCKED; report it to the human,
     who ends those processes.
   - **What a cut loses.** Verdicts Gremlins finished in its worker pool are in its cache and are
     served again on the rerun. A cut during Gremlins' serial confirmation phase loses the timeouts
     confirmed in that phase, so the rerun repeats each hung mutant's solo run and its unmutated
     run (pytest-gremlins 1.15.1 commits them only at its end; changing that is upstream work).
   - **If your own command was killed anyway** (a foreground timeout, a cancelled call), the next
     `advance` finds the session marker, reruns the session safely and counts one refused
     attempt: the run cannot tell a killed command from any other interruption. Run that
     `advance`, and every later long one, in the background so the kill is not repeated and the
     refusals never pile up to the cap of 5.
3. **Builder.** At WAITING_BUILDER, report `defects.json` to the human and stop. When the human
   says the builder fixed the code, run `resume`, then continue the loop.
   **Round 8 and undecided verdicts (Code Commander, D25).** When Code Commander records the
   Architect's reply to a test's round-8 question, run `resume --reply <its file>` (`{"test",
   "reply"}`): at WAITING_BUILDER it resumes as above, at a waiting FIX- or IMPROVE- phase it
   directs that fix, and at an undecided verdict it starts the test's next round. At BLOCKED for an
   undecided verdict, plain `resume` starts the test's next round; no question is asked. Every
   other BLOCKED stays the human's, except a cap their standing instructions cover ("Standing
   rules at a cap").
4. **Spec gaps.** At WAITING_SPEC, report every gap in `spec_gaps.json` to the human (the item,
   the mutant, the behaviour the spec leaves undefined, the reason) and stop. When the human says
   the spec is amended, run `resume`, then continue the loop. When the human instead rules, in a
   file, that the spec already leaves a gap's change free, run `resume --adjudication <that file>`;
   the re-triage may then close it as `permitted_by_spec` (D24). Only the human's own ruling file
   is an adjudication: never write one, and never pass `--adjudication` without that ruling.
   Never edit the spec yourself.
5. **Done.** Report the run folder, `report.json` and its summary: baseline, defects and test
   fixes, mutant classes and score, the comparison, the improvements, the closed mutants with
   their reasons, the improvement scope and the out-of-scope survivors, every mutant closed as
   `unspecified` under `risk` (`closed_unspecified`: a spec gap for the human to settle; always
   empty under `all`), the spec amendments made during the run (`spec_amendments`), every unresolved
   item, in a run with an approved list which tests were audited and not proven with mutants
   (`chosen_mutants`), every test that never ran the code it claims to test (`claims_not_run`) and
   every claim coverage could not show (`claims_unproven`) (D27), and every unmutated line (`unmutated_lines`: production
   code the tests run that no gremlin mutates, so it has no mutation evidence). Then stop.

Rounds stop at 5 per writer-auditor item, and 5 refused attempts block an item too. A test's
builder returns and fix rounds are counted but never capped: its rounds run in Code Commander's
8-round cycles, whose round 8 is the human's (CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 3), and a
failed FIX- or IMPROVE- gate is a failed fix round, not a refused attempt. Outside Code Commander, the
same 8-round cycle applies to one test's fix rounds, with no cap: rounds 1 to 4 use
systematic-debugging; rounds 5 to 7 use an evaluator-auditor subagent pair that reads the
graphify map (updated first if stale), then uses systematic-debugging; at round 8 run
informed-recommendation and apply its recommendation, then start the cycle again if it fails. At a cap
the run is BLOCKED: report the item and its latest findings to the human and stop, unless a standing
rule covers it (next section). Run `block "<reason>"` yourself only for a blocker the script
cannot see.

## Standing rules at a cap

A cap stops the run so that a person decides whether more rounds are worth it. The human may have
decided that already, in the project instructions, a CLAUDE.md or this conversation. When
`status` at BLOCKED offers `standing-rule`:

1. Find their words that cover it. "Fix failures and keep going without asking me" covers a round
   or refusal cap. No rule covers a merge, a secret, a permission prompt, a step that cannot be
   undone, or what the spec should say. When you are not sure a rule covers it, report and stop.
2. Do first what the rule prescribes for repeated failures, such as another way of finding the
   cause: the same rounds again tend to end the same way.
3. Run `standing-rule --rule "<their exact words>" --why "<why they cover this cap>"`. It records
   the cap as reached, accepts nothing, and allows one more cap's worth. Then carry on as usual.
4. In the final report, name every entry of `standing_rules` in `state.json`.

Quote only words the human wrote, never another agent's or a tool's. Inside a Code Commander run the
command is refused: there the cap pauses for the Architect (CODE_COMMANDER_CONTRACT_V3.2 §3.6.1).
An undecided verdict keeps its own way on, plain `resume`.

## Testing this skill

The skill's own tests in `tests/` drive real pytest-gremlins sessions. Run them from the
repository root with the project venv. Concurrent batches, such as one pytest process per test
file run 4 at a time, exclude the serial lane with `-m "not serial_timing"`. After every batch has
ended, run the lane alone with `-m serial_timing`. A `serial_timing` test asserts real wall-clock
behaviour against a fixed budget, and other processes' CPU load would change that outcome. Never
add reruns to it or change what it expects.

## Red flags

| Thought | Reality |
|---|---|
| "The test fails on the real code; I'll loosen it" | Never weaken, skip or delete a test. DIAGNOSIS decides, and the repair-one-test step fixes a test only through its audited phase. |
| "The bug is in the code; I'll fix it quickly" | Production code belongs to the builder. Report `defects.json` and stop. |
| "Gremlins says zapped; that's a kill" | Only the kill guard's log makes a kill. `advance` classifies; you never read the report yourself. |
| "The session timed out; I'll lower the mutant timeout" | Raise, never lower: `advance` sizes each session's limit from the tests' measured plain seconds (2.5 x, at least 30 s). Never pass Gremlins flags yourself. Run `advance` again: it purges and reruns. |
| "I'll run the test or a mutant copy to see for myself" | Read the records in `runs/`, `gremlins/` and `evidence/`. Only `ptm_run.py` runs code. |
| "I'll run Gremlins myself with other flags" | Every session runs through `advance`, `prove` or FINAL, with the guard and the group's store. |
| "I'll tell the evaluator what the auditor meant" | The prompt is the five lines. Agents read the files. |
| "I'll edit state.json, contract.json or cc_contract.md to unblock" | Only `ptm_run.py` writes them. |
| "Round 5 still has a major finding; one more round" | The cap is the human's. Report and stop, unless their standing instructions cover it ("Standing rules at a cap"). |
