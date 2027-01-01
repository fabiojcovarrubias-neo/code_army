# Code Commander v3.2 — Human-Semantic-First Contract

**Version:** 3.2  
**Status:** Canonical; distributed with the `code-commander` skill as `references/CODE_COMMANDER_CONTRACT_V3.2.md`  
**Date:** 2026-10-08; amended 2026-12-20 (ADR-CCTF-CC-TEST-FLOW), 2026-12-22 (§3.6.3 item 9, same ADR), 2026-12-23 (CC3-43, since retired, same ADR), 2026-12-24 (§12.4, units, same ADR), 2026-12-30 (slice planning removed; §11.1, a slice's scoped start; same ADR; and slicing: §12.4, CC3-44, CC3-45), 2026-12-31 (§3.6.1, §4.5 and CC3-31, mutants only for critical behavior, same ADR) and 2027-01-01 (§3.6.1, no list means no mutants, and tests that never ran their code are reported, and CC3-43 retired, same ADR)  
**Host environments:** Claude Code 2.1.293 and Cursor; mechanisms per Appendix A; the fail-closed hooks need Claude Code 2.1.295 or later  
**Owners:** production code §3.5; tests §3.6; diagnosis §3.7; completion audit §11.7. Readings R1–R5 cited below are stated where they apply.  
**Cited decisions:** ADR identifiers, Architect rulings, repository-policy references and the Cursor factory contract name the decisions behind a clause; `references/decisions/` holds the four ADR-CC records. ADR-CCTF-CC-TEST-FLOW and the Cursor factory contract are not distributed with this contract; the clause text here is binding on its own.

---

# 1. Purpose and intent

## 1.1 What Code Commander is for

The user gives one instruction, `Implement <contract>` (or `Implement <contract> phase <id>`), and receives a truthful, completed implementation without operating the workflow. Framework commands, loop and verification selection, debugging handoffs and convergence reruns stay internal.

A request may name one phase. The scope is then that phase's row in the contract's delivery plan, exactly as written: its entry gate, work list and exit gate. Inventory, convergence, coverage and audit cover only that scope; work outside it is reported, never done. `COMPLETE` for a phase means only that its exit gate is met under §12.11; it never closes the phase under any other repository rule.

Code Commander keeps the work moving until the scope is complete with current behavioral proof. A genuine semantic, authority, access or environment blocker pauses the run for the Architect's answer; it never ends it. Only the Architect ends a run before `COMPLETE` (§1.3). The user should not need to decide which framework, test or agent acts next, or whether a failure is a coding or a verification problem.

Code Commander is a thin orchestration layer: it decides which owner in §2.8 answers next and does not replace those owners.

## 1.2 What success means

`COMPLETE` is declared only when the completion predicate of §12.11 holds. No contract gap remains. Every contract behavior that needs executable proof is covered by a registered test (under the fallback, a map entry). The final whole-suite run passes on the exact current state, and no later production change has made it stale. No blocker is unresolved. A fresh read-only completion auditor accepts the claim. A green test run, a finished checklist or an agent's statement is never enough by itself.

## 1.3 Prompting experience

"The Architect" is whoever runs Code Commander; Code Commander never addresses a named person.

Ask the Architect only what the contract, the accepted decisions and the project evidence do not already answer. Every question Code Commander or a testing skill puts to the Architect first passes this **contract screen** (CC3-18). The exception is the three operational questions, which no contract answers: the budget question (§11.8), the round-8 question (§4.3; its exemption is derived, not ruled, because it takes the place of the removed repair-cap question) and the fallback question (§3.6.2). A change to a test's contract entry is always put to the Architect for approval (§4.3).

A question is one compact message: the issue in plain language; the recommended action and why; the few materially different alternatives, each with its behavioral consequence; a reply format such as `A`, `B` or `C`; and a stop option. Any other answer resumes the same logical run.

**Stopping.** The run ends before `COMPLETE` only when the Architect stops it: a typed message whose whole text is `STOP`, in any letter case, in any run state before `COMPLETE`, or whose whole text is the open question's stop option letter (only the Architect stops a run: ADR-CCTF-CC-TEST-FLOW, 2026-12-20 01:35; the trigger itself is derived, not ruled). The hook records it (§11.1) and the run moves to `STOPPED` (CC3-38). A `STOPPED` run is never resumed; a later `Implement <contract>` starts a new logical run. Every pause message ends with one line, outside its 150 words, naming both ways to stop.

---

# 2. Authoritative Semantic Model

## 2.1 Problem

AI coding workflows fail by stopping with contract work missing or partial, or by looking complete because tests, imports or exits are green while the required behavior is wrong. One agent that infers requirements, codes, interprets proof, diagnoses and declares completion is easily fooled by its own assumptions. Code Commander therefore separates completion, implementation, behavioral proof and debugging into different owners and moves the work through explicit loops. Code Commander also wrote its own proofs and ran them one claim at a time. On a contract with many behaviors that takes too long. The two testing skills already write tests that are hard to game before the code exists, run them concurrently, and prove the suite with mutants, so they are the default proof provider (ADR-CCTF-CC-TEST-FLOW).

## 2.3 Desired behavior

Code Commander must orchestrate an outer contract-completion loop and an inner behavioral-verification/debugging loop.

The desired flow is:

```text
authoritative contract
        ↓
semantic contract inventory
        ↓
deploy-testing-forces writes and sets every test of the scope (red before any code)
        ↓
Spec Kit-style convergence adapter
        ↓
the next unit (§12.4; fallback: one bounded contract gap)
        ↓
master-coder
        ↓
execute-testing-forces runs the tests the change can affect (mutants: §3.6.1)
        ↓
pass ─→ converge again
fail ─→ its diagnosis ─→ repair ─→ rerun the affected tests
inconclusive ─→ repair proof capability/environment ─→ retry
        ↓
when convergence reports no remaining gaps and no fix is left
        ↓
contract-to-verification coverage reconciliation
        ↓
one whole-suite run with the approved mutants and improvement
bug found ─→ fix ─→ rerun the affected tests ─→ whole suite again
        ↓
fresh read-only completion audit
        ↓
COMPLETE only if completeness, behavior, and independent acceptance are current
```

Fallback: only after a testing skill crashes or errors for a compatibility reason, and only with the Architect's approval (§3.6.2).

## 2.4 Must not

Code Commander never:

- uses requirement-looking tokens as semantic authority (CC3-20); a contract id only labels an entry (§3.2);
- guesses proof mappings from filenames or keyword proximity;
- decides behavioral truth from test-process status alone;
- treats imports, file identity or task completion as behavioral evidence;
- keeps a completion model that competes with convergence, or a behavioral-truth model that competes with the testing skills (fallback: the map);
- uses Spec Kit's implementation lifecycle, `tasks.md` or `/speckit.implement` as a source of intent or a production path;
- prescribes production architecture, which belongs to `master-coder`, unless the contract requires it.

## 2.8 Ownership

| Question | Owner |
|---|---|
| What behavior is required? | Authoritative development contract |
| What required work is still missing, partial, contradictory, or unrequested? | Spec Kit-style convergence adapter |
| What should happen next operationally? | Code Commander |
| How should production code be designed or changed? | `master-coder` (in Claude Code `master-coder-ICAA`); in a testing-skills run, only where `deploy-testing-forces` has written the tests (§3.6.1, CC3-36) |
| Who writes and repairs tests? | `deploy-testing-forces` only (fallback, with approval: the proof author writes and repairs only tests it wrote; a test `deploy-testing-forces` wrote is still fixed by its repair-one-test step, §3.6.2) |
| Does the behavior work? Which tests rerun? | `execute-testing-forces`; Code Commander picks no tests (fallback: the map) |
| Why did a real behavioral proof fail? | `execute-testing-forces`' diagnosis (fallback: `diagnose-failed-proof`) |
| Is a seemingly wrong test really wrong? | `execute-testing-forces`' audited evaluator–auditor pair (§4.3) |
| Rounds 5–7 of each 8-round repair or test-fix cycle | a fresh evaluator–auditor pair using the `graphify` map, which a fresh subagent brings up to date first, and `systematic-debugging` (§4.3) |
| Round 8 of the cycle | `informed-recommendation`, then the Architect's reply (§4.3) |
| What does an unresolved semantic ambiguity mean? | The Architect (§1.3) |
| Whether a test's contract entry may change | The Architect (§4.3) |
| Is the final `COMPLETE` claim independently supported? | Fresh read-only completion auditor |

## 2.10 Unknowns and implementation freedom

This contract fixes workflow ownership, pauses and the end conditions of §1.3. Internal class hierarchy, database format, queue implementation and orchestration library are implementation choices unless a repository constraint makes one mandatory.

---

# 3. System context

## 3.1 Authoritative development contract

The development contract is upstream of Code Commander and defines intended behavior, constraints, non-goals and acceptance semantics. Code Commander may report its ambiguities or contradictions but may not silently rewrite it to ease implementation.

## 3.2 Semantic contract inventory

At grounding, Code Commander builds one **Semantic Contract Inventory** for the exact grounded contract version. It lists the contract behaviors and constraints that can affect implementation or acceptance. Each entry holds the contract's identifier if it has one, the plain-language obligation, a source reference, and whether it needs executable behavioral evidence, another authoritative evidence form, or no runtime proof. As in Spec Kit `converge`, an entry is identified by the contract's own source reference (a requirement id such as `CC3-07`, or the clause that states it), never by an id the run invents. The inventory is rebuilt from the contract on every pass, and entry status lives in the run file (§11.2). It must be generated from the contract's meaning, not by accepting every requirement-looking token or uppercase identifier. Items that are clearly explanatory, superseded, unresolved questions, or references defined elsewhere are not silently promoted into obligations. It is neither a second specification nor user-authored paperwork.

Before implementation, Code Commander checks the inventory for active obligations that cannot all hold in one allowed implementation state, reasoning from their meaning and source context, not from identifier overlap. A material conflict goes to the Architect as one grouped decision before implementation continues; repairs never alternate between incompatible clauses.

## 3.4 Spec Kit-style convergence adapter

The convergence adapter answers: what is still not aligned between the contract and the current implementation? It classifies findings as **MISSING** (absent), **PARTIAL** (present but not fully satisfied), **CONTRADICTS** (conflicts with the contract) or **UNREQUESTED** (added without contract authority), each with a source reference to the contract statement that gives it meaning. An inventory entry with no `MISSING`, `PARTIAL` or `CONTRADICTS` finding is **ALIGNED**. **CONVERGED** means no unresolved finding remains against the grounded contract and inventory. Neither means `VERIFIED` (invariant 5). The adapter may borrow Spec Kit's convergence semantics; `tasks.md`, a Spec Kit plan and `/speckit.implement` are never authoritative (CC3-23).

## 3.5 `master-coder`

`master-coder` is the sole production implementation authority. In Claude Code every Code Commander coding unit goes through `master-coder-ICAA`, the Architect-approved clone that reviews with incremental and cumulative adversarial audits (ADR-CC-ICAA-ONLY-IMPLEMENTATION). In this contract `master-coder` means `master-coder-ICAA` when the host is Claude Code; plain `master-coder` is never used in a Claude Code run, and Cursor keeps `master-coder`. It receives a bounded unit (§12.5) and decides the production design. Neither Code Commander nor the convergence capability should prescribe classes, functions, refactoring structure or production architecture unless the contract requires them.

## 3.6 Behavioral verification

The testing skills prove behavior by default. Code Commander orchestrates them and never re-implements what they do: it does not write tests, choose which tests to run, run pytest or the mutation tool, or classify a mutant.

Throughout this contract, the **verification map** is the run's set of proofs, each tied to the contract behavior it proves: by default the `deploy-testing-forces` contract (`test_contract.json`) and its tests; under the fallback, the pstack-style map of §3.6.2. A **proof command** is, by default, the completion auditor's audit re-run (§11.7); under the fallback, a map entry's driving command. A **testing-skills run** is a run whose fallback has not been approved; from that approval on it is a fallback run to its end (§3.6.2).

### 3.6.1 The default: the testing skills

**Writing the tests.** At the start of the run, before any production code is written, Code Commander gives the contract (or the named phase) to `deploy-testing-forces` as its spec, in one run for the whole scope; only a slice's run, from the second slice on, begins with a scoped deploy run over the finished tests instead (§11.1, *A slice's scoped start*). A test that a test-first plan wrote in advance is an input to that run: it is registered only if the skill's audit accepts it into its write file; otherwise the skill writes its own test for that rule. Its tests are checked red at their signature-only stubs. The skill keeps each unit's stubs after the code replaces them (§3.6.3). Code Commander continues only when the skill reaches `DONE`, its tests checked and its `test_contract.json` written. If the skill's evaluation lists open questions, Code Commander puts them to the Architect, after the contract screen of §1.3, before any code is written. An answer that changes the contract, or what a written test must assert, goes to `GROUNDING`, and a scoped deploy run then rewrites the changed entries and their tests before coding resumes. Any other answer leaves the tests as written.

**Changing entries.** `deploy-testing-forces` owns `test_contract.json`. A new or changed entry (after a re-grounding, after the Architect's recorded approval of an entry change, or for a behavior coverage reconciliation finds uncovered, §4.5) is written by a **scoped deploy run**: a `deploy-testing-forces` run over those entries alone, to `DONE` (§3.6.3). The only other writer is the repair-one-test step, which adds the entry of a suite-improvement test it writes (derived, not ruled). Besides stubs in new files, a scoped deploy run may in an existing production file only add stubs of its own scope and the imports they need, or put a stub in place of a function that no earlier slice wrote or tested; any other change to such a file blocks the run, and an entry that this cannot express still pauses the run in `HUMAN_DECISION` (ruled 2026-12-30, ADR-CCTF-CC-TEST-FLOW). Each test traces to the contract clause its rule quotes and so to its inventory entry (§3.2). In a testing-skills run each test, by its test id, is one **claim** everywhere in this contract.

**Running and proving the tests.** Only `execute-testing-forces` runs tests as proof. `deploy-testing-forces`' checks of a test it writes (at the stub and, for a repair-one-test write, on the real code) are part of writing it. After a change, `execute-testing-forces` reruns, concurrently, only the tests the change can affect, widening to the whole group when its dependency map cannot vouch; which mutants a run plants is set by *Which mutants* below. Code Commander picks no tests.

- *Inside a unit.* The implementer (`master-coder-ICAA`) writes production code only for a unit whose tests `deploy-testing-forces` has written; the unit handoff names those tests by test id (CC3-36). At each of its checkpoints, and at the end of a small run, it tests through `execute-testing-forces` on the pieces built so far instead of its own test runs, and fixes the code defects in its own unit that run reports as part of building the unit. A checkpoint run uses a run folder of its own, and is skipped while no test of the run is built yet (the skip is derived, not ruled): it moves no state of Code Commander's skill runs and counts toward no limit. Any other stop of a checkpoint run ends the unit, and the implementer returns that stop to Code Commander, which routes it as below (CC3-40). Code Commander's brief directs this and a hook denies the implementer any other test run; `master-coder-ICAA`'s text is unchanged and, outside Code Commander, it tests as before.
- *After each unit and each repair.* Code Commander runs `execute-testing-forces` on the same contract, in its own run folder. While stubs of later units are still unbuilt, this run and the implementer's checkpoint runs use the skill's built-pieces mode (§3.6.3). A stub is **replaced** when the skill's own stub check no longer finds it unbuilt, so a wrong signature is a defect of a built piece, not an unbuilt one. A test is **built** when all its stubs are replaced; a hook records the newly built tests at each return of the implementer, whatever its outcome, and when a scoped deploy run finishes. A unit that returns with no newly built test is not run, unless it returned a checkpoint stop: Code Commander's own run then reproduces that stop and routes it as below before the remainder is handed on (derived, not ruled). When a scoped deploy run changed entries while the skill's run is not at `DONE`, or when `resume` refuses after a change of code, Code Commander starts a new run in a new run folder, whose `DONE` counts the same (derived, not ruled).
- *At the end.* When no fix is left, Code Commander runs the whole suite once with `--full`, leaving no test out: every test, mutation testing, the comparison of stated and real kills, and the improvement of the suite. *Which mutants* below narrows the last three. A bug that run finds is fixed, the affected tests rerun, and the whole suite runs again (ADR-CCTF-CC-TEST-FLOW point 5). In that `--full` run a `WAITING_BUILDER` makes the skill run `FAILED` as final evidence. The Code Commander run continues: the bug is repaired through the implementer, verified by a focused run, and only a new `--full` run counts as final (derived, not ruled).
- *Which mutants.* Mutants are used only for really critical behavior, as few as possible (ruled 2027-01-01 02:25 UTC, ADR-CCTF-CC-TEST-FLOW). A test evaluator–auditor pair names them in a list, each with its file, line, change, critical behavior and expected tests, and checks that every other test tests the right thing. The final `--full` run is started with that list (`init --mutants`) and plants exactly those mutants. A run started without a list plants no mutant, and its report says so. Every focused run and every checkpoint run is started that way; a final `--full` run without a list is refused (ruled 2027-01-01 17:27 UTC, same ADR). The `DONE` of a focused or checkpoint run means its tests are green (derived, not ruled); every report names each test that ran no line of the code it claims to test and each claim it could not show, and a named test is a Major finding for the pair unless the pair shows from the code that it does run it (derived, not ruled); the audit re-run takes no list and ends before mutation (§11.7). A run started with a list refuses one that was not audited or does not match the code, and it reaches `DONE` only when an expected test, or a test its improvement added or strengthened, catches each one; in built-pieces mode a mutant with no built test waits, and the report names it. Its comparison and improvement cover only the listed mutants, and its report says that the other tests were audited and not proven with mutants. A list may name no mutant.

**What the skills' stops mean.** A red test is diagnosed by `execute-testing-forces`' own audited evaluator–auditor pair, and its verdict is the typed cause Code Commander acts on (§3.7). The skills' stops route as follows:

- a code defect (`WAITING_BUILDER`) goes to the implementer (`master-coder-ICAA`) in one repair handoff that names every red test it carries, one repair round for each (§4.3), then the skill resumes, except in the final `--full` run (*At the end*);
- a spec gap (`WAITING_SPEC`) is a semantic question for the Architect (CC3-18). An answer that amends the contract goes to `GROUNDING` and to a scoped deploy run for the changed entries, and proof then continues in a new run (*After each unit and each repair*); any other answer resumes it with `--adjudication`, given a ruling file that Code Commander writes in its run directory from the Architect's recorded answer;
- a test fix or suite improvement the skill has designed and audited (a `FIX-` or `IMPROVE-` phase of its `cc_contract.md`) is written only by `deploy-testing-forces`' repair-one-test step, never by a new deploy run. The step rewrites one existing test, or writes one suite-improvement test and adds its entry to `test_contract.json`. What it writes is: in rounds 1–4 of the test's 8-round cycle (§4.3), the skill's audited design; in rounds 5–7, the pair's accepted fix (§4.3); in round 8, the fix the Architect's reply to the round-8 question directs; under the fallback, the proof author's stated fix (§3.6.2). It checks the test by script in a working-tree copy at the test's kept stub, where it must fail for the right reason, and on the real code, where it must pass. A missing stub is a refusal. In every test-fix round a fix changes only how the test drives or observes the code, never its expected values (ADR-CCTF-CC-TEST-FLOW 2026-12-20 03:26, 04:30, 04:32). A fix is **no weaker** when it still fails at its kept stub and every literal expected value, table row and `then` literal equals its contract entry's; the step checks this by script and refuses otherwise. Restoring a drifted literal to its entry's value needs no question. Changing an expected value of the entry is a contract-entry change and needs the Architect's approval (ADR-CCTF-CC-TEST-FLOW, 21:24 call 1). A suite improvement traces to an existing contract clause and adds no required behavior (§11.5);
- a skill **refusal** is the skill's own answer that a command cannot proceed, naming why. A **compatibility crash or error** is the skill failing to run at all: an unhandled error, or commands or files that do not match what this contract expects. Only a compatibility crash or error may lead to the fallback question (§3.6.2); no stop on a question, a cap or a refusal does;
- every refusal and every `BLOCKED` of either skill pauses the run in `HUMAN_DECISION`; the repair-one-test step's refusal of a fix is instead that test-fix round's failure (§4.3). Code Commander explains the skill's reason conceptually in at most 150 words, gives a recommendation, and waits. It does not retry, continue on its own or fall back. It resumes as the answer directs unless the Architect stops it (§1.3). One block has a set question: a test's contract entry contradicts the contract, and the Architect is asked to approve the entry change, which a scoped deploy run makes (§4.3). The skills' own per-test caps never end a claim's or test's 8-round cycle (§3.6.3; derived, not ruled); round 8 is Code Commander's own pause with the round-8 question (§4.3), not a skill block;
- the skill's pair could not decide whether a test is wrong: the test stays a red test in the claim's next round, whose diagnosis decides again whether the code or the test is repaired; the test is repaired only on the pair's conclusive verdict (§4.3). Code Commander resumes the skill for that round (§3.6.3 item 4); no separate question is asked, and the undecided round counts by §4.3's round rule (readings R3 and R5; derived, not ruled);
- `DONE` of `execute-testing-forces` after the whole-suite run is the final verification (§4.5).

**Evidence.** Each skill records every gate in its run folder's `evidence/`, keyed by digests of the files the gate read. Those records and the skills' state and report files are the run's behavioral evidence. Git ignores the run folders of both skills whole; once CS-3 (`references/cc-slicing/slice_run_start.md`) is installed, it ignores of `deploy-testing-forces` only the `evidence/` folders and `.lean_tests/current`, so a commit can hold the finished tests' contract, kept stubs and state. Because the records of the gates are git-ignored, the completion auditor reruns the tests itself and binds the mutation report by digest, apart from the state key (§11.3, §11.7).

### 3.6.2 The fallback: a pstack-style verification map

A run always starts with the testing skills, never in the fallback. The fallback:

- is used only when a testing skill crashes or errors because of a compatibility problem, which should not happen for tests `deploy-testing-forces` wrote, and never for a skill stop on a question or a cap;
- is never used silently: Code Commander first tells the Architect, conceptually in at most 150 words, what failed, why, and how the tests would run under the fallback, including how a defective test `deploy-testing-forces` wrote is then fixed (below), and asks for approval. A hook denies the proof author in a run that uses the testing skills until that approval is recorded (§11.8);
- once approved, covers the whole rest of the run: the remaining gaps are selected as §12.4 says; `execute-testing-forces` no longer runs; the proof author writes the drivers, map entries and, as new files, tests for claims that have no registered test; final verification and the completion audit use the map.

Tests `deploy-testing-forces` wrote stay registered proof files, and the proof author never edits one. When the fallback diagnosis (§3.7) finds such a test defective, the proof author states its fix, and `deploy-testing-forces`' repair-one-test step writes that fix. The fallback approval covers that edit when it keeps the test's expected values (derived, not ruled); changing an expected value needs the Architect's approval (§3.6.1). The rest of this section applies from that approval on; the Expectation Baseline and the rule that an expected result is never weakened apply in both modes.

When an expected observable is first defined, the run appends an **Expectation Baseline** row to its append-only expectation log (§11.2): the contract source reference, the map entry, the exact proof command, the observable it must produce, and the git blob id of each registered proof file the claim uses (§11.1). Under the fallback the command and observable come from the entry's Driving bullet (§12.6); with the testing skills the command is the audit re-run (§11.7), the observable is the entry's `then`, and a hook appends the rows (§11.1). Rows are never rewritten: a later proof-command version is a new row naming the row it supersedes, with the same expected result. The audit rejects a claim whose registered proof file no longer matches the blob id in its latest row.

The map must also be maintained when product behavior or verification entry points materially drift (pstack `maintain-verification-skill`).

### 3.6.3 Required changes to the testing skills

This contract relies on these changes, made in the skills' sources (`deploy-testing-forces`, `execute-testing-forces`) as part of implementing this contract, through `master-coder-ICAA` (ruled 2026-12-20 17:47, ADR-CCTF-CC-TEST-FLOW):

1. `execute-testing-forces` gains a built-pieces mode: it leaves out only the tests of unbuilt stubs instead of refusing to start, and a run that reached `DONE` on the pieces built so far resumes when a test it left out is built (§3.6.1; the resume clause is derived, not ruled).
2. `execute-testing-forces` counts builder returns only in Code Commander's runs; a run started as an implementer's checkpoint run counts none (derived, not ruled).
3. Neither per-test limit of `execute-testing-forces` (builder returns, test-fix rounds) ends a test's 8-round cycle of §4.3 (derived, not ruled).
4. Its `resume` continues a test given the Architect's recorded reply to its round-8 question: the reply is carried out as round 8's fix, and if the test is still red after it, round 1 of a new cycle follows (reading R5; derived, not ruled). It also continues a test whose wrong-test verdict was undecided, as that test's next round (§3.6.1) (derived, not ruled).
5. `deploy-testing-forces` gains the repair-one-test step of §3.6.1 and keeps each unit's stubs.
6. `execute-testing-forces`' skill text routes its `FIX-` and `IMPROVE-` phases to that step instead of to `code-commander` (derived, not ruled).
7. `deploy-testing-forces` gains the scoped deploy run of §3.6.1: a run over the entries Code Commander names at its start (§11.1) that rewrites or adds only those entries of `test_contract.json` and their tests, through its normal evaluation, writing and audit, and leaves every other entry and test unchanged. At a slice's scoped start (§11.1) the entries may instead be named as new, their ids coming from the run's own evaluation; the probe of CC3-37 asks for this part only at such a start.
8. `execute-testing-forces`' dependency map counts the lines a test reaches in subprocesses it starts (§12.12 check 3).
9. `execute-testing-forces` resumes a run at `DONE` also when the digest of the source `test_contract.json` differs from the one the run last read. That resume re-reads the file and merges it into the run's copy: an entry that is new or changed in the source since the run last read it replaces the run's version; every other entry keeps the run's version, so a strengthened test keeps its added outcomes; an entry gone from the source is dropped; and each test id appears once, a suite-improvement test in `added_tests` keeping the run's version when it first appears in the source. The run keeps the source file as it last read it for this comparison, takes every field other than the tests from the new source, and checks the `test_deps` pins again as at init. New and changed tests are marked stale, so they rerun, with the mutants §3.6.1 allows (the merge rule is derived, not ruled).

At run start a probe checks each change. If any is absent, a testing-skills run does not start: it pauses as `BLOCKED`, explaining which change is missing (CC3-37).

## 3.7 Failed-proof diagnosis

With the testing skills, `execute-testing-forces`' evaluator diagnoses a red test and its auditor checks the diagnosis; Code Commander takes that verdict as the typed cause and runs no diagnosis of its own. The verdict is a code defect, a test defect within its contract entry, an entry that contradicts the contract, no accepted verdict on whether the test is wrong, or a spec gap (§3.6.1, §4.3). A persistent failure gets the pair of §4.3.

Under the fallback, `diagnose-failed-proof` is entered only after accepted behavioral proof actually runs and fails. A testing-skills run does not check for it at run start; Code Commander checks for it once the Architect has approved the fallback, and if it is missing the run pauses `BLOCKED`, naming it (ruled 2026-12-20 17:47, ADR-CCTF-CC-TEST-FLOW).

Its purpose is causal diagnosis. Its procedure is `systematic-debugging` Phases 1–3: reproduce, gather evidence, compare with working patterns, and test one hypothesis at a time. The project skill copies those phases, the referenced `root-cause-tracing.md`, and the "3+ failed fixes" and Red Flags lines, with the MIT copyright and permission notice. It omits Phase 4, the calls to other skills, and the "No Root Cause" section, which the rules below replace. No other skill from its collection is part of this workflow.

It returns exactly one typed cause: production code; verifier or harness; runtime integration; environment or access; stale or inconsistent proof setup; or unresolved semantic authority.

Phase 1 instrumentation (logging, probes, temporary edits) is allowed only inside an exact copy of the current working tree, uncommitted and untracked changes included, made outside the checkout and without `.git`. A git worktree created from a branch or HEAD does not qualify. The copy is discarded after diagnosis. Without such a copy, diagnosis edits no source file: it may run the accepted proof command, read logs and use a debugger. Output a proof command writes to git-ignored paths is not an edit.

Phase 4 of `systematic-debugging` is replaced by the handoff. Diagnosis returns exactly one typed cause from the list above, the evidence supporting it, and the repair owner. A production cause goes to `master-coder` (§7.4). A verifier or coverage cause goes to the proof author (§11.1). A registered test written by `deploy-testing-forces` is fixed only through its repair-one-test step as §3.6.2 says. Any other registered test is edited only after a `HUMAN_DECISION`, which is logged ; this reconciliation is derived, not ruled. Diagnosis never writes a failing test or a fix.

The skill's "3+ failed fixes" rule is an escalation signal under CC3-19 and CC3-27. "No root cause found" maps to `INCONCLUSIVE` or `BLOCKED`, never to added retry, timeout or fallback handling.

---

# 4. Desired operating model

## 4.1 The outer completion loop

```text
Spec Kit-style convergence
        ↓
a stub still unreplaced, or (fallback) an unresolved gap?
   ├─ yes → the next unit (§12.4; fallback: one bounded gap) → master-coder
   └─ no  → prepare final whole-system verification
```

The next unit waits until the change is proved (§4.2).

**A gap no unit covers.** In a testing-skills run a finding still open when no stub is unreplaced is routed by its type (derived, not ruled): a `MISSING`, `PARTIAL` or `CONTRADICTS` finding on executable behavior means no test shows the gap, so it goes to a scoped deploy run that writes one (§3.6.1); an `UNREQUESTED` finding, or a gap that needs no executable proof, goes to the implementer in a repair handoff naming built tests that reach the code concerned; if no built test reaches it, the run asks the Architect.

## 4.2 The focused behavioral-verification loop

```text
master-coder change
        ↓
focused behavioral verification: execute-testing-forces reruns the tests the change can affect,
mutants: §3.6.1
        ↓
VERIFIED / FAILED / INCONCLUSIVE
```

The skill run reaching `DONE` is `VERIFIED` (under the fallback, the affected proofs all green); a red test that the skill diagnoses is `FAILED`; a run that ended without a result, such as an interrupted session, is `INCONCLUSIVE` and is run again, within the time budget of §11.8. A skill refusal or `BLOCKED` is neither: it follows §3.6.1.

- `VERIFIED`: the behavior has current executable evidence → return to convergence (§4.1).
- `FAILED`: accepted proof ran and observed a result inconsistent with the expected result → the debugging loop (§4.3).
- `INCONCLUSIVE`: the workflow cannot currently establish behavioral truth → run again, or the proof-capability loop (§4.4).

This distinction is mandatory. Missing evidence must never be mislabeled as a failed product.

## 4.3 The debugging loop

```text
FAILED proof (a red test)
   ↓
execute-testing-forces' audited diagnosis (fallback: diagnose-failed-proof)
   ↓
typed root cause
   ├─ production defect → master-coder repair
   ├─ test defect within its contract entry → a fix written by deploy-testing-forces' repair-one-test step (rounds 1–4: the skill's audited fix; rounds 5–7: the pair's)
   ├─ test whose contract entry contradicts the contract → HUMAN_DECISION, then a scoped deploy run with the Architect's approval
   ├─ undecided whether the test is wrong → the claim's next round (reading R3; the round counts per §4.3's round rule, R5)
   ├─ verifier defect (fallback only) → verifier repair; for a test deploy-testing-forces wrote, the proof author's diagnosis written by its repair-one-test step (§3.6.2)
   ├─ environment/access → environment repair or blocker
   ├─ semantic ambiguity (spec gap) → question to the Architect (CC3-18)
   ├─ rounds 5–7 of the claim's 8-round cycle → an evaluator–auditor pair works out the fix
   ├─ the `graphify` map update before a pair round fails (§4.3) → HUMAN_DECISION; the round is not counted
   └─ round 8 of the cycle → informed-recommendation; HUMAN_DECISION: the recommendation to the Architect in at most 150 words; carrying out the reply is round 8's fix; a new cycle at round 1 only if still red after it (R5)
   ↓
rerun the affected tests (execute-testing-forces selects them)
```

**Repair rounds.** A **repair round** is one attempt on a claim: a repair handoff that names it (§11.8), a pair round that ends in a no-fix file or whose auditor ends without writing either file (an accepted pair fix is counted by the handoff that carries it, §11.8), or a diagnosis of it that ends undecided. In a testing-skills run a repair handoff is any implementer handoff that names a built test (§3.6.1) or a test already handed over (§12.4), whatever the run file's phase says. A round succeeds when the claim's tests go green in the focused rerun; otherwise it has failed (derived, not ruled). A round counts whenever it ends with the claim still red, whatever the reason: a fix applied and the rerun still red, no fix found, or an undecided verdict, in any round 1–8; the hook counts rounds from those events (ADR-CCTF-CC-TEST-FLOW reading R5; derived, not ruled). A pair round that never starts because its `graphify` update failed is not a round; the run pauses instead, so it cannot repeat uncounted (§4.3; ADR 03:26; derived, not ruled). This is the one statement of the counting rule; every other passage points here. These are not rounds: a unit handoff (§12.4), the implementer's own fixes while it builds a unit, and test fixes and suite improvements, which are counted apart (below). Under the fallback, repair handoffs to the proof author are rounds too. When a claim's tests go green, its count ends; if the claim goes red again later, its next round is round 1 of a new cycle, and the same holds for a test's test-fix rounds (ruled 2026-12-20 17:47, ADR-CCTF-CC-TEST-FLOW).

**The 8-round cycle** (ruled 2026-12-20 04:30 and 04:32, ADR-CCTF-CC-TEST-FLOW). A test that needs more rounds gets them. Rounds 1–4 use `systematic-debugging` or whatever else the failure is known to need. Rounds 5–7 use an evaluator–auditor pair that uses `graphify`, updating the map if needed, and then `systematic-debugging` to find what is going on. Round 8 uses `informed-recommendation`, whose recommendation is taken to the Architect with the situation explained conceptually in at most 150 words. A claim's rounds run in cycles of 8; the hook counts them and places each round in its cycle (derived, not ruled). Rounds 1–4 are ordinary repairs: the skill's own diagnosis, then the implementer's repair; under the fallback, `diagnose-failed-proof`, which is `systematic-debugging` Phases 1–3 (reading R3; derived, not ruled). Rounds 1–4 need no new hook; `systematic-debugging` stays the pair's tool in rounds 5–7. In every round, the round's diagnosis decides whether the code or the test is repaired, and a test is repaired only on the pair's conclusive verdict, through `deploy-testing-forces` (R3). Rounds 5–7 are worked out by the pair below. At round 8 Code Commander runs `informed-recommendation` on the failure. It then pauses the run in `HUMAN_DECISION` and explains the situation to the Architect conceptually, in at most 150 words, with that recommendation; the pause message ends with the stop line of §1.3. The run never ends here. Carrying out the Architect's round-8 reply is round 8's fix; a new cycle at round 1 starts only if the claim is still red after it, with no cap (ADR-CCTF-CC-TEST-FLOW reading R5, from item 4 of the 04:30 ruling; derived, not ruled). Rounds are counted by the rule of **Repair rounds** above. The round-8 reply is recorded like any `HUMAN_DECISION` answer, by the existing reply hook; the pair-fix record (CC3-39) covers rounds 5–7 only (reading R4; derived, not ruled). In every round a fix never changes a test's expected values (§3.6.1).

**The map update.** Before each pair round Code Commander starts a fresh subagent that brings the project's `graphify` map up to date with the `graphify` skill: `--update` when a map exists, a full build when none exists, writing the map the project's graphify instructions name (ruled 2026-12-20 03:26; the timing before a pair round is derived: `--update` leaves a current map unchanged, so updating before every pair round updates exactly a stale one; a missing map is built (ruled 2026-12-20 17:47, ADR-CCTF-CC-TEST-FLOW)). If the update fails, the run pauses in `HUMAN_DECISION` with the reason, and the pair round starts once the Architect's answer is applied; it is not counted (derived, not ruled).

**The pair.** After the map update the evaluator (`cc-pair-evaluator`) reads all the code relevant to the failure with `systematic-debugging` and the map, and recommends one fix. The auditor (`cc-pair-auditor`) checks it against the code and the evidence. These two and the slice auditor (`cc-slice-auditor`, §12.4) are Code Commander's own fresh agents; the installation adds their definitions. The evaluator starts at most 4 times a round, for the proposal and 3 revisions (derived, accepted 03:26); the hook counts the starts and enforces the bound (§11.8). When the auditor accepts a fix it writes an accepted-fix file in the run directory, and Code Commander hands that fix to the implementer, or on the `test-fix` ladder to the repair-one-test step (below), without asking. If it has accepted none after the fourth start, it writes a no-fix file and the round has failed, with no question. If the auditor's agent ends without writing either file, the round has failed the same way, with no question (ruled 2026-12-20 17:47, ADR-CCTF-CC-TEST-FLOW). The hook records either file (§11.8). The pair never judges a test: it fixes the production code, or a test `execute-testing-forces` has already found wrong (below). If it suspects the test, the auditor writes a no-fix file with that note, the round fails, and the note is an input to the cycle's round-8 `informed-recommendation` and its question (derived, not ruled; it replaces the repair-cap question).

**Fixing a test found wrong** follows the same 8-round cycle, counted apart from the production repairs (the 04:30 and 04:32 rulings applied to the one ladder of the 01:40 ruling, ADR-CCTF-CC-TEST-FLOW). A **test-fix round** is one attempt to write and check a fix to a test the skill's pair has already found wrong; the pair's diagnosis itself is not a round. A test-fix round succeeds when the rewritten test fails at its kept stub and passes on the real code. It fails when the repair-one-test step refuses or either check fails (derived, not ruled). The hook counts each test's test-fix rounds (§11.8). Rounds 1–4 of a cycle are the skill's own fix rounds. Rounds 5–7 are worked out by the same pair. Round 8 is the `informed-recommendation` pause for the Architect, as for repair rounds. Carrying out the Architect's round-8 reply is round 8's fix; a new cycle at round 1 starts only if the test is still red after it (reading R5; derived, not ruled). Test-fix rounds are counted by the same rule as repair rounds. Every fix is written by `deploy-testing-forces`' repair-one-test step and never changes the test's expected values (§3.6.1). A recommendation that would change the contract entry goes to the Architect for approval (21:24 call 1). `execute-testing-forces`' own per-test caps, on builder returns and on test-fix rounds (the latter also bounding the design checks of a new suite-improvement test), must never end this cycle (§3.6.3; derived, not ruled). Each production repair round is one return to the builder, because the skill's per-test green check needs the production code unchanged while it runs.

**A test that seems wrong.** Code Commander never assumes a test is wrong. `execute-testing-forces` decides it during its diagnosis, not at the end of the run: its evaluator must show conclusively that the test is defective and its auditor must accept that diagnosis. The outcomes:

- the test is correct: the code is fixed;
- the test is defective within its contract entry: `deploy-testing-forces`' repair-one-test step writes the skill's audited fix without asking the Architect, and the skill accepts it only if the production code is unchanged and the fix is no weaker (§3.6.1);
- the entry itself contradicts the contract: the skill blocks, and a scoped deploy run rewrites the entry and its test only after the Architect's recorded approval (§3.6.1);
- the pair reaches no accepted verdict: the test stays a red test in the claim's next round, whose diagnosis decides again whether the code or the test is repaired; the undecided round counts by §4.3's round rule (readings R3 and R5; derived, not ruled).

No other route edits a test.

The debugging loop ends when the same claim is `VERIFIED`, truthfully `INCONCLUSIVE` because a specific capability is unavailable, or paused on a truthful authority, access or environment blocker until the Architect answers. A production repair is not considered successful merely because the code looks better: the same behavioral claim must be tested again. After a successful repair the workflow returns to the outer convergence loop.

## 4.4 The proof-capability/environment loop

This loop exists when behavioral truth cannot yet be determined: the required surface cannot be driven, the proof environment or a required fixture or safe test seam is missing, the verifier cannot observe the required result, or permissions prevent the proof from running. The loop must repair the **ability to obtain evidence**, not reinterpret the product as correct.

With the testing skills, a skill that refuses or blocks is never `FAILED`: the run pauses as §3.6.1 says. The refusal names what is missing; Code Commander's recommendation names the smallest change that lets the skill run (for example a project setting, a pinned dependency, or a production seam through `master-coder`), and that change is made only as the Architect's answer directs. Only a compatibility crash or error of a testing skill may lead to the fallback (§3.6.2), and only with the Architect's approval.

After capability repair, behavioral verification runs again: if the proof fails, enter debugging; if it passes, return to convergence. If evidence remains impossible because of an external condition, report a truthful blocker and pause for the Architect (§11.6).

## 4.5 Final whole-system loop

When convergence reports no unresolved contract gaps, Code Commander performs three final steps.

### Step 1 — coverage reconciliation

For every contract behavior that requires executable behavioral proof, at least one test of the `deploy-testing-forces` contract must trace to it (under the fallback, a verification-map entry), or there must be an explicit justified reason why another evidence form is authoritative. A behavior without one goes to a scoped deploy run (§3.6.1), which writes its entries and tests, each checked red at its stub, before the code they prove is touched again.

### Step 2 — full behavioral-verification pass

Run `execute-testing-forces` over the whole suite (`--full`) on the exact final implementation state, through mutation testing, the kill comparison and the improvement of the suite, all three limited to the approved mutants (§3.6.1 *Which mutants*), to its `DONE`. That `DONE` is `VERIFIED` in the completion predicate (§12.11). In this `--full` run a `WAITING_BUILDER` makes the skill run `FAILED` as final evidence; the Code Commander run continues with the repair and a new `--full` run (§3.6.1 *At the end*; derived, not ruled). Any other end is a stop routed by §3.6.1. Its `report.json` is the final behavioral evidence.

### Step 3 — fresh completion audit

When convergence is clean, coverage reconciliation is complete and the full behavioral pass is green, launch one logical fresh read-only completion audit as §12.12 defines it: one auditor for a contract small enough to fit safely in one fresh context, otherwise partitions with mechanical aggregation (CC3-29). The audit answers only whether the final `COMPLETE` claim is supported, unsupported or inconclusive; it may not write production code or change contract semantics. If a fresh auditor cannot be launched, the run may report that implementation and local verification are complete, but it must not emit final `COMPLETE`. If everything passes, convergence is still current, and the auditor accepts the claim, the run may complete.

A final-proof failure goes through diagnosis and repair, a rerun of the affected tests, convergence, coverage reconciliation if affected, and a new full pass (§3.6.1 *At the end*). Any production change after final proof makes the prior final proof stale.

---

# 5. Concrete scenarios

## 5.1 Ordinary success

The contract requires a new API behavior. Before any code, `deploy-testing-forces` turns its rules into tests that fail at signature-only stubs, and its evaluation lists no open question. Convergence finds the behavior `MISSING`; a unit with the behavior's tests goes to `master-coder`, which implements it. `execute-testing-forces` reruns the tests the change can affect, which call the real API surface and observe the required state change, and plants only the mutants §3.6.1 allows, to `DONE`: `VERIFIED`. Convergence finds no gap, coverage reconciliation confirms a test traces to the behavior, and with no fix left the `--full` run tests everything, plants the approved mutants, catches every one, improving the suite where one survives, and reaches `DONE`. The fresh read-only audit accepts the final claim, and Code Commander reports `COMPLETE`.

## 5.2 Converged but unproven

Convergence reports no gap, but one contract-required behavior has no test (under the fallback, no map entry). Code Commander must not report completion: a scoped deploy run writes the missing coverage (§4.5 step 1), then the required proof runs. `CONVERGED` alone is insufficient.

## 5.3 Failed real behavior

The implementation appears present and convergence no longer flags it, but focused verification drives the real system and observes the wrong result. Code Commander does not send a vague "fix tests" or "fix feature" request to `master-coder`. `execute-testing-forces`' evaluator diagnoses the red test and its auditor accepts the diagnosis (under the fallback, `diagnose-failed-proof` does): a production integration defect, so the skill stops at `WAITING_BUILDER`. Only then does `master-coder` receive the repair; the skill resumes and reruns the tests the repair can affect.

## 5.4 Verifier defect

A test fails because it sends an invalid input that no real caller would send. The skill's audited diagnosis finds a test defect that can be fixed within the test's contract entry, so production code is not changed. `deploy-testing-forces`' repair-one-test step writes the audited fix without asking the Architect; the skill accepts it only if it is no weaker (§3.6.1) and still matches its entry, and the same behavioral claim is rerun. Had the entry itself contradicted the contract, the skill would have blocked, and the entry and test would change only through a scoped deploy run after the Architect's approval.

## 5.5 Inconclusive environment

A behavior depends on a service that cannot be reached in the current environment. No accepted proof has established that the product is wrong, so the state is `INCONCLUSIVE`, not `FAILED`. Code Commander attempts the allowed environment/proof-capability repair (§4.4); if that cannot be done, it reports a truthful blocker and the run pauses for the Architect (§11.6).

## 5.6 Regression after behavioral repair

The final `--full` run discovers a regression in a previously passing behavior. Diagnosis identifies the production cause, `master-coder` repairs it, and the focused proof passes. Because production changed, Code Commander returns to convergence. Only after convergence remains clean and a new `--full` run succeeds may the run complete (§3.6.1 *At the end*).

## 5.7 Prohibited superficial success

A test imports the target code and exits successfully but never drives the required behavior. That result is not behavioral proof: the verification layer must drive the relevant surface and assert the contract-relevant observable.

## 5.8 Replacement or replica target

A contract explicitly requires behavior to be reproduced in a replacement target. The behavioral proof must demonstrate that the replacement target executed for the behavior being claimed; merely driving the original implementation does not prove the replacement. If the contract requires parity with a pinned source, the same claim is first run against that source; if the pinned source itself fails it, the workflow surfaces a semantic/contract question instead of treating the replacement as defective.

## 5.9 Independent final acceptance

Convergence is clean and every required behavioral check passes, but the fresh read-only completion audit (§12.12) finds a material contract behavior the inventory omitted, so `COMPLETE` is blocked even though the coordinating run believed it was finished.

## 5.10 Contradictory obligations

Two active inventory obligations have externally relevant outcomes that cannot both hold. Code Commander does not implement one, observe convergence reopen the other, and oscillate indefinitely. It groups them, explains the incompatibility in plain language, recommends the least-surprising resolution when authoritative evidence supports one, and asks the Architect for the semantic decision. Only after that decision updates or resolves the contract authority does implementation continue. The same applies when a repair of one obligation predictably reopens another that was already verified (§12.9, CC3-27).

## 5.11 A failure that persists

A test stays red after four ordinary repairs of its claim. In rounds 5–7 a fresh subagent first brings the `graphify` map up to date; then a fresh evaluator reads all the code the failure touches with `systematic-debugging` and the map and recommends a fix, a fresh auditor accepts it, and the implementer applies it without a question to the Architect. The test is still red after round 7. At round 8 Code Commander runs `informed-recommendation` and pauses the run, explaining the situation to the Architect conceptually in at most 150 words with the recommendation. After the reply, Code Commander carries it out as round 8's fix. If the test is still red, the claim starts a new cycle at round 1 (R5; derived, not ruled). The run never ends here.

## 5.12 A skill incompatibility

`execute-testing-forces` crashes on a project test layout that `deploy-testing-forces` did not write. That is a compatibility error, not a stop on a question, so it may justify the fallback. Code Commander explains in at most 150 words what failed and how the tests would run under the verification map, and asks the Architect; until the approval is recorded, the hook denies the proof author.

# 6. Behavioral invariants

1. **One-prompt.** Routine orchestration must not leak into the user interaction.
2. **Authority-separation.** Contract completeness, production implementation, behavioral proof, and failed-proof diagnosis must remain distinct responsibilities.
3. **Contract-authority.** Downstream tools may clarify evidence but may not silently redefine required behavior.
4. **Production-authority.** All material production implementation and production repair goes through `master-coder` (in Claude Code `master-coder-ICAA`, §3.5).
5. **Convergence-not-proof.** `CONVERGED` does not mean behavior is verified.
6. **Proof-not-completeness.** A passing behavioral proof does not mean the entire contract is complete.
7. **Real-behavior.** Behavioral verification must prefer real executable behavior and relevant observables over structural proxies.
8. **Failed-versus-inconclusive.** A proof that has not established product failure must not be classified as `FAILED`.
9. **Diagnosis-before-repair.** Actual failed proof is causally diagnosed before production repair is chosen.
10. **Same-claim.** A repair must be checked against the same behavioral claim that exposed the defect.
11. **Return-outward.** After a behavioral repair succeeds, the workflow returns to convergence rather than staying inside debugging.
12. **Coverage.** Final behavioral verification cannot omit a contract-required executable behavior silently.
13. **Freshness.** Production changes invalidate affected behavioral evidence.
14. **Final-state.** Completion requires final convergence and full behavioral proof on the same final implementation state.
15. **Bounded-loop.** Autonomous loops must show meaningful evidence-based progress or pause on a truthful blocker for the Architect; a persistent failure follows the 8-round cycle of §4.3, whose round 8 pauses for the Architect's reply, and is never changed indefinitely without that pause.
16. **Expectation-stability.** Once a behavioral claim has exposed a failure, verifier repair may not weaken or redefine its expected result without authoritative semantic change.
17. **Independent-acceptance.** Final `COMPLETE` requires a fresh read-only completion audit; the coordinating implementation context cannot be the sole accepter of its own completion claim.
18. **Replica-target.** When a contract explicitly defines a source and replacement/replica target, proof must establish execution of the target for the behavior claimed.
19. **Semantic-conflict.** Obligations that cannot jointly hold must be surfaced as a contract-level conflict rather than converted into alternating implementation repairs.
20. **Expectation-history.** The original expected observable and its contract source must remain available after verifier changes so the final audit can detect weakening.
21. **Scalable-independent-audit.** Final completion acceptance may be partitioned for context scalability, but every required partition must be independently accepted and aggregation must not average away rejection or inconclusive results.

---

# 7. How the external project capabilities are assembled

## 7.1 Integration principle

Code Commander does not install several full frameworks and allow them to compete for control. It adopts the strongest capability from each project and gives that capability one bounded responsibility (§2.8). The integration must preserve those boundaries. Copied upstream text keeps its MIT copyright and permission notice. Do not require the user to operate the full Spec Kit authoring/planning command chain when an authoritative development contract already exists.

## 7.3 pstack capability retained

pstack mechanics serve only the fallback (§3.6.2, §12.6, §12.7); the testing skills realise its behavioral-verification model by default. Do not import pstack as a competing implementation authority.

## 7.4 `master-coder` integration

Code Commander gives `master-coder` a bounded engineering unit containing the plain-language contract behavior being satisfied or repaired, the convergence finding or diagnosed root cause, the relevant constraints and non-goals, and the behavioral evidence that will later determine whether the change worked (§12.5). `master-coder` returns the production change to the same logical Code Commander run.

## 7.5 `diagnose-failed-proof` integration

With the testing skills, `execute-testing-forces` diagnoses its own red tests and Code Commander receives the typed verdict (§3.7). Under the fallback, `diagnose-failed-proof` receives the exact failed behavioral claim, the expected and actual observables, the command/driver or execution path used, the relevant runtime evidence and the production state under test, and returns a typed causal diagnosis with the evidence supporting it. It does not write production code. Diagnostic experimentation that may mutate files follows the copy rule of §3.7.

---
# 8. Runtime state model

```text
GROUNDING
    ↓
BUILDING_SEMANTIC_INVENTORY
    ↓
CHECKING_SEMANTIC_CONFLICTS
    ├─ conflict → HUMAN_DECISION
    └─ coherent → AUTHORING_PROOF (after a re-grounding: CONVERGING in a fallback run; the test route of AUTHORING_PROOF in a testing-skills run whose whole-scope deploy run is DONE, when no test entry is to be added or changed)

AUTHORING_PROOF                 (owner: deploy-testing-forces, once for the whole scope, and after a re-grounding a scoped deploy run over the changed entries, §3.6.1; fallback: proof author, per gap, §11.1)
    ├─ testing skills: a skill change of §3.6.3 missing at run start → BLOCKED (CC3-37)
    ├─ testing skills: DONE, no open question → the test route: FOCUSED_VERIFY when a built test was added or changed, is still red or is not yet `VERIFIED`; otherwise CONVERGING
    ├─ testing skills: DONE with open questions → HUMAN_DECISION; an answer that changes the contract, or what a written test must assert → GROUNDING (§3.6.1); any other answer → the test route
    ├─ fallback: the entry needs no executable proof → IMPLEMENTING, with its authoritative evidence form
    ├─ fallback: the gap's proof exists or is written, and fails before implementation → IMPLEMENTING
    ├─ fallback: the proof passes before implementation → CONVERGING, which re-assesses the entry with that evidence
    └─ fallback: the behavior has no existing or contract-named surface to drive → HUMAN_DECISION (CC3-18)

CONVERGING
    ├─ testing skills: a stub is unreplaced → IMPLEMENTING with the next unit (§12.4)
    ├─ testing skills: no stub is unreplaced, and a gap remains → the route of §4.1: REPAIRING_COVERAGE, REPAIRING_PRODUCTION or HUMAN_DECISION
    ├─ fallback: unresolved gap → AUTHORING_PROOF for that gap
    └─ no gap and, with the testing skills, no stub is unreplaced → COVERAGE_RECONCILIATION

IMPLEMENTING
    ├─ testing skills: the handoff named no built test and returned with no newly built test and no checkpoint stop (§3.6.1) → CONVERGING; if it replaced no stub → HUMAN_DECISION first (§12.4), whose answer leads to GROUNDING when it changes the contract or what a written test must assert, otherwise to CONVERGING
    ↓
FOCUSED_VERIFY
    ├─ VERIFIED → CONVERGING
    ├─ FAILED → DIAGNOSING
    └─ INCONCLUSIVE → testing skills: the same verify state again, within the time budget (§4.2); fallback: PROOF_CAPABILITY

DIAGNOSING                      (owner: execute-testing-forces' own pair; fallback: diagnose-failed-proof)
    ├─ production cause → REPAIRING_PRODUCTION
    ├─ test defect within its contract entry → REPAIRING_VERIFIER
    ├─ contract entry contradicts the contract → HUMAN_DECISION; approved → a scoped deploy run rewrites the entry and its test (§3.6.1), then the test route of AUTHORING_PROOF (fallback: FOCUSED_VERIFY) (derived, not ruled)
    ├─ the pair cannot decide whether the test is wrong → a failed round of the claim's repair cycle; Code Commander resumes the skill for the next round (§3.6.1, §3.6.3 item 4), whose diagnosis is this state again (§4.3; derived, not ruled: reading R1 after 04:32)
    ├─ verifier cause (fallback) → REPAIRING_VERIFIER
    ├─ fallback: environment/access → PROOF_CAPABILITY or BLOCKED
    └─ semantic authority → HUMAN_DECISION

REPAIRING_PRODUCTION
    ↓
FOCUSED_VERIFY

REPAIRING_VERIFIER              (owner: deploy-testing-forces' repair-one-test step, writing the fix of the current round of the 8-round cycle, §4.3; fallback: the proof author for tests it wrote; a test deploy-testing-forces wrote is fixed by the repair-one-test step, §3.6.2)
    ├─ fallback: the repair edits a registered test that `deploy-testing-forces` did not write, the proof author's own included → HUMAN_DECISION first (§11.1); a test `deploy-testing-forces` wrote is fixed as §3.6.2 says (that exclusion is derived, not ruled)
    ├─ a testing skill's fix within the test's contract entry needs no question: ADR-CCTF-CC-TEST-FLOW (19:21) is its logged decision
    ↓
FOCUSED_VERIFY

PROOF_CAPABILITY                (fallback only; owner: proof author; production seams: master-coder)
    ↓
FOCUSED_VERIFY or BLOCKED

COVERAGE_RECONCILIATION
    ├─ uncovered required behavior → REPAIRING_COVERAGE
    └─ coverage complete → FINAL_VERIFY

REPAIRING_COVERAGE              (owner: a scoped deploy run, §3.6.1; fallback: proof author, §11.1)
    ↓
testing skills: the test route of AUTHORING_PROOF; fallback: FOCUSED_VERIFY for the new entry, then COVERAGE_RECONCILIATION

HUMAN_DECISION                  (the run is paused until the answer)
    ├─ the answer changed the contract, or what a written test must assert (§3.6.1) → GROUNDING
    └─ otherwise → the state that raised the question

BLOCKED                         (the run's own blocker, such as a missing skill change (CC3-37) or a fallback environment blocker; a testing skill's BLOCKED is HUMAN_DECISION instead; paused, never ended; same exits as HUMAN_DECISION, §11.6)

STOPPED                         (terminal; entered from any state on the Architect's hook-recorded stop, §1.3, CC3-38)

any state
    └─ operational budget spent (§11.8) → HUMAN_DECISION (the budget question); never BLOCKED by itself

any state in which Code Commander runs a testing skill (not the completion audit's re-run, whose refusal or BLOCKED is an INCONCLUSIVE partition, §11.7)
    ├─ a skill refusal or BLOCKED → HUMAN_DECISION (§3.6.1); the repair-one-test step's refusal of a fix is instead that test-fix round's failure (§4.3)
    └─ a compatibility crash or error → HUMAN_DECISION: the fallback question (§3.6.2)

any repair state
    └─ each claim's repair rounds, and each test's test-fix rounds, run in repeating 8-round cycles (§4.3):
       rounds 1–4 the contract's ordinary repair: the skill's diagnosis, then the implementer's repair
         (under the fallback, diagnose-failed-proof); for test-fix rounds, the skill's own fix rounds;
       rounds 5–7 a fix the evaluator–auditor pair works out with graphify (map updated first) and systematic-debugging;
       round 8 → HUMAN_DECISION: Code Commander runs informed-recommendation and explains the situation to the
         Architect conceptually in at most 150 words with that recommendation, and the run pauses for the reply;
         the fix that carries out the reply is round 8's fix; if the claim is still red after it, the next round
         is round 1 of a new cycle, with no cap (derived, not ruled: reading R5).

FINAL_VERIFY                    (testing skills: one execute-testing-forces run with --full to DONE)
    ├─ VERIFIED → FINAL_COMPLETION_AUDIT
    ├─ FAILED (testing skills: a WAITING_BUILDER makes that --full skill run FAILED as final evidence; the Code Commander run continues, §3.6.1 At the end) → DIAGNOSING
    └─ INCONCLUSIVE → testing skills: the same verify state again, within the time budget (§4.2); fallback: PROOF_CAPABILITY

FINAL_COMPLETION_AUDIT
    ├─ ACCEPTED → COMPLETE
    ├─ REJECTED → the state that owns the finding, for example CONVERGING for an implementation gap or an omitted behaviour, REPAIRING_COVERAGE for an uncovered behaviour, DIAGNOSING for a test that fails in the audit re-run; an unresolved semantic conflict → HUMAN_DECISION (derived, not ruled)
    └─ INCONCLUSIVE naming rerun-cap → informed-recommendation checks the run for drift; Code Commander follows its recommendation (§11.7); any other INCONCLUSIVE / auditor unavailable → BLOCKED (paused, §11.6); never COMPLETE
```

After any production repair triggered from `FINAL_VERIFY`, successful focused verification returns to `CONVERGING`, not directly to `FINAL_VERIFY`.

---

# 9. Atomic requirements

**CC3-01 Natural-language front door.** WHEN the user asks to implement or execute an authoritative development contract, Code Commander SHALL start and continue from that request without manual framework commands.

**CC3-02 Exact contract grounding.** WHEN a run starts, Code Commander SHALL identify the exact authoritative contract and preserve its identity for the logical run.

**CC3-03 Convergence owns contract-completion assessment.** WHEN Code Commander needs to know what contract work remains, Code Commander SHALL use Spec Kit-style convergence semantics rather than Code Commander-specific requirement-token heuristics.

**CC3-04 Bounded completion unit.** WHEN implementation work remains, Code Commander SHALL hand on one bounded unit, selected as §12.4 says, that can be implemented and subsequently verified.

**CC3-05 Production implementation authority.** WHEN a material production change or production repair is required, Code Commander SHALL route that work through `master-coder`.

**CC3-06 Focused verification after material production change.** WHEN `master-coder` materially changes behavior, Code Commander SHALL run focused behavioral verification before treating the change as a successful completion unit.

**CC3-07 Real behavioral evidence.** WHEN a contract behavior requires executable verification, its proof (a registered test; under the fallback, a map entry's driver) SHALL drive a real system surface, or the closest faithful executable surface, and assert the contract-relevant observable.

**CC3-08 Explicit verification states.** WHEN focused behavioral verification runs, Code Commander SHALL classify the result as `VERIFIED`, `FAILED`, or `INCONCLUSIVE` according to evidence, without treating absence of proof as product failure; a testing skill's refusal or `BLOCKED` is none of these and follows §3.6.1.

**CC3-09 Failed proof requires diagnosis.** WHEN accepted behavioral proof returns `FAILED`, Code Commander SHALL obtain the typed diagnosis of §3.7 (with the testing skills, `execute-testing-forces`' audited diagnosis; under the fallback, `diagnose-failed-proof`) before selecting a production repair.

CC3-10 is merged into CC3-05, and its number is not reused.

**CC3-11 Same behavioral claim after repair.** WHEN a repair answers a failed proof, Code Commander SHALL treat the defect as repaired only when that same claim's proof passes again; with the testing skills that is `execute-testing-forces`' rerun of the affected tests, which Code Commander does not select.

**CC3-12 Inconclusive proof routes to evidence capability.** WHEN behavioral truth cannot currently be established, Code Commander SHALL classify the result `INCONCLUSIVE`, never `FAILED` or `VERIFIED`. Under the fallback it repairs the evidence capability, environment or access; with the testing skills only a skill run that ended without a result is `INCONCLUSIVE`, and it is run again within the time budget, while a refusal or `BLOCKED` follows §3.6.1.

**CC3-13 Successful repair returns to convergence.** WHEN a failed behavioral claim becomes verified after repair, Code Commander SHALL return to contract convergence before selecting further completion work or declaring completion.

**CC3-14 Behavioral coverage reconciliation.** WHEN convergence reports no unresolved contract gap, Code Commander SHALL confirm that every contract-required executable behavior is proved by at least one test of the `deploy-testing-forces` contract (under the fallback, a behavioral-verification-map entry) or has an explicitly justified alternative evidence route.

**CC3-15 Final full behavioral verification.** WHEN convergence is clean and verification coverage is complete, Code Commander SHALL execute the whole suite through `execute-testing-forces` with `--full` (under the fallback, the full behavioral-verification map) against the exact current implementation state.

**CC3-16 Freshness.** WHEN a production change can affect previously verified behavior, Code Commander SHALL treat the affected prior behavioral evidence as stale.

**CC3-17 Final completion.** Code Commander SHALL emit `COMPLETE` only when convergence is current, required behavioral coverage is complete, full behavioral verification is current and successful, no later production change invalidates it, no unresolved blocker remains and, in a testing-skills run, no stub is left unreplaced (§12.11).

**CC3-18 Semantic ambiguity.** WHEN authoritative evidence permits materially different externally relevant interpretations, Code Commander SHALL ask the Architect (§1.3, after the contract screen) instead of inventing the missing decision.

**CC3-19 Repair cycle.** WHEN a claim's repair or a test's fix is in round 5, 6 or 7 of its repeating 8-round cycle (§4.3), Code Commander SHALL hand on, without asking the Architect, only a fix that the evaluator–auditor pair has worked out from all the relevant code with `graphify` (map updated first) and `systematic-debugging`; AND WHEN it reaches round 8, Code Commander SHALL run `informed-recommendation`, explain the situation to the Architect conceptually in at most 150 words with that recommendation, and pause the run for the reply; and SHALL carry out the reply as round 8's fix; if the claim is still red, its next round is round 1 of a new cycle, with no cap (derived, not ruled; R5). A test fix in any round is written only by `deploy-testing-forces`' repair-one-test step.

**CC3-20 Semantic Contract Inventory.** WHEN a contract is grounded, Code Commander SHALL create one semantic inventory of material contract behaviors and constraints, with plain-language meaning and source references, without using requirement-looking tokens as semantic authority.

**CC3-21 Expected-result stability.** WHEN an executable behavioral claim is defined, Code Commander SHALL derive its expected observable from authoritative contract semantics or already accepted evidence before using the implementation under test to judge that expectation; after a failure, verifier repair SHALL NOT weaken that expected result without authoritative semantic change.

**CC3-22 Independent final completion audit.** WHEN convergence is clean, required behavioral coverage is complete, and final behavioral verification is current and successful, Code Commander SHALL obtain a fresh completion audit that writes nothing in the checkout and re-executes the current proof commands in its own exact working-tree copy, recorded at the current state key (§11.3, §11.7), before emitting `COMPLETE`.

**CC3-23 Spec Kit adapter boundary.** Code Commander SHALL use Spec Kit-style convergence through an adapter and SHALL NOT make `tasks.md`, `/speckit.implement`, or Spec Kit's implementation lifecycle a competing intent or production authority.

**CC3-24 Diagnostic isolation.** WHEN diagnosis may mutate files, Code Commander SHALL run it only in an exact, discarded copy of the current working tree, uncommitted changes included; otherwise diagnosis SHALL edit no file.

**CC3-25 Replacement/replica proof profile.** WHEN the authoritative contract explicitly defines a source implementation and a replacement or replica target, Code Commander SHALL require behavioral proof that establishes execution of the target for the behavior claimed and, when parity with a pinned source is part of the contract, SHALL establish the relevant source baseline before treating target divergence as a defect.

**CC3-26 Early semantic-conflict check.** WHEN the Semantic Contract Inventory is created or materially changed, Code Commander SHALL identify material obligations that cannot jointly hold and SHALL obtain one grouped semantic decision before implementation proceeds.

**CC3-27 Reciprocal-reopen conflict detection.** WHEN repairing one obligation predictably reopens another obligation that had already been verified, Code Commander SHALL evaluate whether the obligations are semantically compatible before continuing ordinary repair; if they cannot be satisfied together, it SHALL put the grouped conflict to the Architect as one decision (§1.3).

**CC3-28 Expectation Baseline persistence.** WHEN an executable expectation is first defined, Code Commander SHALL append its Expectation Baseline row (§3.6.2) to the append-only expectation log, so that no later verifier change can erase the original acceptance meaning. In a testing-skills run a hook SHALL append one row per test, with its contract entry's expected outcome, when `deploy-testing-forces` is `DONE`, and rows after each exit 0 of the repair-one-test step or a scoped deploy run; in a slice's run it SHALL also append one row per carried test at the scoped start (§11.1).

**CC3-29 Scalable completion audit.** WHEN the final completion audit cannot be performed reliably in one fresh context because of contract or evidence size, Code Commander SHALL partition the audit across fresh read-only auditors using complete inventory coverage and mechanical aggregation in which any rejection rejects, any inconclusive result prevents acceptance, and only all-accepted partitions produce `ACCEPTED`.

**CC3-30 Tests written first by deploy-testing-forces.** WHEN a testing-skills run starts on a contract or phase, Code Commander SHALL have `deploy-testing-forces` write and check every test of the scope, and SHALL start no implementation until that skill is `DONE` and any open question it lists has been put to the Architect.

**CC3-31 Tests run only by execute-testing-forces.** WHEN tests must run in a testing-skills run, after a change or for the final pass, Code Commander SHALL run them only through `execute-testing-forces`, including the mutants §3.6.1 *Which mutants* allows, SHALL let that skill choose them, and SHALL NOT run pytest or the mutation tool itself, nor let the implementer run them other than through `execute-testing-forces` at its checkpoints (§3.6.1).

CC3-32 is retired, and its number is not reused.

**CC3-33 Fallback only with approval.** WHEN a testing skill crashes or errors for a compatibility reason, Code Commander SHALL use the earlier proof mechanism only after explaining to the Architect, conceptually in at most 150 words, what failed and how the tests would run under it, and receiving the Architect's approval. It SHALL NEVER use it for a skill stop on a question, a cap or a refusal. Once approved, the fallback SHALL cover the whole rest of the run (§3.6.2).

**CC3-34 Tests change only through the skills.** WHEN `execute-testing-forces`' audited diagnosis finds a test defective, Code Commander SHALL change the test only through `deploy-testing-forces`. Within the test's contract entry and without asking, the change is the fix of the current test-fix round (§4.3): rounds 1–4, the skill's audited fix; rounds 5–7, the evaluator–auditor pair's accepted fix; round 8, the fix the Architect's reply directs (R5). A change to the entry itself needs the Architect's recorded approval. An undecided test is not changed; it is a red test in its next round (§4.3; readings R1, R3, derived, not ruled).

**CC3-35 Evidence-bound completion.** WHEN the completion audit of a testing-skills run accepts a claim, Code Commander SHALL bind that acceptance to the digests of the testing skills' evidence records it read, and SHALL NOT emit `COMPLETE` once any of those records has changed or when the set is empty.

**CC3-36 Production code only where tests exist.** WHEN the implementer is handed a unit in a testing-skills run, Code Commander SHALL name in the handoff exactly the unit's tests, all registered from `deploy-testing-forces`; a repair handoff SHALL name only built tests and tests already handed over (§12.4), and no handoff SHALL mix the two; no implementer starts before that skill is `DONE` for the whole scope (CC3-30), and the completion audit rejects changed production code that no registered test reaches (§12.12).

**CC3-37 Required skill changes present.** WHEN a testing-skills run starts, Code Commander SHALL probe for each skill change of §3.6.3, the scoped deploy run and the repair-one-test step's entry write included, and, if any is absent, SHALL NOT start but pause the run as `BLOCKED`, naming what is missing.

**CC3-38 The run ends only on the Architect's word.** WHILE a run is not `COMPLETE`, Code Commander SHALL end it only by entering `STOPPED`, and only after the hook has recorded the Architect's stop (§1.3). Every other halt (a skill stop, a refusal, a `BLOCKED`, a spent budget, or a question to the Architect, the round-8 question included) SHALL only pause the run. A `STOPPED` run SHALL never resume.

**CC3-39 Pair fixes recorded by the hook.** WHEN a claim's repair or a test's fix is in round 5, 6 or 7 of its 8-round cycle (§4.3), Code Commander SHALL hand on only a fix whose digest the hook recorded from the accepted-fix file the pair auditor's agent wrote. It SHALL count the round failed when that agent writes a no-fix file instead, or ends without writing either file (ruled 2026-12-20 17:47, ADR-CCTF-CC-TEST-FLOW), each file only on the ladder it names. The hook SHALL count the pair evaluator's starts and deny a fifth start in a round (§4.3, §11.8).

**CC3-40 Checkpoint runs isolated.** WHEN the implementer tests through `execute-testing-forces` inside a unit, Code Commander SHALL use a skill run folder of the implementer's own that moves no state of Code Commander's skill runs and counts toward no limit, and SHALL end the unit and return to Code Commander on any stop other than a code defect in that unit.

CC3-41, CC3-42 and CC3-43 are retired, and their numbers are not reused.

**CC3-44 Slice plan accepted first.** WHEN a request names a whole contract, Code Commander SHALL start no slice until the plan check and a fresh read-only slice auditor have both accepted the slice plan exactly as it stands, and SHALL have every later change of the plan accepted the same way before slicing goes on (§12.4).

**CC3-45 Slices in order.** WHEN a slice plan is accepted, Code Commander SHALL put one slice at a time through a run of its own, in the plan's order; SHALL count a slice as done only when the stop gate has accepted its run's `COMPLETE` and the accepted state is committed; and SHALL then start the next slice without asking, until none is left or slicing pauses (§12.4).

# 10. Acceptance evidence

The implementation of Code Commander v3.2 is accepted only by demonstrating these observable scenarios, not by showing that files or functions exist; at minimum it must demonstrate every row.

| Requirement group | Required evidence |
|---|---|
| One-prompt UX | A run begins from `Implement <contract>` and performs framework handoffs without manual commands |
| Completion loop | A seeded `MISSING`, `PARTIAL`, and `CONTRADICTS` case is surfaced by convergence and routed correctly |
| Production authority | A material production gap is implemented through `master-coder`, not directly by Code Commander |
| Focused behavioral proof | A changed behavior is exercised through a real or faithful executable surface and produces an observable result |
| False-green resistance | A process that exits successfully without exercising the required behavior does not become `VERIFIED` |
| Failed-proof diagnosis | A real failing behavioral proof is routed to diagnosis before production repair |
| Verifier-defect separation | A seeded harness defect is repaired without unnecessary production changes |
| Inconclusive separation | Missing environment/access is classified as `INCONCLUSIVE`, not product `FAILED` |
| Same-claim repair | The behavioral claim that failed is the claim rerun after repair |
| Return to convergence | A successful behavioral repair triggers convergence again |
| Coverage reconciliation | A seeded contract-required behavior omitted from the verification map blocks final completion |
| Final integration | A regression visible only in full verification returns the run through diagnosis, repair, convergence, and final verification |
| Freshness | A production change after prior proof forces affected proof to rerun |
| Semantic ambiguity | A deliberately ambiguous contract decision produces one compact question to the Architect (§1.3) |
| Completion truth | `COMPLETE` is impossible when either contract convergence or final behavioral verification is not current and successful |
| Semantic inventory completeness | A seeded material contract behavior omitted from the initial inventory is caught by the final auditor |
| Expected-result stability | A failed verifier cannot be made green by weakening the expected observable without a contract-level semantic change |
| Independent acceptance | A fresh read-only auditor can reject a false completion claim without changing production code |
| Spec Kit boundary | The workflow uses convergence semantics without creating authoritative `tasks.md` work or invoking `/speckit.implement` |
| Diagnostic isolation | A mutating diagnostic experiment cannot alter the production checkout under test |
| Replica/replacement proof | A target claim fails if proof exercised only the source/original rather than the required target |
| Semantic-conflict handling | Seeded mutually incompatible obligations block implementation and produce one grouped human decision rather than alternating repairs |
| Reciprocal-reopen detection | A repair that predictably reopens a previously verified conflicting obligation triggers semantic compatibility analysis rather than indefinite cycling |
| Expectation history | A verifier change that weakens an expected observable is detected by comparing the current map with the persisted Expectation Baseline |
| Scalable completion audit | A large contract can be partitioned across fresh read-only auditors without losing any inventory entry; one rejection rejects the final claim |
| Stop gate | A run left in a working state cannot stop; a run in `HUMAN_DECISION` stops; an unchanged run file stops as no-progress |
| Operational budgets | A repair handoff of a claim in round 5, 6 or 7 of its cycle without a hook-recorded pair fix is denied, and one with it is allowed; after round 7 has failed, the run pauses with the round-8 question, and the claim's round-8 handoff is denied until the hook has recorded the Architect's reply; that handoff carries out the reply, and if the claim is still red its next handoff is round 1 of a new cycle (derived, not ruled; R5); a round counts whenever it ends with the claim still red, an undecided verdict of the skill's pair included, and the hook counts from those events (derived, not ruled; R1, R5); no round count ends the run; the same holds for a test's test-fix rounds, which the hook counts per test id from the repair-one-test calls naming the test and the pair's no-fix files for it on the `test-fix` ladder, a no-fix file on the `repair` ladder counting none of them; a repair handoff naming no claim, or a test id not in the registered `test_contract.json`, is denied; an implementer handoff naming a built test (§3.6.1) is a repair handoff whatever the run file's phase, its round counted when it ends with the claim still red (§4.3); a unit handoff is not; a spent session budget denies further tool calls; a claim that goes green and red again restarts at round 1; a pair auditor that ends without a file counts a failed round with no pause (ruled 2026-12-20 17:47, ADR-CCTF-CC-TEST-FLOW) |
| Auditor command allowlist | An auditor's command that is not a current proof command is denied; a missing or unreadable verdict blocks `COMPLETE` |
| Expectation freeze | The implementer's edit to a registered proof file is denied; a Driving bullet whose expected result differs from its first expectation-log row is rejected by the audit; in a testing-skills run deploy `DONE` leaves one hook-written row per test, each exit 0 of the repair-one-test step or a scoped deploy run appends a row with `test_contract.json`'s new blob id, against which the audit re-run accepts the file, and a `test_contract.json` whose blob differs from its latest row, or a row that changes an entry's expected outcome and was not written by a scoped deploy run whose hook-recorded entry list holds it (§11.1), is rejected by the audit |
| Proof before implementation | No implementer is started before `deploy-testing-forces` is `DONE`; under the fallback, a gap's proof is recorded failing before its implementation handoff and a proof that passes before implementation is not handed to the implementer: convergence re-assesses the entry, and a gap it still reports goes back to the proof author (§8) |
| Runner stops routed | Each stop of the two skills (`WAITING_BUILDER`, `WAITING_SPEC`, a `FIX-`/`IMPROVE-` phase, `BLOCKED`, `DONE`, deploy's open questions) read from the skills' own run folders, with fixtures captured from real `lt_run.py` and `ptm_run.py` runs, maps to the route of §3.6.1; an unknown phase or a missing file the phase requires is refused |
| Fallback gate | In a testing-skills run, starting the proof author without the Architect's recorded fallback approval is denied; with it, allowed |
| Test-change route | An edit to a registered test by any context but `deploy-testing-forces` is denied (under the fallback, the proof author's own registered tests follow §11.1); its repair-one-test step within the entry is allowed without an approval; a change to a contract entry without the Architect's recorded approval is denied; a test run by the implementer other than through `execute-testing-forces` is denied; the deploy author's own red checks are never denied; the repair-one-test step refuses a fix that passes at its kept stub or whose literals differ from its contract entry, and accepts one that restores a drifted literal to the entry's value |
| Evidence binding | Changing one evidence record the audit read, with the state key unchanged, voids the `ACCEPTED` verdict; an audit that read no record cannot support `COMPLETE` |
| Mutation report record | An `advance` that exits 0 with the run at `DONE` leaves a hook-recorded `report.json` digest; a `report.json` changed afterwards, or one with no recorded digest, makes the audit `REJECTED`; an Edit or Write by the coordinator or the implementer into a skill run folder is denied |
| Non-mutating diagnosis | A `FAILED` proof diagnosed without an exact working-tree copy edits no source file and leaves the state key unchanged |
| Auditor re-execution | In a testing-skills run the audit re-run (§11.7) tests every registered test in a new skill run inside its own copy: a forged green record in the run's skill folder does not make a test that fails in the copy pass, and the audit is `REJECTED`; so is an `init` ending at `WAITING_BUILDER`, while a refusal or `BLOCKED` makes it `INCONCLUSIVE`; the audit leaves the checkout's state key and the run's skill folders unchanged |
| Code only where tests exist | An implementer handoff in a testing-skills run that names no registered test, a test id not in `test_contract.json`, a unit handoff whose tests are not exactly the unit's, or one mixing built and unbuilt tests, is denied; a changed production file (§12.12) with an executable statement other than imports and definitions and no line reached by a registered test in the audit re-run's `depmap.json` makes the audit `REJECTED`; a changed test, a deleted or non-`.py` file, or a file of imports and definitions only does not reject; a line a test reaches only in a subprocess it starts counts as reached |
| Unbuilt code | `COMPLETE` is denied while a stub of a registered test is unreplaced |
| Slice plan | No slice starts from a plan that leaves a requirement out of every slice, estimates a slice above 500 production lines, was rejected by the slice auditor, or differs by one byte from the plan the auditor accepted; a re-plan without a new reason is refused; after 8 planning rounds without an accepted plan slicing pauses |
| Slice order and commit | With two slices, the accepted `COMPLETE` of the first leaves one commit that holds exactly the accepted state, the first slice recorded as done and the second started without a question; with a further changed file, other than the contract, slicing pauses, commits nothing and does not count the slice as done; an interrupted slice continues in its own run |
| Slice map update | No slice starts on a `graphify` map that is not current for the last commit; an update that fails pauses slicing with its reason and starts no slice |
| Contract re-read | After a scoped deploy run, `resume` at `DONE` proves the new and changed tests and reruns no unaffected test; a strengthened test whose source entry did not change keeps its added outcomes, and an improvement test written back to `test_contract.json` appears once |
| Required skill changes | With any change of §3.6.3 absent, a testing-skills run does not start and pauses `BLOCKED` naming it; with all present it starts |
| Terminal stop | A message whose whole text is `STOP` or `stop` in any run state before `COMPLETE`, and an answer whose whole text is the stop option letter, each recorded by the hook, make the run `STOPPED` and the stop gate allows it; nothing else does: a message such as `Stop the map update and continue` does not, a skill `BLOCKED`, a refusal, a spent budget or the round-8 question leaves a resumable paused run; a later `Implement <contract>` starts a new logical run and leaves the `STOPPED` one stopped |
| Pair record | An accepted-fix file written by the coordinator or any context but the pair auditor's agent is not recorded and cannot unlock a round-5, 6 or 7 fix; a handoff whose fix digest differs from the recorded one is denied; the pair auditor's no-fix file (§4.3) counts the round failed with no question; a fifth `cc-pair-evaluator` start for one round is denied, as is a start naming a round other than the claim's current one on its ladder or a start outside rounds 5–7 of the claim's cycle on that ladder, and after the fourth start any other repair handoff for that claim, or repair-one-test call for that test on the `test-fix` ladder, is denied until the auditor's accepted-fix or no-fix file is recorded, so a pair that never agrees reaches round 8 of its cycle, and so the round-8 question, on either ladder |
| Checkpoint isolation | A checkpoint run's stop changes neither Code Commander's skill run folders nor any round count; a checkpoint stop other than a code defect in the unit ends the unit and returns to Code Commander |
| Fallback scope | After an approved fallback, final verification runs the full map, the audit runs the map's proof commands, no later step runs `execute-testing-forces`, and the proof author's edit to a test `deploy-testing-forces` wrote is denied while the repair-one-test step's write of the proof author's diagnosed fix that keeps the expected values is allowed without a further approval |

---

# 11. Implementation constraints

## 11.1 Single production writer

Only `master-coder` (§3.5) makes material production changes; Code Commander, convergence, behavioral verification and diagnosis must not.

- Code Commander runs in the main conversation and never enters `master-coder` or, in Claude Code, `master-coder-ICAA`.
- Each bounded unit is delegated to one implementer agent. The agent enters `master-coder` (in Claude Code, `master-coder-ICAA`; §3.5) through the host's skill-invocation tool; preloading the skill does not count as entry. In Claude Code a hook denies the implementer entering plain `master-coder` during a run.
- Implementation runs in the foreground, one implementer at a time. No implementer spawns another implementer.
- A **registered proof file** is a test or driver file listed in a claim's expectation-log row. It is either one the proof author wrote for that claim, or a **pre-written proof file**: a test the contract's phase row names as already written, for example the RED tests a test-first plan writes before any production phase. Under the fallback the proof author registers a pre-written proof file by its blob id without editing it and runs it before implementation like any proof, and a run supports both kinds in the same phase. In a testing-skills run a pre-written test is an input to `deploy-testing-forces` and is registered only if that skill accepts it (§3.6.1). Production paths are never registered.
- A hook always denies file edits to registered proof files by the implementer. It denies them by the proof author always for a test `deploy-testing-forces` wrote, and for other registered files unless the verification ledger holds the Architect's approval for that file.
- The approval is recorded by a hook on the Architect's next typed message while the run file shows `HUMAN_DECISION`, and only when that message begins with the question's approving option letter; any other reply records the answer but grants nothing . The Architect's reply to a round-8 question is recorded the same way, whatever its text; that record is what the round-8 handoff waits for (§11.8) (derived, not ruled). The same rule records the Architect's approval of the fallback and of a change to a test's contract entry; the same hook records the Architect's stop (§1.3) in any run state. An approved edit appends a new expectation-log row.
- In a testing-skills run the tests and stubs are written by `deploy-testing-forces`' own author (`lt-author`) inside `master-coder-ICAA`. When that skill is `DONE`, before any implementer runs, its tests and `test_contract.json` become registered proof files with their blob ids, and the hook appends one expectation-log row per test with its entry's expected outcome (`then`). A test fix or suite improvement that `execute-testing-forces` has designed and audited, or the fix of the current round of the 8-round cycle (§4.3; rounds 5–7: the pair's accepted fix; round 8: the fix the Architect's reply directs (R5)), is written only by `deploy-testing-forces`' repair-one-test step, and the skill's gate accepts it. Whenever the repair-one-test step or a scoped deploy run exits 0, the hook appends a row for each test it wrote, with the test's new blob id and its entry's expected outcome, and a row with `test_contract.json`'s new blob id. The audit rejects a test or `test_contract.json` whose blob differs from its latest row, and a row that changes an existing entry's expected outcome unless a scoped deploy run whose recorded list holds that entry wrote it. When Code Commander starts a scoped deploy run, it lists the run's entries: after a re-grounding, the entries whose rules quote a clause the Architect's answer amended, taken from the new inventory; after an approved change of an entry, that entry; for uncovered behavior, the new entries; at a slice's scoped start (next item), the slice's new entries, whose ids that run's own evaluation gives. The hook records that list at run start with its authorising record: the Architect's recorded answer or approval, the contract amendment (derived, not ruled) or, for the new entries of a slice's scoped start, the accepted slice plan. The proof author is not used unless the Architect approved the fallback (§3.6.2).
- **A slice's scoped start** (ruled 2026-12-30 21:48, ADR-CCTF-CC-TEST-FLOW). The slicing record (`slicing_record.json`; format: CS-2, `references/cc-slicing/slicing_record_keeper.md`) names the accepted slice plan (`accepted_plan_digest`) and the run of each slice. From the second slice on, a slice's run begins with a scoped deploy run over the **finished tests**: the tests and `test_contract.json` of the run that the record names for its last slice in state `done`. The plan with that digest authorises this start and the slice's new entries, so the Architect is not asked. At the start the hook registers the finished tests, which the new run carries on as its **carried tests**, as registered proof files with one expectation-log row each, and it denies the start unless they equal those in the run's base commit (§11.2; this check is derived, not ruled). The plan never authorises a change to a carried test: a start that changes one still needs the Architect's approval, recorded as above. Every other rule holds unchanged: no implementer starts before this deploy run is `DONE` and its open questions are answered (CC3-30), and a test changes only by the routes of CC3-34.
- Under the fallback, non-production proof artifacts (verification-map entries, drivers, and new tests for claims that have no registered test, §3.6.2) have one writer, the **proof author**: a fresh context briefed from the contract and the inventory entry, which reads public entry points and does not read implementation bodies. A proof drives only an existing surface or one the contract names; it never invents a production interface. It owns `AUTHORING_PROOF`, `REPAIRING_VERIFIER`, `REPAIRING_COVERAGE` and the non-production part of `PROOF_CAPABILITY`. Production seams that `PROOF_CAPABILITY` needs go to `master-coder`.
- Diagnosis and the completion auditor write nothing in the checkout; each writes only inside its own exact working-tree copy (§3.7, §11.7).

## 11.2 Persistent logical run

The run must persist enough state to resume the same logical run after an interruption or compaction; the persistence design is free. A git-ignored run directory holds these files, the ledger and the log after pstack's append-only TSV practice:

- the **run file**, written only by Code Commander: the contract's identity and grounded version, the **base commit** (HEAD when the run started), phase, inventory entry status, findings by convergence round, the selected unit, and any open question or blocker;
- the **expectation log**, append-only (§3.6);
- the **verification ledger**, append-only and written only by hooks, after pstack's `ledger.tsv`: one row per verdict with the claim, the state key (§11.3), the verdict, the evidence path, the writer, and the time. A later state key voids earlier verdict rows for that claim. Hooks also record block events, repair rounds and budget use there.

A spent budget or a claim's round 8 recorded in the ledger, not yet answered by the Architect, is read on resume as a paused run that must ask its question, whatever the run file says. A stop recorded in the ledger makes the run `STOPPED` whatever the run file says (§1.3). Hooks serialise their ledger appends, because parallel tool calls run hook processes at once (ADR-CC-REPAIR-CAP-PAUSE).

After context compaction, a host session-start hook re-injects the run file's phase and any open blocker. The critical rules reach every session through the `code-commander` skill's rules that survive compaction and through that re-injection, which names this contract (the run file's `cc_contract`) and requires re-reading the run file and §3.6, §3.7 and §11.6–§11.8.

## 11.3 Evidence must be state-bound

Behavioral evidence is bound to a **state key**: the git tree id of the working tree, covering tracked files and untracked files that are not git-ignored. It is computed with a temporary git index, so it changes no ref, stash, branch or working file. The run directory and every cache or artifact a proof command writes must be git-ignored, so running a proof does not change the key. A proof that must write tracked files runs in an exact working-tree copy (§3.7) instead, and creating that copy is part of its recorded proof command; if it cannot, its result is `INCONCLUSIVE`. This replaces pstack's commit SHA, because a run makes no commits; slicing commits only between runs (§12.4).

The testing skills keep their evidence records in git-ignored folders (§3.6.1), which the state key does not cover. So an audit verdict is also bound to its **evidence set**: the path and SHA-256 of every skill evidence record, state file and report the verdict read. The ledger records the verdict with an **audit key**, the SHA-256 of the state key, the evidence set's digest and the run-folder paths of the skill runs it read. A verdict supports `COMPLETE` only while the audit key recomputed now equals the recorded one, so a changed record voids it even when the tree is unchanged. A verdict whose evidence set is empty binds nothing and never supports `COMPLETE`. The auditor reruns every test itself but not mutation (§11.7).

## 11.5 Verification map is subordinate to contract semantics

The verification map (§3.6) may reference contract behavior, but it may not silently create new required product behavior. An ambiguity a proof exposes must be resolved in the contract.

## 11.6 Continuation capability

The continuation carrier is a deterministic stop gate that reads persisted state. It is not a model's judgement of the transcript.

The gate blocks stopping while the run file shows work remaining. It allows the stop when:

- the run file shows `COMPLETE`, `STOPPED`, `BLOCKED` or `HUMAN_DECISION`. Stopping at `BLOCKED` or `HUMAN_DECISION` ends the session's turn, never the run: the run is paused, its run file kept, and the Architect's answer resumes it. `STOPPED` is allowed only when the ledger holds the Architect's recorded stop (§1.3). `BLOCKED` stops only with a `blocker` that explains to the Architect, in at most 150 words and conceptually, what is blocked, its root cause and the smallest decision or action needed (ADR-CC-REPAIR-CAP-PAUSE);
- the host reports background work still running, such as a background subagent whose report will arrive later; the gate records a waiting row in its ledger (ADR-CC-BUDGET-PAUSE-AND-WAITING); or
- the run file is unchanged since the gate last blocked, which the gate records in its ledger as a no-progress stop.

`COMPLETE` is allowed only when the verification ledger holds an `ACCEPTED` audit verdict for every required partition at the current state key and, in a testing-skills run, at the current audit key (§11.3, §11.7). A missing or unreadable verdict blocks `COMPLETE`. When the gate accepts `COMPLETE` of a slice's run, it closes the run and blocks that one stop with the instruction to go on with slicing (§12.4); the next stop passes.

While the time budget of §11.8 is spent or a claim or test is at round 8 of its cycle, and its question is not yet answered, the gate allows a stop only to wait for background work or to ask that pause's question (§11.8); neither ends the run by itself.

The gate must not end the run merely because it is already continuing from an earlier block; in Claude Code that means it does not exit early on `stop_hook_active`.

If the host stops the run despite persisted work remaining, the next session resumes from the run file rather than reconstructing the run from chat history.

If no gate is installed and verified, the workflow reports that host limitation truthfully rather than claiming uninterrupted hands-off continuation.

## 11.7 Read-only completion-audit enforcement

Completion auditors run in a fresh context with no file-writing or agent-spawning tools. In Claude Code that is a subagent `tools` allowlist that excludes Write, Edit, NotebookEdit and Agent. No native read-only flag is claimed.

The auditor may execute only the current proof command of each claim in its scope, as recorded in the expectation log (§3.6), `git hash-object <path>` for each registered proof file, so it can check the blob ids §3.6 requires, and, in a testing-skills run, `git diff --name-status <base commit> <state key>` (§11.2, §12.12). In a testing-skills run the proof command is the **audit re-run**, run once per partition for every claim in it: it extracts the state key's tree (§11.3) into a fresh temporary directory with `git archive`, which makes no commit, so the copy holds exactly the tracked and untracked non-ignored files; with `CLAUDE_PROJECT_DIR` set to the copy, it starts a new `execute-testing-forces` run there (`ptm_run.py init <id> --contract <the checkout's registered test_contract.json> --python <the run's interpreter>`, after `git hash-object` shows that file matches its latest expectation-log row, a mismatch making the partition `REJECTED`; `init` only reads it), whose run folder is inside the copy, runs `advance` through `BASELINE` over every registered test, without mutation, reads that run's `depmap.json` for §12.12 check 3, and removes the copy. The new run reuses no record of the run's and writes nothing outside the copy. It reaching `MUTATION`, every test green, supports the claim; `init` ending at `WAITING_BUILDER` (an unbuilt stub) or a test not green makes the partition `REJECTED`; a refused command or `BLOCKED` makes it `INCONCLUSIVE`. The re-run is capped at 30 minutes from the audit's start (ruled 2026-12-20 16:51, ADR-CCTF-CC-TEST-FLOW). A setting may lower the cap but never raise it. Past the cap, the audit ends the skill command's whole process tree, and the partition is `INCONCLUSIVE` with the finding `rerun-cap`. Code Commander then runs `informed-recommendation` to check the run for drift and follows its recommendation. Mutation is not rerun: the mutation evidence is the skill's final `report.json`, bound by its digest in the audit key (§11.3), and the audit accepts it only when that digest equals the one the hook recorded (below). Under the fallback the proof commands also include the map's Launch, Doctor and Cleanup commands (§12.6). It may read any repository file, including implementation and proof source. A pre-execution hook in the auditor's own definition denies any other command. The installation gate must show that the installed host honours that hook, with a negative control in which an auditor's non-listed command is denied. Until that control passes, a project-level hook keyed on the auditor's agent type enforces the same allowlist.

The auditor's verdict is recorded by the host from the auditor's own result, not by the coordinating context. Mutation is not re-executed, so its report is bound to the command that produced it (derived, not ruled): a hook records `report.json`'s digest when an `execute-testing-forces` `advance` command exits 0 with the run at `DONE`, and the audit accepts only that digest. A hook denies Edit and Write by the coordinator and the implementer to the skills' run folders. A Bash write is not blocked; it changes the digest, so the audit rejects it.

## 11.8 Operational budgets

Two operational controls are mandatory, and each is enforced by a hook rather than remembered by the model:

1. a per-claim repair-round cycle over the repair rounds of §4.3. The hook watches Code Commander's repair handoffs to the implementer and, under the fallback, to the proof author; a unit handoff (§12.4) is not one. A repair handoff names every claim it repairs, each on its own line: in a testing-skills run each red test's id, which the hook accepts only if it is in the registered `test_contract.json`; under the fallback each claim's inventory source reference. The hook denies a handoff that names none. A round counts whenever it ends with the claim still red, an undecided verdict of the testing skill's pair included; the hook counts rounds from those events (§4.3; derived, not ruled: readings R1, R5). In rounds 5, 6 and 7 of a claim's cycle the hook denies a handoff naming that claim unless the ledger holds the pair's accepted fix for that round and the handoff carries that fix's digest. The hook appends that ledger row, with the file's digest, only from an accepted-fix file that the host's write event shows the pair auditor's agent wrote; a file any other context wrote is never recorded. By the same rule it records that agent's no-fix file (§4.3) as a failed round of the claim. Each `cc-pair-evaluator` handoff and each accepted-fix or no-fix file names its claim, its ladder (`repair` or `test-fix`) and its round, each on its own line; the hook counts a pair file only on the ladder it names. The hook numbers the pair's revisions itself: it counts `cc-pair-evaluator` starts per claim, ladder and round from the host's agent-start events, denies a start whose round is not the claim's current round on that ladder, denies a start outside rounds 5–7 of the claim's cycle on that ladder, and denies the fifth start for a round. After the fourth start it denies every other repair handoff for that claim, and on the `test-fix` ladder every repair-one-test call naming the test, until the pair auditor's file for the round is recorded, or until the pair auditor's agent ends without writing one, which the hook records as a failed round (ruled 2026-12-20 17:47, ADR-CCTF-CC-TEST-FLOW). A claim whose tests go green ends its count; if it goes red again, its next round is round 1 of a new cycle (ruled 2026-12-20 17:47, ADR-CCTF-CC-TEST-FLOW). When a claim's round 7 has failed, the hook records round 8 in the ledger and denies the claim's round-8 handoff until the Architect's reply to the round-8 question is recorded; that handoff carries out the reply, and if the rerun is still red, the next round is round 1 of a new cycle, with no cap (derived, not ruled; ADR 04:32, readings R4, R5). The same cycle, with the same denials, governs a test's test-fix rounds (§4.3), counted per test id apart from its repair rounds, by the rule of §4.3: each call of `deploy-testing-forces`' repair-one-test step that names the test for a test fix, and each pair no-fix file for it on the `test-fix` ladder, is a round, counted when it ends with the test still red; in rounds 5–7 such a call needs the digest of the recorded `test-fix` pair fix; the round-8 call for the test is denied until the reply is recorded and carries out the reply, and if the test is still red, round 1 of a new cycle follows; suite improvements are not counted;
2. one time or spend budget per logical run, read from the verification ledger and checked before every tool call. A run that keeps calling tools never reaches the stop gate, so this check cannot wait for a stop. The check never denies a write to the run file.

At round 8 of a claim's or a test's cycle the run pauses; it never ends. The hook records the round in the verification ledger (§11.2). Code Commander runs `informed-recommendation` and asks the Architect one round-8 question of at most 150 words that explains conceptually what the claim needs, what the rounds tried, including any pair note that suspected the test, and the root cause they failed on, with that recommendation and a stop option. It is operational and needs no contract screen (derived, not ruled). The hook records the reply like any `HUMAN_DECISION` answer (§11.1). Code Commander carries out the reply as round 8's fix; if the claim or test is still red, the next round is round 1 of a new cycle, with no cap (derived, not ruled; R5). If the skill holds the test `BLOCKED`, Code Commander runs its `resume` for that test (§3.6.3). If `informed-recommendation` cannot run, the question says so and gives Code Commander's own recommendation.

The time budget counts active time only: a gap of more than 15 minutes between hook events is recorded in the ledger as idle and not counted, so waiting for the Architect, a night or one long command does not use it up. Reaching the time budget pauses the run; it never ends it. The run asks the Architect one budget question of at most 150 words that explains, conceptually, what the run was doing, what is done and left, and the root cause of the time spent, with the option to continue on a new budget or to stop. The budget question is operational, so it needs no contract screen. The Architect's answer is recorded by the hook and opens a fresh budget; the run then follows the answer (ADR-CC-BUDGET-PAUSE-AND-WAITING). Code Commander also honors the audit re-run's 30-minute cap (§11.7) and any further time, spend, turn, or host-execution budget configured by the repository or runtime.

One further operational question is enforced the same way: in a testing-skills run the hook denies starting the proof author until the Architect has approved the fallback question of §3.6.2. Like the budget questions it needs no contract screen.

Operational budgets pause the run; they never define semantic correctness (§12.9).

# 12. Detailed implementation design

## 12.1 Code Commander entrypoint

Create one canonical Code Commander runtime entrypoint that recognizes a natural-language implementation request containing or resolving to an authoritative development contract.

The entrypoint must:

1. resolve the exact contract;
2. slice a whole contract first, each slice then being a logical run of its own (§12.4), and establish the logical run;
3. load current project state;
4. have `deploy-testing-forces` write the tests of the scope (§3.6.1), then enter convergence;
5. continue through the state model until `COMPLETE`, pausing on a truthful blocker or question until the Architect answers, and ending before `COMPLETE` only when the Architect stops it (§1.3).

There must not be parallel legacy completion paths with different semantics.

The entrypoint is the Code Commander skill running in the main conversation, not a forked or background skill. Each host has its own skill (Appendix A), and each cites this contract directly. No host's skill defers to another host's skill, and a skill holds only procedure and host mechanisms, never a restatement of this contract. It is the only context that may ask the human (CC3-18). A question is written to the run file, and the turn then ends in `HUMAN_DECISION`.

## 12.2 Contract grounding

Grounding should use repository or project mechanisms that reliably identify the requested contract file and its current version; it then builds the Semantic Contract Inventory and runs the semantic-conflict check before any unit is selected (§3.2). Stable requirement identifiers are references to semantics, not the semantics. The grounded contract version and its inventory stay paired for the logical run; a material contract change invalidates the inventory.

## 12.3 Convergence adapter

The convergence adapter (§3.4) takes the contract, the Semantic Contract Inventory, the current implementation and, only when the contract makes them part of intent, plan or task artifacts. Each finding carries a plain-language explanation, its contract source reference and the implementation evidence for it. As in Spec Kit `converge`, a finding is identified by its source reference and gap type. Each pass re-assesses every inventory entry and every earlier finding against the current code and appends a numbered convergence round to the run file, never renumbering earlier rounds; there is no separate semantic deduplication step. Any internal work queue stays subordinate to the contract and to Code Commander's orchestration.

## 12.4 Unit selection and slicing

A **unit** is the work of one unit handoff (§12.5): the smallest useful work that can be verified on its own, favouring dependency-ready work and meaningful behavioural boundaries. Under the fallback it is one convergence gap; in a testing-skills run it is a set of tests with unreplaced stubs. Neither ever dictates production architecture: `master-coder` designs the code.

**Units in a testing-skills run** (the coordinator's decision of 2026-12-24, not a ruling; ADR-CCTF-CC-TEST-FLOW). When a unit returns, the hook records its tests as handed over. A later handoff naming one of them, its stubs replaced or not, is a repair handoff, which CC3-36 allows; the first handoff naming any other test counts no round. "Built" keeps its meaning of §3.6.1. A handoff that names no built test and returns with no newly built test and no checkpoint stop goes to `CONVERGING`; if it replaced no stub, the run asks the Architect first. While a stub is unreplaced, `CONVERGING` leads to `IMPLEMENTING`, and the run reaches neither coverage reconciliation nor `COMPLETE`.

**Slicing** divides a contract into slices and gives each a run of its own. It applies when a request names a whole contract; a request that names one phase of an ordinary contract is not sliced and stays one run. Its detailed contracts, CS-1 to CS-5 in `references/cc-slicing/`, hold the formats and mechanisms and rank below this contract.

**The slice plan.** Code Commander quotes the contract's requirements word for word and divides them into ordered slices; a slice says what to build, never how the code is designed. The plan obeys these rules:
- Every requirement is in exactly one slice; one that needs several slices is in the last of them.
- The first slice is the thinnest path that works end to end; the others follow by dependency, riskiest first. Each slice is estimated at no more than 500 production lines, aiming for 300.
- No slice rewrites a function an earlier slice finished or changes the signature of one an earlier slice built; it may extend such a function through new tests. A new field, constant or class line goes in the slice of the function that uses it. No slice needs a stub in an older function that an earlier slice changed without a test of its own.

**Accepting the plan.** Before the first slice starts, a script checks the plan and a fresh read-only slice auditor judges it against the contract and the code (CS-4). Later only slices not yet started are re-planned, with a written reason, except where the Architect's answer changes or removes a requirement. Such an answer, also one given inside a slice's run, is written into the development contract, never into the build contract; the plan then follows it, and a changed requirement of a done slice moves to a slice not yet started. Every changed plan is checked and audited again before slicing, or the slice's run that raised the question, goes on.

**One slice at a time.** The whole scope of a slice's run is the slice's phase of the build contract (CS-2): its requirements and what to build, in place of the delivery-plan row of §1.1. It has no gate row; its exit gate is the completion predicate of §12.11 over that scope. Every other rule of this contract holds, and the final whole-suite run covers the tests of all slices so far, this one included. Once its `COMPLETE` is accepted (§11.6), the slicing step (CS-5) commits exactly the accepted state and, in a commit of its own, a changed contract (derived, not ruled), records the slice as done, brings the `graphify` map up to date, and names the next slice, which starts without asking. Before any slice starts, the first and a restarted one included, it commits a changed contract and brings the map up to date if it is not current. Slicing never pushes. The contract is implemented when every slice is done. After an interruption, or a later `Implement <contract>`, slicing goes on at the first slice not done: in that slice's run, or in a new one if the Architect stopped it. That stop also ends slicing for the time being.

**When slicing pauses.** Besides the pauses of a slice's own run, slicing pauses for the Architect when 8 planning rounds end without an accepted plan, when, at the commit of a finished slice, a file other than the contract differs from the accepted state, when, before a slice starts or slicing ends, a file other than the contract and the `graphify` map file has an uncommitted change, when a slice in progress leaves the plan before its run is stopped, when the Architect wants the code or tests of a done slice removed, and when a commit, a map update or the reading or writing of its files fails.

## 12.5 `master-coder` handoff

The handoff package holds what §7.4 lists, with the contract source references. It is delivered to the implementer agent (§11.1) in the foreground and names every test or claim it carries, one per line: a unit handoff of a testing-skills run names exactly the unit's tests (CC3-36); a repair handoff names the claims it repairs, and the hook places each in its repair-round cycle (§11.8). When the implementer returns the unit, Code Commander enters focused behavioral verification at once.

## 12.6 Behavioral-verification map

With the testing skills the map is the `deploy-testing-forces` contract, and the rest of this section is that skill's own concern: it ties each test to its rule's quoted contract source, fixes the expected result before the code exists, and records each test's red check. The paragraphs below describe the fallback.

Under the fallback, the map follows pstack `create-verification-skill`: a project verification skill with Launch, Doctor, Drive, Evidence and Cleanup sections, and one feature file per behavior. Each feature file names the contract source reference it proves, how to reach the behavior, and "Driving" bullets that pair one exact command with its observable result. The map must answer:

- what behavior is being proved;
- which contract behavior it protects;
- how the real system is entered or driven;
- what observable proves success;
- what execution/evidence is produced.

Prefer executable drivers and direct observables: run the real CLI, call the real API, perform the real write path and read the resulting state, drive the real routing input, or run the actual flow or its closest faithful isolated equivalent. A test that only imports the target, compares filenames, asserts that test names exist, or exits green without exercising the behavior is not behavioral proof.

For each mapped behavior, establish the expected observable from the contract or existing accepted evidence before the implementation result is used to judge success. A later harness repair may alter the driver, fixture, instrumentation, or observation mechanism, but not the expected contract outcome. It is persisted as the Expectation Baseline (§3.6.2).

## 12.7 Focused verification runner

After a bounded production change, the behaviours it can affect run at once: with the testing skills, `execute-testing-forces` selects them (§3.6.1), and its INIT and BASELINE checks play the Doctor's role, so a refusal there follows §3.6.1 and is never `FAILED`. Under the fallback, Code Commander selects the affected map entries and, as in pstack, runs the Doctor check before the first drive and after any failed drive; a failed Doctor check is `INCONCLUSIVE`, never `FAILED`. Each required claim gets exactly one evidence-backed state: `VERIFIED`, `FAILED` or `INCONCLUSIVE` (§4.2).

Do not accept caller-supplied success without evidence from the verification execution.

For replacement/replica contracts, the runner must additionally establish that the required target executed for the behavior under proof; import or path presence outside the proof window is insufficient.

## 12.8 Failed-proof diagnosis

With the testing skills, diagnosis is `execute-testing-forces`' own (§3.7) and this section applies to its verdicts as typed causes. Under the fallback, integrate `diagnose-failed-proof` as defined in §3.7, as a diagnosis-only capability. Code Commander invokes it by name after a `FAILED` proof, never by automatic triggering. Code Commander checks that the project skill is present once the Architect has approved the fallback; a missing skill then pauses the run `BLOCKED` (§3.7) (ruled 2026-12-20 17:47, ADR-CCTF-CC-TEST-FLOW). Diagnostic instrumentation must not silently become permanent production behavior.

## 12.9 No-progress detection

Code Commander should track whether repeated attempts make evidence-based progress: a failing observable moves in the predicted causal direction, diagnosis grows more specific, a verifier defect or environment blocker is removed, or the claim becomes verified. Repeated speculative changes with the same unexplained failure are not progress.

A successful local repair is also not sufficient evidence of progress when it predictably reopens another previously verified obligation. In that pattern, Code Commander must test semantic compatibility between the obligations rather than continuing the repair cycle.

With the testing skills, the 8-round cycle of §4.3 governs a failing test: no-progress judgment never pauses its repair; the cycle's own pause is round 8 (§4.3); the semantic-compatibility check above still comes first when a repair reopens another verified obligation. Under the fallback, when repeated attempts produce none of those progress signals, autonomous repair pauses and the blocker is surfaced with the evidence collected. Reaching the time budget of §11.8 is reported as an operational pause, never as a finding that the product or proof is wrong.

## 12.10 Coverage reconciliation

Before the final full pass, Code Commander compares the contract behaviours that need executable evidence with the verification map. The comparison must be semantic, never by keyword. A valid mapping should be explainable in plain language: "this entry proves this behaviour because it drives X and observes Y, which is exactly the required outcome." A mapping that cannot be justified leaves coverage incomplete.

The final completion auditor independently checks both directions: that the Semantic Contract Inventory did not omit a material contract behavior, and that every inventory item requiring executable proof has a valid verification route.

## 12.11 Final verification and completion predicate

Completion is evaluated as:

```text
COMPLETE =
    convergence has no unresolved gap
    AND executable behavioral coverage is complete
    AND full behavioral verification is VERIFIED
    AND the proof applies to the current final production state
    AND the fresh completion audit ACCEPTS the claim in every required partition, at the current state key and, in a testing-skills run, the current audit key (§11.3, §11.6)
    AND in a testing-skills run, no stub is unreplaced (§12.4)
    AND no unresolved blocker exists
```

`COMPLETE` is a Code Commander statement about this contract's implementation and verification state. It does not, by itself, claim that a pull request has been merged, deployed, approved by an external review system, or accepted by any separate repository process that may exist.

## 12.12 Fresh completion audit

Implement one logical fresh read-only audit used only at the final completion gate and again after any material change that invalidates that gate.

For ordinary contracts, one fresh auditor may perform the complete audit.

For large contracts, partition the audit by Semantic Contract Inventory section or coherent behavior group so each fresh context can inspect its assigned material without context overload. Partitioning must cover every inventory item exactly or explicitly overlap for cross-cutting invariants; no item may be silently dropped.

Each auditor receives, as repository files, only what its scope needs plus the shared global invariants: the grounded contract or its relevant sections; its inventory entries; the run file, with the final convergence findings; the verification-map entries; the expectation log, with its Expectation Baselines; the verification ledger; the final behavioral evidence; and the implementation and proof source it needs. A narrative or the private reasoning of the implementer is never an input or an authority. Each auditor re-executes the current proof commands of its scope (§11.7), must not write production code, and ends with one verdict line naming its partition and `ACCEPTED`, `REJECTED` or `INCONCLUSIVE`. A hook records that verdict in the verification ledger with the state key and, in a testing-skills run, the audit key of the evidence set it read (§11.3).

Each auditor checks:

1. whether its inventory scope omits a material contract behavior;
2. whether convergence plausibly left any material gap in that scope;
3. whether every required executable behavior has a valid behavioral route. In a testing-skills run the partition is also `REJECTED` when a changed production file that has at least one executable statement other than imports and definitions has no line reached by a registered test in the audit re-run's `depmap.json` (§11.7; the imports-and-definitions exemption is derived, not ruled). A **changed production file** is a `.py` file in the dependency map's production scope, meaning under the top-level package folder of one of `deploy-testing-forces`' stubs (the stub file itself when it is in no package) and not a test file under the pytest `testpaths`, that was added or modified (not deleted) between the base commit (§11.2) and the state key; a rename counts as an addition. Other changed files are listed in the audit report for the Architect's information and do not reject;
4. whether the final evidence corresponds to those routes and the current state;
5. whether any completion claim depends on a weakened expectation, stale proof, or structural proxy;
6. whether any unresolved semantic conflict remains.

Each partition returns `ACCEPTED`, `REJECTED` or `INCONCLUSIVE`. The audit is `REJECTED` if any required partition rejects; otherwise it is `INCONCLUSIVE` if any is inconclusive; it is `ACCEPTED` only when every required partition accepts.

If the audit cannot be run, Code Commander may truthfully report local implementation/verification status, but final `COMPLETE` is unavailable.

## 12.14 User-visible completion report

On `COMPLETE` the report is concise and should state the contract executed, the convergence result, the final behavioral-verification result, the completion-audit result, and any non-blocking issues left. Internal framework choreography is shown only on request. A pause reports what is blocked, why, the evidence that establishes it, and the smallest decision or external action needed (§11.6).

---

# 13. Implementation sequence

The implementation should be built in stages, each tested on its own: (1) remove or disable any runtime behaviour that uses requirement-token extraction as completion authority, accepts keyword or path proximity, caller-supplied success or import or path identity as behavioral proof, uses a terminal state other than this contract's, or bypasses `master-coder`, and keep legacy machinery only where it directly implements a requirement here; (2) grounding, the inventory, the conflict check, the convergence adapter and the fallback's gap selection (§3.2, §3.4, §12.2–§12.4); (3) the testing skills, after the skill changes of §3.6.3 (§3.6.1), and, for the fallback, the map and the focused runner (§12.6, §12.7); (4) diagnosis routing and the 8-round cycle (§3.7, §4.3); (5) the outer return loop (§4.1); (6) proof-capability handling (§4.4); (7) coverage reconciliation, the final full pass, Expectation Baseline comparison and the partitioned fresh audit (§4.5, §12.10–§12.12); (8) the §10 scenarios end to end. The implementation is ready only when every §10 scenario passes and no critical semantic, authority, loop or verification defect remains.

---

# 17. Definition of done for the Code Commander v3.2 implementation

The Code Commander v3.2 implementation is complete only when every §10 scenario is demonstrated and every CC3 requirement holds; when an independent reconstruction from this contract alone preserves the semantic model of §2 and the invariants of §6, a reconstruction that materially changes them being a contract defect; and when no critical semantic, authority, completion, loop or verification defect remains. Remaining findings, if any, are non-blocking stylistic or editorial issues.

---

# 18. Final governing rule

Code Commander should stay simpler than the systems it coordinates, and must never become another specification framework, coding methodology, test framework or debugging authority. It keeps the work moving through the right specialist until everything the contract requires is implemented, the required behaviours work in the final implementation, and the fresh completion audit, partitioned when needed, confirms both (§12.11, §12.12). Only then is the contract complete.

---

# Appendix A. Host mechanism map

Each row names the host mechanism that realises a control in this contract. The Claude Code column was checked against Claude Code 2.1.293 by probe or official documentation (the fail-closed row needs 2.1.295 or later); the Cursor column cites the Cursor factory contract or is marked `UNVERIFIED`. A mechanism marked `UNVERIFIED` must pass an installation probe before a run relies on it. In Claude Code the run-start probe is the `start` row the hook writes to the verification ledger; without it the run stops before any work. Where a row says project-level hook, the same hook registered in user-level settings serves equally.

| Control | Clause | Claude Code | Cursor |
|---|---|---|---|
| Entry point in the main conversation | §12.1, CC3-01 | The installed `code-commander` skill's `SKILL.md`, citing this contract directly; not forked (`context: fork` runs without conversation history) | `.cursor/skills/code-commander/SKILL.md`, citing this contract directly |
| Production writer | §11.1, CC3-05 | Implementer subagent (`cc-implementer`) that invokes `master-coder-ICAA` through the Skill tool; a hook denies it plain `master-coder` during a run (§11.1); the optional `master-coder` entry gate, when installed, denies governed edits (Python files only) by any context that has not entered it; other production writes rely on the coordinator and proof author keeping §11.1 | Worker invoking `master-coder` (factory §4.3, §7.1); no entry gate. `UNVERIFIED` |
| Proof author (fallback only, §3.6.2) | §11.1 | Fresh subagent briefed from the contract and inventory entry | Focused subagent (factory §13). `UNVERIFIED` |
| Test writing and running | §3.6.1, CC3-30, CC3-31, CC3-34 | Skills `deploy-testing-forces` (the only writer of tests and `test_contract.json`, through its runs, scoped deploy runs and repair-one-test step) and `execute-testing-forces`, driven through their `lt_run.py` and `ptm_run.py` commands from the main conversation; their stops read from their run folders by a read-only view in `tools/code_commander/`; a PreToolUse hook keyed on the implementer's agent type (`cc-implementer`) denies it any test run other than through `execute-testing-forces` and any edit to a test; the deploy author (`lt-author`) is never denied its red checks; the repair-one-test step's script refuses a fix that passes at its kept stub or whose literals differ from its contract entry | `UNVERIFIED` |
| Failed-proof diagnosis | §3.7, §12.8 | `execute-testing-forces`' evaluator–auditor diagnosis; under the fallback, project skill `diagnose-failed-proof` (copied `systematic-debugging` Phases 1–3), invoked by name | Cursor Skill of the same name. `UNVERIFIED` |
| Persistent-failure pairs (rounds 5–7 of each 8-round cycle, repair and test-fix) | §4.3, CC3-19 | Subagents `cc-pair-evaluator` and `cc-pair-auditor` (§4.3); the only contexts of a run allowed `systematic-debugging` | `UNVERIFIED` |
| Fallback gate | §11.8, CC3-33 | PreToolUse hook: denies the proof author without the fallback approval; from the approval the run is a fallback run to its end (§3.6.2) | `UNVERIFIED` |
| Evidence-bound audit key | §11.3, CC3-35 | Hook computes the audit key from the evidence set at verdict time and again at `COMPLETE` | `UNVERIFIED` |
| Mutation report record | §11.7, CC3-35 | PostToolUse hook on a Bash call of `ptm_run.py ... advance` that exits 0 with the run at `DONE` appends `report.json`'s SHA-256 to the ledger; PreToolUse hook denies Edit and Write by the coordinator and `cc-implementer` into the skills' run folders; Bash writes are not covered, so the audit compares the digest | `UNVERIFIED` |
| Diagnosis copy | §3.7, §7.5, CC3-24 | Copy of the working tree outside the checkout; a worktree from a branch or HEAD does not qualify (probe: worktrees omit uncommitted edits) | Isolated project copy (factory §13.3). `UNVERIFIED` that it includes uncommitted edits |
| Auditor that writes nothing | §11.7, CC3-22 | Subagent `tools` allowlist without Write, Edit, NotebookEdit or Agent (probe: allowlist holds under bypass mode); in a testing-skills run its allowlisted audit re-run makes, uses and removes its copy (§11.7) | Read-only subagent mode (factory §13, §14.6) |
| Auditor command allowlist | §11.7 | Project-level PreToolUse hook keyed on agent type is the enforcing mechanism; the hook in the auditor's frontmatter is kept but did not fire on 2.1.293 (Windows, headless, 2026-10-08), while the project-level hook denied a non-listed command in a live run | `preToolUse` hook (factory §14.3). `UNVERIFIED` per subagent |
| Audit verdict recording | §11.7, §12.12 | Hook on the auditor's tool result appends to the verification ledger | `postToolUse` hook (factory §14.4). `UNVERIFIED` |
| Stop gate | §11.6 | Project `Stop` command hook reading the run file; does not exit early on `stop_hook_active` (probe: continues while tools are called; host ends after 8 consecutive blocks without tool use) | `stop` hook (factory §14.7). `UNVERIFIED` that it can continue a run |
| Per-claim repair-round cycle | §11.8 | PreToolUse hook on repair handoffs to the implementer or proof author, and on calls of `deploy-testing-forces`' repair-one-test step: one claim or test id per line, test ids checked against the registered `test_contract.json`; a round counted whenever it ends with the claim still red (§4.3); a hook-recorded pair fix required in rounds 5–7; at round 8 the claim's handoff denied until the Architect's reply is recorded; a `SubagentStop` hook on `cc-implementer` records the newly built tests (§3.6.1) | `preToolUse` hook. `UNVERIFIED` |
| Session time or spend budget | §11.8 | PreToolUse hook on every tool call (time per logical run); `--max-budget-usd` in headless runs. Observed live: a spent budget ended the headless session and left the run file `BLOCKED`, a pause of the run, not its end (§11.6); whatever state the host leaves, the run records a spent budget as `HUMAN_DECISION` with the budget question (§8, §11.8) | `UNVERIFIED` |
| Expectation freeze | §3.6, §11.1, CC3-28 | Append-only expectation log with registered-file blob ids, `test_contract.json` among them in a testing-skills run, its rows hook-appended at deploy `DONE` and after each exit 0 of the repair-one-test step or a scoped deploy run; PreToolUse hook denying Edit/Write on registered proof files (implementer always; proof author always on tests deploy wrote, whose fallback fixes only the repair-one-test step writes, §3.6.2; otherwise without a recorded approval); Bash writes are not covered, so the audit checks the blob ids | `preToolUse` hook (factory §14.3); shell writes not covered |
| Human approval recording | §11.1 | `UserPromptSubmit` hook appends the Architect's message to the verification ledger while the run file shows `HUMAN_DECISION` (event shape captured on 2.1.293); it records the reply to a round-8 question the same way (R4); in any run state it records the stop of §1.3 | `UNVERIFIED` |
| Terminal stop | §1.3, §11.6, CC3-38 | The approval hook records the stop; the stop gate allows `STOPPED` only with that ledger row; the `SessionStart` hook does not resume a `STOPPED` run | `UNVERIFIED` |
| Pair record | §4.3, §11.8, CC3-39 | PostToolUse hook on Write by `cc-pair-auditor` appends the digest of the accepted-fix or no-fix file it wrote to the ledger; the ladder hook accepts only that digest and counts a no-fix file as a failed round; a PreToolUse hook on starting `cc-pair-evaluator` reads the claim, ladder and round lines, counts the starts per claim, ladder and round, denies a wrong round, a start outside rounds 5–7 of the claim's cycle on that ladder, and the fifth start and, after the fourth start, denies any other repair handoff or `test-fix` repair-one-test call for the claim until a pair file is recorded; a `SubagentStop` hook on `cc-pair-auditor` records a failed round when the agent ends without writing either file (ruled 2026-12-20 17:47, ADR-CCTF-CC-TEST-FLOW) | `UNVERIFIED` |
| Code only where tests exist | §3.6.1, CC3-36 | PreToolUse hook on implementer handoffs: denies one that names no test id of the registered `test_contract.json`, a unit handoff whose `TEST:` lines are not exactly the unit's tests, and one mixing built and unbuilt tests; the coverage check runs in the audit re-run (§11.7, §12.12) | `UNVERIFIED` |
| Required skill changes probe | §3.6.3, CC3-37 | Run-start probe of the two skills' commands, modes and limits, the scoped deploy run, the repair-one-test step's entry write, `resume` of a `BLOCKED` test, `resume` at `DONE` on a changed `test_contract.json` and subprocess line counting included; a missing change leaves the run `BLOCKED` | `UNVERIFIED` |
| Checkpoint runs | §3.6.1, CC3-40 | The implementer's brief names its own skill run folder, started as a checkpoint run that counts no builder return (§3.6.3) | `UNVERIFIED` |
| Slice plan check and audit | §12.4, CC3-44 | The plan check of CS-4 (`tools/code_commander/plan_gate.py`); subagent `cc-slice-auditor` with only Read, Grep and Glob, its verdict recorded for that exact plan by hooks on its final report (PreToolUse on `SubagentHandback`, and `SubagentStop`). They belong to slicing and are no run hooks in the sense of the fail-closed row: they never block, and a verdict they lose leaves the plan not accepted. `UNVERIFIED` until the live probe of CS-4 shows which hook carries the report | `UNVERIFIED` |
| Slice order, commits and map | §11.6, §12.4, CC3-45 | The command `global_hooks.py tools.code_commander.slicing_step` (CS-5), which the skill and the stop gate name in full, names each next step and alone commits and updates the map between runs; the progress stands in the slicing record (CS-2); the `Stop` hook gives the instruction to go on | `UNVERIFIED` |
| Compaction re-injection | §11.2 | `SessionStart` hook with the `compact` matcher | Always-applied Rule (factory §12.3). `UNVERIFIED` for run state |
| State key | §11.3 | `git add -A` into a temporary `GIT_INDEX_FILE`, then `git write-tree`; changes no ref, stash or working file | Same git commands |
| Competing user-level skills | §3.7 | Project-level PreToolUse hook denying the Skill tool for the competing upstream skills in every context of an active run, coordinator and subagents alike, except `systematic-debugging` for `cc-pair-evaluator` and `cc-pair-auditor` (§4.3); outside a run they stay available. This hook fails open: a crash lets the call through (ruled 2026-12-20 17:47, ADR-CCTF-CC-TEST-FLOW). Observed 2026-10-19 in a live desktop session with a `BLOCKED` probe run active: denied `systematic-debugging` for the coordinator and `test-driven-development` for a subagent | `UNVERIFIED` |
| Fail-closed run hooks | §11.1, §11.8, CC3-28 | Every run hook except the competing-skills hook fails closed, the hooks that protect tests and frozen files (the expectation freeze, and the denial of test edits by anyone but `deploy-testing-forces`) among them (ruled 2026-12-20 17:47, ADR-CCTF-CC-TEST-FLOW): each denies the call when it cannot decide (an error it catches → a `deny` decision or exit code 2), and its handler sets `onFailure: "block"`, so a crash, timeout or wrong path blocks too. One exception (ruled 2026-12-21 01:03, ADR-CCTF-CC-TEST-FLOW): when the governing run is unknown (two live runs, or a farther checkout's live run beside the nearer checkout's ended run), every tool call is still denied, but the Architect's prompt (STOP included) and the session's stop pass; derived in that ADR section, a subagent's stop passes too, no row is written to either run, and the human is shown the conflict, its recovery (clear the nearer checkout's `.code_commander/current`) and that a prompt sent meanwhile must be sent again; a stop the hook cannot decide for any other reason stays blocked. Also derived there: while a run is live or STOPPED, no edit or command may plant a second run (another run's pointer or folder, or a new `.git`), the command check being best-effort (it does not see a path built at run time, a script run later, a reader shadowed by a function or alias, a reader option that runs a program, or a path spliced by quotes, backslashes or braces). A session is bound to the first live run that answers it and governed by it wherever it works, until that run is over or its pointer no longer names it, so a bound session never meets a run conflict; the bindings are hook-owned and a binding the hook cannot write fails closed (ruled 2026-12-21 03:25, ADR-CCTF-CC-TEST-FLOW). Derived there: a binding is valid only when the live run it names holds the session's hook-owned mark; a binding that is unreadable, names no run directory, or is forged is no run conflict: the session's tool calls are denied and its stops blocked, its prompt passes, and the Architect's STOP leaves a stop permit that lets the next stop through, naming the binding file to delete and telling the human the prompt reached no run; a prompt the hook cannot record passes with that notice, and the Architect's STOP is then kept as a stop permit; the binding is written after the event's handler, so a binding the hook cannot write never loses a STOP. The recorded audit command names the hook's project directory (`--project-dir`); the auditor may run it only as the exact command the hook builds from its own `CLAUDE_PROJECT_DIR`, and the audit runs on the run the binding under that directory names for `CLAUDE_CODE_SESSION_ID`, INCONCLUSIVE without the argument, the session id or a valid binding. The command check also reads path words normalised and denies globs touching `.code_commander`, a `cd` into it, and any command naming a run folder itself or a hook-owned entry in it whose program is not a known reader; file tools may not write the run's ledger, its session marks, another run's folder, or its pointer, which never goes empty: emptying a BLOCKED run's pointer is denied, and recorded as a `released` row that ends the run only when the stop gate would let that BLOCKED stop through and leaves only its hook-owned files gated (ledger, expectations, audit results, session marks, pointer; new checkouts are allowed), and once the run is over a Write may name only a new run with no folder yet. Official hooks reference, checked 2026-12-20 and 2026-12-21: without `onFailure`, a crash or a non-zero exit other than 2 lets the action proceed; `onFailure` needs Claude Code 2.1.295 or later; exit 0 with no `decision` lets a prompt or a stop proceed, and `systemMessage` is shown to the user | `UNVERIFIED` |
| Run state, expectation log, verification ledger | §11.2 | Files in a git-ignored run directory; ledger after pstack `ledger.tsv` | Same files |
