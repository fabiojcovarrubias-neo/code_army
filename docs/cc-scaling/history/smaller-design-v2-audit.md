I read v2, the code at 28a27368, pytest-gremlins and the recorded run. I ran no tests and changed nothing.

## Findings

**M1 (major): a start error can hide an unkillable copy (R6, A6).**
- When one copy raises `OSError`, `_run_pool` stops the others and waits, then re-raises only that first exception (ptm_backend.py:374-400).
- If another copy cannot be killed, its `SessionKillFailure` stays unread in its future. Only a `blocked-*` marker is written (line 413).
- R6 turns the `OSError` into "one worker", so the mutation session starts beside a copy that is still running. The next meeting uses a new folder, so nobody reads the marker.
- This breaks the promise that an unkillable process blocks the run. Both errors have the same likely cause, a full machine.
- *Wording is enough:* "after any exception, call `refuse_if_blocked(<meeting folder>)` before returning 1" (existing function, line 268). Add the double fault to A6.

**M2 (major): an outdated confirmation stops runs that work today (R3).**
- `contract_errors` guards `init`, `resume` (ptm_reread.py:102) and `stub-check` (ptm_stub_check.py:39).
- An approved split of T1 keeps every other top-level key (`dict(done, tests=…)`, lt_scope.py:358) but removes T1's id. `copies_together` then names an unknown test, so all three commands refuse.
- The same happens when a confirmed test loses its resource or gains `serial_with`, or when any new test is undetermined.
- `PTM_JUDGED=apart` does not help. The deploy skill forbids editing the contract by hand.
- *Removal is enough:* take the confirmation out of `contract_errors`. `join_confirmed` marks nothing and prints the errors. Only `--accept` refuses.

**M3 (major): a confirmation cannot be renewed as written (R2, section 2).**
- `--accept` "adds only this key". Nothing says it may replace an existing one.
- Rounds stop at `r5` in one folder, apparently for the contract's whole life.
- *Wording is enough:* "`--accept` adds or replaces the key; the five rounds count per confirmation." Give each confirmation its own folder, or state how the count restarts.

**m1 (minor): the way back is described wrongly.** See question 4. *Wording.*

**m2 (minor): A11 cannot show the gain.** It stops at MUTATION and times nothing. Your rule (d) needs the whole run timed, and a gain under about 20% reported before merge. R9 also logs no meeting time. *Wording:* run to DONE, and log the meeting's seconds.

**m3 (minor): R9's reasons are incomplete.**
- "Not confirmed when this run began" is false for a confirmed test that was narrowed.
- The report must also say that narrowed is slower than today, and how that ends (c).
- `prove` records `workers_for(...)` (ptm_improve.py:343), so it would say 1 for a wide session. `ptm_improve.py` is missing from section 6.
- *Wording, plus removing or correcting that field.*

**m4 (minor): `ptm_confirm.py` does not say how it finds the project root.** `init` uses `CLAUDE_PROJECT_DIR`, then the current folder. For the first case that can be another repository. *Wording:* add `--project`, as `stub-check` has.

## Your questions

**1. Earlier findings.**
- C1 is closed. M1 of round 1 is closed except for the new M1 above. m1, m2, m3 and m5 are closed. m4 is closed except for the root and renewal.
- One pre-scan worker beside many mutant workers is possible. The options are read separately, and only `prescan_workers > 1` shards (plugin.py:803-819, 4063).
- Coverage, covering sets and the pre-scan limit then follow the same single-process path as today. `--gremlin-workers=1` already uses the pool, so the width does not change the execution mode.

**2. New faults.**
- *Script without a run folder:* m4. *Briefs:* fine once they say to skip `state.json` and `check`.
- *`contract_errors`:* M2. *Exception with copies running:* they are ended first, except in M1.
- *`PTM_KILL_LOG`:* harmless; without `ACTIVE_GREMLIN` only the heartbeat is touched.
- *Order seed:* correct, and needed so the copies meet in the same order. *rerunfailures:* a sound exclusion.
- Session numbers are never reused, so an old meeting's stored results cannot answer for a new one.

**3. Classes, killers and routes.**
- I found no further way to a different class or killer beyond section 5.
- MUTATION, retries, `prove`, `recheck`, FINAL and `--full` all reach `_run_one`. `resume` and scoped runs add no other route.
- A strengthened test keeps its mark, but its digest narrows the group.

**4. Getting the workers back.**
- A new run alone does not do it. The digests are in the contract, so `init` copies the old ones and the group narrows again.
- It takes a new confirmation, then a new `init`. Section 2 says only "until a new run", which is wrong for changed or added tests, and gives no way back for a changed judged file.
- For the first case, any edit to a non-test `.py` file in `tools/code_commander` has this effect.
- Optional: do not mark when the digests already differ at `init`. That run then costs the same as today.

**5. Acceptance points.**
- Testable once names exist: A1 to A5, A7 to A9.
- Too vague: **A6** (how a test causes "cannot start" and "unkillable"), **A10** (no field names), **A11** (no timing; "outside CPU load" has no amount).
- Missing names and formats:
  - the return shapes of `judged_files`, `width` and `join_confirmed`
  - the meeting record's file and keys
  - the `report.json` key
  - the type of `joined` (number or text)
  - which file's digest the audit names

**6. Time for return-rules-2.**

| | Recorded | After (estimate) |
|---|---|---|
| INIT and BASELINE | about 228 s | same |
| MUTATION | about 736 s | about 500 s: 332 safe, 25–35 meeting, 130–145 joined |
| Triage by agents | about 239 s | same |
| FINAL and report | about 91 s | same; no session, no meeting |
| **Whole run** | **about 1,315 s** | **about 1,080 s** |

- MUTATION has the only joined session.
- The gain is about 18% of the whole run, or about 22% without agent time. **20% on the whole run is possible but not likely.** It needs the meeting and the joined session together to take at most about 140 s.
- Making the confirmation is extra, once per change of the judged files.

VERDICT: REVISE (0 critical, 3 major, 4 minor)
