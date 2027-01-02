> One evaluator's advice, not a ruling and not audited itself. "Drop" and "wait" cut nothing. Where it differs from facts.md, facts.md is right.

# cc-scaling: what is still worth building (1 January 2027)

Code read, nothing run: `<CODE_ARMY>/skills/execute-testing-forces/scripts` (main be0279f), called S. *Rec* = recorded, *est* = estimated.

## 1. Where a run's time goes now

`--full` runs, 16 CPUs, no test needing a shared resource. Seconds, *rec*:

| Run (`<HOME>/code/...`) | Total | BASELINE | MUTATION | FINAL tests | FINAL session | Mutants |
|---|---|---|---|---|---|---|
| `cc-slicing-3/.proving_tests/cs3-full-4` | 4,246 | 976 | 1,326 | 961 | 942 | 13 |
| `cc-slicing-5/.proving_tests/cs5-full-1` | 2,820 | 596 | 1,057 | 593 | 497 | 9 |
| `cc-slicing-1/.proving_tests/cs1-full-1` | 2,981 | 704 | 958 | 693 | 569 | 5 |

Mutants overlap on up to 16 workers and take only 371–582 s of MUTATION (from file times). Still one at a time:

- **A test's three copies**, if it uses its own temporary folder: `state_free` (S/ptm_baseline.py:336) accepts only isolation `none`.
- **The suite**, which waits for all copies (`beside_workers`, S/ptm_checkpoint.py:135). In cs3-full-4's FINAL: copies 714 s, suite 197 s, coverage 47 s.
- **Gremlins' unmutated run**, one process by its design: 474–932 s per session with its coverage pre-scan.

FINAL also repeats BASELINE on unchanged files, and its session takes every mutant from the cache (13/13, 9/9, 5/5), so it retests none.

## 2. All items

"Lines" are production lines (*est*); "saved" is for cs3-full-4.

| # | Item | Asked by | Verdict and reason | Lines | Saved |
|---|---|---|---|---|---|
| 1 | Cut pre-scan gives a short map | thread | **Build**, section 3 | 15–20 | 0 |
| 2 | Shared-resource tests join batches | the owner | **Needs the owner**; recommend waiting: recent runs have no such test | ~400 | 0 |
| 3 | Lighter mutant start | thread | **Drop**: only 5–13 mutants, and their tests take the time | unknown | few s |
| 4 | Own temp folders, second run after a limit | thread, coordinator | **Drop**: large, and a listed mutant that times out is already refused | large | 0 |
| 5 | Reopen finished contracts | coordinator | **Wait** with 2, which it serves | – | 0 |
| 6 | False kills with `python -m` | thread | **Wait**. Real by reading: Gremlins' loader lacks the `get_code` that `-m` needs, so a mutated module fails to start. Until then, the mutant-list audit should reject such an expected test | 0 | 0 |
| 7 | AWS runner | the owner | **Needs the owner**; recommend trial, then build | 500–700 | 0 at 16 CPUs |
| 8 | Record processor time | coordinator | **Wait** for 7; helps choose the machine | 10–15 | 0 |
| 9 | Dev Drive | the owner | **Needs the owner** to create it; then measure | 0 | unknown |
| 10 | Run only what a change affects | not traced | **Drop**: exists (`stale_tests`, S/ptm_checkpoint.py:276) | 0 | – |
| 11 | Faster T19 | not traced | **Drop**: mattered in all-mutant runs; changing an accepted test needs the owner | 0 | 0 |
| 12 | Processor limit; no silent shrink | coordinator, thread | **Build the notice only**: low memory silently cuts workers (`tf_tests_phase.py:287`) | ~3 | 0 |
| 13 | *New:* no FINAL session when no row is stale | me | **Build**: same files, same rows; stale rows still rerun | 1, plus rule D15 | 942 *rec* |
| 14 | *New:* no second FINAL test round when nothing changed | me | **Needs the owner**: 3 repeats per test instead of 6 | 1–3 | up to 961 |
| 15 | *New:* overlap temp-folder copies, suite beside them | me, from the owner's batch rule | **Needs the owner**: accepted tests forbid it | ~2 | ~380 per round *est* |

Item 15, best case: (3 × 2,324 + 1,584) / 16 + 47 ≈ 580 s, against 961–976.

## 3. Item 1 in full

**Still there**, by reading; not reproduced. On Windows, pytest-timeout ends the whole process with exit code 1, which Gremlins' `coverage/sharded_prescan.py` accepts as finished. Coverage has already saved the earlier tests, so the map is short, with no message. `prescan_of` (S/ptm_gremlins.py:387) reports `used`. On Linux only the cut test's map is short.

Paths into it:

- **Sessions with a mutant list** (S/ptm_mutation.py:342, MUTATION and FINAL): a mutant may miss its expected test. The run refuses it or opens a false item: lost time, no hidden gap.
- **Proof of a new test** (S/ptm_improve.py:367): wrongly rejected; also only lost time.
- **`--mutants all`, and runs started before the list rule:** a false `survived` or lost killer can be recorded.
- **Groups run outside the process:** no pre-scan, unaffected.

Risk today is low: the slowest suite case took 54–92 s against a 300 s limit.

**Smallest fix:** in `ptm_kill_guard.py`, a pre-scan process (recognised by Gremlins' `subprocess_bootstrap` plugin) writes a marker file at start and removes it at the end only if no test failed. `run_session` (S/ptm_gremlins.py:429) clears old markers first and treats a leftover one as an interrupted session.

## 4. Smallest remaining scope

**Local part** (1, 12, 13, and 15 if approved), about 25 production lines:

- A cut or failed pre-scan is never used as a complete map.
- FINAL starts no session when every row is still valid.
- Fewer workers because of low memory is printed.
- Temp-folder copies overlap, with the suite beside them.

Files: `ptm_kill_guard.py`, `ptm_gremlins.py`, `ptm_final.py`, `ptm_baseline.py`, `tf_tests_phase.py`, `schema.md`.

cs3-full-4 would fall from 4,246 s to about 3,300 s with 13, 2,530 s with 15 too, and 1,950 s with 14 as well (*est*).

**AWS part** (7, 8), 500–700 lines:

- A run is sent, runs and returns its results; the VM then switches off.
- It stops at 1 hour, $1, or when stuck.
- The machine is chosen by time and cost.

Files: a new provider and run wrapper, plus `ptm_vm.py`, `ptm_vm_files.py` and `ptm_scale.py`, ported from branch `claude/cc-scaling-vm`. Do not merge it: it lacks later code.

A full run this size cannot meet the under-5-minutes or $0.10 aims: one mutant alone lasts 375 s, and $0.10 buys about 8 minutes at 16 CPUs ($0.71/h, from the notes).

## 5. Slices

The local part is **too small to slice**. The rules (contract §12.4) aim for 300 lines a slice, at most 500, so the AWS part makes two:

1. Start, send, run, return, switch off, with all limits: 350–450 lines.
2. Machine choice, processor time, and no AWS capacity: 150–250 lines.

Order: local part, AWS trial, slice 1, slice 2.

## 6. What needs the owner

1. May shared-resource joining (2, 5) wait until a listed mutant needs it? *Yes.*
2. May temp-folder copies overlap, with the suite beside them, changing the accepted tests (`test_ptm_baseline.py:111`, perhaps `test_ptm_checkpoint.py`)? *Yes; their mutants already overlap.*
3. May FINAL skip its second test round when no file changed? *No: repeats catch unstable tests.*
4. May the audited AWS trial run (at most $1)? *Yes, before any runner code.*
5. Should the runner wait for the 32-CPU quota? *Yes: 16 CPUs there are about as fast as this computer, and Code Commander runs must stay local.*
6. Will the owner create the Dev Drive and give its letter? *Only if convenient; its gain is unmeasured.*

## 7. Time estimate

- **Local part:** 1.5–2.5 hours: about 10 minutes of agent writing (80,000 tokens at 7.25 s per 1,000), then test runs; one `--full` run takes 47–71 minutes.
- **AWS part:** roughly 4–6 hours: 20–30 minutes of writing, a `--full` run per slice, and the trial. Waiting for answers or quota is extra.

Token counts are guesses; each repair could add a full run.

**Not verified:** items 1 and 6 by running; that temp-folder copies are safe to overlap; AWS prices, quota and VM state; some differences between the installed skills and `code_army` (those checked were wording only).
