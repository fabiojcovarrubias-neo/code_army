# execute-testing-forces: file formats

The run folder is `<project>/.proving_tests/<run-id>/`. `ptm_run.py` writes every file in it
except the agents' round files and the kill logs (`ptm_kill_guard.py`). The approved design's §3
is the source of every script-written shape not listed under "Deltas from the approved design".

## Agent files

Every agent writes exactly the `PTM_OUT` file its five prompt lines name, with
`"round": <PTM_ROUND>`, and runs `ptm_run.py check <kind> <file>` until it prints `valid`. Round
files are never reused: a step that starts again on an item numbers its rounds after the highest
round already in its folder.

| File | Writer (task) | Kind | Shape |
|---|---|---|---|
| `diagnosis/T<k>/r<n>.json` | `ptm-evaluator` (diagnose-red) | `diagnosis` | `{round, test, verdict: CODE_DEFECT \| TEST_DEFECT, fix_within_contract: bool, spec_source, evidence, fix?}`; `fix` is required, non-empty, for a TEST_DEFECT fixable within the contract and absent for a CODE_DEFECT |
| `bindings/T<k>/r<n>.json` | `ptm-evaluator` (bind-kills) | `bindings` | `{round, test, kills: [{index, gremlins: [ids]} \| {index, gremlins: [], not_generated: reason}]}`; one entry per index the script left unbound; every id is one of its kill's recorded candidates, state `comparison.candidates["T<k>#<index>"]` (D11) |
| `triage/<item>/r<n>.json` | `ptm-evaluator` (triage-survivor) | `triage` | `{round, mutant, for_test?, verdict: equivalent \| unspecified \| missing_behaviour \| weak_assertion, behaviour, test?, reason}`; `for_test` is the `T<k>` of a `<gremlin>@T<k>` item; `weak_assertion` names `test` |
| `design/<item>/r<n>.json` | `ptm-author` (write-design) | `design` | `new_test`: `{round, mutant, action, behaviour, title, seam, given, when, then, anti_gaming, test_file, test_name, in_process, tier: every_change \| checkpoint, parallel: {resources?, isolation, serial_with?}, killed_by}`; `strengthen`: `{round, mutant, action, strengthen: <test id>, added_then, killed_by}` |
| `checks/<item>/r<n>.json` | `ptm-evaluator` (check-test) | `check` | pass 1's check shape: `{round, test, test_file_sha256, verdict: MATCH \| MISMATCH, findings?}`; `test` is the checked test's id |
| `<any>/r<n>.audit.json` | `ptm-auditor` | `audit`, or `check-audit` for a check | pass 1's audit shape: `{round, target_sha256, verdict: CLEAN \| ISSUES, findings?}`; a finding is `{id, severity: critical \| major \| minor, issue, evidence}`, plus `target: test \| check` in a check's audit |

`ISSUES` exactly when a finding is critical or major; only critical and major findings start a
new round. A new test must use a pytest file name, a node no test of the run has, and a file
holding fewer than 10 tests of the run.

## Run state

`state.json` (only `ptm_run.py` writes it) holds the design's keys plus D3, D6, `improvement_scope` (D19) and `spec_amendments` (D20) below;
`contract.json` is the pass-1 contract plus `source_sha256` and `added_tests` (each accepted new
test, with `added_by` naming its IMPROVEMENT item); an accepted `strengthen` extends that test's
`then`. `cc_contract.md` holds one `FIX-T<k>` phase per fixed test and one `IMPROVE-<item>` phase
per designed improvement, each with its exit gate (`green-check`, `prove`). FINAL writes
`mutants-final.json` beside the last accepted `mutants.json`, and `report.json`. A run under the
scope `all` that stops on spec gaps writes `spec_gaps.json` (D20).

## Deltas from the approved design

- **D1. Baseline checkpoint record.** One `runs/checkpoint-<n>.json` per BASELINE pass, not one
  `per_test` and one `suite` record:
  `{"kind": "baseline", "repeats": 3, "tests": {"T1": {"outcomes": ["passed", "passed", "passed"], "suite": "passed", "verdict": "green"}}}`.
  `outcomes` is empty for a test the INCREMENTAL selection did not rerun; the suite runs every
  contract test. The record adds `reused_runs` (per test whose runs were reused instead of run: the
  file they came from, `evidence/green/T<k>.json` in BASELINE or `runs/checkpoint-pending.json`),
  `order` (`{"plugin": "randomly" | null, "suite_seed", "copy_seeds": [3 seeds]}`, nulls without
  pytest-randomly) and `slowest_case` (`{"test", "seconds"}`: the largest case time in `suite.xml`,
  to compare with the project's own pytest timeout, which ptm never changes).
- **D2. INIT defect.** A defect found by the INIT gate (a stub still `raise NotImplementedError`,
  a changed signature, a missing symbol) is `{"test", "stub", "observed", "expected"}`: no agent
  diagnosed it, so it has no `spec_source` or `diagnosis`. A defect found by DIAGNOSIS has the
  design's shape `{"test", "spec_source", "observed", "expected", "diagnosis"}`.
- **D3. Added state keys.** `testpaths` (the test roots pytest itself resolved at INIT),
  `deps` (per test, the project files its green result depends on), `checkpoint` (the last
  baseline record's number), `diagnose` (the non-green tests DIAGNOSIS works through), `step`
  (the DIAGNOSIS step of the item: `diagnose`, `fix` or `check`), `round_base` (the first round of
  the item's current step: round files are never reused, and a cap counts the rounds since
  `round_base`) and `code_defects` (the CODE_DEFECT entries of the DIAGNOSIS pass in progress,
  moved to `defects.json` when the pass ends), and per fixed test `fixes[T].rounds`, its fix rounds
  over every DIAGNOSIS pass: CHECK_CAP bounds them per test, never per pass. `checkpoint_order`
  (`{"plugin": "randomly" | null, "seed"}`, probed once per run; the seed is the first 8 hex digits
  of `contract_sha256`: the suite and INIT's run use it, copy n of a test seed + n) and
  `suite_limit_hit` (the limit, in seconds, a suite checkpoint passed; the next limit is at least
  2.5 times it; cleared after a suite that completes) and `suite_batches` (what the last suite
  checkpoint's batch count N was sized from, read on the machine just before that suite started:
  `{"batches": N, "cpus", "busy_cpus" (null where the load cannot be read), "free_memory" (null where
  unmeasurable), "memory_per_worker", "parallel_safe", "serial"}`; written each checkpoint, never read
  back, so a run folder without it still advances). N = max(1, min(parallel-safe tests, CPUs, free
  memory // memory per worker, idle CPUs)), never under D22's floor, at most W // 2 beside the per-test runs; the parallel-safe
  tests (ptm_gremlins' `safe-*` groups) run round-robin in N concurrent processes, each given every
  contract test file and its own nodes, its data in `measure/suite/<k>`, and the serial tests alone in
  one more after them; the suite's coverage times it and attributes nothing (D23). Only this count reads the
  CPU load: the per-test pool W and the Gremlins workers are sized from CPUs and memory alone.
- **D5. A pardoned bound gremlin.** COMPARISON's result for a kill bound to a `pardoned` gremlin is
  `INCONCLUSIVE`, like `timeout` and `invalid`: a pardon is reported, never counted as met, and is
  no IMPROVEMENT item. State `comparison` holds `bound` (`T<k>#<index>` -> `{gremlins, bound_by,
  not_generated?}`), `pending` (the tests whose kills the pair binds) and `candidates` (D11); `improvement_items` holds
  the IMPROVEMENT item ids in order.
- **D6. Mutation state.** `mutation` (`{done: [group keys]}` while MUTATION runs), `mutation_code`
  (the code digest the kill-log stores belong to), `purge_pending` (an interruption happened: purge
  the cache's `error` entries before the next session, owner decision C4) and `session_running`
  (`{group, session}`, set before a session starts and cleared when its exit is recorded, owner
  decision C2). `mutants.json` rows also keep `groups`: per group key, that group's `class`,
  `killed_by`, `infra_in` and `covering`. Kill logs live in `gremlins/killlog/<group key>/<id>.json`
  with `selected` (owner decision C1), and each group's classes in `gremlins/classes-<group>.json`.
  `plain_seconds` (per test id: its slowest of the REPEATS plain pytest processes, start-up
  included, written by every per-test run: checkpoints, IMPROVEMENT's selection and the
  green-check and improve-check gates) sizes each session's limits: per mutant 2.5 x the selection's
  plain seconds, at least 30 s; for the coverage pre-scan 2.5 x its case seconds in the last
  `suite.xml`, at least 120 s, and at least the mutant limit when a selected test has no case there;
  both at most Gremlins' 86,400 s. A selection with a test that has no `plain_seconds` is refused
  before any session starts (MUTATION returns to BASELINE, whose INCREMENTAL selection treats such a
  test as stale). `test_order` (`{plugin: "randomly", seed}` when the project's pytest loads
  pytest-randomly, else `{plugin: null, seed: null}`; the seed is the first 8 hex digits of the
  code digest) is recorded when a MUTATION pass starts and pins every session of that pass
  (`--randomly-seed=<seed>`, or `-p no:randomly`). Each session's output streams into
  `gremlins/session-<n>.out`, kept whatever its end; a session with no progress (no kill log, no
  output, no `gremlins/killlog/<group>/.heartbeat` touch by any finished test) for twice its mutant
  limit is cut, its process tree killed and the cut noted at the end of that file; a session still
  running `KILL_WAIT_SECONDS` (60) after that kill blocks the run, its `blocked` naming the process
  and what the kill reported, since a rerun beside it would share its files and cache. Verdicts
  Gremlins finished in its pool are served from its cache on the rerun; a cut during its serial
  confirmation phase loses the timeouts confirmed there, which the rerun repeats (an upstream
  pytest-gremlins change would be needed to keep them).
- **D7. A skipped Gremlins session.** When Gremlins skips mutation testing because an unmutated
  test fails under it, the run returns to BASELINE (design §2.4) and the skip also counts as a
  refused attempt toward FAILURE_CAP (item `MUTATION`), so a test that fails only under Gremlins
  cannot loop the run forever. Gremlins' output of that session is kept in
  `gremlins/session-<n>.out` for the diagnosis.
- **D8. Improvement and final state.** `improvement` maps each settled or current item to its
  record: `triage` and `verdict` (the audited triage), `reason` (a closing verdict's), `design`,
  `test` (the new or strengthened test id), `fix_rounds` (CHECK_CAP counts them), `findings`,
  `assertions` (a strengthened test's count before), `proof` (`{session, group}` of the proving
  session, whose rows are `gremlins/classes-<group>-session-<n>.json`) and `verdict_after`
  (`accepted`). An item killed by an earlier accepted test closes with verdict
  `killed_before_its_turn`. FINAL keeps `step` (`checkpoint`, `sessions`) and `final_done` (the
  groups classified again, in `gremlins/classes-final-<group>.json`).
- **D9. FINAL's records.** FINAL's checkpoint is `runs/checkpoint-<n>.json` with kind `final`;
  state `baseline_checkpoint` names the last BASELINE record. `report.json` carries both, as
  `baseline` and `final_checkpoint`. A red final checkpoint and a skipped final session are refused
  attempts (item `FINAL`). `regressed` also lists an accepted improvement whose test no longer
  kills its gremlin, and only items whose gremlin is in the final table are reported as settled.
  IMPROVEMENT's `select` step reruns the INCREMENTAL selection after an accepted test. An
  optional field written as `null` is read as absent. State `final_sessions` lists FINAL's session
  numbers. A MUTATION pass on changed code voids `improvement` and `improvement_items`.
- **D10. Proving and log checks.** A proof is always a fresh execution: its targeted session (D14)
  runs without the Gremlins cache, and under `--full` `prove` deletes the targets from the cache
  before the group's full session. A cached row's kill log counts when every node it selected is one of the
  group's nodes (a gremlin's own selection is its covering subset, F17); a fresh row's log must
  have selected exactly the row's `selected_tests` (owner decision C1). Merged classes: pardoned,
  then killed, then invalid, then timeout, then survived.
- **D11. Kill candidates on reached lines.** A kill's candidates are the gremlins with its
  operator on a line of the stub symbol's AST span, or on a statement the test's own execution
  reached in its current isolated measurement (D23); a test with none takes every gremlin with
  the kill's operator. A gremlin's line counts by the first line of its innermost statement, the line
  coverage records; coverage's own contexts also hold a multi-line statement's continuation
  lines, so they are mapped the same way. The script binds alone when exactly one candidate's description matches
  (C3); zero or several matches go to the pair. State `comparison.candidates` maps
  `T<k>#<index>` to the candidate ids in table order: the pair reads it and `check bindings`
  enforces it. State `coverage` is `{checkpoint, code_sha256, sha256}`: the code digest taken
  before the last checkpoint's suite (`null` when the code changed while it ran) and the digest
  of the `coverage.json` it wrote. COMPARISON refuses (FAILURE_CAP) when that code is not the code
  MUTATION ran on or the report changed since. Why: in live run split-bill-1 (2026-12-08) the
  builder implemented the stub as a thin function over private helpers in the same file; 14 of 15
  gremlins lay outside the stub's span, and 121 of 132 expected kills were reported
  `NOT_GENERATED` although the stated test killed the mutant.
- **D12. Unmutated lines.** `report.json` adds `unmutated_lines`: `[{file, line, source}]`, sorted
  by file and line, one entry per production statement (by its first line) that some run test's
  own execution reached while it ran (its test-time lines only: a `def` line run at import is no
  evidence, the human's "Code: test-time lines only", 2026-12-15; deps keep import- and
  collection-time lines, D23) in the final checkpoint and that no gremlin of the final table sits on,
  whatever its class; `source` is that line's text, stripped. It is read from the final
  checkpoint's coverage of the INIT code only; its content never blocks the run, but coverage
  that cannot be tied to that code is a refused attempt (item `FINAL`) like D11, never a guess.
  The printed summary lists each entry as `Unmutated <file>:<line>: <source>`. Why: Gremlins
  1.15.1 has no operator for some guards; in live run split-bill-1 (2026-12-08) the
  `type(value) is not int` guard of spec rule 6 got no mutation proof and the report did not say so.
- **D4. A DIAGNOSIS defect's `expected`.** The diagnosis shape has no expected-value field, so
  `expected` repeats the diagnosis's quoted `spec_source`.
- **D13. Evidence records; only the script runs code.** No agent runs pytest, pytest-gremlins or a
  copy of the code; each reads what the script recorded. A gate run writes a record under
  `evidence/` with the digests it was taken on, the selected tests and mutants, the outcome,
  errors, failure text, workers and seconds, and every later `advance`, `green-check`,
  `improve-check` or `prove` reads it while its digests still equal the files now. Where the platform
  cannot measure free memory (macOS), workers follow the CPUs alone with a printed notice, and the
  green record and the `checkpoint` line of `evidence/runs.jsonl` say so with `memory_measured`
  false; the prove record and MUTATION's sessions do not record it (ptm_improve.py, ptm_mutation.py):
  - `evidence/green/T<k>.json` (`green-check` of a FIX phase, `improve-check` of an IMPROVE phase):
    digests `test_file`, `entry` (the test's contract entry), `deps` (its dependency key), `support`
    (every non-test `.py` file under the test's folder, which a new import may use), `code`
    (the production-code digest), `assertions_before`; `outcomes`, `output`, `outcome`, `order`
    (`{"plugin", "copy_seeds"}`), `memory_measured`. A BASELINE checkpoint uses a passing record's outcomes instead of
    running the test while every digest but `assertions_before` and the `order` equal those now and
    the test has plain seconds.
  - `runs/checkpoint-pending.json`: a refused checkpoint's finished runs, `{"kind", "tests": {T<k>:
    {"digests", "order", "outcomes", "output"}}}`, used by the next checkpoint on the same digests
    and order, deleted once a checkpoint record is written.
  - `evidence/prove/<item>.json`: the green digests plus `mutants` (`mutants.json`) and
    `group_tests` (every test digest of the proving group); `mutants` (the targets), `kept` (the rows merged), `selected` (its nodes),
    `session`, `proof`, `outcome`.
  - A run that could not execute is never recorded. Every run and reuse is a line of
    `evidence/runs.jsonl` (`kind`, `item`, `ran`, `why`, `seconds`; a `checkpoint` line adds `workers`
    and `memory_measured`). `ptm_run.py --full <command>`
    reuses no record and narrows no selection.
  - A non-green test's entry in `runs/checkpoint-<n>.json` adds `output`, its first failure text
    (from its own runs; a test that fails only in the suite has its text in the record's
    `suite_failures[<test id>]` instead),
    which `diagnose-red` and its audit read instead of running the test.
  - The exit gate of `IMPROVE-<item>` is `improve-check <item>`: green REPEATS times on the real
    code, the production code unchanged, a strengthened test keeping its assertions. The one
    Gremlins proof runs afterwards in `advance` (`prove`). Owner decision 1 (2026-12-08):
    code-commander accepts the runner's valid record; re-executing its gate checks the record.
- **D14. The targeted proof session.** pytest-gremlins 1.15.1 cannot select single gremlins (its
  options select operators, target files and excluded globs only), and a gremlin id is a per-file
  counter over every operator, so a proof mutates whole target files: the files that hold the
  item's gremlin and, for a strengthened test, every gremlin it killed before. It selects only the
  proving test and the targets' covering tests of the last accepted table (the whole group when a
  covering set is unknown: an out-of-process group, owner decision 2), runs without the Gremlins
  cache (whose key names test files, not nodes) and in its own store
  `gremlins/killlog/<group>-targeted`. It keeps the targets' rows and every row the proving test
  now covers whose earlier covering tests were all selected; `accept` merges only those rows into
  `mutants.json`, cell by cell, so every merged row is the row a full session would give. Proofs
  are not batched across items (spec user story 23): IMPROVEMENT keeps one item at a time, so at
  most one written fix ever waits for its proof; FINAL's one session per group is where every
  changed row is proven together. A proof records `covers`, every mutated row the proving test ran;
  before an item opens whose gremlin an accepted proof covered but could not keep, the item is
  rechecked in one targeted session over its earlier covering tests and the accepted tests.
- **D15. The affected set.** `depmap.json`, written at every suite checkpoint, holds per test its
  dependency files with their digests then, the production lines its own execution ran, whether it
  runs in process, and `production` (every production file's digest then); `snapshots/<sha>` keeps
  each mapped file's text. A green test whose dependency key changed reruns only when the change
  can affect it (`ptm_affected.py`): anything in its test file but the other contract tests in it
  changed (its function, a fixture or helper whatever its name, a module-level line), or its test
  cannot be found by name;
  a non-production file it depends on changed; a production function whose lines it ran changed;
  it runs out of process; or its lines are unmeasured (a test made green by a fix or an accepted
  improvement, until the next checkpoint). A production change outside every function body (an
  import, a module-level or class-level statement, a file added or removed) makes every test
  stale: the map cannot see who reads it (owner decision 2). FINAL's checkpoint reruns only when a
  test is stale or unmeasured; otherwise it writes `checkpoint-<n>.json` with `"reused": true`.
  Each classified row stamps `tests_sha`, per covering test a digest of its test file without its
  sibling tests plus every other file it depends on; FINAL reuses every accepted row whose
  covering tests' digests are unchanged and that no test newly covers, and reruns the rest in one
  targeted session per group (D14's rules) over every test that covers them before or now. A
  group with no row for some mutant (one an accepted test created) gets its full session.
  `--full` reruns every test and every row in the group's full session.
- **D16. Concurrent sessions.** MUTATION and FINAL start every pending group's session in one
  `advance`: every safe group and at most one serial group per wave, launched in group order one
  second apart. A lone session takes the budget of `workers_for`; in a wave of several, each serial
  group gets 1 worker and the safe groups share the rest. pytest-gremlins 1.15.1 writes its report
  and cache under the rootdir, so the run's first group runs in the project and every other group
  in its own mirror `gremlins/mirror/<group>`, re-copied before each session (version control,
  run folders, caches, virtual environments and `.env` files excluded). Gremlins hashes a file's
  absolute path into its gremlin ids, so a mirror's rows are renamed to the project's ids, and a
  session refuses when that rule does not reproduce Gremlins' own ids or when it mutated files
  outside its root. The project group is pinned in state `project_group` at the run's first
  session. No mirror is used, and every group runs in the project one at a time, when the project
  interpreter's own import path reaches into the project (an editable install, a PYTHONPATH entry):
  a mirror's tests would import the project's code. One `session_running` marker covers the
  batch (`group` lists its groups); a finished session is classified even when another in its
  batch was interrupted, and the next `advance` reruns only the unfinished groups.
- **D17. The run's account.** Every checkpoint, gate, proof, session and FINAL group writes a line
  to `evidence/runs.jsonl` with its `phase`. `report.json` adds `runs`: `by_phase` (`tests_run`,
  `reused`, `sessions`, `seconds`) and `sessions` (each with `phase`, `group`, `session`, `workers`,
  `tests`, `targets`, `targeted`, `seconds`). A session's line also has `limit`, `coverage_limit`,
  `idle_limit`, `limit_capped`, `prescan` (`used`, `disabled` when Gremlins disabled its pre-scan,
  `off` for an out-of-process group) and `test_order`.
- **D18. A deploy-testing-forces contract.** INIT accepts `schema` `lean-tests/1` beside
  `testing-forces/1` (P1). Its `test_deps` (`{package: exact version}`) must pin `hypothesis` and
  must each import in the project's interpreter at that version, or INIT refuses (P7). Its tests
  carry `risk` and no `expected_kills`, so COMPARISON has nothing to bind. IMPROVEMENT is
  risk-scoped (P3; under the default scope `risk`, D19), failing closed: a survivor is an item unless every covering test is known to be
  below high (`risk` `medium` or `low`; any other value, none, and pass 2's own added tests count
  as high) and its coverage is fully known (empty, unknown, or partly unknown after the group merge,
  `covering_note`, keeps it an item); the others go to `report.json` `out_of_scope_survivors`. On any contract `report.json` adds `tests_without_kills`: the run's
  tests in no final mutant's `killed_by`, evidence only, never a deletion (P4). Gremlins mirrors
  never copy `.lean_tests` or `.hypothesis` (P8).
- **D19. The improvement scope.** `init` takes `--improvement-scope {risk,all}` (default `risk`;
  any other value is a usage error, exit 2, and no run folder is made) and writes it to state
  `improvement_scope` on both schemas. Only `init` writes it: `init_gate`, `resume` and MUTATION
  reruns keep it, and no command switches an existing run's scope; a new scope needs a new run.
  `risk` is D18's rule. Under `all` every `survived` mutant is an IMPROVEMENT item whatever the
  risk of the tests that cover it, the MISSED kills as before and in the same order, and
  `out_of_scope_survivors` is `[]` by construction. On a `testing-forces/1` contract both scopes
  give the same items. A state without the key (a run folder made before D19) reads as `risk`; a
  present value outside `risk` and `all` refuses COMPARISON and FINAL, never read as `risk`.
  `report.json` adds `improvement_scope` and `closed_unspecified`: the `closed` entries whose
  verdict is `unspecified`, `[{item, verdict, reason}]`, each a spec gap for the human to settle
  (coordinator ruling D2, 2026-12-14); it is always `[]` under `all` (D20). `out_of_scope_survivors` stays in the report under both
  scopes. The summary prints `Improvement scope: <scope>; out-of-scope survivors: <list>.` and
  `Closed as unspecified: <count> ...`. Triage, the caps and COMPARISON's bindings are the same
  under both scopes; its closing verdicts are `equivalent` and `unspecified` under `risk`, and
  under `all` only `equivalent` closes (D20). Timeout, invalid and pardoned mutants are never
  items under either.
- **D20. Spec gaps under the scope `all`.** The human's ruling of 2026-12-14: under the bar "fix
  all mutants", closing a surviving mutant as `unspecified` would defeat the purpose of the
  mutant. It supersedes D19's ruling D2 for `all` only; `risk`, and a state without
  `improvement_scope` (read as `risk`), keep D19 unchanged. Under `all`:
  - An audited `unspecified` triage records `triage`, `verdict` and `reason` as before (no new
    verdict, no marker), and the item is an open spec gap, never settled: `advance` announces
    `<item> is a spec gap (unspecified)` and moves to the next item. A record of that shape the
    code before D20 wrote is an open gap too.
  - The pass goes on through every item. Where it would start FINAL with at least one open gap,
    it writes `spec_gaps.json`, `{"spec": <contract component.spec as named>, "spec_sha256",
    "gaps": [{"item", "mutant": {"id", "file", "line", "operator", "description"}, "behaviour",
    "reason", "triage"}]}` (gaps in `improvement_items` order; `mutant` is the row of
    `mutants.json`; `behaviour` and `reason` come from the audited triage file, `triage` is its
    run-relative path), and sets phase `WAITING_SPEC` (item, step none, round 0). `status`
    lists every gap and says to report them to the human and stop; `advance` refuses.
  - The spec digest is the sha256 of the spec file's bytes with CRLF read as LF; the path is
    `component.spec`, resolved against the project when relative. A contract without
    `component.spec`, or a spec file missing at the stop, blocks the run: no amendment could ever
    be detected.
  - `resume` in WAITING_SPEC refuses, with `state.json` unchanged and no refusal counted, when the
    spec is missing or its digest equals `spec_gaps.json` `spec_sha256`. On a changed digest it
    drops the records of exactly the listed items, appends `{"from", "to", "items"}` to state
    `spec_amendments` (an optional list), and returns to IMPROVEMENT with no item. The next
    `advance` reopens those items through the usual item loop (an item killed meanwhile becomes
    `killed_before_its_turn`), each with a fresh triage numbered after its old rounds. A gap still
    `unspecified` stops the run again with the new digest. Pass 1's contract is never re-read.
  - FINAL, after its code-digest check, sends a run with an open gap back to the item loop, which
    stops at WAITING_SPEC: FINAL never writes `report.json` with an open gap.
  - `report.json` adds `spec_amendments` (state's list, `[]` when none, under both scopes) and the
    summary prints `Spec amendments: <n>.`
  - Acceptance test change: `test_ptm_lean.py::test_a_lean_run_under_scope_all_improves_and_reports_every_survivor`
    pinned ruling D2 under `all` (one `unspecified` closure reaching DONE). It now closes every
    item `equivalent` and asserts `closed_unspecified == []`, on the human's ruling above. The
    human signed off this change of an acceptance test: "Yes, change it" (2026-12-14), the
    human's reply to the coordinator's question whether the stricter rule may change that test.
  - Known limits: a gap whose gremlin a later item's accepted test kills in the same pass is still
    listed at the stop (the resumed loop closes it as `killed_before_its_turn`, but the resume
    still needs a spec edit); an amendment that contradicts the code makes the designed test red
    until a cap blocks the run (a builder matter); FINAL's checkpoint reruns existing tests only
    on file changes, so an amendment is not re-checked against them.
- **D21. Batched suite attribution.** Each test's `deps`, `lines_by_test` and reached lines must be the
  same for every suite batch count N, N = 1 included, so never depend on the CPU load (human ruling "No,
  then B. Never sequential!!! Always in batch", 2026-12-15). They feed rerun selection, `run_digests`,
  green-record reuse and D15 depmap staleness. D23 meets this by measuring each test in its own process;
  the suite's coverage feeds no attribution, and the suite no longer loads `ptm_imports` (review_4 M2).
  Ledger D21-R1 (code run once per process on first use counted for the first test of each batch) is
  closed by D23.
- **D22. The batch floor.** Two or more parallel-safe tests always run in at least two suite batches: a
  busy machine (or little free memory) reduces N linearly with the idle CPUs, down to 2, never to 1; N is 1
  only for a single parallel-safe test, and for none (the serial tests' own process). A CPU counter that
  cannot be read stays a counted refusal (human ruling "a busy machine should not drop batch to 1. It
  should reduce it linearly but not have the default to 1", 2026-12-15).
- **D23. Per-test isolated attribution.** Approved by the human on 2026-12-15 (card choices on audit 3:
  "Build the subset (Recommended)", batch split "Round-robin by test (Recommended)", unmeasured tests in
  COMPARISON "Widen candidates (Recommended)", import- and collection-time lines in deps "Accept
  (Recommended)"; and "I approve the 11 proposed acceptance-test changes, subject to the following four
  corrections."). Copy 1 of each test's REPEATS runs under `coverage run` with the static context
  `PTM_TEST_<sha256(test_file::test_name)>` and its own data file `measure/staging/.coverage.<sha>`, with the
  `ptm_contexts` and `ptm_imports` plugins: a test's lines carry the label `PTM_TEST_<sha>|<node>` while it
  runs, and the bare `PTM_TEST_<sha>` while a module executes (collection, or an import inside the test
  body), so import-time lines are the test's for deps but never test-time lines (`unmutated_lines`, D12).
  Copy-1 outcome classes (the human's ruling, SESSION_RULINGS §9, "Keep the existing JUnit outcome semantics
  unchanged"): any recorded junit outcome (failed, error, skipped, or a missing node) is the test's
  verdict and publishes nothing; no junit outcome at all (a crash, no junit report, a launch failure, a
  timeout) is an `EnvironmentFailure`, a refused attempt; a passing copy whose data file is missing,
  unreadable, not a coverage database or holding only another context's lines is an `EnvironmentFailure`,
  the checkpoint stays pending (its finished runs kept) and the passing verdict is unchanged. A valid data
  file with no context at all is a measurement that ran no in-scope line: it publishes, and the test's
  lines are empty, never null (audit 3 §(d)2). Only a passing copy publishes. A valid one is published to `measure/per-test/.coverage.<sha>` with
  `<sha>.json`, `{node, files: {rel: sha256}, lines}` over the test file, its conftests, its support
  modules, its recorded dependency files and every production file. It is current while every file named
  has that digest; a test made green outside a checkpoint keeps its lines only when the record names every
  dependency file it has now. Every
  checkpoint combines the current artifacts of every contract test, not only those it ran, with
  `coverage combine --keep` over the files named one by one, into `coverage.json` (`{"files": {}}`
  when there are none), which also lists the contexts it combined (`ptm_measured`). A line is a test's when its label's static part is the test's context, import-
  and collection-time lines included. A test with no current artifact has `lines` null and its deps
  widened (its previous deps, else the default); COMPARISON gives it every gremlin with the kill's
  operator and FINAL counts it as covering every mutant if it runs in process; `report.json`'s
  `unmeasured_tests` lists such tests in id order. `plain_seconds` is the slowest of copies 2 and 3,
  never the measured copy. `PTM_SUITE_NODES` is set only in suite processes. The suite runs under
  coverage for timing only: its data stays in `measure/suite/<k>` (N = 1: the run folder's
  `coverage.data`, removed when the session fails) and is never combined.
