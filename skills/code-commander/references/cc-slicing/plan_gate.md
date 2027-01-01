# CS-4 Plan Gate

## 1. Identity
- Contract CS-4, version 1.1. Status: accepted 2026-12-30, probe of §10 done. Owner: the Architect.
- Component: Plan Gate, `tools/code_commander/plan_gate.py` and a new function in `host_events.py`.
- Rank: below the Code Commander contract, above the implementation parts of the design (§12).

## 2. Purpose
Slicing divides a contract into slices by a written plan. This component says whether that plan may
be built from: it checks what a script can, and ties the auditor's verdict to that one exact plan.

## 3. Scope and boundaries
- It judges nothing that needs reading beyond these rules, and writes no file itself: the Slicing
  Record Keeper (CS-2) stores the verdict.
- Callers: the Step Sequencer; and Claude Code, by a PreToolUse hook on `SubagentHandback` and a
  SubagentStop hook, both for the agent cc-slice-auditor.
- Built as two slices. **Slice 1, plan check:** PG-1 to 22. **Slice 2, verdict reader:** PG-23 to
  31; it needs slice 1 and adds to `host_events.py`.

## 4. Dependencies and context
- Python 3.12, standard library only; CS-2's `plan_history`, `record_plan_verdict`, `Defect`,
  `Requirement` and `SlicingRecordError`.
- The coordinator writes the plan, `slice_plan.json`, in CS-2's run folder. The Step Sequencer has
  the plan's digest recorded when it asks for an audit, and passes as `root` the checkout the
  session works in; the hooks look for the run from that same checkout outwards (PG-26).

## 5. Functional requirements
"Contract" here is the one the plan names. Two texts are "the same" when they are equal after every
run of white space (Python's `str.split`) is made one space, the ends trimmed; case counts. A text
is, or stands, "in the contract" when, treated so, it is a part of the contract treated so. A text
of white space only is "blank". Each defect named here has the slice and item of the table in §6.

**Slice 1: reading**
- **PG-1** `plan_standing` SHALL call `plan_history` first and let its `SlicingRecordError` through.
- **PG-2** `plan_digest` SHALL be the SHA-256 of the plan file's exact bytes, in lower-case
  hexadecimal, or `""` when they cannot be read. The file is read once for the whole answer.
- **PG-3** When the plan cannot be read in the format of §6, or is missing, the check's only defect
  SHALL be `plan-unreadable`.
- **PG-4** When the contract is missing, is not a readable UTF-8 file, or its path is absolute or,
  with links resolved, not inside `root`, there SHALL be the defect `contract-unreadable`. PG-5 is
  then left out, and in PG-14 and 18 no recorded text counts as standing in the contract.

**Slice 1: the plan check.** There SHALL be a defect for exactly:
- **PG-5** each requirement whose text is blank or not in the contract: `requirement-not-quoted`.
- **PG-6** each requirement in no slice: `requirement-unplaced`; and each in more than one slice:
  `requirement-repeated`, once.
- **PG-7** each id in a slice's `requirement_ids` that `requirements` lacks: `requirement-unknown`.
  All other rules read the slice without that id.
- **PG-8** each slice whose `what_to_build` is blank: `nothing-to-build`.
- **PG-9** each entry of `depends_on` that names no earlier slice: `dependency-not-earlier`.
- **PG-10** each estimate below 1 or above 500: `estimate-out-of-range`.
- **PG-11** One defect SHALL never hide another: all of PG-4 to 10 and 13 to 18 are reported.

**Slice 1: the re-plan check**
- **PG-12** PG-13 to 18 SHALL apply only when `accepted_plan_digest` is another digest, not `None`.
- **PG-13** When no reason in `replan_reasons` is new, there SHALL be the defect
  `replan-without-new-reason`. A new one is not blank and not the same as any accepted reason.

"Recorded" means as `started_slices` of the plan history gives it. A recorded slice is "done" or, in
state `started`, "in progress"; a planned slice that is not recorded is "not started". A recorded
requirement is "removed" when `requirements` lacks its id and its recorded text no longer stands in
the contract. For each recorded slice there SHALL be a defect for exactly:
- **PG-14** the slice, when the plan lacks it: `started-slice-gone`, and none of PG-15 to 18. No
  defect when it is in progress and all its recorded requirements, if any, are removed.
- **PG-15** its `what_to_build`, when it is done and this is not the same: `what-to-build-changed`.
- **PG-16** each requirement it has beyond the recorded ones: `requirement-added`.
- **PG-17** each recorded one it still has, when it is done and the text is not the same:
  `requirement-changed`.
- **PG-18** each recorded requirement it no longer has: `requirement-missing`. No defect when the
  requirement is removed; nor when the slice is done, the requirement stands in one or more slices
  that are all not started, and its text is not the same as the recorded one.
- All else in a re-plan is free, also the order of the slices and of a slice's requirements.

**Slice 1: the answer**
- **PG-19** `standing` SHALL be the first that fits: `"to be corrected"` when the checks found a
  defect; `"to be corrected"` when the last entry of `verdicts` with this digest is REJECTED;
  `"not audited"` when there is no such entry; otherwise `"accepted"`.
- **PG-20** `defects` SHALL hold the checks' defects, sorted by kind, slice and item as texts, then,
  when that last entry is REJECTED, its defects as recorded.
- **PG-21** `contract` and `slices` SHALL be the plan's, whatever its defects: the slices in its
  order, each with its requirements in the order of `requirement_ids` and all texts unchanged. For
  a plan with the defect `plan-unreadable` they are `""` and `[]`.
- **PG-22** `plan_standing` SHALL create and change no file or folder.

**Slice 2: the verdict reader**
- **PG-23** `final_report` SHALL return the agent type, the report's text and the checkouts around
  the event's `cwd` for a PreToolUse event on `SubagentHandback` (text: `tool_input.message`) and
  for a SubagentStop event (text: `last_assistant_message`), and `None` for any other event. A
  checkout is a folder that holds `.git`; the innermost comes first. A field that is missing or not
  text gives `""`; a `cwd` that is so, or not absolute, gives no checkouts; one that does not exist
  gives those around it. For input that is no readable event, one whose `hook_event_name` is
  missing or not text included (ruled 2026-12-30), it raises `HookEventError`.
- **PG-24** For both events, only a report of the agent type `cc-slice-auditor` SHALL be read.
- **PG-25** A report SHALL be usable only when it has the format of §6.
- **PG-26** The run SHALL be looked for in the innermost checkout around `cwd` that holds the folder
  `.code_commander/slicing/<run name>/`, and nowhere else: `project_root` is not used.
- **PG-27** The verdict SHALL be recorded, by one call of `record_plan_verdict`, exactly when the
  report is usable, the run is found, its plan can be read (PG-3), and the digest of the plan's
  bytes as they are now equals `audited_plan_digest`. The record is read last. The call gets that
  digest, the verdict, the defects in the report's order, and `replan_reasons` as those same bytes
  have them.
- **PG-28** In every other case it SHALL record nothing and create and change no file or folder.

## 6. Interfaces and data contracts
Only this section states the formats of the plan, the auditor's report and a defect.
```
slice_plan.json    UTF-8 JSON, no byte order mark, one object, exactly these fields, no key twice
{"contract": text, "requirements": [{"id": text, "text": text}],
 "slices": [{"id": text, "requirement_ids": [text], "what_to_build": text, "depends_on": [text],
             "risk": "high" | "medium" | "low", "estimated_production_lines": whole number}],
 "replan_reasons": [text]}
the auditor's report
RUN: <run name>
VERDICT: ACCEPTED | REJECTED
DEFECT: <kind> | <slice> | <item> | <detail>      one line for each defect of a REJECTED
```
- The plan: `contract` is a path relative to the project root. Slices stand in building order. A
  slice id matches `S[1-9][0-9]*` and is never used again for another slice (no check sees that); a
  requirement id is not blank. No id stands twice in `requirements`, `slices`, a `requirement_ids`
  or a `depends_on`. `true` and `1.0` are no whole numbers. Lists may be empty, other texts blank.
- The report: lines end at a line feed, and white space around a line, a name, a verdict and a part
  is dropped. Exactly one line begins with `RUN:` and one with `VERDICT:`. The run name matches
  `[A-Za-z0-9-]+` as a whole. REJECTED has at least one line that begins with `DEFECT:`, ACCEPTED
  has none. Such a line is divided at its first three `|`, so a detail may hold more; it has all
  four parts, and only slice and item may be empty. Other lines, in any place, are ignored.
- A defect is `{"kind", "slice", "item", "detail"}`, all texts, `""` where there is none. The
  detail of a check's defect is not blank and says what is wrong, in free wording.

| Kind of the check's defect | slice | item |
|---|---|---|
| `plan-unreadable` | `""` | `slice_plan.json` |
| `contract-unreadable` | `""` | the plan's `contract` |
| `requirement-not-quoted`, `requirement-unplaced`, `requirement-repeated` | `""` | requirement id |
| `requirement-unknown`, `dependency-not-earlier` | slice id | the id it names |
| `nothing-to-build`, `estimate-out-of-range` | slice id | `""` |
| `replan-without-new-reason` | `""` | `""` |
| `started-slice-gone`, `what-to-build-changed` | slice id | `""` |
| `requirement-added`, `requirement-changed`, `requirement-missing` | slice id | requirement id |

```python
# plan_gate.py, slice 1
class PlannedSlice(TypedDict)   # slice_id: str, requirements: list[Requirement], what_to_build: str
class PlanStanding(TypedDict)   # standing: Literal["to be corrected", "not audited", "accepted"],
                                # defects: list[Defect], plan_digest: str, contract: str,
                                # slices: list[PlannedSlice]
def plan_standing(root: Path, run_name: str) -> PlanStanding
# plan_gate.py, slice 2; `python -m` on the module gives it standard input, exits with its answer
def record_audit_report(raw: bytes) -> int
# host_events.py, slice 2: agent type, report text, checkouts; nothing else there changes
def final_report(raw: bytes) -> tuple[str, str, tuple[Path, ...]] | None
```

## 7. Invariants
- **PG-29** The hook SHALL never block or deny: it returns 0 or 1, never 2, writes nothing on
  standard output, and lets no exception out, whatever arrives.

## 8. Errors and edge cases
- **PG-30** When the event cannot be read, `SlicingRecordError` is raised or anything else fails,
  `record_audit_report` SHALL write one line with the reason on standard error and return 1.
- **PG-31** Otherwise it SHALL return 0. When a report of cc-slice-auditor was not recorded, it
  SHALL also write one line with the reason on standard error; else it writes nothing.
- A report that both hooks bring is recorded twice; a lost verdict: CS-2's `audit_without_verdict`.
- No check is needed for an argument that breaks its type annotation: only our own code calls these
  functions (ruled 2026-12-30).
- A detail this contract does not settle is left to the implementer, whose choice preserves the
  intended behavior as this contract and its model file (§12) state it. Still asked is a
  detail that could change that behavior, weaken a finished test, let an unaccepted plan be built,
  lose or mix work, or change what the Architect sees (ruled 2026-12-30).

## 9. Acceptance scenarios
Run `r1`; `docs/c.md` holds `Add.\nPrint  the\nsum.\n`. Plan P: FR-1 `"Add."`, FR-2
`"Print the sum."`; S1 [FR-1] `"core"`, 100 lines; S2 [FR-2] `"print"`, after S1, 300 lines; no
reasons. "Re-plan": `"aa"` is accepted with reasons `["x"]`, S1 is done and S2 in progress, both as
in P, and the plan is P with the reasons `["x", "y"]` and the change named.
- **AC-1** (PG-2, 19 to 22) Given P and no record, then the standing is `"not audited"` with no
  defect, P's digest, `"docs/c.md"` and both slices. ACCEPTED on it gives `"accepted"`; REJECTED
  with one defect after that gives `"to be corrected"` with that defect.
- **AC-2** (PG-5, 11) Given P with FR-2 `"print the sum."` and S2 with 501 lines, then the defects
  are `estimate-out-of-range` for S2 and `requirement-not-quoted` for FR-2, in this order.
- **AC-3** (PG-17, 18) Given a re-plan and a contract with `Add two.` for `Add.`, when FR-1 has that
  text in S1, then `requirement-changed` for S1; when it is in a new S3 instead, no defect.
- **AC-4** (PG-14, 18) Given a re-plan without FR-2 and S2, then `started-slice-gone` for S2 while
  the contract still has the sentence, and no defect once it is gone from there.
- **AC-5** (PG-23 to 28, 31) Given P under audit in a worktree, whose main checkout has a run `r1`
  too, when the auditor's ACCEPTED for `r1` arrives by either hook with `cwd` in the worktree, then
  the worktree's record has the verdict, the main checkout's files keep theirs, and 0 is returned.
  If P changed by one byte before that, nothing is recorded, and standard error has one line.

## 10. Verification
- Tests first, through deploy-testing-forces, on real files in temporary folders; only `os.replace`
  may be made to fail. Every PG number needs a test, and so does every case under `required_cases`
  in this component's model file (§12), which lists the critical and major ones.
- PG-5, 14, 18, 19, 26 and 27 carry the most risk: a wrong plan is built, or a verdict is lost.
- **Condition for acceptance, not a test:** a live run of a draft cc-slice-auditor in a throwaway
  project shows by which hook, and in which field, its final report arrives, with and without auto
  mode. Its events become fixtures in `tests/fixtures/code_commander/host_events/`.
- Install conditions the reviewer checks: the module's command line of §6; in
  `.claude/lib/sync_from_repo.py`, `CODE` names `tools/code_commander/plan_gate.py` and `BUNDLED`
  copies this file to `skills/code-commander/references/plan_gate.md`.

## 11. Out of scope
What only a reader can judge (cc-slice-auditor), making a plan, the limit on rounds, git (CS-5), and
wiring the two hooks in `.claude/settings.json`, which waits for amendment A3.

## 12. References
- The slicing design's files (not distributed here; its text is code_army's
  `docs/code-commander/cc-slicing-architecture.md`): `brief.json` (G1, G2, C2), `reviews/contract-plan.json`;
  this component's file is `model/components/slicing-script/plan-gate.json`.
