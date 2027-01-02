> Audit of an earlier version of facts.md. Its corrections are in the version beside it. `step4/` paths: the AWS files are in ../aws/, `fresh/findings.md` is faults-for-any-design.md.

# Audit of facts.md (sections 2 to 6)

By reading and by recomputing the records; no test run, no AWS call. Section 1 skipped (chat not visible).
S = `<CODE_ARMY>/skills/execute-testing-forces/scripts` (be0279f). G = `pytest_gremlins` in the venv's site-packages.

## Major

**M1. Section 3, FINAL: true only under `--full`.**
Without `--full`, FINAL reuses the checkpoint when no test is stale and all are measured (S/ptm_final.py `_final_checkpoint`, `_reuse_checkpoint`) and starts no session when no row is stale (`_final_plan`: `if not stale: ... None`). Under `--full` the rerun is the written rule (references/schema.md D15, line 233), and the Code Commander contract requires `--full` for its final run (CC3-15).
> Corrected: "Under `--full`, which Code Commander's final run must use, FINAL repeats BASELINE on unchanged files and starts its session though every row is still valid. That is schema rule D15, not a fault. Without `--full` both are already skipped."

**M2. Section 4, "longest first": the code sorts, but has no times to sort by.**
`LocalBackend.run` orders by `durations(self.store)` (S/ptm_backend.py:322). That store is `runs/copies`: emptied for a new request (S/ptm_copies.py `_open_folder`) and deleted after judging (line 124). After a stopped run it holds only finished copies, whose ids are not those still to run; copies to be rerun are dropped first (`_clear`). Every waiting copy gets the same expected time, and the stable sort keeps contract order.
> Corrected: "Copies run at once, up to the processors and free memory. The code means to start the longest first, but never has past times when it sorts, so they start in contract order." Add it to section 2 as a fault.

**M3. Section 5, AWS quota: the notes say 16, not 5.**
step4/aws-roles.md:104 "The quota is 16 since 25 December" and its table row "16 to 31 (today)". 5 appears only as a table row. No request for 32 was found in step4; line 113 says the gain must be measured "before a larger quota is worth asking for".
> Corrected: "a quota of 16 processors since 25 December (aws-roles.md:104), not checked since." Keep "32 requested" only with its source.

**M4. Section 6, longest mutant: 553.6 s, not 375 s.**
375.1 s is the longest in cs3-full-4 (`slice_start_b54d_g055`). In cs5-full-1 `slicing_step_bf2f_g016` took 553.6 s (gremlins/session-1.json, `execution_time_ms`); in cs1-full-1 the longest was 355.6 s. "Alone" is also wrong: these ran beside 12, 8 and 4 other mutants, so their time without company is unknown.
> Corrected: "the longest single mutant took 375, 554 and 356 s while the others ran beside it; its time alone is not recorded."

**M5. Section 3 omits the sequence that sets that floor.**
One mutant's selected tests run one after another in one process, all of them, because the kill guard lifts `-x` (S/ptm_kill_guard.py `pytest_configure`, `maxfail = 0`). In the same way, one copy of a test runs all its parametrized cases in one process.
> Add: "The tests of one mutant, and the cases of one test copy: one process each, one after the other."

## Minor

**m1. Fault 1 is real, with four wording corrections.**
Confirmed: pytest_timeout.py:542 `os._exit(1)`; exit 1 accepted (G/coverage/sharded_prescan.py:58); coverage writes each finished phase to its SQLite file at the next context switch (coverage/collector.py `switch_context` calls `flush_data`; sqlitedb.py commits on exit), so earlier tests are saved; `prescan_of` returns `used`.
- "Can hide a missing kill" should be "can hide a kill".
- Harm needs another test still mapped to the mutant's line. With none left, Gremlins runs every test (G/plugin.py:5076-5078).
- Approved list: a mutant counts as caught when any one expected test kills it (S/ptm_chosen.py `_caught`), so losing one of several expected killers is not noticed.
- `--mutants all`: FINAL usually repairs a map cut in MUTATION. Without `--full`, newly covering tests make the row stale (S/ptm_affected.py `stale_cells`); with it, a fuller selection should miss the cache. A cut in FINAL's own pre-scan stays unnoticed unless it loses a kill the earlier table or the contract had.
- With one worker the pre-scan's exit code is not checked at all (G/plugin.py `_launch_prescan`), so any early exit gives a short map.

**m2. Fault 3 holds.** `GremlinLoader` has no `get_code` (G/instrumentation/origin_finder.py:205); `runpy` calls `loader.get_code` and catches only ImportError. Gremlins' control run only collects tests, so it does not see this. Conditions to add: the module started with `-m` is itself a mutated file, the child inherits the environment, and the test fails when the child fails.

**m3. Fault 4, places.** The VM's own timer (1 hour, idle, money) is in step4/vm/build_vm.sh:20-46, not in the trial package; trial.sh only requires it and states the $1 limit in a comment. Section 5 should list build_vm.sh, whose setup had not run (aws-roles.md:3).

**m4. A recorded fault is missing from section 2.** A mutant process that dies early writes no kill log, and an older log of the same mutant in the store can be read as new (step4/fresh/findings.md, fault 15). Still possible by reading: `run_session` does not clear the store, and `log_is_valid` compares only test files and selection.

**m5. Section 3, conditions.**
- The suite waits only when some test is not state-free, fewer than 2 workers fit, or its smallest batch plan does not fit beside the copies (S/ptm_checkpoint.py:136 `beside_workers`, `_execute`). It did wait in all three runs: every test there has isolation `tmp_dir`.
- One worker also applies to tests with a `serial_with` partner or no determined parallel setting (S/ptm_gremlins.py `group_key`).
- Also sequential: the suite's serial tests after its batches; a second serial group after the first wave; the targeted sessions of IMPROVEMENT, one per command.

**m6. Section 4, reuse.** Two mechanisms are merged. After a stop, tests whose copies all passed are reused only if no file of the request changed, and never under `--full` (S/ptm_copies.py `_open_folder`). `stale_tests` is the separate choice between checkpoints, also off under `--full`, and it picks tests affected by a change, not only tests whose own files changed.

**m7. Section 5, branches.** Both are in the source repository, which does not contain be0279f. cc-scaling-vm is 9 commits ahead of and 165 behind that repository's main. "Older limits" appear only as test values (7200 s, $8). In the trial package, 27 of its 39 skill files differ from be0279f, so a trial would measure older code.

**m8. Section 6, "Total".** It runs from the start of BASELINE to the end of the last session. INIT and the report are left out; whole runs took about 4,298, 2,910 and 3,060 s.

## Confirmed

- Table: every phase figure and mutant count matches `runs.jsonl` and `session-*.json`. Totals match under m8's definition.
- Mutants together: 378, 582 and 371 s (first start to last log). All FINAL mutants came from the cache (13/13, 9/9, 5/5). No test lists a resource.
- Fault 2: `size_workers` prints only when memory cannot be measured, not when it is low. The worker count itself is logged.
- `decide` is called only by tests. A test past its limit ends with its process tree (Linux has the exceptions stated in ptm_item_tree.py).
- Both branches are unmerged, at the commits named; ptm-full-batches has uncommitted changes.

## Not verified

- Faults 1 and 3 by running them; the cache miss in m1.
- That the trial package was audited and never run: step4 holds no audit record of it.
- That cc-scaling-vm was not written under the full ICAA audit (its last commit says only "audit pending"), and that ptm-full-batches was dropped.
- The current AWS state.

VERDICT: REVISE
