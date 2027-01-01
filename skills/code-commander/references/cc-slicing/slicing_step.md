# CS-5 Slicing Step

## 1. Identity
- Contract CS-5, version 1.1. Status: written 2026-12-30, installed only with amendment A3 (§4). Owner: the Architect.
- Component: Step Sequencer, `tools/code_commander/slicing_step.py`, and one change each in
  `claude_hook.py` (the stop gate) and `run_state.py` (ST-33) of the same folder.
- Rank: below the Code Commander contract, above the implementation parts of the design (§12).

## 2. Purpose
Slicing puts the slices of a plan through cc-testing (Code Commander's testing flow) one after
another. This component is the one command that says what comes next. First it does the work that is
due between two slices: commit, record, code map. The stop gate sends the session back to it.

## 3. Scope and boundaries
- It judges no plan (CS-4), writes no slicing file itself (CS-2) and starts no agent or run.
- It alone, of all parts of slicing, commits and updates the code map. It never pushes.
- Caller of the command: the slicing loop, a section of the code-commander skill. Calls for one run
  come one after another; two that overlap are not protected from each other.

## 4. Dependencies and context
- Python 3.12, standard library only; git and graphify as installed commands.
- CS-2's `slice_progress`, `record_audit_request`, `record_planning_rounds`,
  `record_started_slices`, `record_finished_slice`, `SlicingRecordError`; CS-4's `plan_standing`.
- Of Code Commander: `state_key` (the tree id of the working tree), `latest_verdicts`, `CLOSED_KIND`
  and `stopped`, used as they are, but `run_state._git` reads git's text as ST-33 says.
- git ignores `.code_commander/` and `graphify-out/`, and of `.lean_tests/` only `*/evidence/` and
  `current` (CS-3), so a slice's commit holds the finished tests, their kept stubs and their state.
- Amendment A3 of the Code Commander contract allows these commits and the gate's instruction.

## 5. Functional requirements
Terms:
- "Slice's run": the cc-testing run the slicing record names for a slice, with its files in
  `.code_commander/runs/<its name>/`. It is "accepted" when its ledger has a row of `CLOSED_KIND`,
  "stopped" when it is not accepted and `run_binding.stopped` says so. Without files it is neither.
- "Accepted tree": the one `state_key` that the latest verdict rows of all partitions in the run
  file's `audit_partitions` hold, each ACCEPTED. Rows of other partitions do not count.
- "Changed": what `git status` shows, each untracked file by itself. In every comparison a renamed
  file counts under both its names.
- "Map file": `.planning/graphs/graph.json`. "Pause": the step is `paused` with a reason (§6), and
  the call does nothing more.

- **ST-35** A call SHALL do these parts in this order, each from what is true at that moment.

**Part 1: read**
- **ST-1** The project root SHALL be the innermost folder, from the current one outwards, that holds
  `.git`, a folder or a file.
- **ST-2** With `--architect-answered` the planning rounds SHALL be recorded as 0 before all else.
- **ST-3** A changed path is the contract only when it equals, as a whole, the plan's `contract`
  written with forward slashes (`Path(contract).as_posix()`). For `""` no path is the contract.

**Part 2: finish a slice**, only when a slice is started and its run is accepted
- **ST-4** When any path but the contract, the map file included, differs between the accepted tree
  and the working tree, it SHALL pause.
- **ST-5** When the tree of HEAD is not the accepted tree, it SHALL add one commit whose tree is
  exactly the accepted tree. No working file changes, so a later contract change stays uncommitted.
- **ST-6** When it fails, or HEAD's tree is then another one, it SHALL pause; a commit made stays.
- **ST-7** Only then SHALL it record the slice as finished, and go on.

**Part 3: settle**, only when no slice is started and at least one is done
- **ST-8** It SHALL commit the contract if that is changed (ST-20) and bring the map up to date
  (ST-22), also when the plan is not accepted.

**Part 4: the plan.** `plan_standing` is asked again. When it is not accepted, the first that fits:
- **ST-9** The planning rounds are 8: it SHALL pause, with the standing's defects.
- **ST-10** To be corrected: it SHALL add one round, then at 8 pause as in ST-9; else the step is
  `correct plan` with the standing's defects.
- **ST-11** Not audited, and `audit_without_verdict` is true: it SHALL add one round, then at 8
  pause as in ST-9, else do as in ST-12.
- **ST-12** Not audited: it SHALL record the audit request with `plan_digest`; the step is
  `audit plan`.

**Part 5: the slice**, with an accepted plan: ST-13 and 14, then the first that fits of ST-15 to 18
- **ST-13** When the plan lacks the started slice and that slice's run is not stopped, it SHALL
  pause and leave the record and the build contract as they are.
- **ST-14** Otherwise, when the record holds a slice, it SHALL give the recorded slices that the
  plan still has to `record_started_slices`, with the plan's texts and their recorded run names.
  So a stopped slice that left the plan leaves both files.
- **ST-15** A slice is started and its run is not stopped: the step is `continue slice`, with no
  commit, no map update and the same run name.
- **ST-16** A slice is started and its run is stopped: part 6, then it SHALL be recorded with a new
  run name; the step is `start slice`.
- **ST-17** A slice is not done: part 6, then the first such slice in the plan's order SHALL be
  recorded as started, beside those recorded before; the step is `start slice`.
- **ST-18** Every slice is done: part 6, then the step is `finished`.
- **ST-19** A run name SHALL be `<slicing run>-<slice id>-<n>`. n is the first number, from 1 or, in
  ST-16, from one above the recorded run's, for which no folder of that name stands in
  `.code_commander/runs/`.

**Part 6: make ready**
- **ST-20** It SHALL commit the contract if that is changed, also when git does not track it yet, by
  a commit that holds nothing else, whatever is staged.
- **ST-21** When anything but the map file is then changed, it SHALL pause.
- **ST-22** The map is current when the map file is a JSON object, its `built_at_commit` is the full
  id of a commit git knows, and nothing but the map file differs between that commit and HEAD. When
  it is not, it SHALL be updated, at most once in a call. An unknown id is no failed git command.
- **ST-23** An update SHALL copy the map file, if it is a JSON object, to `graphify-out/` (made when
  missing), run `graphify update .` in the project root and, when that exits with 0 and left a JSON
  object in `graphify-out/graph.json`, put that in the map file's place, uncommitted.
- **ST-24** When graphify cannot be started or exits with another code, or its result is missing or
  no JSON object, it SHALL pause. An unchanged `built_at_commit` is no failure.

**The stop gate**
- **ST-25** When `complete_stop` accepts COMPLETE, it SHALL write the closed row as today and then
  return `block_stop` with the instruction of §6 if the run is a slice's, else `None` as today.
- **ST-26** A run is a slice's when its name has the form `<slicing run>-S<k>-<n>` and the slicing
  record of just that slicing run names it, or CS-2 cannot read its files. No other is asked.
- **ST-27** Nothing else in the gate SHALL change; the next stop passes, as the run is closed.

## 6. Interfaces and data contracts
```
python -m tools.code_commander.slicing_step <slicing run> [--architect-answered]
{"step": "correct plan" | "audit plan" | "start slice" | "continue slice" | "paused" | "finished",
 "slice": text, "defects": [defect], "pause_reason": text, "slice_states": {slice id: state}}
```
- **ST-28** Standard output SHALL hold exactly this one JSON object, in UTF-8 on every system, and
  nothing of what git or graphify print. Its exit code is 0 for every step, `paused` included.
- `slice` is the slice to start or continue, else `""`. `defects` are CS-4's, given with
  `correct plan` and the pause at 8 rounds, else `[]`. `pause_reason` is `""` unless paused.
- `slice_states` gives each slice of the plan, and no other, as `not started`, `started` or `done`
  after the call's last change; `{}` when the plan or one of CS-2's two files cannot be read.

| Pause | The reason names |
|---|---|
| ST-4, ST-21 | the paths that differ or are changed |
| ST-6 | git's message, or that the commit does not hold the accepted tree |
| ST-9 to 11 | that 8 planning rounds ended without an accepted plan |
| ST-13 | the slice and its run, which must be stopped first |
| ST-24 | graphify's message, or what is missing |
| ST-31 | git's message, or the text of the error |

- **ST-36** The commit messages SHALL be `<slicing run> <slice id>: accepted in <slice's run>` and
  `<slicing run>: contract changed`.

The gate's instruction, one line given to `block_stop`; the project root has forward slashes:
```
slice run <slice's run> is accepted. Go on with the slicing loop of the code-commander skill; its
command, run in <project root>, is: python -m tools.code_commander.slicing_step <slicing run>
```
```python
# slicing_step.py
class NextStep(TypedDict)    # step, slice, pause_reason: str; defects: list[Defect];
                             # slice_states: dict[str, str]
def next_step(root: Path, run_name: str, architect_answered: bool) -> NextStep
def main(arguments: list[str]) -> int    # finds the root, prints, returns the exit code
# claude_hook.py: new; the instruction for a slice's run, else None. complete_stop calls it.
def slicing_instruction(run: ActiveRun) -> str | None
```

## 7. Invariants
- **ST-29** A call cut off at any point and then repeated SHALL leave the same commits, slice
  states, run name and build contract as an uninterrupted one. Its step may be `continue slice`
  where that one had `start slice`, and planning rounds may differ.
- **ST-30** No commit hook SHALL be skipped. No working file changes but the map file and what
  graphify and the commit hooks write.

## 8. Errors and edge cases
- **ST-31** A failed git command, `SlicingRecordError`, `RunStateError`, no checkout around the
  current folder, or a file that cannot be read or written SHALL give a pause, never a crash.
- **ST-32** When the slicing record, or the started slice's ledger or existing run file, cannot be
  read, or an accepted run has no single accepted tree, no commit, record or map SHALL change. Only
  the 0 of ST-2 may be recorded.
- **ST-33** git's message SHALL be read as UTF-8, with bytes that are none replaced.
- **ST-34** Wrong arguments, `--help` among them, SHALL give exit code 2, a fault not foreseen here
  1; both write to standard error and nothing to standard output.
- The next call tries again what paused, and goes on when it succeeds.
- No time limit is set for a git or graphify command: a slow one may be healthy (ruled 2026-12-30).
- No check is needed for an argument that breaks its type annotation: only our own code calls these
  functions (ruled 2026-12-30).
- A detail this contract does not settle is left to the implementer, whose choice preserves the
  intended behavior as this contract and its model file (§12) state it. Still asked is a
  detail that could change that behavior, weaken a finished test, let an unaccepted plan be built,
  lose or mix work, or change what the Architect sees (ruled 2026-12-30).

## 9. Acceptance scenarios
Run `r1`, accepted plan S1, S2, contract `docs/c.md`. "Accepted" as in §5, with tree T.
- **AC-1** (ST-4 to 8, 17, 19 to 23) Given S1 started, `r1-S1-1` accepted and `docs/c.md` changed
  since, then one commit has tree T, a second only `docs/c.md`, the map is updated once, and the
  step is `start slice` S2 with S1 `done`, S2 `started` and run `r1-S2-1` recorded.
- **AC-2** (ST-4) Given the same and a new file `docs/c.md.bak`, then the step is `paused`, the
  reason names that file, HEAD is as before and S1 is still started.
- **AC-3** (ST-16, 19) Given S2 started and `r1-S2-1` stopped, in a clean tree with a current map,
  then the step is `start slice` S2 and the record has `r1-S2-2`.
- **AC-4** (ST-2, 9, 10) Given a plan to be corrected and 7 rounds, then the step is `paused` with
  its defects; the same with `--architect-answered` is `correct plan`, with 1 round recorded.
- **AC-5** (ST-25 to 27) Given a Stop event with COMPLETE accepted for `r1-S1-1`, which the record
  of `r1` names, then the ledger has one closed row and the stop is blocked with the instruction for
  `r1`; the next stop passes. For `r1-S1-10`, which it does not name, the first stop passes.

## 10. Verification
- Tests first, through deploy-testing-forces, on real git repositories in temporary folders, with
  CS-2's and CS-4's real functions and a stand-in for graphify. Every ST number needs a test, and so
  does every case under `required_cases` in this component's model file (§12). That nothing else in
  the gate changes (ST-27) needs none: its existing tests show it, unchanged and green.
- ST-4, 5, 7, 15, 21, 25 and 29 carry the most risk: work is lost, or mixed into another slice.
- **Not a test:** one live run over two slices shows that the project's commit hooks let the commits
  through, that the map keeps its links, and that the session goes on after COMPLETE.
- The run that builds this changes the stop gate, so it takes its hooks from another checkout.
- The reviewer checks that `CODE` in `.claude/lib/sync_from_repo.py` names the new module.

## 11. Out of scope
Making or judging a plan, everything inside a slice's run, putting a stopped slice's files back, the
text of the slicing loop, and a pause after a slice that finished under the fallback.

## 12. References
- The slicing design's files (not distributed here; its text is code_army's
  `docs/code-commander/cc-slicing-architecture.md`): `brief.json` (G2 to G5), `model/containers.json`,
  `reviews/contract-plan.json` (CS-5, A3); this component's file is
  `model/components/slicing-script/step-sequencer.json`.
