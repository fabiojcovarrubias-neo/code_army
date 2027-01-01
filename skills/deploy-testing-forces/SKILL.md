---
name: deploy-testing-forces
description: >
  Use when a component's tests must be written before its production code exists, quickly: spec
  rules tagged by risk, property tests and parametrised tables written against signature-only
  stubs through master-coder-ICAA, every test shown by a script to reach its stub and fail there
  (which proves the call, not the assertions), and one
  batched audit that can add or cut tests; output is a contract execute-testing-forces
  accepts. Use for "write the tests first", "write the tests before the code", "write lean
  tests", "lean pass 1", or "tests first for this spec, fast".
---

# Deploy testing forces

You are the coordinator. You run `lt_run.py` and start the agent it names with the exact lines it
prints. You never evaluate, write, audit or judge a test or a stub yourself, and you never pass
your own opinions to an agent.

This skill stops at failing tests and a `lean-tests/1` contract. Running the tests on real code
and mutation testing belong to `execute-testing-forces` (pass 2), which accepts this contract.

`lt_run.py` is the deterministic mechanism: it hands out one task at a time, checks every file
against `references/schema.md`, routes the author's ICAA outcome, runs the gate (boundary binding,
the Hypothesis allow-list, the stub check and every red check at once, under a runtime profile
guard), enforces the caps and writes `test_contract.json` at DONE only. Run it as one plain command:
`{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/deploy-testing-forces/scripts/lt_run.py" <command>`.
When your working directory is not the project, pass the run folder before the command:
`lt_run.py --run <run folder> <command>`.

## Before you start

The target project must be a git work tree with a commit, and must pin Hypothesis exactly
(`hypothesis==<version>`) in `pyproject.toml` `[dependency-groups]` or
`[project.optional-dependencies]`, or in a `requirements*dev*.txt` file in its root, with that
version installed in the project's interpreter. `init` refuses otherwise; installing and pinning
are the human's steps, never yours. The human also ignores `.hypothesis/` in the project's
`.gitignore`.

## Phases

| Phase | Who | Done when |
|---|---|---|
| INIT | `lt_run.py init` | health check, pin and git base recorded |
| EVALUATE | `lt-evaluator` (evaluate), then `lt-auditor` (audit-evaluation) | the audit holds no finding; at most 10 rounds |
| WRITE | a fresh `lt-author` (write-tests, later fix-tests) inside master-coder-ICAA | `advance` routes its ICAA outcome and the gate passes |
| AUDIT | one `lt-auditor` (audit-tests), batched over every test | CLEAN, else a fix round; at most 10 write rounds |
| DONE | `lt_run.py` | final gate and pin re-check pass; `test_contract.json` written |
| AMEND | `lt-evaluator` (determine-resources), then `lt-auditor` (audit-resources) | CLEAN and the drift check passes: `forces.parallel` rebuilt; at most 10 rounds |
| REPAIR | a fresh `lt-author` (repair-test or improve-test) inside master-coder-ICAA | `advance` accepts or refuses the one round; either way back to DONE |

## Run

1. **Start.** Ask the human for the component's spec file if they gave none. Pick a run id
   (`lowercase-with-hyphens`) and run `init <run-id> --spec <path>`. Add `--python <interpreter>`
   when the project's pytest is not in `.venv`.
2. **Loop.** Repeat until `status` says DONE or BLOCKED.
   - Run `status`. It prints one next action and the run's measures.
   - If it names an agent, start a fresh agent of that type with exactly the five lines it prints
     (`LT_TASK`, `LT_ITEM`, `LT_ROUND`, `LT_RUN`, `LT_OUT`) and nothing else, one agent at a time.
     If it runs in the background, wait for its completion notice.
   - Then run `advance`. It accepts the work, runs the gate, opens the next round, or prints what
     is missing, and exits 0. It exits 1 on a refusal (the next `status` hands the same task to a
     fresh agent, which reads the refusal) or a cap that blocks the run.
3. **Done.** Report the run folder, `test_contract.json`, the test and stub files, the
   evaluation's open questions, and the measures `status` prints (minutes and agents against 30
   and 10; they are recorded, never a stop). Hand-off: the builder replaces the stubs, then pass 2
   runs on the contract. Then stop.
4. **Upgrade a contract made before seams carried resources.** A DONE run whose `status` says its
   tests carry no parallel determination runs serially in pass 2. To upgrade it, run
   `amend-parallel`, then the same `status`/`advance` loop until `status` says DONE. It records each
   seam's and test's `resources`, has them audited, and rebuilds only `forces.parallel` and
   `determined_by`; tests and red checks are untouched. If the amendment is blocked, report its
   reason and stop, unless a standing rule covers it (next section): the contract is unchanged.
5. **Repair one test.** On a DONE run, when a designed test fix or suite improvement arrives
   (execute-testing-forces' `FIX-` or `IMPROVE-` phase, a pair's accepted fix, the Architect's
   round-8 reply, or the fallback proof author's fix), run
   `repair-test <id> --design <file> [--improve] [--fix-digest <sha256>]`, then one `status`
   hand-out and one `advance`. Exit 0 means accepted; exit 1 means that round is refused, the
   tests and contract unchanged: report it and stop, since the caller counts the rounds
   (references/schema.md "Repair one test"). `capabilities` prints what the step offers.
6. **Scoped run.** When Code Commander changes named entries of a DONE contract, start a new run
   with `init <run-id> --spec <path> --scope <DONE run folder> --entries <ids>` and run the same
   loop. It rewrites or adds only those entries and their tests, may add their stubs to existing
   files, and at DONE writes the entries into the DONE run's `test_contract.json`; an untouched
   test changed meanwhile BLOCKs it with the DONE contract unchanged (references/schema.md "Scoped
   deploy run"). When a slice's run starts, `--entries` may hold `new`, alone or beside ids: the
   write rounds then give the new tests their ids. For a split the Architect approved, add `--split <ruling.json>` with `--entries`
   naming the one entry split ("A split").
7. **Blocked.** Report the reason `status` prints and the latest findings, and stop, unless the
   block is a cap that a standing rule covers (next section). Run
   `block "<reason>"` yourself only for a blocker the script cannot see, such as a spec that
   contradicts itself.

## Standing rules at a cap

A cap stops the run so that a person decides whether more rounds are worth it. The human may have
decided that already, in the project instructions, a CLAUDE.md or this conversation. When `status`
offers `standing-rule`, at BLOCKED or at DONE with a blocked amendment:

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
| "I'll write this test or stub myself" | You own no file. Start the agent `status` names. |
| "I'll tell the author what the auditor meant" | The prompt is the five lines. Agents read the files. |
| "I'll run pytest to see how it fails" | Read `evidence/red/T<k>.json`. Only `lt_run.py` runs tests. |
| "I'll resume the last author for the fix round" | Every task goes to a fresh agent. |
| "I'll edit state.json or test_contract.json to unblock" | Only `lt_run.py` writes them. |
| "Round 10 still holds a finding; one more round" | The cap is the human's. Report and stop, unless their standing instructions cover it ("Standing rules at a cap"). |
| "I'll install Hypothesis or add the pin" | The human installs and pins. Report `init`'s refusal. |
| "Now I'll run the mutants" | Stop at DONE. Mutation testing is pass 2. |
