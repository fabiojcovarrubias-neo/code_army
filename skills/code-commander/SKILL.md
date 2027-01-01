---
name: code-commander
description: >
  Drive one development contract, or one named phase of it, to its exit gate from one request.
  Use when the user says "Implement <contract> [phase <id>]" or asks Code Commander to execute
  a contract.
---

# Code Commander (Claude Code)

Governing contract: `${CLAUDE_SKILL_DIR}/references/CODE_COMMANDER_CONTRACT_V3.2.md`.
Read it in full before the first step. This skill holds procedure and Claude Code mechanisms
only; the contract is the authority and wins on any conflict.

## Rules that survive compaction

- Run in this main conversation. Never enter `master-coder` or `master-coder-ICAA` yourself;
  a hook denies it.
- Production code goes only through `cc-implementer`, which always codes with
  `master-coder-ICAA`.
  No hook stops you editing production files directly (the optional master-coder gate covers
  Python files only), so keep this rule yourself.
- **Two kinds of run (§3.6).** Every run is a *testing-skills run*: `deploy-testing-forces`
  writes every test, `execute-testing-forces` runs and proves them (section below). It becomes a
  *fallback run*, with `cc-proof-author` and the verification map (steps 4–7), only after the
  Architect answers the approving letter of a `question.kind` `"fallback"`, asked only for a
  testing skill's compatibility crash or error; it stays one to its end. Hooks deny the proof
  author before that approval and `ptm_run.py` after it.
- **Handoff lines, one per line.** A testing-skills implementer handoff names each test it builds
  or repairs as `TEST: <id>` from the registered `test_contract.json`; a fallback repair handoff
  names each claim as `CLAIM: <source-ref>`. A rounds 5–7 handoff adds `FIX-DIGEST: <sha256>` of
  the pair's accepted-fix file. Hooks deny a handoff that breaks this.
- **8-round cycle per claim, and per test on the `test-fix` ladder (§4.3).** The hook numbers the
  rounds. Rounds 1–4: ordinary repair. Rounds 5–7: start a fresh subagent that updates the
  `graphify` map (`--update`, or a full build when none exists; if it fails, ask in
  `HUMAN_DECISION`, the round is not counted), then the pair: `cc-pair-evaluator` (prompt lines
  `CLAIM:`, `LADDER: repair|test-fix`, `ROUND: <n>`; at most 4 starts a round) and
  `cc-pair-auditor` (the same three lines), which writes the round's file in `<run dir>/pair/`;
  if it ends without one after the fourth start, the round has failed. Hand on only an
  accepted fix, by digest. When a claim goes green its count ends; red again is round 1. Round 8: run `informed-recommendation`, then ask `question.kind`
  `"round-8"` with `claims` listing every paused claim (at most 150 words, conceptual, with the
  recommendation and a `stop_option`); a reply releases only the claims it names;
  carry out the reply as round 8's fix. There is no cap: round 9 starts a new cycle.
- The run's active time is budgeted (default 480 minutes; gaps over 15 minutes between hook
  events are idle and not counted; set `CODE_COMMANDER_RUN_MINUTES` for a heavy contract). A
  spent budget, round 8, and every refusal or `BLOCKED` of a testing skill pause the run in
  `HUMAN_DECISION`; none ends it. Ask the question the hook describes; the budget and round-8
  questions, and the fallback question, need no contract screen.
- **Stopping (§1.3).** Only the Architect ends a run before `COMPLETE`: a message whose whole text
  is `STOP`, or the open question's `stop_option` letter. The hook records it; then set phase
  `STOPPED` and end the turn. Never resume a `STOPPED` run. Every pause message ends with one line,
  outside its 150 words, naming both ways to stop.
- The expectation log is append-only and the ledger is hook-only. Never weaken an expected result.
- Diagnosis goes through `cc-diagnoser`; it never repairs.
- `COMPLETE` needs an `ACCEPTED` verdict from `cc-completion-auditor` for every partition at the
  current state key; the stop hook checks it.
- Update `run.json` every turn. Stop only in `COMPLETE`, `BLOCKED`, `HUMAN_DECISION` or
  `STOPPED`, or to
  wait while a background subagent is still running (its hand-back resumes the run). `BLOCKED`
  stops only with a `blocker` that explains, in at most 150 words and conceptually, what is
  blocked, its root cause, and the smallest decision or action the Architect can take.
- **Slicing (§12.4).** While a whole contract is being implemented, the loop of the section
  "Slicing" below drives the runs. After compaction, or when unsure where it stands, read that
  section again and ask its script for the next step.
- After compaction, re-read `run.json`, then §3.6, §3.7 and §11.6–§11.8 of the contract at its
  `cc_contract` path, and the testing-skills step 5 when a `--full` run is next or `DONE`.
- **Evidence-record gates (owner decision 1, 2026-12-08).** When a phase's exit gate is a skill
  runner's recorded gate (testing-forces `red-check`; execute-testing-forces `green-check` and
  `improve-check`), the runner runs the check once per state of its files and records the result
  in its run folder's `evidence/`; re-executing the gate reads that record while it is valid. That
  re-execution is the proof for focused verification, final verification and the completion audit:
  run the gate command, never pytest or Gremlins directly, and never another phase's gate.

## Run files (contract §11.2)

`.code_commander/` must be git-ignored (step 1 makes sure of it). Start a run by writing the run id to `.code_commander/current`
and creating `.code_commander/runs/<run-id>/` with the files below. While the pointer names a
`BLOCKED` run, release that run first (step 10); the hook accepts only a new id with no run folder.
Each run folder holds:

- `run.json` (you write it): `run_id`, `cc_contract` (absolute path of the governing contract
  above; subagents and the session-start hook read it from here), `contract`, `scope` (whole contract or phase id),
  `base_commit` (the output of `git rev-parse HEAD` when the run starts; never changed later),
  `phase`,
  `inventory` (list of `{source_ref, status}`), `rounds` (numbered convergence rounds), `unit`,
  `audit_partitions` (list of partition names), `question` (`null` or `{text, approve_option,
  approval_files, screen, stop_option}`, step 9; or `{kind: "budget" | "round-8" | "fallback",
  text, approve_option, stop_option, approval_files}`, which needs no screen; a change to
  registered contract entries asks `{kind: "entry-change", entries: [<ids>], ...}`, screened),
  `blocker`.
- `expectations.tsv`: header `ts	kind	claim	map_entry	command	expected	supersedes	blobs`;
  in a testing-skills run the hook appends one row per test at deploy `DONE` and after each
  rewrite; in a fallback run `cc-proof-author` appends them.
- `ledger.tsv`: created and appended by the hook only.

Every handoff to `cc-implementer`, `cc-proof-author`, `cc-diagnoser` and `cc-completion-auditor`
starts with a `RUN: <run-id>` line, so the subagent can find `run.json`.

## Slicing: a request for a whole contract (§12.4, CC3-44, CC3-45)

A request that names a whole contract goes through this loop; one that names a phase of an ordinary
contract is one run and skips it. The loop keeps no state of its own: the script's answer always
says where slicing stands. Files of a slicing run are in `.code_commander/slicing/<run>/`. You write
only `slice_plan.json` there, always the whole file with the Write tool; `slicing_record.json` and
`build_contract.json` are the script's. The script, run in the project root:

`{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/code_army/hooks/global_hooks.py" tools.code_commander.slicing_step <run> [--architect-answered]`

(The stop gate names the same command.) It needs the `graphify` command on `PATH`. It prints one JSON object: `step`,
`slice`, `defects`, `pause_reason`, `slice_states`. It alone commits, and it updates the map.

Before point 1, check the project's `.gitignore`: the script pauses on any uncommitted file, so git
must ignore what the runs write, and must not ignore the finished tests. It needs these lines, the
last three at its end, and no line that ignores `.lean_tests/` whole:

   __pycache__/
   .pytest_cache/
   .coverage
   .coverage.*
   .hypothesis/
   .gremlins_cache/
   coverage/gremlins/
   .proving_tests/
   .code_commander/
   graphify-out/
   !.lean_tests/*/kept/**
   .lean_tests/*/evidence/
   .lean_tests/current

When something differs, show the user the change, make it once they agree, and commit `.gitignore`
alone before asking the script.

1. **Find the run.** For each `slicing/*/slice_plan.json` whose `contract` is the one named, ask the
   script. Any step but `finished` means that run is unfinished: go on with it and take that answer
   to point 4. Otherwise choose a new run name of letters, digits and hyphens.
2. **Plan.** Read the contract whole and the code it touches, then write the plan in the format of
   CS-4 §6 (`${CLAUDE_SKILL_DIR}/references/cc-slicing/plan_gate.md`). Quote every requirement word for word. Obey the rules of "The slice
   plan" in §12.4: first the thinnest path that works end to end; then, again and again, the
   riskiest slice whose dependencies are placed; a requirement that needs several slices in the last
   of them; each slice near 300 production lines, never above 500. Say what to build, never how.
3. **Ask** the script for the next step. Add `--architect-answered` only the first time after the
   Architect has answered a pause. Report each slice newly `done` in one line, without a question.
4. **Do the step.**
   - `correct plan`: correct the plan from `defects`, then point 3.
   - `audit plan`: start a fresh `cc-slice-auditor` in the foreground with the one prompt line
     `RUN: <run>`, then point 3. Its verdict reaches the script by a hook; never copy it yourself.
   - `start slice`, `continue slice`: run or continue one testing-skills run. Its id is the slice's
     `run_name` in `slicing_record.json`, its `contract` is `build_contract.json`, its `scope` the
     slice id. From the second slice on, the deploy `init` is a scoped start (§11.1): `--scope` the
     last done slice's finished deploy folder and `--entries new`, or `new,<ids>` when a requirement
     moved here from a done slice changes finished tests, after the `entry-change` letter.
   - `paused`: tell the Architect the reason, with the defects, in at most 150 words; end the turn.
     While a slice's run is open, first set its phase to `BLOCKED` with this reason as `blocker`, do
     not release the run, and end the message with the line that names both ways to stop. After the
     answer, give the run its phase back and go to point 3.
   - `finished`: every slice is done. Report as in step 10 and end.
5. **After the slice's run.** COMPLETE: the stop gate blocks once and sends you back here. Judge
   whether what was built shows that the slices not started no longer fit; if so, re-plan only
   those, with a new reason in `replan_reasons`. Then point 3, without asking. A pause of the run is
   the run's own; ask it as step 9 says. STOPPED: the loop ends here; do not ask the script.
6. **The Architect's answer.** One that adds, changes or removes contract text, a behaviour left
   free included, goes into the development contract and the quoted text in the plan, with a new
   reason, never into `build_contract.json`.
   - Text added for the slice in progress: write it in the contract directly beside a requirement
     that slice has, and extend that requirement's quote over it; the slice may get no new
     requirement id. Any other new requirement goes in a slice not started, a new one if none is left.
   - The requirement's slice is done: move a changed one to a slice not started, a new one if none
     is left. Leave a removed one out; the done slice's code and tests stay, and a wish to remove
     those is a question to the Architect.
   - The slice in progress builds it: fit its `what_to_build`; if nothing is left to build, take the
     slice out of the plan. The script then pauses until the Architect has stopped its run.
   Then judge the remaining slices as in point 5 and go to point 3, also when the answer came inside
   a slice's run: the changed plan is accepted before that run goes on.

## Testing-skills run (§3.6.1, §3.6.3)

Drive both skills from this conversation through their commands (`lt_run.py`, `ptm_run.py`);
read their stops from their run folders. Never edit `.lean_tests/`, `.proving_tests/` or a test.
The hooks' `tools/code_commander/skill_runs.py` (`deploy_stop`, `execute_stop`) maps each stop to the route
below and refuses an unknown phase or a missing file the phase requires: treat that refusal as a
compatibility error (§3.6.2).

1. **Probe.** The first `lt_run.py init` triggers the hook's probe of both skills'
   `capabilities`. A denial names the missing changes: write phase `BLOCKED` with a `blocker`
   that names them for the Architect.
2. **Deploy.** Run `deploy-testing-forces` over the whole scope to `DONE`. No implementer starts
   before it; the hook then registers every test of `test_contract.json`. If it lists
   `open_questions`, screen them (step 9) and ask them in `HUMAN_DECISION` before any code, as
   `question.kind` `"open-questions"` with `questions` copied from the contract in order; the
   hook denies every implementer until such a question is answered. In a slice's run (one that
   began with a scoped deploy run over finished tests) ask only the questions that the finished
   contract did not list in the run's base commit, in the contract's order; the earlier ones are
   answered. An answer that changes the
   contract, or what a written test asserts, re-grounds (step 1); a scoped deploy run (step 4)
   then rewrites the changed entries before coding resumes. Any other answer leaves the tests.
   **Mutant lists (§3.6.1 *Which mutants*).** Focused and checkpoint runs take no list and plant no
   mutant. Start each final `--full` run (step 5) with
   `--mutants <run dir>/mutants/critical-<n>.json`; the hook refuses one without it. The list and its
   audit are in the format of that skill's `references/schema.md` D26; the run refuses a list whose
   audit did not pass or whose files have changed since. The list names as few mutants as possible,
   only for really critical behavior; it may name none.
   - **Pair.** For each list, a fresh `general-purpose` evaluator judges whether every test tests
     what its entry and the contract require, and writes the critical list from the contract, the
     final code and the tests. Then a fresh `general-purpose` auditor checks those verdicts and
     that each mutant is really critical, that none is missing and that each names
     exactly one mutation Gremlins makes. It writes the audit file, `PASS` only with no Critical or
     Major finding. Both write only in that folder and run no test.
     Give the evaluator your own latest focused run's `report.json`: each test in `claims_not_run` is a
     Major finding unless the evaluator shows from the code that it runs the code it claims, and it
     judges each item of `claims_unproven` by reading the test.
   - **Findings.** One on the list goes back to a fresh evaluator. One on a test needs its entry
     rewritten by a scoped deploy run: first ask an `"entry-change"` question naming it (step 9);
     the issue to screen is whether that registered entry may change. If the
     answer leaves the entry as it is, run the pair again with that answer, quoted in full; what it
     settles is no longer a finding. When the test and its entry are right and the behavior was built
     outside the claimed code, it is a code defect for one implementer repair (step 4).
   - After a test file is added or changes, or a listed code file changes, run the pair again before
     the next `--full init`, or `resume` of the final run.
3. **Build units.** While a stub is unreplaced, choose the next unit, a set of tests with
   unreplaced stubs, and route its return as §12.4 says. After every deploy run, scoped ones
   included, and after a re-grounding that changes no test entry, go on by the test route of §8.
   Hand each unit to `cc-implementer` with its `TEST:` lines, telling it to test only through
   `execute-testing-forces` in its own checkpoint run (`ptm_run.py init <own id>
   --checkpoint-run`, then
   `--run .proving_tests/<own id>`), to fix the code defects in its unit that run reports, and to end the unit and return any other stop (`WAITING_SPEC`, a `FIX-` or
   `IMPROVE-` phase, `BLOCKED`, a refusal) to you (CC3-40); route that stop as in step 4. At its
   return the hook records its tests; a later handoff naming one of them is a repair round.
4. **Prove.** After each unit and each repair (except as step 3 routes a return), run
   `execute-testing-forces` in your own run folder,
   named with `--run .proving_tests/<your run id>` on every command after `init` (an
   implementer's checkpoint run moves the skill's current pointer; the hook denies a command
   without it), in built-pieces mode while stubs remain. Route its stops: `WAITING_BUILDER` to
   one implementer repair naming every red test; a designed `FIX-`/`IMPROVE-` to `lt_run.py
   repair-test <id> --design <file>` (`--improve` for a suite improvement, `--fix-digest
   <sha256>` in rounds 5–7), then `lt_run.py advance` until the round ends `DONE` (the hook
   registers an accepted round's test and ends its test-fix round; `--improve` names a new
   id); an undecided verdict to `ptm_run.py resume` (the hook counts it as a round); a refusal or
   `BLOCKED` to `HUMAN_DECISION` with `question.kind` `"skill-blocked"` (an entry that
   contradicts the contract: `"entry-change"`); `WAITING_SPEC` to a screened semantic question,
   `question.kind` `"spec-gap"` (CC3-18). An answer that amends the contract re-grounds (step 1),
   a scoped deploy run rewrites the changed entries, then plain `ptm_run.py resume`. Any other
   answer: write the ruling, with a line `ANSWER: <the recorded answer, verbatim>`, into a file
   in the run directory (`<run dir>/rulings/<n>.md`), then `ptm_run.py --run <folder> resume
   --adjudication <that file>`; the hook allows one adjudicated resume per recorded answer.
   Write each skill command out directly, one per
   tool call, each option once and in full: no shell variable, substitution or `bash -c`.
   New entries (uncovered behaviour) and changed ones are written by a scoped deploy run over
   the registered run, `lt_run.py init <id> --spec <spec> --scope <its folder> --entries <ids>`,
   to `DONE`; changing a registered entry first needs the Architect's approving letter on an
   `"entry-change"` question whose `entries` names it. The hook allows one whole-scope deploy, drives no skill command but
   through Bash and the probed scripts, and registers a scoped run's entries.
5. **Final (§4.5 step 2).** When no fix is left and every behaviour has its test, start a
   new run, `ptm_run.py --full init <new id> --contract <contract> --mutants <critical list>`, and drive it with `--full` on every command
   to `DONE`; the hook
   denies `--full` on any other run and a command without it on this one. A `WAITING_BUILDER`
   in it makes it `FAILED` as final evidence for good (phase `DIAGNOSING`): repair through the
   implementer, verify with a focused run, converge, then begin this step again with a new
   `--full` run. Only the latest `--full` run at `DONE` that never reached `WAITING_BUILDER` is
   the final verification. Any other stop routes as in step 4. At its `DONE`, go to step 8.

## Steps (fallback run; steps 1–3 and 8–10 serve both kinds)

1. **Ground.** Do these checks in order; the first that fails stops the run with its message,
   reported to the user in chat.
   - **Repository.** `git rev-parse --is-inside-work-tree` must succeed in the project folder:
     evidence is keyed to a git tree (§11.3). Otherwise stop: "Code Commander needs the project
     to be a git repository (`git init`)."
   - **Run folder ignored.** If `git check-ignore -q .code_commander/probe` fails, append the
     line `.code_commander/` to the file `git rev-parse --git-path info/exclude` names (a local
     ignore rule, never committed) and tell the user you did. An un-ignored run folder changes
     the state key on every hook event, so `COMPLETE` could never be accepted. Do the same for
     `.proving_tests/`, `.gremlins_cache/`, `coverage/gremlins/`, `.hypothesis/` and
     `graphify-out/`, which a run also writes.
   - **Parts.** The skills `master-coder-ICAA`, `deploy-testing-forces`, `execute-testing-forces`,
     `testing-forces`, `create-verification` and `maintain-verification`, and the agents
     `cc-implementer`, `cc-proof-author`, `cc-diagnoser`, `cc-completion-auditor`,
     `cc-pair-evaluator`, `cc-pair-auditor`, `icaa-auditor`, and for slicing `cc-slice-auditor`,
     must all be available in this session. Otherwise stop, naming the missing ones: "Code
     Commander is not fully installed; run code_army's `install.py`, then restart Claude Code."
     Check `diagnose-failed-proof` only once the fallback is approved; if it is missing, record
     `BLOCKED` naming it (§12.8).
   - **Run files.** Resolve the development contract and record its path and git blob id. For a
     new run, write the run files as "Run files" says; a re-ground keeps the active run.
   - **Hooks.** Read `.code_commander/runs/<run-id>/ledger.tsv`. The hook creates it, with a row
     whose `kind` is `start`, on the first tool call after `current` is written; the Read itself
     is that call. If the file or the row is missing, the hooks are not installed or not firing,
     and every hook-held guarantee above (stop gate, repair rounds, budget, auditor allowlist,
     expectation freeze, verdict and approval recording) is absent. Set phase `BLOCKED`, blocker
     "Code Commander hooks are not installed or not firing", empty `.code_commander/current`, and
     stop with: "Code Commander hooks are not active. Run code_army's `install.py` and register
     the `settings.json` hooks block it prints (or rerun it with `--write-settings`), restart
     Claude Code, then start the run again."
   - **Scope.** With `phase <id>`, the scope is that phase's row: entry gate, work list, exit gate
     (§1.1). Check the entry gate against files, not prose.
2. **Inventory and conflicts (§3.2, CC3-20, CC3-26).** Rebuild the inventory from the contract
   each pass, keyed by the contract's own source references. Obligations that cannot jointly hold
   become one question (step 9).
3. **Converge (§3.4, §12.3).** Classify each entry `MISSING`, `PARTIAL`, `CONTRADICTS`,
   `UNREQUESTED` or `ALIGNED` with file:line evidence, re-assessing earlier findings too. Append the
   round to `run.json`. No gap → step 7.
4. **Author the proof first (`AUTHORING_PROOF`).** Pick one dependency-ready gap (§12.4). Hand it
   to `cc-proof-author` (foreground, `CLAIM:` line). Its drift check compares the verification map
   with the files; it never runs the proof commands of other claims or phases. It returns the map entry, the appended
   expectation rows, and the proof's pre-implementation result. When the phase row names
   pre-written proof files, the proof author registers them by blob id, unedited, instead of
   writing new ones (§11.1); when the contract says to register them all at run start, do that
   in the first proof-authoring step, before any implementer runs. A proof that already passes
   goes back to step 3; an entry with no drivable surface becomes a question.
5. **Implement (`IMPLEMENTING`).** Hand the unit to `cc-implementer` in the foreground with the
   `CLAIM:` line, behavior, finding, sources, non-goals and the proof (§12.5). One implementer at a
   time.
6. **Focused verification (§12.7).** Run the map's Doctor, then the claim's current proof command.
   Record `VERIFIED`, `FAILED` or `INCONCLUSIVE` in `run.json`. Doctor failure is `INCONCLUSIVE`.
   - `VERIFIED` → step 3.
   - `FAILED` → spawn `cc-diagnoser` with the claim, expected and actual observables, the command
     and the evidence. By its `CAUSE:` line: production → `REPAIRING_PRODUCTION` via
     `cc-implementer`; verifier → `REPAIRING_VERIFIER` via `cc-proof-author`, but if the repair
     would edit a registered proof file, ask first (step 9) with that file in `approval_files`;
     environment → `PROOF_CAPABILITY`; semantic → step 9. Rerun the same proof, then step 3.
   - `INCONCLUSIVE` → `PROOF_CAPABILITY`: the proof author repairs the means of proof, production
     seams go to `cc-implementer`; if impossible, `BLOCKED`.
7. **Coverage and final verification (§12.10, §12.11).** Every entry needing executable proof has
   a map route; otherwise `REPAIRING_COVERAGE` via `cc-proof-author`. Have it run
   `maintain-verification` when surfaces changed. Run every current proof command on the final
   state. Any failure → step 6's `FAILED` branch, then back to step 3. Then make the state key
   stable (§11.3): compare `git status --porcelain --untracked-files=all` before and after one
   more run of the proof commands; every path a proof command wrote (caches, reports, build
   output) must be git-ignored, through the same local exclude file as in step 1, or that proof
   must run in a working-tree copy.
8. **Completion audit (§11.3, §11.7, §12.12).** Set `audit_partitions` in `run.json` (one
   partition, or several by inventory section for a large contract). For each, spawn
   `cc-completion-auditor` in the foreground (never `run_in_background`) with only two lines:
   `RUN: <run-id>` and `PARTITION: <name>`. In a testing-skills run the auditor runs the audit
   re-run that every test row of `expectations.tsv` records as its proof command; do not run it
   yourself, and do not touch `.lean_tests/` or `.proving_tests/` after the final `--full` run's
   `DONE`: the hook binds each verdict to the audit key of those folders' records, and any change
   to them voids it. Any `REJECTED` → back to the step its finding names (`unreached-production`
   → a scoped deploy run for the uncovered behaviour, step 7; `not-green` or
   `unbuilt-stub` → repair; `blob-mismatch`, `report-digest-*` or `unauthorised-expected-change` → `BLOCKED`
   with the finding); an `INCONCLUSIVE` naming `rerun-cap` (the re-run hit its 30-minute cap) →
   run `informed-recommendation` to check the run for drift, then follow its recommendation; any
   other `INCONCLUSIVE` → `BLOCKED`. All `ACCEPTED` → set phase `COMPLETE`. If the stop hook then
   refuses `COMPLETE` for want of an accepted verdict at the current state key, something
   changed the working tree after the audit: find it with `git status`, ignore it if a proof
   wrote it (step 7), and audit again. If it refuses a second time, set `BLOCKED`.
9. **Screen the contract, then ask the human (CC3-18, CC3-26).** Every route to a question
   passes this screen first; a question the contract already answers is a defect. The stop hook
   refuses a `HUMAN_DECISION` stop whose question lacks an open screen line per issue or runs
   over 150 words.
   - **Screen.** Spawn a fresh `Explore` agent (foreground) with only the contract path, the
     issue in one sentence, and the source refs that raised it. It reads the whole contract,
     including precedence and conflict rules, definitions, non-goals, the phase row, and
     decisions or ADRs the contract cites, and checks the issue for a gap, an ambiguity or a
     conflict in the contract itself. It returns one line: `RESOLVED <ref>: <answer>`,
     `CONFLICT <refs>: <summary>` or `UNRESOLVED: <the gap or ambiguity>`. It does not see your
     draft options or recommendation.
   - **`RESOLVED`.** Read the cited clause. If it settles the issue, apply it, record the ref in
     the current round of `run.json`, and continue without asking. If it does not, record it as
     `UNRESOLVED: <ref> does not settle <issue>` and name that clause in the question.
   - **Batch.** Screen every open issue before asking; survivors go out as one grouped question.
   - **Ask.** Write `question` (`text`, recommendation, options as `A`/`B`/`C`, `approve_option`,
     a distinct `stop_option`, `approval_files`, `screen`: one screen line per issue, verbatim) and phase `HUMAN_DECISION`
     to `run.json`, ask once in chat with `text` exactly, and end the turn. `text` is at most 150
     words and conceptual: the behaviour left undecided, why the contract leaves it open, and
     what each option changes for users or callers. No file:line lists, run mechanics or proof
     detail; those stay in `run.json`. The hook records the answer. A contract change
     re-grounds (step 1).
10. **Report (§12.14).** Contract, convergence, final verification, audit result, open issues; or
    the blocker, its evidence and the smallest human action. `COMPLETE` does not close a phase:
    that still needs the Architect's verification file. After reporting `COMPLETE`, empty
    `.code_commander/current` so later sessions run ungated. Release a `BLOCKED` run the human
    will not resume instead: Write an empty `.code_commander/current`. The hook denies that write
    and records a `released` row that ends the run, but only when the run may stop as `BLOCKED`
    (no pause open, blocker explained); the pointer keeps naming it, and later
    sessions run ungated but for its hook-owned files (ledger, expectations, audit results,
    session marks, the pointer). A `BLOCKED` run must be released before a new run's id is
    written to the pointer.

Do not inspect `.env` files. Do not create `tasks.md` or run `/speckit.implement`.
