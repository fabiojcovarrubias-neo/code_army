# proving-tests-with-mutants: file formats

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

`state.json` (only `ptm_run.py` writes it) holds the design's keys plus D3 and D6 below;
`contract.json` is the pass-1 contract plus `source_sha256` and `added_tests` (each accepted new
test, with `added_by` naming its IMPROVEMENT item); an accepted `strengthen` extends that test's
`then`. `cc_contract.md` holds one `FIX-T<k>` phase per fixed test and one `IMPROVE-<item>` phase
per designed improvement, each with its exit gate (`green-check`, `prove`). FINAL writes
`mutants-final.json` beside the last accepted `mutants.json`, and `report.json`.

## Deltas from the approved design

- **D1. Baseline checkpoint record.** One `runs/checkpoint-<n>.json` per BASELINE pass, not one
  `per_test` and one `suite` record:
  `{"kind": "baseline", "repeats": 3, "tests": {"T1": {"outcomes": ["passed", "passed", "passed"], "suite": "passed", "verdict": "green"}}}`.
  `outcomes` is empty for a test the INCREMENTAL selection did not rerun; `suite` is `missing` for
  a test the per-test runs did not collect (it is kept out of the suite run).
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
  over every DIAGNOSIS pass: CHECK_CAP bounds them per test, never per pass.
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
- **D10. Proving and log checks.** `prove` deletes the item's gremlin from the Gremlins cache before
  its session, so the proof is always a fresh execution even when an earlier `prove` already ran
  the same files. A cached row's kill log counts when every node it selected is one of the
  group's nodes (a gremlin's own selection is its covering subset, F17); a fresh row's log must
  have selected exactly the row's `selected_tests` (owner decision C1). Merged classes: pardoned,
  then killed, then invalid, then timeout, then survived.
- **D11. Kill candidates on reached lines.** A kill's candidates are the gremlins with its
  operator on a line of the stub symbol's AST span, or on a statement the test's own execution
  reached in the last checkpoint (its node-id coverage contexts; a parametrized case counts for
  its base node). A gremlin's line counts by the first line of its innermost statement, the line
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
  own execution reached in the final checkpoint and that no gremlin of the final table sits on,
  whatever its class; `source` is that line's text, stripped. It is read from the final
  checkpoint's coverage of the INIT code only; its content never blocks the run, but coverage
  that cannot be tied to that code is a refused attempt (item `FINAL`) like D11, never a guess.
  The printed summary lists each entry as `Unmutated <file>:<line>: <source>`. Why: Gremlins
  1.15.1 has no operator for some guards; in live run split-bill-1 (2026-12-08) the
  `type(value) is not int` guard of spec rule 6 got no mutation proof and the report did not say so.
- **D4. A DIAGNOSIS defect's `expected`.** The diagnosis shape has no expected-value field, so
  `expected` repeats the diagnosis's quoted `spec_source`.
