# CS-2 Slicing Record Keeper

## 1. Identity
- Contract CS-2, version 1.1. Status: accepted 2026-12-30. Owner: the Architect.
- Component: Slicing Record Keeper, the module `tools/code_commander/slicing_record.py`.
- Rank: below the Code Commander contract, above the implementation parts of the design (§12).

## 2. Purpose
Slicing divides a contract into slices and puts them through cc-testing (Code Commander's testing
flow) one after another. Today nothing remembers which plan was accepted and how far the slices have
come, so an interrupted run could not go on. This component keeps that in two files.
It stores and gives back; it judges nothing.

## 3. Scope and boundaries
- It owns `slicing_record.json` and `build_contract.json` and is the only writer of both.
- They stand in `<project root>/.code_commander/slicing/<run name>/`, called the run folder. Git
  ignores it. It is never under `.code_commander/runs/`, where the run guard denies edits.
- The same folder holds `slice_plan.json`. This component never reads or changes it.
- Callers, by function call in the same process: the Step Sequencer and the Plan Gate, no others.
- Readers of the files: cc-testing (both) and the agent cc-slice-auditor (the slicing record). For
  them, a planned slice that is absent from the record is not started.

## 4. Dependencies and context
- Python 3.12, standard library only. No other component is needed.
- Callers check what they give: the Plan Gate, that a verdict belongs to the plan under audit; the
  Step Sequencer, which slice may start, that no slice is given twice, and the round count.
- Calls for one run come one after another; the slicing loop waits for each. There is no lock, and
  two calls that overlap are not protected from each other.

## 5. Functional requirements
A slice is "started" from its start until its work is committed, then "done". "Given" means passed
in the call. Requirements are matched by `requirement_id`, slices by `slice_id`.
- **RK-1** When nothing stands at a file's path, every call SHALL treat it as its empty form (§6).
- **RK-2** `plan_history` and `slice_progress` SHALL create and change no file or folder.
- **RK-3** When the run folder is missing, a call that records SHALL create it.
- **RK-4** `record_audit_request` SHALL set `audited_plan_digest` to the given digest.
- **RK-5** `record_planning_rounds` SHALL set `planning_rounds` to the given number.
- **RK-6** `record_plan_verdict` SHALL add the given digest, verdict and defects, unchanged, as one
  new last entry of `verdicts`, also when an equal entry is there.
- **RK-7** When the verdict is ACCEPTED, the same single write SHALL also set `accepted_plan_digest`
  to the given digest, `accepted_replan_reasons` to the given reasons and `planning_rounds` to 0.

`record_started_slices` gets every slice started so far, the one starting now included:
- **RK-9** A given slice absent from the record SHALL be added at its end, several in the given
  order, with state `started` and the given `run_name`.
- **RK-10** A given slice in state `started` SHALL keep that state and take the given `run_name`.
- **RK-11** The phase of a given slice that is not done SHALL hold exactly the given requirements,
  in the given order, and the given `what_to_build`.
- **RK-12** A done slice's entry in the record SHALL stay as it is, whatever is given for it.
- **RK-13** A done slice's phase, when it has one, SHALL keep its recorded `what_to_build` and
  requirement texts, lose each requirement whose id is no longer given for it, and gain none.
- **RK-29** A done slice without a phase SHALL get the phase that is given for it.
- **RK-14** A slice in state `started` that is not given SHALL leave both files.
- **RK-30** If a done slice is not given, it SHALL raise `SlicingRecordError` and change no file.
- **RK-21** After the call the build contract SHALL hold one phase for each slice then in the
  record, in the record's order, and no other phase. A phase may have no requirement left.
- **RK-15** The build contract SHALL be put in place first, the slicing record second.

The other calls:
- **RK-16** `record_finished_slice` SHALL set that slice's state to `done`; a done one stays done.
- **RK-17** `plan_history` SHALL return the two digests, the verdicts, the accepted reasons, and
  each slice of the record, in its order, with its state and the content of its phase.
- **RK-18** For a slice without a phase, `plan_history` SHALL return `requirements` `[]` and
  `what_to_build` `""`.
- **RK-19** `slice_progress` SHALL return the record's slices, in its order, and `planning_rounds`.
- **RK-20** `slice_progress` SHALL return `audit_without_verdict` as true exactly when
  `audited_plan_digest` is not null and no entry of `verdicts` has that digest.

## 6. Interfaces and data contracts
This is the only place that states these two formats. Both are UTF-8 JSON, one object per file, with
exactly the fields shown. A digest is text, or `null` when there is none.
```
slicing_record.json
{"audited_plan_digest": null, "accepted_plan_digest": null, "accepted_replan_reasons": [text],
 "verdicts": [{"plan_digest": text, "verdict": "ACCEPTED" | "REJECTED", "defects": [defect]}],
 "planning_rounds": integer,
 "slices": [{"slice_id": text, "state": "started" | "done", "run_name": text}]}
build_contract.json
{"phases": [{"slice_id": text, "requirements": [{"requirement_id": text, "text": text}],
             "what_to_build": text}]}
```
- Empty forms: both digests `null`, `planning_rounds` 0, every list `[]`.
- **RK-31** The text SHALL be indented by 2, with non-ASCII characters written as themselves.
- `verdicts` stand in the order recorded, `slices` in the order started. A `slice_id` stands at most
  once in `slices` and in `phases`. A slice's `run_name` is its cc-testing run; the functions' own
  `run_name` is the slicing run. A defect is an object of texts; CS-4 (Plan Gate) states its fields.

Public names of the module. Each `TypedDict` has the keys listed; `root` is the project root.
```python
class SlicingRecordError(RuntimeError)
Defect = dict[str, str]
class Requirement(TypedDict)    # requirement_id: str, text: str
class GivenSlice(TypedDict)     # slice_id: str, run_name: str,
                                # requirements: list[Requirement], what_to_build: str
class PlanVerdict(TypedDict)    # plan_digest: str, verdict: Literal["ACCEPTED", "REJECTED"],
                                # defects: list[Defect]
class StartedSlice(TypedDict)   # slice_id: str, state: Literal["started", "done"],
                                # requirements: list[Requirement], what_to_build: str
class SliceRun(TypedDict)       # slice_id: str, state: as above, run_name: str
class PlanHistory(TypedDict)    # audited_plan_digest: str | None, accepted_plan_digest: str | None,
                                # verdicts: list[PlanVerdict], accepted_replan_reasons: list[str],
                                # started_slices: list[StartedSlice]
class SliceProgress(TypedDict)  # slices: list[SliceRun], planning_rounds: int,
                                # audit_without_verdict: bool
def plan_history(root: Path, run_name: str) -> PlanHistory
def slice_progress(root: Path, run_name: str) -> SliceProgress
def record_audit_request(root: Path, run_name: str, plan_digest: str) -> None
def record_plan_verdict(root: Path, run_name: str, plan_digest: str,
    verdict: Literal["ACCEPTED", "REJECTED"], defects: list[Defect],
    replan_reasons: list[str]) -> None
def record_planning_rounds(root: Path, run_name: str, planning_rounds: int) -> None
def record_started_slices(root: Path, run_name: str, slices: list[GivenSlice]) -> None
def record_finished_slice(root: Path, run_name: str, slice_id: str) -> None
```
State outside the process: the two files only. No git, environment variable, clock or network.

## 7. Invariants
- **RK-22** Each file SHALL at every moment be the whole old or the whole new text, never a part:
  the new text goes to a temporary file beside it, which `os.replace` puts in place.
- **RK-23** A call SHALL leave every field it is not said to change as it was. Only
  `record_started_slices` writes the build contract.
- **RK-24** Repeating a call that stopped between the two writes of RK-15 SHALL give the same two
  files as an uninterrupted one. Until then the record alone says which slices are started. A
  temporary file left behind SHALL not hinder it and is never read.

## 8. Errors and edge cases
- **RK-25** When either file is damaged (not UTF-8, not JSON, or not in the format of §6), every
  call SHALL raise `SlicingRecordError` and change neither file. It is never treated as empty.
- **RK-26** When a file cannot be read, written or replaced, for example because another process on
  Windows holds it open, the call SHALL raise `SlicingRecordError` and leave that file whole as it
  was. It neither tries again nor writes further. A new build contract already in place stays.
- **RK-27** When `record_finished_slice` names a slice that is not in the record, it SHALL raise
  `SlicingRecordError` and change nothing.
- **RK-28** When `run_name` does not match `[A-Za-z0-9-]+` as a whole, every call SHALL raise
  `SlicingRecordError` and touch nothing on disk.

## 9. Acceptance scenarios
Run `r1`. A = `{"requirement_id": "FR-1", "text": "Add."}`, B = the same with `FR-2`, `"Print."`; B2
= B with the text `"Print twice."`. "S1 done [A, B]" means: S1 is done, run `r1-S1-1`, and its phase
holds A and B and `what_to_build` `"core"`. D = `{"kind": "size", "slice": "S1", "item": "",
"detail": "600 lines"}`.
- **AC-1** (RK-1, 2, 17, 19, 20) Given no run folder, when both answers are asked, then
  `plan_history` has two `None` digests and three empty lists, `slice_progress` is `{"slices": [],
  "planning_rounds": 0, "audit_without_verdict": False}`, and no folder exists.
- **AC-2** (RK-3, 4, 20, 23) Given no run folder, when an audit of `"aa"` is recorded, then the
  record is its empty form with `audited_plan_digest` `"aa"`, there is no build contract, and
  `audit_without_verdict` is true. REJECTED on `"bb"` leaves it true, on `"aa"` makes it false.
- **AC-3** (RK-5, 6, 23) Given accepted digest `"aa"`, reasons `["x"]` and 3 rounds recorded, when
  REJECTED on `"bb"` with `[D]` and reasons `["x", "y"]` is recorded twice, then `verdicts` ends
  with two equal entries holding D, and the digest `"aa"`, reasons `["x"]` and 3 rounds stand.
- **AC-4** (RK-7) Given the state after AC-3, when ACCEPTED on `"cc"` with reasons `["x", "y"]` is
  recorded, then the accepted digest is `"cc"`, the reasons are `["x", "y"]`, the rounds are 0, all
  earlier verdicts stand, and the record was replaced once.
- **AC-5** (RK-9, 11, 12, 13, 21) Given S1 done [A], when S1 is given with run `r9`, `[A, B]` and
  `"other"`, and S2 with run `r1-S2-1`, `[B]` and `"print"`, then S1's entry and phase are as
  before, and S2 is last in both files, `started`, with these values. So too if S2 is given first.
- **AC-6** (RK-10, 11) Given S2 started with run `r1-S2-1`, `[B]` and `"print"`, when it is given
  with run `r1-S2-2`, `[B2]` and `"print twice"`, then it is still `started`, with these new values.
- **AC-7** (RK-13) Given S1 done [A, B], when S1 is given with `[A]` and S2 with `[B2]`, then S1's
  phase is `[A]` with `"core"` and S2's phase is `[B2]`. When S1 is given with `[A, B2]` instead,
  its phase still holds B with the text `"Print."`.
- **AC-8** (RK-14, 30) Given S1 done [A] and S2 started, when only S1 is given, then S2 is in
  neither file and S1 is unchanged in both. When only S2 is given instead, `SlicingRecordError` is
  raised and no byte of either file changes.
- **AC-9** (RK-16, 23, 27) Given S2 started, when it is finished twice, then its state is `done`,
  and its run name and the bytes of the build contract are unchanged. Finishing `"S9"` raises
  `SlicingRecordError` and changes no byte.
- **AC-10** (RK-11, 15, 18, 21, 24, 26) Given S1 done [A], when S2 is given too and the second
  `os.replace` raises `PermissionError`, then the call raises `SlicingRecordError`, the build
  contract has S2 and the record's bytes are the old ones. The same call again gives the files of an
  unhindered call. When S1 and S3 are given instead, no phase of S2 is left. When S2 is given with
  `[B2]` and `"print twice"` instead, its phase holds exactly these. Given S2 started but its phase
  missing, `plan_history` has `[]` and `""` for S2.
- **AC-11** (RK-22, 26) Given S1 started, when the first `os.replace` of any recording call raises
  `PermissionError`, then the call raises `SlicingRecordError` and both files keep their old bytes.
- **AC-12** (RK-25, 26) Given that either file holds `{"slices": [`, `[]`, `{}` or the byte 0xFF,
  that the record is whole but for a slice with state `"paused"` or one field more, or that a folder
  stands at the path of either file, when any of the seven functions is called, then
  `SlicingRecordError` is raised and nothing on disk changes.
- **AC-13** (RK-17, 19) Given ACCEPTED on `"aa"` with `[]` and reasons `["x"]`, then 2 rounds, S1
  done [A], and S2 started with run `r1-S2-1`, `[B]` and `"print"`, then the two answers are:
  ```
  {"audited_plan_digest": None, "accepted_plan_digest": "aa", "accepted_replan_reasons": ["x"],
   "verdicts": [{"plan_digest": "aa", "verdict": "ACCEPTED", "defects": []}],
   "started_slices": [
     {"slice_id": "S1", "state": "done", "requirements": [A], "what_to_build": "core"},
     {"slice_id": "S2", "state": "started", "requirements": [B], "what_to_build": "print"}]}
  {"slices": [{"slice_id": "S1", "state": "done", "run_name": "r1-S1-1"},
              {"slice_id": "S2", "state": "started", "run_name": "r1-S2-1"}],
   "planning_rounds": 2, "audit_without_verdict": False}
  ```
- **AC-14** (RK-28) Given the run names `"../x"`, `""`, `"r 1"` and `"r1\n"`, when any of the seven
  functions is called, then `SlicingRecordError` is raised and no file or folder is made.
- **AC-15** (RK-29) Given S1 done [A, B] and the build contract deleted, when S1 is given with `[A,
  B]` and `"core"`, then its phase is `[A, B]` with `"core"` and the record is unchanged.
- **AC-16** (RK-31) Given a requirement text `"§4 – ü"`, when its slice is started, then the UTF-8
  bytes of that text stand in `build_contract.json`, each requirement's `text` is on its own line,
  and `plan_history` gives the same text back.

## 10. Verification
- Tests first, through deploy-testing-forces, on real files in a temporary folder; only `os.replace`
  may be made to fail. Every RK number needs a test, and so does every case under `required_cases`
  in this component's model file (§12), which lists the critical and major ones.
- RK-7, 13, 15, 21, 22, 25 and 30 carry the most risk: slicing could go on from a false state.
- One live check on Windows: a replace while another process holds the file open. Whether the system
  refuses it is not proven; RK-26 holds if it does.
- Install condition, not a rule for deploy-testing-forces, since no stub can make its test fail:
  before the merge the tuple `CODE` in `.claude/lib/sync_from_repo.py` names
  `tools/code_commander/slicing_record.py`. The reviewer checks that entry.

## 11. Out of scope
Judging or digesting a plan, who may start a slice, the limit on rounds, naming runs, git, the code
map, and what cc-testing does with the files (CS-3, CS-4, CS-5).

## 12. References
- The slicing design's files (not distributed here; its text is code_army's
  `docs/code-commander/cc-slicing-architecture.md`): `brief.json` (G2, G3, G4, C2, A2), `model/containers.json`,
  `model/components/slicing-script/slicing-record-keeper.json`, `reviews/contract-plan.json` (CS-2).
