# Code Commander slicing — C4 architecture

Divides a contract into good slices and puts them through cc-testing one after another until all are tested. cc-testing is Code Commander's finished testing flow: it writes a slice's tests, writes the code, runs the tests and mutants, and debugs and fixes until they pass.

## Brief

- **G1** (goal): Divide the contract into ordered slices that keep a coding agent from drifting. Every requirement is in exactly one slice; one that needs several slices goes in the last of them, so its test proves they work together. The first slice is the thinnest path that works end to end; the rest follow by dependency, riskiest first. Each slice is estimated at no more than 500 production lines, aiming for 300, and none needs to rewrite a function an earlier slice finished.
- **G2** (goal): Before the first slice starts, a script and a fresh, independent, read-only auditor check the slices. Slices not yet started can be re-planned with a recorded reason, and are then checked again.
- **G3** (goal): Put one slice at a time through cc-testing, in order. A slice is done only when its cc-testing run is COMPLETE; its work is then committed, it is recorded as done, and the next slice starts without asking, until none is left. An interrupted run continues at the first slice that is not done.
- **G4** (goal): After each slice, the tests of all slices done so far run together, mutants included. If one fails, it is debugged and fixed through cc-testing before the next slice starts. After the last slice this run covers the whole contract.
- **G5** (goal): The graphify map is checked before each slice, and brought up to date if needed, and updated after each slice. If an update fails, the run pauses.
- **C1** (constraint): Everything inside a slice belongs to cc-testing: writing the tests, coding, running tests and mutants, debugging, fixing and auditing. Slicing repeats none of it and weakens none of its gates.
- **C2** (constraint): Slicing is the smallest change to Code Commander that delivers these goals.
- **C3** (constraint): A slice says what to build, never how the code is designed.
- **A1** (choice): Each slice goes through cc-testing whole, so its tests are written inside the slice and not all at the start.
- **A2** (choice): Each slice is handed to cc-testing as its own small contract.
- **A3** (choice): The independent auditor is a read-only cc-slice-auditor agent.

## Brief coverage

| Brief id | Kind | Containers | Components | Coverage exception |
|---|---|---|---|---|
| G1 | goal | slicing-coordinator, slicing-script, cc-slice-auditor | slicing-coordinator/slicing-loop, slicing-script/plan-gate, cc-slice-auditor/slice-plan-judgement |  |
| G2 | goal | slicing-coordinator, slicing-script, cc-slice-auditor | slicing-coordinator/slicing-loop, slicing-script/plan-gate, slicing-script/slicing-record-keeper, slicing-script/step-sequencer, cc-slice-auditor/slice-plan-judgement |  |
| G3 | goal | slicing-coordinator, slicing-script | slicing-coordinator/slicing-loop, slicing-script/slicing-record-keeper, slicing-script/step-sequencer |  |
| G4 | goal | slicing-script | slicing-script/slicing-record-keeper, slicing-script/step-sequencer |  |
| G5 | goal | slicing-script | slicing-script/step-sequencer |  |
| C1 | constraint | slicing-coordinator, slicing-script | slicing-coordinator/slicing-loop, slicing-script/step-sequencer |  |
| C2 | constraint | slicing-coordinator, slicing-script | slicing-coordinator/slicing-loop, slicing-script/plan-gate, slicing-script/slicing-record-keeper, slicing-script/step-sequencer |  |
| C3 | constraint | slicing-coordinator, cc-slice-auditor | slicing-coordinator/slicing-loop, cc-slice-auditor/slice-plan-judgement |  |
| A1 | choice (hard) | slicing-coordinator | slicing-coordinator/slicing-loop |  |
| A2 | choice (soft) | slicing-script | slicing-script/slicing-record-keeper |  |
| A3 | choice (hard) | cc-slice-auditor | cc-slice-auditor/slice-plan-judgement |  |

## Containers

```mermaid
flowchart LR
  architect(["Architect"])
  cc-testing(["cc-testing"])
  project-repository(["Project repository"])
  graphify(["graphify"])
  slicing-coordinator["Slicing Coordinator<br/>Claude Code main conversation running t…"]
  slicing-script["Slicing Script<br/>Python 3.12 command-line script in tool…"]
  cc-slice-auditor["Slice Auditor<br/>Claude Code subagent cc-slice-auditor,…"]
  architect -->|"slicing-chat (ui)"| slicing-coordinator
  slicing-script -->|"slice-plan (file)"| slicing-coordinator
  cc-slice-auditor -->|"slice-plan (file)"| slicing-coordinator
  slicing-coordinator -->|"slicing-commands (sync-api)"| slicing-script
  slicing-coordinator -->|"slice-audit (other)"| cc-slice-auditor
  slicing-script -->|"slice-audit (other)"| cc-slice-auditor
  cc-testing -->|"build-contract (file)"| slicing-script
  cc-testing -->|"slicing-record (file)"| slicing-script
  cc-slice-auditor -->|"slicing-record (file)"| slicing-script
  slicing-coordinator -->|"slice-run (sync-api)"| cc-testing
  slicing-script -->|"run-record (file)"| cc-testing
  slicing-coordinator -->|"project-files (file)"| project-repository
  slicing-script -->|"project-files (file)"| project-repository
  cc-slice-auditor -->|"project-files (file)"| project-repository
  slicing-script -->|"git-commands (sync-api)"| project-repository
  slicing-script -->|"map-commands (sync-api)"| graphify
```

### Slicing Coordinator (`slicing-coordinator`)

Makes the judgements of slicing. It reads the contract, lists its requirements and divides them into the slice plan by the rules of G1, stating for each slice what to build and never how the code is designed. A requirement too large for one slice has parts of it built in earlier slices. When the named contract already has an unfinished slicing run, it goes on with that run's name and plan instead of making a new plan. Then it repeats one loop: ask the slicing script for the next step and do it, which is to correct the plan, start the slice auditor, or start or continue the cc-testing run of the named slice. It goes on without asking until the script says no slice is left, or ends when the Architect stops a slice's run. Between slices, before it asks for the next step, when what was built or an Architect's answer shows the remaining slices no longer fit, it re-plans the slices not yet started and writes the reason; the same loop then has the new plan checked and audited. When an Architect's answer changes a requirement, it changes the contract and the quoted text in the plan and writes the reason; if that requirement's slice is already done, it moves the requirement to a slice not yet started, a new one if none is left. When the answer removes a requirement, it takes it out of the contract and the plan; the code and tests of a done slice stay, and a wish to remove them pauses for the Architect. If that leaves nothing to build in the slice in progress, it takes the slice out of the plan, and the script pauses until the Architect has stopped its run. It speaks to the Architect only to report a finished slice, or when cc-testing or the script pauses.

Technology: Claude Code main conversation running the code-commander skill, with a short slicing section added. Serves: G1, G2, G3, C1, C2, C3, A1.

```mermaid
flowchart LR
  slicing-loop["Slicing Loop"]
  slicing-chat{{"slicing-chat"}} --> slicing-loop
  slice-plan{{"slice-plan"}} --> slicing-loop
  project-files{{"project-files"}}
  slicing-loop -->|reads| project-files
  project-files{{"project-files"}}
  slicing-loop -->|writes| project-files
  slicing-commands{{"slicing-commands"}}
  slicing-loop -->|calls| slicing-commands
  slice-audit{{"slice-audit"}}
  slicing-loop -->|calls| slice-audit
  slice-run{{"slice-run"}}
  slicing-loop -->|calls| slice-run
```

- **Slicing Loop** (`slicing-loop`): Takes the contract the Architect names from its first plan to its last slice, and owns the slice plan. When the named contract has an unfinished slicing run, that is, a folder of .code_commander/slicing/ holds a slice plan for it and the slicing script does not answer finished for that run, it goes on with that run's name and plan instead of making a new plan. To make a plan, it reads the contract and the code, quotes the contract's requirements word for word and divides them into ordered slices: each requirement in exactly one slice, one that needs several slices in the last of them; first the thinnest path that works end to end, then by dependency, riskiest first; each slice estimated at no more than 500 production lines, aiming for 300, and none needing to rewrite a function an earlier slice finished. It states for each slice what to build, never how the code is designed. It builds parts of a requirement too large for one slice in earlier slices. Then it repeats: ask the slicing script for the next step, saying whether the Architect has answered since the last time, and do it, which is to correct the plan from the defects it is given, start the slice auditor, or start or continue the cc-testing run of the named slice. When cc-testing's stop gate has accepted a slice's run as COMPLETE, and when the Architect answers, before it asks for the next step, it judges whether what was built or the Architect's answer shows the remaining slices no longer fit, and if so re-plans the slices not yet started and writes the reason. When an Architect's answer changes a requirement, it changes the contract and the quoted text in the plan and writes the reason; if that requirement's slice is already done, it moves the requirement to a slice not yet started, a new one if none is left. When the answer removes a requirement, it takes it out of the contract and the plan; the code and tests of a done slice stay, and a wish to remove them pauses for the Architect. If that leaves nothing to build in the slice in progress, it takes the slice out of the plan, and the script pauses until the Architect has stopped its run. It goes on without asking until the script says no slice is left. When the Architect stops a slice's run, that run is STOPPED and the loop ends there, without asking for the next step. It speaks to the Architect only to report a finished slice, or when cc-testing or the script pauses. Everything inside a slice it leaves to cc-testing.

### Slicing Script (`slicing-script`)

Does the deterministic part of slicing and is the only writer of its record. It checks the plan: every requirement is quoted from the contract and is in exactly one slice, every slice says what to build, dependencies come first, no estimate is above 500 lines, and a re-plan has a reason and leaves started slices as they are, except that a requirement the Architect changed has its text updated in the slice in progress, or moves out of a done slice to one not yet started, that a requirement the Architect removed, whose recorded text no longer stands in the contract, leaves its slice and the plan, and that what the slice in progress says to build may change with a requirement it builds, wholly or in part, or that slice leaves the plan when none of its requirements is left. It accepts a plan only when this check passes and the auditor's ACCEPTED is recorded for that exact plan: it notes the plan's digest when it asks for the audit, and records the verdict only if the plan still has that digest when the auditor's final report arrives. It counts the planning rounds that ended without an accepted plan: each time the plan is to be corrected, and each time an audit left no recorded verdict. After 8 rounds without an accepted plan, the length of cc-testing's own repair cycle, it pauses with the open defects; an ACCEPTED plan or the Architect's answer sets the count back to zero. It names the next step from the record, so an interrupted run continues at the first slice that is not done; a started slice whose cc-testing run was stopped by the Architect, or released while BLOCKED, starts again under a new run name, because such a run never resumes; if the accepted plan no longer has that slice, the script pauses until its run is stopped and then takes the slice out of the record and the build contract. Before a slice starts it commits any change the Architect gave to the contract, checks that the working tree has no other uncommitted changes than the code map file and that the code map is current, updating it if needed, and adds the slice to the build contract. It updates the build contract when the Architect changes or removes a requirement. When the slice's cc-testing run is COMPLETE it commits the tree cc-testing accepted, leaving out any change the Architect has given to the contract since, records the slice as done only when that commit succeeded, commits that change, and updates the map; the updated map file stays uncommitted. It pauses with the reason, and names no next slice until the cause is gone, when a map update or a git command fails, when the tree has uncommitted changes other than the Architect's contract change and the map file before a slice starts or finished is named, or when, after COMPLETE, the working tree differs from the one cc-testing accepted by anything other than a change the Architect gave to the contract. It runs no test and judges no code.

Technology: Python 3.12 command-line script in tools/code_commander, also called by two hooks on the slice auditor's final report, PreToolUse on SubagentHandback and SubagentStop. Serves: G1, G2, G3, G4, G5, C1, C2, A2.

```mermaid
flowchart LR
  plan-gate["Plan Gate"]
  slice-plan{{"slice-plan"}}
  plan-gate -->|reads| slice-plan
  project-files{{"project-files"}}
  plan-gate -->|reads| project-files
  slice-audit{{"slice-audit"}}
  plan-gate -->|subscribes-to| slice-audit
  plan-gate -->|calls| slicing-record-keeper
  slicing-record-keeper["Slicing Record Keeper"]
  slicing-record{{"slicing-record"}} --> slicing-record-keeper
  build-contract{{"build-contract"}} --> slicing-record-keeper
  step-sequencer["Step Sequencer"]
  slicing-commands{{"slicing-commands"}} --> step-sequencer
  step-sequencer -->|calls| plan-gate
  step-sequencer -->|calls| slicing-record-keeper
  run-record{{"run-record"}}
  step-sequencer -->|reads| run-record
  git-commands{{"git-commands"}}
  step-sequencer -->|calls| git-commands
  map-commands{{"map-commands"}}
  step-sequencer -->|calls| map-commands
  project-files{{"project-files"}}
  step-sequencer -->|reads| project-files
```

- **Plan Gate** (`plan-gate`): Says whether the current slice plan may be built from. It checks the plan with a plan validator written in pure Python: every requirement is quoted from the contract and is in exactly one slice, every slice says what to build, dependencies come first, no estimate is above 500 lines, and a re-plan has a reason the accepted plan did not have and leaves started slices as they are, except that a requirement the Architect changed has its text updated in the slice in progress, or moves out of a done slice to one not yet started, that a requirement the Architect removed, whose recorded text no longer stands in the contract, leaves its slice and the plan, and that what the slice in progress says to build may change with a requirement it builds, wholly or in part, or that slice leaves the plan when none of its requirements is left. When the slice auditor's final report arrives, it reads the verdict and its defects from it and has them recorded for the run the message names, only if that run's plan still has the content digest noted for the audit. Its answer is one of: to be corrected, with the defects the check or the auditor found, when the check fails or the auditor's REJECTED is recorded for that exact plan; not audited, when the check passes and no verdict is recorded for it; or accepted, when the check passes and the auditor's ACCEPTED is recorded for it. It judges nothing that needs reading beyond these rules.
- **Slicing Record Keeper** (`slicing-record-keeper`): Keeps the two files that hold what slicing has settled, and is the only writer of both. They are JSON files, and every change is a load, modify and atomic file replace in pure Python. In the slicing record it keeps the digest of the plan under audit and of the accepted plan, the accepted plan's re-plan reasons, the auditor's verdicts with their defects, the count of planning rounds since the last accepted plan or the Architect's last answer, and the state (started or done) and cc-testing run of each slice started so far; an ACCEPTED verdict makes the audited plan the accepted one and sets that count to zero. In the build contract it keeps one phase for each started slice, with that slice's requirements word for word and what to build, as the accepted plan gives them: a newly started slice gets a phase, a changed requirement gets its new text in the phase in progress, together with what that slice now says to build, a requirement removed, or moved out of a done slice, leaves its phase, a started slice that left the plan leaves both files, and every other phase stays unchanged. It gives both back to the other components and decides nothing itself.
- **Step Sequencer** (`step-sequencer`): Answers the slicing coordinator's one command, which asks for the next step, as an idempotent reconcile script in pure Python: at every call it reads what is true now and does only the due work whose result is not there yet. It first carries out the work that is due: when cc-testing's stop gate has accepted COMPLETE for the started slice's run, it commits the work, has the slice recorded as done, commits any change the Architect gave to the contract, and then updates the map. It then asks the plan gate about the plan as the record now stands and names one step. For a plan to be corrected the step is to correct it, with its defects; a plan not audited is to be audited, and its digest is noted. It counts a planning round each time the plan is to be corrected, and each time it asks for an audit after one that left no recorded verdict. When 8 rounds, the length of cc-testing's own repair cycle, have ended without an accepted plan, it names paused, with the open defects, until the Architect answers; the answer, like an ACCEPTED plan, sets the count back to zero. With an accepted plan it has the build contract brought in line with it and names the started slice to continue or, when none is started, the first slice not done to start, once the repository is ready and the slice is recorded as started with the name it gives the slice's cc-testing run. When the started slice's run ended without COMPLETE and can never resume, because the Architect stopped it or it was released while BLOCKED, it names that slice to start again in the same way, with a new run name recorded in place of the old one; a paused run keeps its name and is continued. When the accepted plan no longer has the started slice, it names paused until that slice's run is stopped, and then has the slice taken out of the record and the build contract. It names finished when every slice is done, the repository is ready as before a start, and the map is current. Its repository work, which no other part of slicing does, leaves the project repository mapped, and clean and committed except for the code map file, between two slices. The updated map file stays an uncommitted change, which the check before a slice starts allows and which is already in the tree that slice's COMPLETE is accepted for. Before a slice starts it commits any change the Architect gave to the contract, checks that the working tree has no other uncommitted changes than the code map file, and checks that the code map is current, updating it if needed. After COMPLETE it commits the tree cc-testing accepted, if the working tree differs from it by nothing other than a change the Architect gave to the contract, which is left out and committed by itself once the slice is recorded as done; if the accepted tree is already committed, it does not commit it again. When this work cannot be done, it names paused, with the reason: other uncommitted changes, a working tree that differs from the accepted one in anything else, which stops the work before the map is updated, a failed git command, a commit included, or a failed map update. A slice whose commit failed is not recorded as done. The next time it is asked, it tries that work again, and goes on only when it succeeds. Every step comes with the state of each slice; a planned slice absent from the slicing record is not started.

### Slice Auditor (`cc-slice-auditor`)

Judges, independently of the plan's author, what a script cannot: that the requirement list leaves nothing of the contract out; that a requirement needing several slices is in the last of them; that the first slice is the thinnest path that works end to end; that no dependency is missing and the riskiest slice that can come next does; that the estimates are believable, and that a slice well above 300 lines could not sensibly be divided; that no slice needs to rewrite a function an earlier one finished; and that what a slice says to build comes from the contract and does not say how the code is designed. For a re-plan it judges the whole requirement list, the slices not yet started, what the slice in progress says to build, and the reason. It ends with ACCEPTED, or REJECTED with each defect. It writes nothing.

Technology: Claude Code subagent cc-slice-auditor, started fresh for each audit, with the tools Read, Grep and Glob only. Serves: G1, G2, C3, A3.

```mermaid
flowchart LR
  slice-plan-judgement["Slice Plan Judgement"]
  slice-audit{{"slice-audit"}} --> slice-plan-judgement
  slice-plan{{"slice-plan"}}
  slice-plan-judgement -->|reads| slice-plan
  slicing-record{{"slicing-record"}}
  slice-plan-judgement -->|reads| slicing-record
  project-files{{"project-files"}}
  slice-plan-judgement -->|reads| project-files
```

- **Slice Plan Judgement** (`slice-plan-judgement`): Given the run's name, reads that run's slice plan and slicing record, the development contract, and the code and code map the slices touch, and judges the plan against them by an LLM-as-a-judge checklist, as a Claude Code subagent. It judges that: the requirement list leaves nothing of the contract out; a requirement needing several slices is in the last of them; the first slice is the thinnest path that works end to end; no dependency is missing, and the riskiest slice that can come next does; the estimates are believable, and a slice well above 300 lines could not sensibly be divided; no slice needs to rewrite a function an earlier slice finished; and what each slice says to build comes from the contract and does not say how the code is designed. For a re-plan it judges the whole requirement list, the slices not started, which are the planned slices absent from the record, what the slice in progress says to build, and the reason. It ends with one message, which names the run: ACCEPTED, or REJECTED with each defect. It writes nothing.

## Review decisions

| Review | Finding | Severity | Decision | Rationale |
|---|---|---|---|---|
