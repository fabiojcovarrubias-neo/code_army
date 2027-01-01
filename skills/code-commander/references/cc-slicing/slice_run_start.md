# CS-3 A slice's start over finished tests

## 1. Identity
- Contract CS-3, version 1.1. Status: draft 2026-12-30. Owner: the Architect.
- Component: the start of a slice's run in cc-testing (Code Commander's testing flow): its hooks in
  `tools/code_commander/` and `--entries new` in deploy-testing-forces.
- Rank: below Code Commander contract §11.1 "A slice's scoped start", which it carries out.

## 2. Purpose
Slices go through cc-testing one after another. Today every run must write all its tests anew, so a
second slice cannot build on the first one's. After this change its run starts with a scoped deploy
run that adds tests to the finished ones, provided none of these was weakened in between.

## 3. Scope and terms
- "Record": a `slicing_record.json`; CS-2 §6 states its format. "Deploy `init`": `lt_run.py init`.
- "Slice's run": a run that a record names (`run_name`) for a slice in state `started`, while that
  record holds a slice in state `done`. The first slice's run is none: it starts as today.
- "Finished run": the deploy run whose `test_contract.json` (the "finished contract") the last
  `deploy-done` row of the last done slice's run names. "Last" is by the record's order.
- "Carried tests": the tests of the finished contract as it stands in the run's base commit.
- "Scoped start": a slice's run's deploy `init` with `--scope`, before the run has a `deploy-done`
  row. "Named": a test id given in `--entries`. "DONE": the scoped run's DONE, with its merge.
- "Blob": a file's git blob id, so that line ends changed by git's own settings do not count.

## 4. Dependencies
Git; the record, and the ledger and expectation log of the last done slice's run, all read only;
CS-1's stubs in existing files. Python standard library only. No slicing component is called.

## 5. Functional requirements
**Finding the finished tests.** While a run has no `deploy-done` row, each deploy `init`:
- **SS-1** SHALL look for the run's folder name as `run_name` in every
  `.code_commander/slicing/*/slicing_record.json`.
- **SS-2** SHALL be denied when a record is damaged: not readable as UTF-8 JSON, or one of
  `accepted_plan_digest`, `slices` and a slice's `slice_id`, `state` and `run_name` is missing or
  not as CS-2 §6 says. It is never treated as naming no run.
- **SS-3** SHALL be denied when more than one slice names the run, in one record or in several, or
  when the slice that names it is done.
- **SS-4** SHALL, but for SS-13, be decided and recorded as today when no slice names the run, or
  when its record has no done slice.

**What a slice's run may start.** Until its `deploy-done` row, a deploy `init` SHALL be denied:
- **SS-5** when the last done slice's run has no `deploy-done` row; no earlier slice stands in;
- **SS-6** unless `--scope` names the finished run's folder, so also when there is no `--scope`;
- **SS-7** when `accepted_plan_digest` is null. Otherwise the plan authorises the start, and the
  Architect is not asked;
- **SS-8** when it names a carried test, unless this run's ledger holds the Architect's approval of
  that test since its last `scope-start` row, as today for a registered entry.

**The finished tests are unchanged.** A scoped start SHALL also be denied:
- **SS-9** when the run file has no base commit, or one that git does not know;
- **SS-10** when the finished contract, the finished run's `state.json` or a carried test's file is
  not in the base commit, whether git ignores it or not, or when the finished contract there is no
  readable UTF-8 JSON (ruled 2026-12-30);
- **SS-11** when one of these differs between the base commit and the working tree: a file in the
  finished run's folder, a carried test's file, or any `conftest.py`. An edited, deleted or added
  file differs, staged or not, committed since or not; a renamed file is one deleted and one added.
  Only files that git tracks or would track count. No other file matters;
- **SS-12** when, for a carried test, the latest expectation row in the last done slice's run is
  missing or does not hold the blobs its test file and the finished contract have in the base
  commit. This finds a test weakened and committed between the two runs.

**`--entries new` in the hooks.**
- **SS-13** At a scoped start `--entries` may hold `new`, alone or beside ids. A deploy `init` with
  `new` that is no scoped start SHALL be denied, also in a slice's run after `deploy-done`.
- **SS-14** A scoped start SHALL run the probe each time, passed before or not, and ask also for
  `new-entries` and `stubs-in-existing-files` (§6). Every other deploy `init`, and one after an
  approved fallback, is probed or not as today.

**When the scoped start exits 0,** the hook SHALL record in this order; otherwise nothing:
- **SS-15** one expectation row for each carried test without an equal one in this run: the entry's
  `then` and both blobs as in the base commit, whatever the same tool call changed;
- **SS-16** a `scope-start` row: `claim` the scoped run's folder; `verdict` the named ids sorted,
  then `new` if given, joined by commas; `evidence` the accepted plan digest, followed by a comma
  and the approval's `ts` when a carried test is named;
- **SS-17** a `step-open` row that lists, as today, the carried test files still as registered. So a
  new test may share a carried test's file.

There is no `deploy-done` row yet, so every implementer handoff stays denied, as today.

**When a scoped run so started is DONE,** the hook SHALL record once, in this order:
- **SS-18** expectation rows, as after any merge today, where only the scope's tests may get a new
  expected outcome. These are the named ids and, with `new`, the ids in the scoped run's
  `state.scope.entries` that are not carried;
- **SS-19** the `scope-merged` row for the scope's tests, never for the word `new`;
- **SS-20** a `unit-built` row for each carried test that is not named, and for no other test. A
  later handoff that names one is a repair and spends a round;
- **SS-21** a `repair-recorded` row for each round in the finished run's `state.repairs`, with
  today's fields, and nothing else for it: no expectation row, no success. Later rounds as today;
- **SS-22** last, the `deploy-done` row, which names the finished contract. From here on the run is
  as any run after its whole-scope deploy, and no rule from SS-1 to SS-12 applies to it.

**Open questions.**
- **SS-23** After such a start, code SHALL wait only for an answer to the questions of the merged
  contract that the finished contract did not list in the base commit. An answer to the whole list
  counts too. The earlier ones were answered before the finished slice's code was written.

**`--entries new` in deploy-testing-forces.**
- **SS-24** `init` SHALL accept `new` once, alone or beside ids. The ids keep today's checks. With
  `--split`, `new` is refused as no test id.
- **SS-25** With `new`, `state.scope` SHALL hold `named`, the given ids in their order, and
  `entries`, first the same and after each accepted write round that round's ids.
- **SS-26** With `new`, a write round SHALL be refused when its own `tests` list, carried rows not
  counted, is empty, and for a missing named id, an unnamed id of the finished contract, or an id in
  the finished run's `cut`. Other ids are new tests.
- **SS-27** An id that a later round leaves out SHALL be cut in the scoped run as today: it is not
  merged, and using it again is refused.
- **SS-28** With `new`, `LT_ITEM` SHALL be `scoped new`, or `scoped new,<named ids>`.

**The project's `.gitignore`.**
- **SS-29** The line `.lean_tests/` SHALL go; the file SHALL end with `!.lean_tests/*/kept/**`,
  `.lean_tests/*/evidence/` and `.lean_tests/current`. A commit holds contract, kept stubs, state.

## 6. Interfaces
```python
# tools/code_commander/slice_start.py: new. It imports neither skill_records nor testing_run.
class SliceStartError(RuntimeError)   # its text is the reason of the denial
class FinishedTests(NamedTuple)       # finished_run: ActiveRun, contract: Path (absolute),
                                      # plan_digest: str | None
class CarriedTest(NamedTuple)         # entry: dict, blobs: str, as in an expectation row:
                                      # "<test file>=<blob>;<finished contract>=<blob>"
def finished_tests(run: ActiveRun) -> FinishedTests | None   # None: SS-4. Raises for SS-2, 3, 5
def carried_tests(run: ActiveRun, finished: FinishedTests) -> list[CarriedTest]
    # in the contract's order, all read from the base commit; raises for SS-9 and SS-10
def start_fault(run: ActiveRun, finished: FinishedTests) -> str | None   # reason by SS-9 to 12
def earlier_questions(run: ActiveRun) -> tuple[str, ...]
    # SS-23; () when no scope-start row stands before the deploy-done row, or git cannot tell
# skill_probe.py
def missing_capabilities(deploy_script: Path, slice_start: bool = False) -> list[str]
```
Changed inside, with today's signatures: `_deploy_init_gate` and `probe_gate` in `testing_run.py`;
`_record_scope_start` and `_record_scope_merges` in `skill_records.py`; `open_questions_denial` in
`stop_routes.py`; `open_scope` and `write_errors` in `lt_scope.py`; `advance_write` and `_item` in
`lt_run.py`.

`capabilities`: `scoped_deploy` gains `"new_entries": "new"` and `"stubs_in_existing_files": true`;
the rest stays. For any other value the probe names `new-entries` or `stubs-in-existing-files`.

A denial is today's PreToolUse denial. Rules are checked in this order (option spelling and probe
come first, as today, with today's text), and the reason of the first that fails holds this text:

| Rule | Text |
|---|---|
| SS-2 | `the slicing record <path> is damaged`; it looks at no field but those SS-2 names |
| SS-3 | `name this run for more than one slice`, else `name this run for a slice that is done` |
| SS-5 | `the last done slice's run <run name> has no deploy-done row` |
| SS-6 | `this slice's run starts with a scoped deploy run over <finished folder>` |
| SS-7 | `the slicing record holds no accepted plan` |
| SS-8 | today's text for a registered entry, with the ids |
| SS-9 | `the run file names no base commit that git knows` |
| SS-10 | `not in the base commit: <paths>`, else `cannot be read in the base commit: <path>` |
| SS-11 | `changed since the base commit: <paths>` |
| SS-12 | `not as the last done slice left them: <test ids>` |
| SS-13 | `--entries new belongs to a slice's scoped start`, but today's text if that fails too |

Paths are relative to the project root, with `/`; lists are sorted as text, joined by `, `. SS-26
refuses with `tests: none written` alone or, for each id, `T1: named in the scope, but not in the
write round`, `T2: a test of the DONE run that the scope does not name`, `T9: a cut id of the DONE
run`.

## 7. Invariants
- A denied start leaves no expectation, `scope-start`, `step-open` or `deploy-done` row.
- A run that no record names gets the same decisions and rows as today, but for SS-13, and a deploy
  run without `new` the same files and messages. Existing hook and scope tests stay as is, green.
- `registered_contract` stays as it is: only a `deploy-done` row registers a contract.
- A detail this contract does not settle is left to the implementer, whose choice preserves the
  intended behavior as this contract and the design's JSON (§10) state it. Still asked is a
  detail that could change that behavior, weaken a finished test, let an unaccepted plan be built,
  lose or mix work, or change what the Architect sees (ruled 2026-12-30).

## 8. Limits
- No hook protects the record. The start trusts that its digest is not null and does not read the
  plan; an edit by hand could stand in for an accepted plan.
- A `conftest.py`, kept stub or state changed and committed between two runs is not found; SS-12
  covers the carried tests' files and the contract.
- A damaged record of another slicing run stops every deploy `init` before `deploy-done`, by design.
- A scoped run that ended BLOCKED may leave changes in a carried test's file. They must be taken
  back before the next start. Each start that names a carried test needs its own approval.
- A slice that writes no test cannot finish its scoped run and pauses for the Architect.

## 9. The texts
Changed in the same build, in meaning:
- deploy-testing-forces `references/schema.md`: SS-24 to 28 and the two new capabilities.
- Its `SKILL.md` step 6: `--entries` may hold `new` when a slice's run starts.
- `.claude/agents/lt-author.md` step 8: with `new` in `LT_ITEM`, write the named tests and the new
  ones the evaluation needs, under ids that neither the DONE run's contract nor its `cut` holds.
- code-commander `SKILL.md` step 2: in a slice's run, ask only the questions of SS-23.

## 10. Verification
- Tests first, through deploy-testing-forces. Every SS number but SS-29 needs a test, and so does
  every case under `required_cases` of this change in
  the slicing design's `model/containers.json` (not distributed), the critical and major ones.
- Hook tests go through `claude_hook.respond`, on a real git repository with the lines of SS-29.
  "The real parts together" is run in the proof, once CS-1, CS-2 and SS-29 are in place.
- SS-8, 11, 12, 15, 18 and 22 carry the most risk: a weakened test accepted, code before tests.
- `tests/fixtures/code_commander/skill_capabilities.json` is captured again from the real script.
- Install conditions, checked by the reviewer because no stub can make their test fail: SS-29, and
  `tools/code_commander/slice_start.py` in the tuple `CODE` of `.claude/lib/sync_from_repo.py`.

## 11. Out of scope
Stub rules (CS-1), the record's writing (CS-2), digesting or judging a plan (CS-4), commits, the
stop after COMPLETE and the slicing loop (CS-5).

## 12. References
The slicing design's files (not distributed here; its text is code_army's
  `docs/code-commander/cc-slicing-architecture.md`): `model/containers.json`, `reviews/contract-plan.json` (CS-3).
Code Commander contract §3.6.1, §3.6.3 item 7, §11.1, §12.4, CC3-28, 30, 34, 36, 37.
