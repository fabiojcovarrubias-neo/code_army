# cc-scaling: facts for the new design (1 January 2027)

Facts only. No behavior is cut here: the verdicts "drop" and "wait" in `scope-evaluation.md` are one evaluator's advice, not rulings.
S = `<CODE_ARMY>/skills/execute-testing-forces/scripts` at main be0279f. G = pytest_gremlins in the source repository venv.
Nothing was run for this list. One audit (`facts-audit.md`): five major and eight minor corrections, all taken in below; not audited again.

## 1. What the owner asked for in chat, in short (25 and 26 December 2026)

- Tests and mutants run in batches as large as the processors allow. Batches follow one another; everything inside a batch runs at once.
- The number of processors has no fixed ceiling such as 32: it follows what the tests need, at the least total time and cost.
- One run on AWS may take at most 1 hour and $1. Under 5 minutes and under $0.10 is the aim, not a limit.
- The machine goes off when the tests end. Long idling is not acceptable.
- After an audit, mutation tests that share a resource can run in the full batches. A finished contract is opened again for that confirmation alone.
- A test that fails only from overload passes if its whole file passes alone; one repeat, every case reported (23 December).

Added by the project's assistants, not by the owner: the limits count all starts of the machine for one run together; before joining, each
test's confirmation is audited, its copies run together once on the real code, and the results are compared with recorded ones; a mutant
killed only by a timeout from crowding is not a kill.

## 2. Faults still in the runner

1. **A coverage pre-scan cut short can hide a kill. Still there, by reading; never reproduced.** On Windows, pytest-timeout ends the
   process with exit code 1 (pytest_timeout.py:542). Gremlins accepts 0 and 1 as finished (G/coverage/sharded_prescan.py:58), and with
   one worker doesn't check the exit code at all. Coverage has already saved the earlier tests, so the map is short, while `prescan_of`
   (S/ptm_gremlins.py:387) reports `used`. Harm needs another test still mapped to the mutant's line; with none left, Gremlins runs all.
   With an approved list, the loss of one expected killer goes unnoticed while another one kills. With `--mutants all`, FINAL usually
   repairs a map cut in MUTATION; a cut in FINAL's own pre-scan can stay unnoticed.
2. **An old kill log can be read as new,** when a mutant's process dies early and the store still holds that mutant's older log
   (by reading: `run_session` doesn't clear the store, `log_is_valid` compares only test files and selection).
3. **Low memory cuts the number of workers without saying so:** `size_workers` in `skills/testing-forces/scripts/tf_tests_phase.py`.
   The worker count itself is logged.
4. **False kill with `python -m`,** by reading only: if a test starts a mutated file with `-m`, it can't start, because Gremlins' loader
   lacks `get_code` (G/instrumentation/origin_finder.py:205). If the test then fails, the mutant looks killed.
5. **"Longest first" never happens.** The code sorts copies by past times, but the store it reads is emptied or holds only finished
   copies, so they start in contract order (S/ptm_backend.py:322, S/ptm_copies.py).
6. **The runner on main has no AWS part:** no time limit, money limit or switch-off for a VM.

## 3. What still runs one after the other

- The three copies of a test that uses its own temporary folder: `state_free` (S/ptm_baseline.py:336) needs isolation `none`.
- The suite, which waits for the copies when some test is not state-free, or when it doesn't fit beside them (`beside_workers`,
  S/ptm_checkpoint.py:135). It waited in all three runs of section 6. Its serial tests come after its batches.
- Mutants of tests that share a resource, have a serial partner, or have no determined setting: one worker per group; a second such
  group waits for the first wave.
- The tests of one mutant, and the cases of one test copy: one process each. This sets the shortest possible time of a run.
- Gremlins' own run of the tests without a mutant: one process, by its design.
- IMPROVEMENT's targeted sessions: one per command.
- Under `--full`, which Code Commander's final run must use, FINAL repeats BASELINE on unchanged files and starts its session though
  every row is valid. This is a written rule (schema D15), not a fault. Without `--full` both are already skipped.

## 4. Merged and working

- Copies of tests run at once, up to the processors and free memory: `ptm_copies.py`, `ptm_backend.py`.
- A test past its limit ends with its whole process tree: `ptm_item_tree.py` (Linux exceptions are stated in that file).
- After a stopped run, tests whose copies all passed are reused if no file of the request changed.
- Separately, only tests affected by a change run again (`stale_tests`, S/ptm_checkpoint.py:276). Both are off under `--full`.
- `ptm_scale.decide` compares machines by time; only tests call it.

## 5. Written, not merged

- `claude/cc-scaling-vm` (d8b12ac0, in the source repository): `ptm_vm.py`, `ptm_vm_files.py`, a pass estimate in `ptm_scale.py`. It is 165
  commits behind that repository's main. Its last commit says "audit pending".
- `../aws/build_vm.sh`: the VM's setup, with its own timer for time, idling and money. Never run on AWS.
- `../aws/trial/`: trial package, waiting for the owner's yes and sign-in. Its audits were reported in this thread, but no audit file was
  kept. 27 of its 39 skill files now differ from main, so as it stands it would try older code.
- `claude/ptm-full-batches` (c0e4eff5 and uncommitted changes): an earlier design this thread gave up, unaudited. Ideas only.
- AWS, as noted in `../aws/roles.md`, not checked since 26 December: one stopped VM in the chosen region, a quota of 16 processors since
  25 December (the older 5 in `../history/report-23-to-25-december.md` is out of date).

## 6. What the short mutant lists change

Recorded `--full` runs on 16 processors (`<HOME>/code/cc-slicing-N/.proving_tests/`), in seconds. Total: from the start of
BASELINE to the end of the last session; INIT and the report add 50 to 90 s.

| Run | Total | BASELINE | MUTATION | FINAL tests | FINAL session | Mutants | Longest mutant |
|---|---|---|---|---|---|---|---|
| cs3-full-4 | 4,246 | 976 | 1,326 | 961 | 942 | 13 | 375 |
| cs5-full-1 | 2,820 | 596 | 1,057 | 593 | 497 | 9 | 554 |
| cs1-full-1 | 2,981 | 704 | 958 | 693 | 569 | 5 | 356 |

- All mutants of a run together take only 371 to 582 s. The rest is mostly test runs that repeat or wait for each other.
- In all three FINAL sessions every mutant came from the cache, so no mutant was retested.
- No test in these runs shares a resource, so they say nothing about the gain of joining such tests.
- The longest mutant took 356 to 554 s while others ran beside it; its time alone is not recorded. If it is not much shorter alone,
  more processors can't bring such a run under 5 minutes: only shorter test runs per mutant can.
