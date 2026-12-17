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
   reason and stop: the contract is unchanged.
5. **Blocked.** Report the reason `status` prints and the latest findings, and stop. Run
   `block "<reason>"` yourself only for a blocker the script cannot see, such as a spec that
   contradicts itself.

## Red flags

| Thought | Reality |
|---|---|
| "I'll write this test or stub myself" | You own no file. Start the agent `status` names. |
| "I'll tell the author what the auditor meant" | The prompt is the five lines. Agents read the files. |
| "I'll run pytest to see how it fails" | Read `evidence/red/T<k>.json`. Only `lt_run.py` runs tests. |
| "I'll resume the last author for the fix round" | Every task goes to a fresh agent. |
| "I'll edit state.json or test_contract.json to unblock" | Only `lt_run.py` writes them. |
| "Round 10 still holds a finding; one more round" | The cap is the human's. Report and stop. |
| "I'll install Hypothesis or add the pin" | The human installs and pins. Report `init`'s refusal. |
| "Now I'll run the mutants" | Stop at DONE. Mutation testing is pass 2. |
