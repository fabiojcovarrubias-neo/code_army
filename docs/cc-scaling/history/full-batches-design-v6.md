> The design behind code/ptm-full-batches-*.patch. Given up after its audits; kept to explain the code.

# Design, step 1 (version 6, after the drift check of 26 December and two audits): the largest batches the processors allow

Requirement (the owner, 25 December 2026): the batch rule (batches as large as the processors allow, one after another, everything inside a batch at once) Only tests that truly conflict are kept apart, and only from
each other. No check may get weaker: every mutant's class and killers must equal those of the one-at-a-time run, and a
mutant that only runs out of time from crowding is not killed.

Rule changed by the owner, 26 December 2026: after an audit, mutation tests that share a resource can run in the full batches, and
by choosing on the card the option that includes finished contracts, each opened again for this confirmation alone. The card rests the answer on three safeguards: the audit of each test's confirmation, a
first run of the test's copies together on the real code, and a comparison with the recorded results before any merge.
It relaxes section 4 of the approved design (`design_approved_r3.md`, 8 December): "a test is mutant-parallel-safe only when
`forces.parallel` exists, `resources` is empty and `serial_with` is empty". The same
answer changes the clauses that follow from that sentence: the approved design's 2.2 and "Running tests" ("a test's own
copies never overlap"; isolation `none` with a resource "runs alone"); the final-gate rule of the testing-forces schema and
the `test_contract.json` rule of the deploy-testing-forces schema that repeat it; the BASELINE row of execute-testing-forces'
SKILL.md. New beside them: the setting PTM_WORKERS in section 4's formula for W, two fields in D17's session line, and
the entry rule, drift check and later rounds of `amend-parallel`. 2.4 changes for
pytest-timeout's own exception only (D5). Everything else stays as written, D10, D16 and D22 of
execute-testing-forces included, and no older test changes.

Base: local main 28a27368, branch claude/ptm-full-batches in <WORK>/cc-scaling-vm. Skills under `.claude/skills/`.

## Facts
- pytest-gremlins 1.15.1 starts one new pytest process per mutant (`parallel/pool.py` `_run_gremlin_test`). Workers
  of a session share the project copy, home and temporary folder, inherited environment and ports; never a process.
- `ptm_gremlins.group_key` calls a test serial when it lists any resource. The lean schema has evaluators list process
  globals, caches, files and ports alike, and the projection adds the resources of every seam the test's stubs sit at.
- None of the recorded launcher, b3-a, return-rules and wc2 tests reaches another process (evaluator, from the code).

## D1. Name the conflict instead of guessing it
`forces.parallel.cross_process`: a list, a subset of `resources`: those that one pytest process running this
contract's tests could change, hold or observe while another such process runs in the same project folder, as the same
user, at the same time. Judged per test over the union of its own and its seams' resources: one reached only through
an argument counts as what this test passes in. A fixed default the code could fall back to when wrong counts, unless
the test points that default itself into its own folder: a mutant may ignore the argument. The evidence cites where. `[]` is an audited claim that also says two things, each
with its evidence. The test or its fixtures, never the code under test, restore every piece of process state it changes,
or leave it unable to affect another test (an audit hook that is switched off), even when that code fails or is mutated:
it now shares a pytest process with more tests. And no time limit inside the test can end it merely because every
processor is busy: the evidence gives the limit and the test's measured seconds alone.
- `group_key`: `safe-*` when the setting is determined, `serial_with` is empty and either `resources` is empty or
  `cross_process` is present and empty with an isolation other than `own_process`; else `serial-*`. The group names do not change, so mirrors, kill logs, caches
  and `mutants.json` keep their meaning.
- `serial-*` sessions keep one worker and run beside the full-width session. This is D4's safe rule: resource names are
  free text (part 01 gives the environment four names), so unjudged tests cannot be compared by name; they share the
  one-worker session. Splitting it by resource name waits until a real cross-process test exists.
- Red checks: `tf_tests_phase._runs_alone` lets a test with `cross_process: []` run beside others.
- The control of a wrong claim: `state_free` is also true for a test with resources and `cross_process: []` (not
  `own_process`), so BASELINE runs its copies at once and turns red or flaky before any mutant runs. Overlapping
  processes do not prove that the tests in them ever met, so the meeting is made, not measured. For a judged test
  (resources, `cross_process: []`, copies the schedule lets overlap) copy 3 is a pair: one runner item, `ptm_meet.py`,
  starts two pytest processes of that test in the same order. Before each case's setup and again before its teardown
  each process waits for the other, so whatever one holds during the case, the other meets. The copy's report is the
  first process's when both passed, the failing one's when one failed, and none when a wait ran out: that copy could
  not run, which is an environment failure and never a green. As one item it cannot starve the pool, needs no rerun,
  and holds for BASELINE, `green_once` and every checkpoint. It uses one process more than its slot, at any limit.
- `--basetemp`: with pytest-gremlins 1.15.1 parallel mutants that share a `--basetemp` folder can delete each other's
  files, a false kill (fixed in 1.19.0, #1319). INIT asks the project's own pytest for
  its effective `basetemp`, where it already asks for the test roots, so every configuration file, option variable and
  conftest counts. When it is set, a run reads every judged test as
  reachable through that folder (`cross_process` = its resources): serial group, no overlapping copies, with a notice.
- In the suite the `serial-*` tests still run after the batches, on purpose: the suite only times them.

## D2. The processor limit is a setting
`PTM_WORKERS`: a whole number of at least 1, the most test processes at once; read once, in `tf_tests_phase`, and applied
by `size_workers`, so it binds red checks, baseline copies, suite batches, Gremlins workers and pre-scan shards. Unset:
every processor. Never more than the machine has. Anything else is refused. Two written rules may pass a
very low limit (D1's pair is the third case) and stay as they are: D22's floor of two suite batches (the owner: a busy machine makes a batch smaller, never a single test) and D16's waves, every safe group and at most one serial group, one worker each at least. So a limit or free
memory of one or two workers can start up to three sessions, as before this change. User story 15 (never oversubscribe)
points the other way; D16 is the exact rule and wins until the owner changes it. With three or more workers nothing passes W.

## D3. A full batch, checked
A wave uses W = min(limit, free memory // memory per worker) workers in all. When memory makes a batch smaller than the
limit and the jobs allow, a notice says "<W> of <wanted>", and the session's or checkpoint's line in
`evidence/runs.jsonl` carries `limit_workers` and `limited_by: "memory"` (the coordinator asked for the log).

## D4. New contracts carry the answer; finished ones can gain it
- A missing answer is valid everywhere: the test then runs as the written rules said before this change, one worker. An
  answer that names a resource the test does not list is refused. It is a scheduling field: left out of an entry when
  absent, so old entries keep their digests.
- The slow default never stays hidden. Where tests are scheduled (red checks of the final gate, baseline, mutation) a
  notice names the tests that run alone because nobody answered, and `report.json` counts them.
- The briefs always ask for the answer on rows being written, and the auditors report a missing answer in a new
  contract, like a wrong `[]`, as a major finding.
- `amend-parallel` accepts a DONE run with a test that has resources and no `cross_process`, and is refused while an
  unfinished scoped run names this run as its parent. It projects from the kept rows (repairs and merged scoped rows
  included) where the run keeps them; when a scoped run was merged into it, `component` and `test_deps` come from the contract
  on disk, and `_drift_view`
  ignores the field. The amendment file gives `cross_process` per test; it is refused when it is no subset of the final
  union over the contract's stubs. A second amendment starts at the first unused round and counts its cap from there.
  `test_contract.before.json` keeps the first contract and is never rewritten; each later amendment writes its own
  `test_contract.before-<round>.json`, and its record names that file and digest.
- The briefs and schemas say who decides: lt-author (new rows), lt-evaluator (amendments), tf-evaluator, ptm-author; the
  findings above are for lt-auditor, tf-auditor and ptm-auditor.
- Finished testing-forces/1 contracts, and runs whose earlier amendment ended blocked, have no route: they stay serial.
- Part 01 is amended only after its open scoped run has merged. An amended test loses its evidence in a proving run and
  its mutants run again: safe, and expected.

## D5. Crowding
- `timeout` is never `killed` (ptm classification, Gremlins' own confirmation run). Unchanged.
- A process ended by the project's pytest-timeout leaves no kill log, and D10 refuses the session, unless an older log for
  that mutant is still in the store and is read in its place. Two fixes inside D10; the marker of version 3 goes.
  1. pytest-timeout's thread method ends the whole process. In a mutant's process the kill guard implements
     `pytest_timeout_set_timer` (`optionalhook=True`, `tryfirst=True`) and returns True where that method would be used
     (method `thread`, or `signal` off the main thread), so no timer is set; Gremlins' own limit ends the hang, as
     `timeout`, or `invalid` when Gremlins reports an error (F8). The signal method fails only that test in `call`, which
     section 2.4 counts as a kill "whatever the exception type". That clause changes for this one exception: the guard
     logs a failure raised by pytest-timeout under the phase `timeout`, so it never kills, alone it makes the mutant
     `invalid`, and a real kill by another test in the same process still counts.
  2. The guard deletes that mutant's old log as soon as it is loaded, before any conftest. A process that dies for
     another reason leaves no log, and D10 refuses the session as written.
- Deferred to step 2, with repeated mutants: rerunning `timeout` mutants with nothing else running.
- Deferred to the VM work: a temporary folder per process (pytest tries ten names under the shared root; paths on
  Windows would grow towards 260 characters).

## Acceptance
1. Each run compared is first amended, so its contract carries audited `cross_process` answers, and its judged tests are seen
   in a `safe-*` session with more than one worker; otherwise the comparison proves nothing. Then: same mutants, classes
   and killers as the recorded passes of return-rules-2 (66 killed, 2 survived) and plan-check-1
   (68 killed), whose code digest still equals the mutated one, and of part 01 at its recorded commit or against a new
   one-at-a-time reference. Every difference is rerun alone and explained; it counts against the fix until then.
2. Tests: a missing answer and a non-empty one give one worker, the missing one with a notice and a count; an empty one
   gives full width, but not with `--basetemp`; the pair of a judged test
   meets even at a limit of 1; a test that holds a fixed port and wrongly claims `[]` turns BASELINE red every time, though
   its body lasts a millisecond; a pair that never met is an environment failure, never a kept green; an unjudged test's
   copies run as before; the limit binds every pool,
   except where D16 and D22 say otherwise; a real session with a hanging mutant and a short project timeout reports
   `timeout`; a mutant that exits its process with an old killed log in place is refused, never counted; memory shrinking is told; part 01's finished contract can be amended (on a copy).
3. A positive control: two copies of a test that holds a fixed port do fail when run together.
4. Broken variants: each rule above, removed, makes a named test fail.
5. No test file that existed at 28a27368 differs from it. The suites of testing-forces, execute-testing-forces and
   deploy-testing-forces pass in full.
6. The schemas, SKILL.md files and briefs say what the code does; each changed clause names the owner's ruling and the date.
