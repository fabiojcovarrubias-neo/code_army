# cc-scaling: saved for later

Postponed by the owner on 1 January 2027, until it is needed. Nothing in this folder is installed, and none of it is finished.

## What it is for

Make the test and mutant runs of execute-testing-forces as fast and cheap as possible without weakening a check. First by running the
largest possible batches on the local computer, then, only when that pays off, on a larger AWS machine that is stopped when idle.

## When to pick it up

When full test runs hold up the work. Three recorded full runs took 47 to 71 minutes; their mutants took only 6 to 10 of those. The rest
is mostly tests that repeat or wait for each other (`findings/time-breakdown.md`), so the local part comes first and needs no AWS.

## Merged and working (`skills/execute-testing-forces/scripts`, `be0279f`)

- Test copies run at once, up to the processors and free memory, except the copies of a test with its own temporary folder or a shared
  resource: `ptm_copies.py`, `ptm_backend.py`.
- A test past its limit ends with its whole process tree: `ptm_item_tree.py`.
- After a stopped run, finished green tests are reused. After a change, only affected tests run again.
- `ptm_scale.py` compares machines by time, but only its tests call it.

## Not merged

| What | State |
|---|---|
| `code/cc-scaling-vm.patch` | The local side of the AWS machine and a run-time estimate. Last audit still pending. |
| `code/ptm-full-batches-1-committed.patch`, then `-2-uncommitted.patch` | Shared-resource tests in full batches, and a processor limit. Its design was given up. Use it for ideas only. |
| `aws/build_vm.sh`, `aws/trial/` | The machine's setup and a trial package. Neither ran on AWS. The package's skill files were older than `be0279f`. |
| `probes/mutant_start/` | A measuring script, never run. Its corrections were not checked. |

The patches were made in the private source repository, where the skills live under `.claude/`. They do not apply to this repository and
are for reading: they show the changes with some lines around them, and new files in full.

## Known faults in the runner (details in `findings/facts.md`)

1. A coverage pre-scan cut short by a test's time limit can hide a kill. Found by reading, never reproduced.
2. An old kill log can be read as new when a mutant's process dies early.
3. Low memory cuts the number of workers without saying so.
4. A test that starts a mutated file with `python -m` can give a false kill.
5. Copies were meant to start longest first, but start in contract order.
6. There is no AWS part, so no time or money limit for a machine.

## How to pick it up again

1. Read `behaviors.md`: 50 intended behaviors, each marked as the owner's or as added by an assistant. **The list was not independently
   audited.** B03, B44 and everything dated 19 December are cited from notes of earlier work, not from the original messages.
2. Check `findings/facts.md` against the runner of that day.
3. The owner reads and approves `brief.draft.json`. **It is a draft and was never approved.**
4. Run designing-c4-architecture on the brief, then jaao on the result.
5. Three checks, each by an independent pair: every behavior is still in the design; the architecture JSON holds every behavior the tests
   will need; the jaao diagram is updated where a behavior needs it.
6. Build with the testing skills, in slices where it is large enough. Before any AWS use, rebuild and audit the trial package; the owner
   approves each first step there.

## What is in here

| Path | Content |
|---|---|
| `behaviors.md`, `brief.draft.json` | What it should do |
| `older-plan-extracts.md` | The parts of the unpublished plan and decision record that the behaviors cite |
| `findings/` | Facts with their audit, one evaluator's advice, the time breakdown, why work waits, faults any design must face |
| `aws/` | Permissions, runner plan, setup script, trial package |
| `probes/` | Small measuring scripts |
| `code/` | The unmerged code |
| `history/` | Older designs and reports, kept to explain the code |

Private details were replaced. `<HOME>`, `<WORK>`, `<NOTES>`, `<SOURCE_REPO>` and `<CODE_ARMY>` stand for folders; `ACCOUNT`, `INSTANCE`,
`BUCKET` and `REGION` for AWS names. Scripts need them filled in. Test files end in `.py.txt` so that pytest does not collect them.
Commit ids other than `be0279f` belong to the source repository.

Not kept: the plan and the decision record as a whole, owner messages, the packed trial archive (`aws/trial/package.py` builds it),
designs that only earlier versions of these replaced, and one page of advice whose audit found five major errors.
