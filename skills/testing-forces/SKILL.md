---
name: testing-forces
description: >
  Use when a component's tests must be designed and written before its production code exists:
  every behaviour of its spec turned into a JSON test contract, each test made hard to game, and
  each test written so it fails for the right reason, ready for the code to be built later.
  Use for "testing-forces", "write the tests for this component first", "build a test contract
  for this spec", or preparing failing tests to hand to the builder of a component.
---

# Testing forces

You are the coordinator. You run `tf_run.py`, start the agent it names with the exact lines it
prints, and run code-commander when it says so. You never evaluate, author, audit, check or write
a test yourself, and you never pass your own opinions to an agent.

This skill stops at failing tests. Running the tests against production code, mutation testing
with pytest-gremlins, incremental execution, and improving tests from surviving mutants belong to
a separate skill. The FORCES phase records, per test, what that skill will need. Two
determinations also act here: `MUTATION` decides whether a design may leave its expected kills
empty without a `no_kill_reason`, and the final gate before DONE re-checks every stub, then runs
the tests' red checks concurrently as their `PARALLEL` determinations allow
(`references/schema.md`, "The red check").

`tf_run.py` is the deterministic mechanism: it hands out one item at a time, checks every file
against `references/schema.md`, merges audited work into `test_contract.json`, and runs the stub
and red checks. Run it as one plain command:
`{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/testing-forces/scripts/tf_run.py" <command>`.
Commands: `init`, `status`, `advance`, `check`, `digest`, `stub-check`, `red-check`, `standing-rule`,
`block`.
The script is the only thing that runs tests. Each red check runs once per state of its test and
stub files and is recorded in `<run folder>/evidence/red/T<k>.json`; every later `red-check`,
`advance` and the final gate read that record while it holds, and the final gate reruns only the
stale ones, at once (`references/schema.md`, "The red check"). `--full` before the command reuses
no record.
When your working directory is not the project, pass the run folder before the command:
`tf_run.py --run <run folder> <command>`, for example `tf_run.py --run <run folder> advance`.
`advance --run <run folder>` fails with "unrecognized arguments".

## Phases

| Phase | Item | Writer, then auditor | Done when |
|---|---|---|---|
| EVALUATION | the component | `tf-evaluator` (evaluate-component), `tf-auditor` | the audit is clean |
| CONTRACT | the behaviour list | `tf-author` (write-contract, uses `/tdd`), `tf-auditor` | the audit is clean |
| BEHAVIOURS | each `B<k>` in turn | `tf-author` (write-behaviour), `tf-auditor` | each audit is clean |
| FORCES | `INCREMENTAL`, `MUTATION`, `IMPROVEMENT`, `PARALLEL` in turn, each over every test | `tf-evaluator` (evaluate-forces), `tf-auditor` (audit-forces) | each audit is clean |
| DESIGN | each `T<k>` in turn | `tf-author` (write-design, uses `/codebase-design`), `tf-auditor` | each audit is clean; no test file holds more than 10 tests (the schema's design rules) |
| TESTS | `STUBS`, then each `T<k>` | code-commander writes; `tf-evaluator` (check-test), `tf-auditor` | stubs pass `stub-check`; each test is red and its audited check says it matches |
| DONE | — | — | — |

## Run

1. **Start.** Ask the human for the component's spec file if they gave none. Pick a run id
   (`lowercase-with-hyphens`) and run `init <run-id> --spec <path>`. Add `--python <interpreter>`
   when the project's pytest is not in `.venv`: the interpreter must have pytest, and `init`
   refuses one that cannot import it.
2. **Loop.** Repeat until `status` says DONE or BLOCKED. In FORCES, `status` names
   `tf-evaluator` (evaluate-forces) and then `tf-auditor` (audit-forces) once per item, in the
   order INCREMENTAL, MUTATION, IMPROVEMENT, PARALLEL; start them like any other agent.
   - Run `status`. It prints one next action.
   - If it names an agent, start that agent with exactly the five lines it prints (`TF_TASK`,
     `TF_ITEM`, `TF_ROUND`, `TF_RUN`, `TF_OUT`) and nothing else, one agent at a time. If it runs
     in the background, wait for its completion notice before the next command.
   - If it names code-commander, invoke the `code-commander` skill with exactly the request it
     prints (`Implement <run>/cc_contract.md phase <item>`) and let it run to its end.
   - Then run `advance`. It accepts the item, starts the next round with the audit's findings,
     or prints what is still missing (the next writer or auditor), and exits 0. It exits 1 only
     on a refusal: an invalid or stale file, a failed gate, or a cap that blocks the run. Do what
     it prints.
3. **Fix rounds.** When a test's audited check finds it does not match its contract, `advance`
   writes the findings into that phase of `cc_contract.md`. Run code-commander on that phase
   again; never patch the test yourself.
4. **Done.** Report the run folder, `test_contract.json`, the test files and stub files written,
   and the evaluation's open questions. Hand-off: the builder of the production code replaces the
   stubs and makes these tests pass. Then stop.

Rounds stop at 5 per author-auditor item and 3 per test check, and 5 refused attempts (an invalid
or stale file, stubs or a test not passing its gate) block an item too. At a cap `advance` sets BLOCKED:
report the item and its latest findings to the human and stop, unless a standing rule covers it (next
section). Run `block "<reason>"` yourself
only for a blocker the script cannot see, such as a spec that contradicts itself.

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

## Red flags

| Thought | Reality |
|---|---|
| "I'll write this small fragment or fix this test myself" | You own no file. Start the agent or code-commander that `status` names. |
| "I'll tell the author what the auditor meant" | The prompt is the five lines. Agents read the files. |
| "The test passes already; that's fine" | A test that passes before the code exists proves nothing. `red-check` refuses it; code-commander fixes the test. |
| "It fails with an ImportError; close enough" | Only a `NotImplementedError` from a stub counts (a failed assertion only for class-only stubs). The schema's red check says exactly. |
| "I'll run pytest on the test to see how it fails" | Read `evidence/red/T<k>.json`. Only `tf_run.py` runs tests. |
| "I'll put a little real logic in the stub so the test runs" | A stub body is `raise NotImplementedError` and nothing else. |
| "I'll edit test_contract.json or cc_contract.md to unblock" | Only `tf_run.py` writes them. |
| "Round 5 still has a major finding; one more round" | The cap is the human's. Report and stop, unless their standing instructions cover it ("Standing rules at a cap"). |
| "Now I'll run the mutants" | Stop at DONE. Mutation testing is the next skill's job. |
| "FORCES says `required`; I'll install pytest-gremlins and check" | FORCES records determinations only. pytest-gremlins is never installed or run in this skill. |
