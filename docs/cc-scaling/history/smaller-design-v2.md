> On hold since 26 December 2026: three open faults (smaller-design-v2-audit.md) and a small estimated gain.

**Basis:** code read at 28a27368, nothing run.

**Idea:** confirmed tests get one new group that always runs alone. Only its worker count can change, decided in one place just before its session. BASELINE, DIAGNOSIS, `resume` and `prove` keep their code.

## 1. Design

**R1. Narrow confirmation.** The contract gains one top-level key, `copies_together`: `{tests: [{id, reason, evidence}], files: {path: sha256}}`. Each named test meets all of these:
- (a) Every listed resource lives and dies inside the test's own process.
- (b) The test and the code it reaches write nothing outside the process except fresh temporary paths.
- (c) It has no deadline or wall-clock assertion of its own, and starts no pytest.
- (d) It is not a Hypothesis property test.

`confirmation_errors(contract)` (new `ptm_together.py`) also requires the test to be in-process and determined, with a resource and no `serial_with`. Every other contract test must be determined too, because a later `amend-parallel` would see the new key as drift.

**R2. Writing it.** A separate script, `ptm_confirm.py <contract>`, needs no run folder:
- `--tests T1,T2,T3 --out <contract folder>/copies/r1.json` writes a draft with the digests from `judged_files(root, contract)`. Those are each named test's file, its conftests, the support modules in its folder, and all code under the contract's stub packages (`code_files`, no testpaths).
- `ptm-evaluator` (task `confirm-copies`) fills in reasons and evidence in that file. `ptm-auditor` (task `audit-copies`) writes `r1.audit.json`, judging each test.
- Both get the usual five lines: `PTM_ITEM` is the contract path, `PTM_RUN` is `none`, `PTM_OUT` is the file. Their briefs say that these two tasks skip `state.json` and `check`.
- `--accept r<n>.json` is the only validation. It needs a well-formed file, a CLEAN audit (`check_audit`) naming its digest and round, and unchanged judged files. It keeps the old contract bytes in `copies/`, then adds only this key. A refusal lists every error; the next round is `r<n+1>`, at most 5.

**R3. Joining is fixed at `init`.** `contract_errors` refuses a malformed confirmation, and a source entry that already carries the mark, at `init` and on re-read. `cmd_init` then calls `join_confirmed(run)`. On Windows, unless `PTM_JUDGED=apart`, it marks each confirmed entry `joined: true` in the run's own contract copy, stores `files` in state `together`, and prints which tests joined or why none did. Nothing else writes the mark.

**R4. One new group.** `group_key` returns `joined-in` for a marked entry; `GROUP_ORDER` places it after `safe-out`. The suite still treats these tests as serial.

**R5. Always alone.** When `joined-in` is present, `waves` gives all safe groups together, then `joined-in` alone, then each serial group alone. Without it, `waves` is unchanged.

**R6. One width decision.** `workers_for` returns 1 for `joined-in`. Only `_run_one`, after the mirror is synced, may widen it, through `ptm_together.width(...)`. That returns W = `worker_count(MAX_WORKERS, memory_per_worker)` when both hold:
1. `judged_files` in the session's root equals state `together.files`.
2. The meeting (R7) passes.

Otherwise it returns 1 and the reason. An `OSError` or `RuntimeError` on the way (a failed start, a process tree that could not be held, `SourceMismatch`) also gives 1 and the reason. Only `SessionKillFailure` passes through, and `_run_wave_or_block` blocks the run, as today. No verdict is stored.

W sets only the mutant workers. `session_command` gets a separate pre-scan count, which is always 1 for `joined-in`; every other group keeps today's command.

**R7. The meeting.** W copies of the session's nodes run at once on the real code, in the session's root.
- **Runner:** `LocalBackend` with W workers, a new folder `gremlins/meeting-<session>`, a constant `identify=` (its default runs git over the tree), and the pre-scan limit as each copy's time-out.
- **Command:** `-p no:cacheprovider -p ptm_meeting --rootdir=<root>` and the nodes.
- **Environment:** from `session_env`: the scripts folder on `PYTHONPATH` and the session's one order seed for every copy. `PTM_KILL_LOG` points to the meeting folder.
- **Plugin:** `ptm_meeting.py` is loaded only by that `-p`, so a nested pytest does not get it. Before each test, outside pytest-timeout's timer, it waits until all W copies have arrived. Its `pytest_timeout_set_timer` hook is declared `optionalhook=True`, for projects without pytest-timeout.
- **Meaning:** copies are released together before setup. Their bodies usually overlap, but this is not guaranteed.
- **Record:** outcomes, `basetemp`, any Hypothesis test, whether pytest-rerunfailures is loaded, and the lowest item or session limit. No limit, or 0, counts as unlimited.

It passes only if every copy exits 0, every test passed, there is no `--basetemp`, no Hypothesis test, no pytest-rerunfailures, and R8 holds. A missing or unreadable record, a time-out or a crash is a fail.

**R8. Project limits cannot fire first.** The lowest limit seen must be at least the larger of the session's mutant and pre-scan limits. Gremlins then ends the process before pytest-timeout can.
- With one pre-scan worker, the pre-scan is the same single process with the same limit as today.
- pytest-rerunfailures is excluded because Gremlins then stretches its own limits (`_rerun_scaled_timeout`), which would break this comparison.
- Gremlins reruns pooled time-outs alone. A pre-scan time-out makes every mutant run every node.
- For the first case: 300 s is at least 120 s and 52 s. The meeting is also cut at 120 s, before any 300 s limit.

**R9. Report.** The session's log line and `runs_summary` gain `joined` (W, or the reason for one worker). `report.json` and the summary list every test that names a resource and stayed on one worker, "not confirmed when this run began".

## 2. What stays on one worker, and the cost

- **Files, ports, databases, any resource outside the process:** no gain. This is the largest cost.
- **Linux:** left out entirely, whatever its time limits.
- **`--basetemp`, pytest-rerunfailures, property tests, out-of-process tests, tests with `serial_with`, or a project limit below the session's limits:** no gain.
- **Tests added by IMPROVEMENT, or new or changed on `resume`:** one worker until a new run.
- **Any change to a judged file:** the whole joined group drops to one worker. A new test in the same file does this too, so FINAL may be slow.
- **Contracts written before the code:** one worker until confirmed on the real code.
- **`prove` of a strengthened test:** one worker, because its file changed.
- **One joined test failing the meeting:** one worker for all joined tests in that session.
- **Changed settings:** measured again before the next session, and narrowed if needed. This replaces "nothing starts".

**Narrowed is slower than today.** The joined group never runs beside the safe groups. For the first case that means about 332 + 720 s plus the meeting (at most 120 s), against about 720 s today. If another serial group exists, it also loses its overlap with the safe wave.

**When it works:** about 332 s, plus the meeting, plus the T1–T3 session, which I estimate at 1–2 minutes (720 s for 68 mutants, on up to 16 workers).

**The width can differ between runs of the same command.** It is measured for each session, so a loaded machine may give fewer workers, or one. The rows do not depend on it: each mutant has its own process, with the same covering tests (one-process pre-scan), order seed and limits at every width, and pooled time-outs are rerun alone. The exceptions are the exposures in section 5.

## 3. The 18 faults

| # | Answer |
|---|---|
| 1 | Impossible: greens play no part; the meeting runs at the session itself. |
| 2 | Impossible: added tests cannot be marked; settings are measured before every wide session. |
| 3 | Impossible: nothing is sent back to BASELINE. |
| 4 | Handled: a red test never reaches MUTATION; a failed meeting narrows only `joined-in`. |
| 5 | Handled: a replaced entry loses the mark. `prove`'s record reuse stays as today. |
| 6 | Handled: `width` calls neither `fail` nor `count_refusal`, and start errors become one worker. An unkillable process blocks the run, as today. |
| 7 | Impossible: with `joined-in` present, no serial group runs beside safe groups. |
| 8 | Impossible for joined tests: no `serial_with`, and no other group overlaps them. Otherwise as today. |
| 9 | Impossible: own group, session, root and store. T4–T13 keep their nodes; up to 16 workers instead of 15. |
| 10 | Handled: changed test text breaks the digest, so one worker. |
| 11 | Handled for code in the stub packages, conftests and support files in the test's folder. Helpers elsewhere are an exposure. |
| 12 | Partly: copies start each test together, but bodies need not overlap. Equal writes and mutant-only effects rest on the audit of R1(a, b). |
| 13 | Handled: excluded by audit, and the meeting detects it. |
| 14 | Impossible in a wide session for limits the meeting sees (R8). Elsewhere as today. |
| 15 | As today; R8 removes the time-limit cause in wide sessions. |
| 16 | Impossible: no limit is switched off; the plugin is not inherited. |
| 17 | Not applicable: Windows has no `signal` limit; Linux does not join. |
| 18 | Handled: only `ptm_meeting.py` imports pytest, and the runner never imports it. |

## 4. Acceptance points

- **A1:** `confirmation_errors` rejects, one by one: out-of-process, undetermined, no resource, has `serial_with`, unknown id.
- **A2:** `--accept` refuses an audit with issues, an audit of another file, or a judged file changed since the draft; the contract bytes stay the same. On success only the new key differs.
- **A3:** `PTM_JUDGED=apart`, Linux, a run folder from before the change, and a re-read replaced entry each give no `joined-in` group.
- **A4:** `suite_plan` gives the same plan with and without the mark.
- **A5:** With safe, joined, serial-in and serial-out groups on real processes, start and end times show no overlap with the joined session.
- **A6:** Real sessions:
  - Unchanged files give W mutant workers and 1 pre-scan worker.
  - Editing the test file, a conftest or production code gives 1 and the reason.
  - A copy that cannot start gives 1, no failure counted and no `session_running` left.
  - An unkillable copy blocks the run.
- **A7:** Real processes: a test whose body holds an exclusive lock for a few seconds fails the meeting. The conftest staggers the copies' starts by longer than that, so removing the plugin's wait is the mutant to kill. `--basetemp`, a property test and pytest-rerunfailures each give 1.
- **A8:** A limit below the session's limits (ini, marker or `PYTEST_TIMEOUT`) gives 1. A 300 s limit, no limit, 0, and no pytest-timeout installed each give W.
- **A9:** Two joined test files whose second covers a line only after the first ran in the same process give the same `covering`, classes and killers at W as at 1. Sharding the pre-scan is the mutant to kill.
- **A10:** The report names the width, the reason, and a test added by IMPROVEMENT as left on one worker.
- **A11, before any merge:** Confirm return-rules-2's T1–T3, then `init` a new run on the same code and tests as the recorded run.
  - Run it through MUTATION and compare `mutants.json` with the recorded MUTATION table, matched on file, line, operator, description and `g<NNN>`.
  - Every class and every `killed_by` must be equal (66 killed, 2 survived), with `joined-in` above 1 worker.
  - Repeat once under outside CPU load, with the same result.

## 5. Exposures that remain

- **NEW for joined tests; exists today for T4–T13:** memory or handle exhaustion fails a test body. `worker_count` limits this; it does not exclude it.
- **NEW for joined tests; exists today for T4–T13:** a mutant makes the code write to a fixed path that the real code never writes.
- **NEW:** a wrong audit of R1(b) or (c). The meeting catches it only if it shows on the real code and the bodies happen to overlap.
- **NEW:** a limit set only while a mutant runs is not seen by the meeting.
- **NEW:** helpers outside the test's folder, code outside the stub packages, or an installed package change without breaking the digest. The meeting still runs again.
- **Exists today for the same test:** an old kill log read after an early process death (15), and `prove`'s record reuse (5).

**For the coordinator to accept:** "one worker" in place of "nothing starts" when a setting changes.

## 6. Estimated changed production lines

| File | Lines |
|---|---|
| `ptm_together.py` (new) | 170 |
| `ptm_confirm.py` (new) | 110 |
| `ptm_meeting.py` (new) | 75 |
| `ptm_mutation.py` (480 now) | 12 |
| `ptm_gremlins.py` | 8 |
| `ptm_concurrent.py` | 8 |
| `ptm_init.py` | 4 |
| `ptm_final.py` | 16 |
| `ptm_run.py` (498 now) | 2 |
| **Code total** | **about 405; expect 380 to 430** |
| Agent briefs, `SKILL.md`, `schema.md` | about 70 |

`ptm_run.py` ends at exactly 500 lines, with no room left. No changes to testing-forces, deploy-testing-forces or existing test files.

## Rules that changed

1. **R2:** command moved to its own script, `ptm_confirm.py`; I chose this over `ptm_together.py` so the runtime module stays free of command code. Agent lines, paths and validation defined (m4, m5).
2. **R3:** marking and its message moved into `join_confirmed`; malformed confirmations are refused by `contract_errors` (m5).
3. **R6:** pre-scan always 1 worker (C1); start errors give one worker, only `SessionKillFailure` passes (M1).
4. **R7:** exact runner, command, environment and hook settings (m3); no claim that bodies overlap (m1).
5. **R7, R8:** pytest-rerunfailures now means one worker. I found this while rechecking the limits; it is a restriction, not an audit finding.
6. **R8:** rechecked with one pre-scan worker; holds for the first case.
7. **Section 2:** cost when narrowed, lost overlap, Linux, and varying width stated (m2).
8. **Faults 6, 11, 12:** reworded to what is true.
9. **Acceptance:** A6 to A8 extended; A9 is new, for C1; the old A9 and A10 are now A10 and A11.
