> Never finished. Its audit found open faults, named at the top.

# Step two, not designed to the end: the two protections and the old-session rule

Moved out of design-batches.md version 15 on 26 December 2026, by the coordinator's decision, to be built after step one. Its audit found faults that are
still open here: a note file's existence cannot mean "a limit fired"; a one-worker pre-scan that cannot write its note leaves coverage; pytester's inner pytest loads no
plugin; six smaller ones. 

Also open: rerunning `timeout` mutants with nothing else running.

Whether a session may simply set no limit of its own at all (D5) is a simpler way to weigh first.

## D7. Two causes of false kills, removed
Both can happen today, to tests without resources too. These fixes replace the coordinator's first rule, which took such projects out of
the parallel mode.

**Every place that starts the project's pytest, and what covers it.** "Folder" is fix 1, "limit" fix 2.

| Place | Folder | Limit |
|---|---|---|
| Gremlins session (`run_session`, environment from `session_env`) and all it starts: parent with the first unmutated run, pre-scan whole or split, mutants, confirmation runs | yes | yes |
| Test copies in BASELINE, `green_once` and checkpoints, plain and measured (`ptm_copies._copy`) | yes | none: R |
| The pair (`ptm_meet.py`), each of its two processes | yes | none: R |
| Suite batches (`ptm_baseline._suite_process`) | yes | none: R |
| INIT's single run (`run_once`), red checks of both test-writing skills (`red_check`), kept tests on the real code (`lt_kept._green_one`): all three through `tf_code_checks.run_pytest_node` | yes | none: R |
| `pytest --help` and `--version` (`randomly_loaded`, `lt_init`), and lt_init's collection in an empty folder | none: no project test runs | none: no timer is set |
| Pytest processes that a project's test starts itself | inherited through the environment; a `--basetemp` on their own command line is left alone | yes in a session: its limit notes against the mutant or session it runs in. It never deletes a note and never writes a kill log |

R: a limit that fires there makes a test red, never green and never a kill, as today. On a crowded machine it can be a false red, which DIAGNOSIS or
the red check's own message shows. Baseline seconds and coverage are taken from green copies only.

**When a `signal` limit can fire, and what can come of it** (pytest-timeout sets its timer per test, from before the setup to after the teardown, or around the
body alone with `func_only`):

| When | Result in a mutant's process | Covered by |
|---|---|---|
| Collection; session end | no timer is set | nothing needed |
| Fixture setup or teardown | `invalid` (failures outside `call` only), or `killed` together with another test's failure | fix 2 |
| Test body | `killed`; `survived` when the test itself swallows the failure | fix 2 |
| Any of the three, and Gremlins ends the process afterwards | `timeout`, without a kill log | fix 2: the note is on the disk at once |
| `pardoned` mutants | no process runs | nothing needed |
| A kill at collection (`<collection>`), or a fresh row without a valid log | `invalid`, or the session is refused, as today | nothing needed: no test ran, or nothing is classified |
| Parent's unmutated run | Gremlins skips mutation | fix 2 |
| Pre-scan | missing coverage: a lost killer or a false `survived` | fix 2 |
| Confirmation run | only its duration or its collection counts; it can only turn a result into an error | fix 2 repeats the group; more than needed, never less |
| `session_timeout`, between two tests | killers can be missing | none: a mechanism of its own, named below |

**1. A temporary folder for each process.** With pytest-gremlins 1.15.1, mutants that run at once under one `--basetemp` delete each
other's files, because pytest clears that folder at every start (fixed in 1.19.0, #1319). The same happens between copies, the two processes of a pair,
suite batches and red checks that run at once; there it gives false reds, and a judged test that uses `tmp_path` could hardly pass its pair.
- When a project's settings, environment or conftest set `--basetemp`, each pytest process of the places marked "yes" uses its own new folder inside
  it. It does so after the project's conftests and before pytest reads the value, and creates the parent folder if that is missing.
  Without `--basetemp` nothing changes. A folder given on the process's own command line, as Gremlins does for the parts of its split pre-scan, is left alone.
- Gremlins' parent process still knows the shared path, and later deletes the numbered folders of its pre-scan there. So our folder
  names are never plain numbers: they are a letter and eight random hexadecimal digits, always the same length. Two split pre-scans never share those
  numbers: a wave has at most one in-process group with more than one worker. The waves must keep that.
- Each process writes its folder's path to a list its starter gave it before it makes the folder, and removes the folder when it ends. When the process it started is
  over, the starter removes what is left on that list, and nothing else. The runner keeps its lists in the run folder; after a killed runner the next launch cleans up, once D8
  found nothing alive. A red check that is itself killed can leave an unused folder behind.
- A path that gets too long for a test fails first on the real code, never as a kill, because all folder names have one length. The test is red there, or the run goes back to BASELINE and, after five
  refusals, is blocked: the message names the folder and asks for a shorter `--basetemp`.
- It is one plugin module and one function that adds it to an environment, through `PYTEST_ADDOPTS` and `PYTHONPATH`, as `session_env` and the lean gate already do.
  Commands stay as they are. Four callers use the function: `session_env`, `_copy` (the pair included), `_suite_process` and `run_pytest_node`. The module lies in testing-forces,
  which the other two already import, and needs only pytest's own hooks. Moving to pytest-gremlins 1.19.0 means deleting that module, the function, its four calls and its tests; what
  1.19.0 does not cover (copies, suite, red checks) then has to be decided anew.

**2. A `signal` limit that fired is checked alone.** A crowded machine can pass such a limit, and 2.4 counts the failure as a kill. In a pre-scan
it cuts a test's coverage short: Gremlins then never picks that test for some mutants, which loses a killer or gives a false `survived`.
- **The note.** The guard wraps the handler that `pytest_timeout_set_timer` installed and writes a note to the disk the moment it runs, before the test sees the
  failure, in every process of a session. It sees the event, so it does not matter where the limit came from. A mutant has a note file of its own beside its kill log,
  named after its id; the guard deletes both when the mutant's process starts. Only the outermost pytest of a mutant does that and writes the log: it leaves the
  mutant's id in its environment, and a guard that finds its own mutant's id there, in a pytest the test started, does neither. Every other process has one file in a folder of its session. So a
  mutant's note never repeats a whole group. The kill log has the field `alone`.
- **Alone** means: a session with one worker and no other session of the run beside it.
- **The rule.** Whatever the class, a mutant whose note file exists is **unsettled** unless its session ran alone. A `killed` or `survived` also needs a log with
  the field `alone`. And while another process of the session has noted a limit, every mutant of the group is unsettled, unless that session ran alone.
  An unsettled mutant is never classified, merged or reported under any class.
- **The second run.** After the last wave of a launch, each group with unsettled results runs once more, alone, one group after the other,
  before anything is classified. This and a skip of Gremlins in the first run are no refused attempts.
  - Only mutants' notes: the unsettled mutants run again, and those whose selected tests changed; the rest comes from the cache. Under `prove --full` all targets
    of the item are forgotten by the cache once more, so they too run fresh in the second run, whose number, report and rows are the proof's. The proof's list `covers` holds fresh
    rows only, as today; `recheck` does not need it there, because a full proof keeps every row.
  - A note elsewhere: every mutant of the group runs again. A targeted session has no cache and runs again whole.
- **The second result counts as it is.** A limit that fires again in a mutant is a kill, as 2.4 says. One that fires again in the first unmutated run
  sends the run back to BASELINE and counts a refused attempt, as today.
- **Its cost.** The second run includes the group's unmutated run and its pre-scan on one worker. When only mutants had notes that is most of
  it; after a note elsewhere the whole group runs one mutant at a time, for that launch. Not measured.
- **The cache.** Before a session with the cache starts, the runner deletes, by mutant id, the entries of the mutants that are to run again and of no
  other: those that are unsettled, those whose log lacks the field `alone`, and a proof's targets; after a note elsewhere, every mutant of the group's
  target files. Without mirrors the groups share one cache; then another group's entry for the same mutant goes too, and only its next full
  session repeats it. Recorded rows stay in their tables until the new result replaces them, so no survivor is dropped without one. The
  notes of a session are deleted only after the entries are.
- **When something fails.**
  - The runner dies in between: the notes and logs are on the disk, and `alone` is known from the session's own folder. The next launch of that group deletes those entries first, runs
    as usual, and runs again alone what is unsettled then. Finished, settled mutants stay in the cache.
  - A mutant's log cannot be written: its row is `invalid`, which the report counts as `unresolved`, or the session is refused (D10).
  - Every process opens its note file before the first test. One that cannot open it, or cannot write to it when the limit fires, ends at once with `os._exit(4)`, never by a pytest
    exit, so no coverage is saved. A mutant is then `invalid`, never a kill. A pre-scan, whole or split, leaves no coverage: Gremlins drops it and gives every mutant every
    test. The first unmutated run ends the session, which is refused.
  - A note that exists and cannot be read counts as "a limit fired".
  - The second run is cut off or refused: an interrupted session as today, with the next `advance` repeating it up to the cap. The message and
    the blocked run's text name the unsettled mutants, and `report.json` has the list `unsettled`. A run with one never reaches DONE.
- **Runs begun before this change.** Their logs lack the field, so their cached results are never reused. Rows classified under the rule carry `settled: true`
  in `mutants.json` and in the classes files. In MUTATION a finished group with a row without it runs again. In FINAL such a group gets its full session, as when a
  mutant has no row yet. The price is one repeat of the mutants of each unfinished run.
- **Older pytest-timeout.** The hook exists since 2.1.0. With an older one where Python has SIGALRM, every session of the run has one
  worker and runs alone, and the notice and `report.json` give the reason and the remedy: upgrade pytest-timeout.
- Without SIGALRM (Windows), or without pytest-timeout, no limit is ever noted and nothing runs twice.
- **All of it sits in `launch_sessions`**, the one place that starts sessions for MUTATION, `prove` and FINAL, so `--full` is covered too.

## D8. An old session is never raced
A killed runner can leave its Gremlins sessions alive. A second session over the same folder, port or cache would race them.
- While a session of a killed runner is alive in this project, `advance` and `prove` start none. They say which processes live and that the
  human ends them, exit as a refusal that counts nothing, and go on at the next call once those are gone. This comes before `recover_marker`
  and before any entry, store or folder is deleted. The interruption itself still counts once, as today.
- Sessions start through `ItemTree`, which the runner's other items use. On Windows the system then ends a session with its runner, so none is
  ever left. On Linux one record per session (process id, start time, boot id) lies in one folder for the whole project, so that a new run sees
  it too. The started process waits for a go-ahead that the runner gives once the record is on the disk; when the runner dies first, the
  process ends without running Gremlins. `ptm_item_tree.py` imports `ptm_gremlins.py`; the start must sit where no circle arises.
- On Linux a second run started on purpose in the same project is refused while the first one's sessions run.
- A `session_running` marker written by the code before this change names no process. The run refuses until the human confirms, with
  `advance --old-session-ended`, that none runs; the confirmation is written to the run's log.


## Acceptance rows of step two
   - **Temporary folders, on real processes.** Two sessions, and two mutants of one session, that disturb each other through one `--basetemp`: a false
     kill without the fix, none with it, at full width. The setting comes once from the settings and once from a conftest. No folder is left,
     also after a mutant was ended early or the runner was killed, and no other file under `--basetemp` is touched. Without `--basetemp`, a split pre-scan
     uses the folders Gremlins gave. A path that gets too long gives the message that names it, never a kill.
   - **The other places.** With one `--basetemp`, each of these at once and seen to clash without the fix: two plain copies of a test that uses `tmp_path`, a plain and the measured copy,
     the pair of a judged test, two suite batches, two red checks, and a kept test beside a red check. All green or red as when run alone. A pytest a test starts itself with its own `--basetemp` keeps it.
   - **A fired limit, on real processes (Linux).** A `signal` limit that fires under load and not alone, in a mutant: a false kill without the
     fix; with it the mutant runs again alone and has the class and killers of a one-worker run. The same with a marker added while the
     test runs, in a targeted session, in `prove` and in FINAL. One that also fires alone is `killed`.
   - The same limit in a fixture's setup and in its teardown (`invalid` without the fix), swallowed by the test (`survived`), and followed by Gremlins ending the process (`timeout`): each
     runs again alone and gets the class and killers of a one-worker run, and no other mutant of the group runs again for it.
   - A test that starts a pytest of its own, in a new process and in the same one, after a limit fired in an earlier test of the mutant: the note is still there, and the log is the outer one's.
   - `prove --full` with a settled target and another mutant unsettled: the proof passes and its targets are fresh in the session it names. With two targets both are.
   - One that fires only in the pre-scan: without the note a killer is missing; with it the group runs again and equals a one-worker run. One
     that fires only in the first unmutated run: the group runs again and no attempt is counted; if it fires alone too, back to BASELINE and one is counted.
   - The second run overlaps no other session, and when only mutants had notes it runs those and the ones whose selected tests changed, no others.
     Cache entries of all other mutants are still there afterwards.
   - A mutant's log that cannot be written is never `killed` or `survived`. A pre-scan that cannot write its file, split and whole (one worker), costs no killer; the
     first unmutated run that cannot is refused. A file that cannot be read makes the group run again.
   - The second run is cut off, and also refused until the cap: the run names the unsettled mutants, `report.json` lists them where a report is written, and
     the run does not reach DONE.
   - The runner killed before the second run, with a note from a mutant and with one from the pre-scan: nothing unsettled is classified by the next
     `advance`, and settled mutants do not run again.
   - A run of the old code with a false kill and a false `survived` planted in rows, logs and cache: neither is in the report, with and without
     `--full`, and with `prove --full`; a group done in MUTATION runs again. The old rows stay in `mutants.json` until the new ones are written.
   - pytest-timeout older than 2.1.0 where SIGALRM exists: one worker, alone, with reason and remedy in the notice and the report.
   - **Old sessions (Linux).** Two sessions in one wave, runner killed, one session ended and the other alive: `advance` starts nothing, deletes nothing,
     names the live one and counts nothing for the wait; once it ended the run goes on. With `--basetemp` and without. The same for a new run in the project.
     The runner killed between start and record: Gremlins never runs. A marker of the old form is refused until confirmed. On Windows no
     process of a session outlives its runner.

Also open (coordinator, 26 December, 12:45 UTC: left out of the first build): decide each contract test's place once, at the first BASELINE that collects it, so that shared-resource tests that arrive after DONE join the
full batches in the same run.
