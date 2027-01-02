# Facts and findings so far, for a fresh start

Four written designs failed their audits. They are not shown to you on purpose. These are facts and faults that any new design must live with. Code: base 28a27368. Marks: [code] an auditor named the lines; [me] confirmed by a second reading. Nothing here was shown by running it, except where it says so.

## Decided by the owner, not up for debate
- The batch rule: batches as large as the processors allow, one after another, everything inside a batch at once.
- After an audit, mutation tests that share a resource can run in the full batches; a finished contract is opened again for this confirmation alone. Safeguards (added by the coordinator, known to the owner): an audit of each test's confirmation, a first run of the test's copies together on the real code,
  a comparison with the recorded results before any merge.

## Decided by the coordinator
- No check gets weaker. Same classes and killers as one at a time. A kill caused only by crowding does not count.
- A project with `--basetemp` or `signal` time limits (the Linux default) does not get the larger batches yet; the run says why. Own temporary folders come in a second step.
- Which tests join is fixed once per run. Tests that arrive later stay on one worker until a new run, and the report says so plainly. A run never changes course halfway; a changed setting or no answer from pytest means that nothing starts and nothing is altered,
  and the same command gives the same answer.
- One setting can switch the whole thing off (`PTM_JUDGED=apart`). A run begun before the change stays as it is.
- Compared runs are new runs, started with `init` after their contract is amended.
- No existing test file changes (a rule of the source repository, not of the coordinator). Tests are written from the design by someone who has not seen the code.

## The first case: return-rules-2
Windows, 16 processors, finished (DONE). Contract of 13 tests. T1 to T3 list one resource, the same process-wide file-access audit hook, and have no confirmation yet; T4 to T13 list none. No test is out of process as far as recorded. Recorded: 66 killed, 2 survived.
T4 to T13: 332 s on 15 workers; T1 to T3: 720 s on one worker. No project `--basetemp`; time limits on Windows are never `signal`.

## How the code works today
- `group_key` makes a test with any resource serial; `groups_of` gives up to four groups (safe or serial, in process or not). `waves`: every safe group with the first serial group present, each further serial group alone. A session runs one new pytest process per mutant; its workers share project copy, home, temp folder,
  environment and ports. Mirrors are per group, not per worker.
- Copies of a test with a resource never overlap each other today; the suite puts such tests in one process after the batches.
- Only `launch_sessions` starts mutation sessions (MUTATION, `prove`, `recheck`, FINAL). `green-check`, `prove`, `improve-check` are commands without a phase check.
- `resume` at DONE can take in units built later (`--built-pieces`) or a changed contract. IMPROVEMENT adds and strengthens tests; DIAGNOSIS repairs them.

## Faults found, by theme
**Which tests, and when**
1. `green-check` may run before the first `advance`, and BASELINE then adopts its record. Greens made without the first run of copies together can so let a test into a full batch. [code] An existing test uses this order, so it cannot be refused.
2. A test that IMPROVEMENT adds can be the first one with a confirmation; settings can change between commands. A check made only at BASELINE and MUTATION misses both.
3. Sending a run back to BASELINE loses the improvement item under way, skips the audit of a repaired test, or reopens a blocked or finished run. [me]
4. One broken, missing or hanging test file must not keep every test off the batches, nor block a run that today goes to DIAGNOSIS.
5. Test ids can be reused after a contract is re-read; an entry can stop qualifying; left-out tests of unbuilt units are not part of the run yet. `prove` reuses its record by digests that name neither the group nor the pass. [me]
6. A refusal through `fail` or `count_refusal` writes to the run and blocks it after five.

**Company**
7. When every test of the first serial group moves out, the next serial group takes its place beside the safe groups. It then gets company it does not have today, and a `signal` limit or a one-sided `serial_with` can turn that into a false kill. [me]
8. `serial_with` may name a test on one side only. Copies honour that (`_may_overlap`), waves do not.
9. Mixing such tests into the sessions of tests without resources changes those sessions' nodes, width and results.

**The confirmation**
10. A repaired or strengthened test keeps its contract entry, so nobody judges its confirmation again on the new text. [me]
11. When the code, a conftest or a shared fixture changes under it, nobody does either. For a contract written before the code, the confirmation is never judged on the real code. A mutant that writes another value to one fixed file can then fail a neighbour: a false kill that one worker would not give. [code]
12. Two copies that overlap prove little unless they really meet; a clash inside a body shows only when the bodies overlap. Equal writes to one place, and what only a mutant does, never show.
13. Hypothesis's constants cache in the project is written without a lock. A property test with another resource must not start to share it.

**Time limits and evidence**
14. pytest-timeout's `thread` method ends the whole process with exit code 1. In Gremlins' pre-scan that is taken as finished, and the tests after the cut are missing: a lost killer or a false `survived`. This can happen today, on Windows too.
15. A process that dies early leaves an older kill log of the same mutant in the store, and it can be read as new.
16. A rule that switches limits off must not reach a pytest that a test itself starts, in a new process or through `pytest.main`; it must keep its own limits and must not touch the outer one's kill log.
17. A `signal` limit fires as a normal failure, so a crowded machine can make a false kill. A test can also set such a limit while it runs.
18. The runner starts with a plain Python that has no pytest, so no module it imports may import pytest.
