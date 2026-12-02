# Code Commander v3.2 — Human-Semantic-First Contract

**Version:** 3.2  
**Status:** Canonical; distributed with the `code-commander` skill as `references/CODE_COMMANDER_CONTRACT_V3.2.md`  
**Date:** 2026-10-08  
**Host environments:** Claude Code 2.1.293 and Cursor; mechanisms per Appendix A  
**Production implementation authority:** `master-coder`; in Claude Code, its clone `master-coder-ICAA` (§3.5)  
**Contract-completion model:** adapted from GitHub Spec Kit `converge`  
**Behavioral-verification model:** adapted from pstack verification-map and real-artifact verification practices  
**Failed-proof diagnosis:** project skill `diagnose-failed-proof`, whose procedure is `systematic-debugging` Phases 1–3 (§3.7)  
**Final completion acceptance:** fresh completion auditor that writes nothing and re-executes the stored proof commands  
**Cited decisions:** ADR identifiers, Architect rulings and the Cursor factory contract name the decisions behind a clause. They are not distributed with this contract; the clause text here is binding on its own.

---

## v3.2 host-binding summary

v3.2 keeps the v3.1 architecture and binds it to the hosts that run it:

- the host mechanism for each control is named in Appendix A;
- the loop backstops are enforced by hooks, not remembered by the model (§11.6, §11.8);
- the completion auditor re-executes the recorded proof commands and can execute nothing else (§11.7);
- each control reuses the upstream mechanism it is adapted from: Spec Kit `converge` for the inventory and convergence (§3.2, §12.3); pstack `create-verification-skill`, `maintain-verification-skill` and its verification ledger for the map, the drift check and evidence (§3.6, §7.3, §11.2); `systematic-debugging` Phases 1–3 for diagnosis (§3.7). Copied upstream text keeps its MIT copyright and permission notice;
- the proof for a gap is authored before it is implemented (§8, `AUTHORING_PROOF`);
- a request may name one phase of the contract (§1.1);
- amended 2026-10-25 by the Architect ("make it work for both types of contracts, this new one and the current setup"): a proof may be authored in the run or pre-written before it, as a test-first plan writes them, and both are registered and frozen the same way (§11.1).

The mandatory operational budgets of §11.8 supersede the v3.1 summary's statement that no universal budget is added. They remain operational stops, not correctness rules.

---

## v3.1 adversarial-hardening summary

v3.1 keeps the v3.0 architecture unchanged and adds only controls that close demonstrated failure modes:

- an early semantic-conflict check to prevent contradictory obligations from producing repair oscillation;
- adaptive partitioning of the final independent audit for large contracts;
- persisted Expectation Baselines so weakened success criteria remain detectable;
- explicit read-only enforcement for completion auditors;
- clarification that Code Commander `COMPLETE` is contract-completion status, not merge/deployment status;
- respect for any operating budget already configured by the host or repository, without imposing arbitrary universal budgets.

v3.1 deliberately does **not** reintroduce retired external acceptance authority, add universal retry/time limits, or introduce new user-operated process.

---

# 1. Purpose and intent

## 1.1 What Code Commander is for

Code Commander exists so a user can give one ordinary instruction such as:

```text
Implement contracts/FEATURE_X.md
```

and receive a truthful completed implementation without having to operate the workflow manually.

The request may name one phase: `Implement <contract> phase <id>`. The scope is then that phase's row in the contract's delivery plan: its entry gate, its work list and its exit gate, as written. The inventory, convergence, coverage and audit cover only that scope. Work outside it is reported, never done. `COMPLETE` for a phase means its exit gate is met under §12.11; it does not close the phase under any separate repository rule.

From that single request, Code Commander is responsible for keeping the work moving until one of two things is true:

1. the contract is complete and the final implementation has current behavioral proof; or
2. a genuine semantic, authority, access, or environment blocker requires human input.

The user should not need to decide which framework to invoke, which test to run, whether a failure is a coding problem or a verification problem, or which agent should act next.

Code Commander is therefore a **thin orchestration layer**. It does not replace the specialized systems beneath it.

Its job is to keep four questions separate:

1. **What does the contract still require?**  
   Answered by Spec Kit-style convergence.

2. **How should production code be changed?**  
   Answered by `master-coder`.

3. **Does the changed behavior actually work through the real system surface?**  
   Answered by pstack-style behavioral verification.

4. **Why did a real behavioral proof fail?**  
   Answered by `diagnose-failed-proof`.

Code Commander decides which of those questions must be answered next.

---

## 1.2 What success means

Code Commander may declare a run complete only when:

- the authoritative contract has no remaining missing, partial, or contradictory implementation gap;
- every contract-required behavior that needs executable proof is represented in the behavioral-verification map;
- the final full behavioral-verification pass succeeds against the exact current implementation state;
- no later production change has invalidated that proof; and
- no unresolved blocker remains; and
- a fresh read-only completion auditor independently confirms that the final `COMPLETE` claim is supported by the contract, implementation, convergence state, verification coverage, and current evidence.

In plain language:

> **Everything the contract requires must be present, and the required real behaviors must demonstrably work in the final state.**

A green test process, a completed checklist, a task marked done, or an agent's statement that the work is finished is never enough by itself.

---

## 1.3 Prompting experience

The normal interaction is intentionally simple.

The user says:

```text
Implement <contract>.
```

Code Commander then operates automatically.

Routine framework commands, loop selection, debugging handoffs, verification selection, and convergence reruns are internal concerns.

The user should be interrupted only when a material decision cannot be derived from the authoritative contract or project evidence.

When human input is genuinely required, Code Commander asks one compact question containing:

- the issue in plain language;
- the recommended interpretation or action and why;
- the few materially different alternatives;
- the behavioral consequence of each;
- a simple response format such as `A`, `B`, or `C`.

After the answer, the same logical run resumes.

---

# 2. Authoritative Semantic Model

This section is the compact reference model for the intended architecture.

## 2.1 Problem

AI coding workflows commonly fail in two different ways:

1. they stop while contract work is still missing or only partially implemented; or
2. they appear complete because tests, imports, or process exits are green even though the real required behavior is wrong.

A single agent that tries to infer requirements, implement code, interpret proof, diagnose failures, and declare completion is too easy to fool with its own assumptions.

Code Commander solves this by separating **completion**, **implementation**, **behavioral proof**, and **debugging** into different responsibilities and by forcing the workflow to move through explicit loops.

## 2.2 Current design problem

Earlier Code Commander designs accumulated custom logic for interpreting requirement identifiers, deciding whether tests proved requirements, inferring completion, and interpreting verification status.

That approach was vulnerable to structural proxies such as:

- a document reference looking like a requirement;
- a test file mentioning a requirement without exercising it;
- a module being imported without its behavior actually being used;
- a successful process exit being treated as proof of the required behavior.

The new architecture must avoid solving these problems with more heuristic inference inside Code Commander.

## 2.3 Desired behavior

Code Commander must orchestrate an outer contract-completion loop and an inner behavioral-verification/debugging loop.

The desired flow is:

```text
authoritative contract
        ↓
semantic contract inventory
        ↓
Spec Kit-style convergence adapter
        ↓
one bounded contract gap
        ↓
master-coder
        ↓
focused pstack-style behavioral verification
        ↓
pass ───────────────→ converge again
fail ─→ diagnose ─→ repair ─→ rerun same proof
inconclusive ─→ repair proof capability/environment ─→ retry
        ↓
when convergence reports no remaining gaps
        ↓
contract-to-verification coverage reconciliation
        ↓
full behavioral-verification pass
        ↓
fresh read-only completion audit
        ↓
COMPLETE only if completeness, behavior, and independent acceptance are current
```

## 2.4 Must change

Code Commander must no longer act as the primary semantic engine for:

- parsing arbitrary requirement-looking tokens from contracts;
- guessing proof mappings from filenames or keyword proximity;
- deciding behavioral truth from test-process status alone;
- treating imports, file identity, or task completion as behavioral evidence;
- creating a separate completion model that competes with Spec Kit-style convergence;
- creating a separate behavioral truth model that competes with pstack-style verification;
- invoking Spec Kit's own implementation lifecycle, `tasks.md`, or `/speckit.implement` as a competing source of intent or production implementation path.

## 2.5 Must remain unchanged

The following responsibilities remain intentional:

- the development contract remains the authority for required behavior;
- `master-coder` remains the sole production implementation authority;
- Code Commander remains the one-prompt run owner and routing layer;
- failed behavioral proof is diagnosed before production repair;
- genuine semantic ambiguity is escalated to the human rather than guessed;
- routine workflow complexity remains hidden from the user.

## 2.6 Must never happen

Code Commander must never:

- declare completion because tasks are marked done;
- accept a requirement as satisfied only because related words appear in code or tests;
- treat a green test command as proof when the required behavior was not exercised;
- ask `master-coder` to debug a failed proof before the failure has been causally diagnosed;
- let a failed verifier silently rewrite the contract's meaning;
- let the verification layer become a second product specification;
- let Code Commander prescribe production architecture that belongs to `master-coder`;
- continue changing production code indefinitely when the same proof is not becoming more discriminating or more successful;
- declare `COMPLETE` from stale verification evidence;
- weaken or redefine an expected behavioral observable after that observable exposes a failure, unless the authoritative contract itself is changed by the responsible authority;
- let the same long-running implementation context be the sole accepter of the final `COMPLETE` claim.
- oscillate between mutually incompatible contract obligations as if each were an ordinary implementation defect; when the contract itself cannot be satisfied coherently, the conflict must be surfaced to the human authority.

## 2.7 Causal mechanism

The architecture works because each failure mode is assigned to the authority best suited to detect it.

- A semantic contract inventory gives convergence a stable, human-readable set of required behaviors without reducing the contract to regex-derived tokens.
- A semantic-conflict check runs on that inventory before implementation begins so obligations that cannot jointly hold are resolved before they create repair oscillation.
- A Spec Kit-style convergence adapter repeatedly compares intended work with current implementation, making unfinished contract work visible.
- `master-coder` receives bounded engineering problems instead of owning completion judgment.
- pstack-style verification drives the real behavior and observes the outcome, reducing reliance on proxy evidence.
- `diagnose-failed-proof` separates the cause of a failed proof from the repair, preventing premature production changes.
- Returning to convergence after repairs catches contract regressions introduced while fixing behavior.
- A final full verification pass catches integration failures that focused checks can miss.
- A fresh read-only completion auditor checks the final completion claim without inheriting the implementer's working narrative.

No one subsystem is trusted to certify the entire run by itself.

## 2.8 Ownership

| Question | Owner |
|---|---|
| What behavior is required? | Authoritative development contract |
| What required work is still missing, partial, contradictory, or unrequested? | Spec Kit-style convergence adapter |
| What should happen next operationally? | Code Commander |
| How should production code be designed or changed? | `master-coder` |
| Does the real required behavior work? | pstack-style behavioral verification |
| Why did a real behavioral proof fail? | `diagnose-failed-proof` |
| What does an unresolved semantic ambiguity mean? | Human authority |
| Is the final `COMPLETE` claim independently supported? | Fresh read-only completion auditor |

## 2.9 Critical boundary cases

The architecture must handle these cases explicitly:

1. **Convergence finds unfinished work.**  
   The next bounded gap goes to `master-coder`.

2. **Focused behavioral proof fails.**  
   The failure enters diagnosis before any repair is chosen.

3. **Proof cannot currently determine truth.**  
   This is `INCONCLUSIVE`, not `FAILED` and not `VERIFIED`.

4. **A behavioral repair changes production code.**  
   The affected focused proof must be rerun, then convergence must run again.

5. **Convergence says no gaps remain but a required behavior is absent from the verification map.**  
   Completion is blocked until coverage is repaired.

6. **Final full verification finds a regression.**  
   The run returns through diagnosis and repair, then re-converges and reruns the full verification pass.

7. **A verifier fails after the expected result was established.**  
   The harness or way of driving the behavior may be repaired, but the expected result may not be weakened to fit the implementation.

8. **A contract explicitly defines a source implementation and a replacement or replica target.**  
   Proof must show that the target executed for the behavior under test. If parity with a pinned source is required, the relevant proof is first run on that source baseline.

9. **The contract contains obligations that cannot jointly hold.**  
   The run groups the conflicting obligations into one semantic decision and asks the human before implementation continues.

10. **A repair of one obligation predictably reopens another obligation that had already been verified.**  
    Code Commander stops treating the recurrence as an ordinary coding defect, checks whether the obligations are semantically compatible, and escalates only if they cannot be satisfied together.

11. **The contract itself permits materially different externally relevant interpretations.**  
    The run asks the human rather than choosing silently.

12. **The run appears complete in its own working context.**  
    A fresh read-only completion audit must independently accept the completion claim before `COMPLETE` is emitted.

## 2.10 Unknowns and implementation freedom

This contract defines workflow ownership and stopping conditions.

It does not require one specific internal class hierarchy, database format, queue implementation, or orchestration library.

Those are implementation choices unless a repository constraint independently makes them mandatory.

---

# 3. System context

## 3.1 Authoritative development contract

The contract is upstream of Code Commander.

It defines intended behavior, constraints, non-goals, and acceptance semantics.

Code Commander may identify ambiguity or contradiction in the contract, but it may not silently rewrite the contract to make implementation easier.


## 3.2 Semantic contract inventory

At grounding, Code Commander creates one internal **Semantic Contract Inventory** for the exact grounded contract version.

The inventory is a stable list of the contract behaviors and constraints that can affect implementation or acceptance.

Each entry contains:

- an existing contract identifier when one exists;
- the plain-language semantic obligation;
- a source reference into the contract;
- whether the item requires executable behavioral evidence, another authoritative evidence form, or no runtime proof.

As in Spec Kit `converge`, an entry is identified by the contract's own source reference (a requirement id such as `CC3-07`, or the clause that states it), never by an id the run invents. The inventory is rebuilt from the contract on every pass. Entry status lives in the run file (§11.2).

The inventory is not a second specification and is not user-authored bureaucracy.

Its purpose is to prevent every convergence pass from rediscovering a different interpretation of what the contract contains.

It must be generated semantically from the contract, not by accepting every requirement-looking token or uppercase identifier.

Items that are clearly explanatory, superseded, unresolved questions, or references defined elsewhere are not silently promoted into obligations.

Before implementation begins, Code Commander also performs a semantic-conflict check over the inventory.

The check asks whether any two or more active obligations cannot all be satisfied in the same allowed implementation state. It must reason from their plain-language semantics and source context, not merely from identifier overlap.

If a material conflict is found, Code Commander groups the related obligations into one compact human decision before implementation continues. It does not alternate repairs between incompatible clauses.

The fresh completion audit checks that this inventory does not omit a material contract behavior before accepting `COMPLETE`.

## 3.3 Code Commander

Code Commander is the run owner.

It:

- grounds the exact contract requested by the user;
- invokes or adapts the convergence capability;
- selects the next bounded unresolved gap;
- routes production work to `master-coder`;
- invokes focused and final behavioral verification;
- routes actual failed proof to diagnosis;
- routes inconclusive proof to proof-capability or environment repair;
- reruns the required outer loop after repairs;
- persists enough run state to resume the same logical run;
- reports either truthful completion or a truthful blocker.

It does not implement production code.

## 3.4 Spec Kit-style convergence adapter

The convergence adapter answers:

> **What is still not aligned between the authoritative contract and the current implementation?**

It classifies findings as:

- **MISSING** — required behavior or artifact is absent;
- **PARTIAL** — some required behavior exists, but the requirement is not fully satisfied;
- **CONTRADICTS** — current implementation conflicts with the authoritative contract;
- **UNREQUESTED** — behavior or scope appears to have been added without contract authority.

**ALIGNED** names an inventory entry with no `MISSING`, `PARTIAL` or `CONTRADICTS` finding. `ALIGNED` is a convergence statement only; it never means `VERIFIED` (invariant 5).

The capability must retain a source reference back to the human-readable contract statement that gives the finding meaning.

`CONVERGED` means no unresolved completion finding remains relative to the grounded contract and Semantic Contract Inventory.

The adapter may borrow Spec Kit's convergence semantics, but it must not make `tasks.md`, a Spec Kit plan, or `/speckit.implement` authoritative. The development contract remains the source of intent and `master-coder` remains the production implementation path.

It does **not** mean the real behavior has been proven.

## 3.5 `master-coder`

`master-coder` is the sole production implementation authority.

**Claude Code binding.** In Claude Code every Code Commander coding unit goes through `master-coder-ICAA`, the Architect-approved clone of `master-coder` that reviews with incremental and cumulative adversarial audits. In this contract, `master-coder` means `master-coder-ICAA` when the host is Claude Code. Plain `master-coder` is not used in a Claude Code run. Cursor keeps `master-coder`.

It receives bounded implementation or repair work with enough semantic context to understand:

- the contract behavior being satisfied;
- the observed gap or diagnosed defect;
- relevant constraints;
- the evidence that will later be used to verify the result.

`master-coder` decides the production design and implementation shape within those constraints.

Neither Code Commander nor the convergence capability should prescribe classes, functions, refactoring structure, or production architecture unless the governing contract itself requires them.

## 3.6 pstack-style behavioral verification

Behavioral verification answers:

> **Can the required behavior be driven through the real system surface, and does the expected observable occur?**

The maintained behavioral-verification map is a Code Commander adaptation of pstack's user-facing feature-map pattern. It connects a contract behavior to:

- the behavior or feature being proved;
- the real entry point or system surface;
- the driver or executable action;
- the observable result;
- the evidence produced.

The map is not a second requirements document.

The expected observable must come from the authoritative contract or an already accepted authoritative test/evidence definition. When a new executable translation is needed, it must be derived before the implementation under test is used to judge the expected outcome.

When an expected observable is first defined, Code Commander persists an **Expectation Baseline**: one row appended to the run's append-only expectation log (§11.2) holding the contract source reference, the map entry, the exact proof command, the observable result that command must produce, and the git blob id of each registered proof file (§11.1) the claim uses. The audit rejects a claim whose registered proof file no longer matches the blob id in its latest row. The proof command and its observable are taken from the map entry's "Driving" bullet (§12.6). Rows are never rewritten. A later proof-command version is a new row that names the row it supersedes and repeats the same expected result.

After a behavioral claim has failed, verifier repair may change how the behavior is driven, observed, or instrumented, but it may not weaken or redefine the expected result. Changing the expected result is a semantic contract decision.

The current map and the original Expectation Baseline both remain available to the final completion audit so that weakening cannot be hidden by replacing the current map in place.

Its purpose is to prove behavior already defined by the contract. The map must also be maintained when product behavior or verification entry points materially drift.

## 3.7 `diagnose-failed-proof`

`diagnose-failed-proof` is entered only after accepted behavioral proof actually runs and fails.

Its purpose is causal diagnosis. Its procedure is `systematic-debugging` Phases 1–3: reproduce, gather evidence, compare with working patterns, and test one hypothesis at a time. The project skill copies those phases, the referenced `root-cause-tracing.md`, and the "3+ failed fixes" and Red Flags lines, with the MIT copyright and permission notice. It omits Phase 4, the calls to other skills, and the "No Root Cause" section, which the rules below replace. No other skill from its collection is part of this workflow.

It determines whether the failure is caused by:

- production code;
- the verifier or harness;
- runtime integration;
- environment or access;
- stale or inconsistent proof setup;
- unresolved semantic authority.

It does not own production implementation and does not declare the contract complete.

Phase 1 instrumentation (logging, probes, temporary edits) is allowed only inside an exact copy of the current working tree, uncommitted and untracked changes included, made outside the checkout and without `.git`. The copy is discarded after diagnosis. Without such a copy, diagnosis edits no source file: it may run the accepted proof command, read logs and use a debugger. Output a proof command writes to git-ignored paths is not an edit.

Phase 4 of `systematic-debugging` is replaced by the handoff. Diagnosis returns exactly one typed cause from the list above, the evidence supporting it, and the repair owner. A production cause goes to `master-coder` (§7.4). A verifier or coverage cause goes to the proof author (§11.1); a repair that would edit a registered test first goes to `HUMAN_DECISION` and is logged, because changing an acceptance test needs the human's approval and a logged decision. Diagnosis never writes a failing test or a fix.

The skill's "3+ failed fixes" rule is an escalation signal under CC3-19 and CC3-27. "No root cause found" maps to `INCONCLUSIVE` or `BLOCKED`, never to added retry, timeout or fallback handling.

---

# 4. Desired operating model

## 4.1 The outer completion loop

The outer loop asks one question:

> **What contract work remains?**

```text
Spec Kit-style convergence
        ↓
unresolved gap?
   ├─ yes → select one bounded gap → master-coder
   └─ no  → prepare final whole-system verification
```

After `master-coder` changes production behavior, the workflow does not immediately choose the next gap.

It first proves the changed behavior.

## 4.2 The focused behavioral-verification loop

The focused loop asks:

> **Does the behavior affected by this production change actually work?**

```text
master-coder change
        ↓
focused behavioral verification
        ↓
VERIFIED / FAILED / INCONCLUSIVE
```

### VERIFIED

The affected behavior has current executable evidence.

Return to the outer convergence loop.

### FAILED

Accepted proof ran and observed behavior inconsistent with the expected result.

Enter the debugging loop.

### INCONCLUSIVE

The workflow cannot currently establish behavioral truth.

Enter the proof-capability/environment loop.

This distinction is mandatory. Missing evidence must never be mislabeled as a failed product.

## 4.3 The debugging loop

The debugging loop asks:

> **Why did this specific behavioral proof fail?**

```text
FAILED proof
   ↓
diagnose-failed-proof
   ↓
typed root cause
   ├─ production defect → master-coder repair
   ├─ verifier defect → verifier repair
   ├─ environment/access → environment repair or blocker
   ├─ semantic ambiguity → human decision
   └─ repair-round cap for this claim reached (§11.8) → HUMAN_DECISION: the repair-cap question with the root cause
   ↓
rerun the same discriminating proof
```

The debugging loop ends when the same behavioral claim becomes:

- `VERIFIED`;
- truthfully `INCONCLUSIVE` because a specific capability is unavailable; or
- truthfully blocked on authority/access/environment.

A production repair is not considered successful merely because the code looks better. The same behavioral claim must be tested again.

After successful repair, the workflow exits debugging and returns to the outer convergence loop.

## 4.4 The proof-capability/environment loop

This loop exists when behavioral truth cannot yet be determined.

Examples:

- the required surface cannot be driven;
- the environment needed for proof is unavailable;
- the verifier cannot observe the required result;
- a required fixture or safe test seam is missing;
- permissions prevent the proof from running.

The loop must repair the **ability to obtain evidence**, not reinterpret the product as correct.

After capability repair, behavioral verification runs again.

If the proof then fails, enter debugging.

If it passes, return to convergence.

If evidence remains impossible because of an external condition, report a truthful blocker.

## 4.5 Final whole-system loop

When convergence reports no unresolved contract gaps, Code Commander performs three final steps.

### Step 1 — coverage reconciliation

For every contract behavior that requires executable behavioral proof, the verification map must contain a corresponding proof entry or an explicit justified reason why another evidence form is authoritative.

This prevents a green verification map from hiding a contract behavior that was never mapped.

### Step 2 — full behavioral-verification pass

Run the complete required behavioral map against the exact final implementation state.

### Step 3 — fresh completion audit

When convergence is clean, coverage reconciliation is complete, and the full behavioral pass is green, launch one logical fresh read-only completion audit.

For a contract small enough to fit safely in one fresh context, one auditor may perform the audit. For a large contract, the audit may be partitioned across several fresh read-only auditors by Semantic Contract Inventory section or coherent behavior group. Partitioning is a scalability mechanism, not an additional approval layer.

Every partition receives the contract context needed for its assigned behaviors, the relevant inventory entries, current implementation evidence, verification-map entries, Expectation Baselines, and final proof artifacts. Cross-cutting invariants must be assigned to every partition they materially constrain.

Aggregation is mechanical:
- any `REJECTED` partition makes the audit `REJECTED`;
- any `INCONCLUSIVE` partition makes the audit `INCONCLUSIVE`;
- the audit is `ACCEPTED` only when every required partition is `ACCEPTED`.

Auditors did not participate in production implementation and do not receive the implementer's private narrative as authority.

The audit answers only whether the final `COMPLETE` claim is supported, unsupported, or inconclusive. It may not write production code or change contract semantics.

If a fresh auditor cannot be launched, the run may report that implementation and local verification are complete, but it must not emit final `COMPLETE`.

If everything passes, convergence is still current, and the auditor accepts the claim, the run may complete.

If a final proof fails:

```text
full verification failure
        ↓
diagnose
        ↓
repair
        ↓
rerun affected proof
        ↓
converge again
        ↓
coverage reconciliation again if affected
        ↓
full behavioral verification again
```

Any production change after final proof makes the prior final proof stale.

---

# 5. Concrete scenarios

## 5.1 Ordinary success

The contract requires a new API behavior.

Convergence identifies it as `MISSING`.

Code Commander sends one bounded gap to `master-coder`.

`master-coder` implements it.

Focused behavioral verification calls the real API surface and observes the required state change.

The proof is `VERIFIED`.

Convergence runs again and finds no remaining gap.

Coverage reconciliation confirms the behavior is mapped.

The full behavioral map passes against the final state.

The fresh read-only completion audit accepts the final claim.

Code Commander reports `COMPLETE`.

## 5.2 Important boundary case — converged but unproven

Convergence reports no remaining implementation gap.

However, one contract-required behavior has no behavioral-verification entry.

Code Commander must not report completion.

It repairs the verification coverage, then runs the required proof.

`CONVERGED` alone is insufficient.

## 5.3 Failed real behavior

The required implementation appears present and convergence no longer flags it.

Focused verification drives the real system and observes the wrong result.

Code Commander does not send a vague "fix tests" or "fix feature" request to `master-coder`.

It invokes `diagnose-failed-proof`.

Diagnosis identifies a production integration defect.

Only then does `master-coder` receive the repair.

The same behavioral proof is rerun.

## 5.4 Verifier defect

Behavioral verification fails because the harness sends an invalid input that no real caller would send.

Diagnosis identifies a verifier defect.

Production code is not changed.

The verifier is repaired and the same intended behavioral claim is rerun.

## 5.5 Inconclusive environment

A behavior depends on a service that cannot be reached in the current environment.

No accepted proof has established that the product is wrong.

The state is `INCONCLUSIVE`, not `FAILED`.

Code Commander attempts the allowed environment/proof-capability repair.

If that cannot be done, it reports a truthful blocker.

## 5.6 Regression after behavioral repair

Final full verification discovers a regression in a previously passing behavior.

Diagnosis identifies the production cause.

`master-coder` repairs it.

The focused proof passes.

Because production changed, Code Commander returns to convergence.

Only after convergence remains clean and the full verification pass succeeds again may the run complete.

## 5.7 Prohibited superficial success

A test module imports the target code and exits successfully, but never drives the required behavior.

That result is not behavioral proof.

The verification layer must drive the relevant surface and assert the contract-relevant observable.

---


## 5.8 Replacement or replica target

A contract explicitly requires behavior to be reproduced in a replacement target.

The behavioral proof must demonstrate that the replacement target executed for the behavior being claimed. Merely driving the original implementation does not prove the replacement.

If the contract requires parity with a pinned source, the same relevant behavioral claim is first run against that source. If the pinned source itself fails the required claim, the workflow surfaces a semantic/contract question instead of treating the replacement as defective for not exceeding its defined source.

## 5.9 Independent final acceptance

The coordinating run reaches clean convergence and all required behavioral checks pass.

A fresh read-only completion audit independently inspects the contract, Semantic Contract Inventory, final code, coverage map, Expectation Baselines, and evidence. For a large contract, the logical audit may be partitioned across fresh read-only auditors as defined in Section 4.5.

If it finds a material omitted contract behavior, `COMPLETE` is blocked even though the original run believed it was finished.

## 5.10 Contradictory obligations

The Semantic Contract Inventory contains two active obligations whose externally relevant outcomes cannot both hold.

Code Commander does not implement one, observe that convergence reopens the other, and then oscillate indefinitely.

It groups the conflicting obligations, explains the incompatibility in plain language, recommends the least-surprising resolution when authoritative evidence supports one, and asks the human for the semantic decision.

Only after that decision updates or resolves the contract authority does implementation continue.

# 6. Behavioral invariants

1. **One-prompt invariant**  
   Routine orchestration must not leak into the user interaction.

2. **Authority-separation invariant**  
   Contract completeness, production implementation, behavioral proof, and failed-proof diagnosis must remain distinct responsibilities.

3. **Contract-authority invariant**  
   Downstream tools may clarify evidence but may not silently redefine required behavior.

4. **Production-authority invariant**  
   All material production implementation and production repair goes through `master-coder`.

5. **Convergence-not-proof invariant**  
   `CONVERGED` does not mean behavior is verified.

6. **Proof-not-completeness invariant**  
   A passing behavioral proof does not mean the entire contract is complete.

7. **Real-behavior invariant**  
   Behavioral verification must prefer real executable behavior and relevant observables over structural proxies.

8. **Failed-versus-inconclusive invariant**  
   A proof that has not established product failure must not be classified as `FAILED`.

9. **Diagnosis-before-repair invariant**  
   Actual failed proof is causally diagnosed before production repair is chosen.

10. **Same-claim invariant**  
    A repair must be checked against the same behavioral claim that exposed the defect.

11. **Return-outward invariant**  
    After a behavioral repair succeeds, the workflow returns to convergence rather than staying inside debugging.

12. **Coverage invariant**  
    Final behavioral verification cannot omit a contract-required executable behavior silently.

13. **Freshness invariant**  
    Production changes invalidate affected behavioral evidence.

14. **Final-state invariant**  
    Completion requires final convergence and full behavioral proof on the same final implementation state.

15. **Bounded-loop invariant**  
    Autonomous loops must show meaningful evidence-based progress or terminate in a truthful blocker rather than modifying indefinitely.

16. **Expectation-stability invariant**  
    Once a behavioral claim has exposed a failure, verifier repair may not weaken or redefine its expected result without authoritative semantic change.

17. **Independent-acceptance invariant**  
    Final `COMPLETE` requires a fresh read-only completion audit; the coordinating implementation context cannot be the sole accepter of its own completion claim.

18. **Replica-target invariant**  
    When a contract explicitly defines a source and replacement/replica target, proof must establish execution of the target for the behavior claimed.


19. **Semantic-conflict invariant**  
    Obligations that cannot jointly hold must be surfaced as a contract-level conflict rather than converted into alternating implementation repairs.

20. **Expectation-history invariant**  
    The original expected observable and its contract source must remain available after verifier changes so the final audit can detect weakening.

21. **Scalable-independent-audit invariant**  
    Final completion acceptance may be partitioned for context scalability, but every required partition must be independently accepted and aggregation must not average away rejection or inconclusive results.

---

# 7. How the external project capabilities are assembled

## 7.1 Integration principle

Code Commander does not install several full frameworks and allow them to compete for control.

It adopts the strongest capability from each project and gives that capability one bounded responsibility.

```text
Spec Kit-derived convergence
        = contract completeness

master-coder
        = production implementation

pstack-derived verification
        = behavioral correctness

diagnose-failed-proof
        = failed-proof diagnosis

Code Commander
        = orchestration and continuation
```

The integration must preserve those boundaries.

## 7.2 Spec Kit capability retained

Retain the behavior of the Spec Kit convergence model that is useful for contract completion:

- compare authoritative intent with current implementation;
- classify unresolved work as `MISSING`, `PARTIAL`, `CONTRADICTS`, or `UNREQUESTED`;
- keep findings traceable to source intent;
- repeat implementation and convergence until no unresolved gap remains.

Do not require the user to operate the full Spec Kit authoring/planning command chain when an authoritative development contract already exists.

Code Commander does not need Spec Kit to become the product specification authority. The existing contract already has that role.

Code Commander must use a **convergence adapter** derived from Spec Kit's convergence semantics. It must not install or invoke Spec Kit's implementation lifecycle as a competing workflow.

`tasks.md`, `/speckit.implement`, and Spec Kit planning artifacts are not sources of product intent unless the authoritative development contract explicitly incorporates them.

## 7.3 pstack capability retained

Retain pstack's behavioral-verification model:

- maintain an explicit verification map;
- drive the real system surface when practical;
- define the expected observable before accepting proof;
- treat proxy evidence as weaker than direct behavioral evidence;
- verify small changed units before accumulating more work;
- perform a final broad verification pass;
- distinguish verifier failure from product failure;
- invalidate stale proof when relevant state changes;
- debug from reproduced evidence rather than from speculation.

Do not import pstack as a competing implementation authority.

The contract-to-behavior link in the verification map is a Code Commander adaptation; pstack's native feature map is user-facing rather than contract-clause-centric. Preserve pstack's feature/entry-point/driver/observable shape while using the contract only to identify which behaviors must be proved.

When the verification map or relevant product surfaces materially change, run the pstack maintenance/drift check before relying on the map as final evidence. Its steps (re-read each feature's source, re-drive every feature live, triage into doc drift, harness gap or product gap) are copied into a project skill with pstack's MIT notice, because the upstream skill is not model-invocable. The proof author applies doc-drift and harness-gap corrections; product gaps return to convergence.

`master-coder` remains the production writer.

## 7.4 `master-coder` integration

Code Commander gives `master-coder` a bounded engineering unit containing:

- the plain-language contract behavior being satisfied or repaired;
- the convergence finding or diagnosed root cause;
- relevant constraints and non-goals;
- the behavioral evidence that will later determine whether the change worked.

Code Commander should not tell `master-coder` which classes, functions, or architecture to create unless the contract itself requires them.

`master-coder` returns the production change to the same logical Code Commander run.

## 7.5 `diagnose-failed-proof` integration

`diagnose-failed-proof` receives:

- the exact failed behavioral claim;
- the expected observable;
- the actual observable;
- the command/driver or execution path used;
- relevant runtime evidence;
- the production state under test.

It returns a typed causal diagnosis and the evidence supporting that diagnosis.

It does not write production code.

Diagnostic experimentation that may mutate files runs only in an exact copy of the current working tree, uncommitted changes included, and the copy is discarded afterwards. A git worktree created from a branch or HEAD does not qualify. Without such a copy, diagnosis is read-only as defined in §3.7.

---

# 8. Runtime state model

The runtime state should remain conceptually small.

```text
GROUNDING
    ↓
BUILDING_SEMANTIC_INVENTORY
    ↓
CHECKING_SEMANTIC_CONFLICTS
    ├─ conflict → HUMAN_DECISION
    └─ coherent → CONVERGING

CONVERGING
    ├─ unresolved gap → AUTHORING_PROOF
    └─ no gap → COVERAGE_RECONCILIATION

AUTHORING_PROOF                 (owner: proof author, §11.1)
    ├─ the entry needs no executable proof → IMPLEMENTING, with its authoritative evidence form
    ├─ the gap's proof exists or is written, and fails before implementation → IMPLEMENTING
    ├─ the proof passes before implementation → CONVERGING, which re-assesses the entry with that evidence
    └─ the behavior has no existing or contract-named surface to drive → HUMAN_DECISION (CC3-18)

IMPLEMENTING
    ↓
FOCUSED_VERIFY
    ├─ VERIFIED → CONVERGING
    ├─ FAILED → DIAGNOSING
    └─ INCONCLUSIVE → PROOF_CAPABILITY

DIAGNOSING
    ├─ production cause → REPAIRING_PRODUCTION
    ├─ verifier cause → REPAIRING_VERIFIER
    ├─ environment/access → PROOF_CAPABILITY or BLOCKED
    └─ semantic authority → HUMAN_DECISION

REPAIRING_PRODUCTION
    ↓
FOCUSED_VERIFY

REPAIRING_VERIFIER              (owner: proof author, §11.1)
    ├─ the repair edits a registered test → HUMAN_DECISION first (human approval, §11.1)
    ↓
FOCUSED_VERIFY

PROOF_CAPABILITY                (owner: proof author; production seams: master-coder)
    ↓
FOCUSED_VERIFY or BLOCKED

COVERAGE_RECONCILIATION
    ├─ uncovered required behavior → REPAIRING_COVERAGE
    └─ coverage complete → FINAL_VERIFY

REPAIRING_COVERAGE              (owner: proof author, §11.1)
    ↓
FOCUSED_VERIFY for the new entry, then COVERAGE_RECONCILIATION

HUMAN_DECISION
    ├─ the answer changed the contract → GROUNDING
    └─ otherwise → the state that raised the question

any state
    └─ operational budget or per-claim repair-round cap reached (§11.8) → HUMAN_DECISION (the budget or repair-cap question); never BLOCKED by itself

FINAL_VERIFY
    ├─ VERIFIED → FINAL_COMPLETION_AUDIT
    ├─ FAILED → DIAGNOSING
    └─ INCONCLUSIVE → PROOF_CAPABILITY

FINAL_COMPLETION_AUDIT
    ├─ ACCEPTED → COMPLETE
    ├─ REJECTED → CONVERGING or coverage/proof repair, according to finding
    └─ INCONCLUSIVE / unavailable → truthful blocker; not COMPLETE
```

After any production repair triggered from `FINAL_VERIFY`, successful focused verification returns to `CONVERGING`, not directly to `FINAL_VERIFY`.

---

# 9. Atomic requirements

These requirements formalize the semantic model above. They do not introduce new architecture.

## CC3-01 — Natural-language front door

WHEN the user asks to implement or execute an authoritative development contract,  
THE Code Commander workflow  
SHALL start and continue from that request without requiring manual framework commands.

## CC3-02 — Exact contract grounding

WHEN a run starts,  
THE Code Commander workflow  
SHALL identify the exact authoritative contract and preserve its identity for the logical run.

## CC3-03 — Convergence owns contract-completion assessment

WHEN Code Commander needs to know what contract work remains,  
THE workflow  
SHALL use Spec Kit-style convergence semantics rather than Code Commander-specific requirement-token heuristics.

## CC3-04 — Bounded completion unit

WHEN convergence reports unresolved implementation gaps,  
THE Code Commander workflow  
SHALL select a bounded gap that can be implemented and subsequently verified.

## CC3-05 — Production implementation authority

WHEN a material production change or production repair is required,  
THE Code Commander workflow  
SHALL route that work through `master-coder`.

## CC3-06 — Focused verification after material production change

WHEN `master-coder` materially changes behavior,  
THE Code Commander workflow  
SHALL run focused behavioral verification before treating the change as a successful completion unit.

## CC3-07 — Real behavioral evidence

WHEN a contract behavior requires executable verification,  
THE behavioral verifier  
SHALL drive an appropriate real system surface or the closest faithful executable surface and evaluate the contract-relevant observable.

## CC3-08 — Explicit verification states

WHEN focused behavioral verification runs,  
THE workflow  
SHALL classify the result as `VERIFIED`, `FAILED`, or `INCONCLUSIVE` according to evidence, without treating absence of proof as product failure.

## CC3-09 — Failed proof requires diagnosis

WHEN accepted behavioral proof returns `FAILED`,  
THE Code Commander workflow  
SHALL invoke `diagnose-failed-proof` before selecting a production repair.

## CC3-10 — Diagnosis does not own production repair

WHEN `diagnose-failed-proof` identifies a production defect,  
THE workflow  
SHALL route the production repair through `master-coder`.

## CC3-11 — Same behavioral claim after repair

WHEN a repair is made in response to failed behavioral proof,  
THE workflow  
SHALL rerun the proof for the same behavioral claim before considering the defect repaired.

## CC3-12 — Inconclusive proof routes to evidence capability

WHEN behavioral truth cannot currently be established,  
THE workflow  
SHALL treat the result as `INCONCLUSIVE` and repair the evidence capability, environment, or access rather than declaring the product failed or verified.

## CC3-13 — Successful repair returns to convergence

WHEN a failed behavioral claim becomes verified after repair,  
THE Code Commander workflow  
SHALL return to contract convergence before selecting further completion work or declaring completion.

## CC3-14 — Behavioral coverage reconciliation

WHEN convergence reports no unresolved contract gap,  
THE workflow  
SHALL confirm that every contract-required executable behavior is represented in the behavioral-verification map or has an explicitly justified alternative evidence route.

## CC3-15 — Final full behavioral verification

WHEN convergence is clean and verification coverage is complete,  
THE workflow  
SHALL execute the full required behavioral-verification map against the exact current implementation state.

## CC3-16 — Freshness

WHEN a production change can affect previously verified behavior,  
THE workflow  
SHALL treat the affected prior behavioral evidence as stale.

## CC3-17 — Final completion

THE Code Commander workflow  
SHALL emit `COMPLETE` only when convergence is current, required behavioral coverage is complete, full behavioral verification is current and successful, no later production change invalidates it, and no unresolved blocker remains.

## CC3-18 — Semantic ambiguity

WHEN authoritative evidence permits materially different externally relevant interpretations,  
THE Code Commander workflow  
SHALL ask the responsible human instead of inventing the missing decision.

## CC3-19 — Bounded autonomous repair

WHEN repeated repair attempts do not produce meaningful progress toward the same discriminating proof,  
THE workflow  
SHALL stop the repair loop and surface a truthful blocker or unresolved diagnostic condition rather than continuing indefinite modification.

---


## CC3-20 — Semantic Contract Inventory

WHEN a contract is grounded,  
THE Code Commander workflow  
SHALL create one semantic inventory of material contract behaviors and constraints, with plain-language meaning and source references, without using requirement-looking tokens as semantic authority.

## CC3-21 — Expected-result stability

WHEN an executable behavioral claim is defined,  
THE workflow  
SHALL derive its expected observable from authoritative contract semantics or already accepted evidence before using the implementation under test to judge that expectation; after a failure, verifier repair SHALL NOT weaken that expected result without authoritative semantic change.

## CC3-22 — Independent final completion audit

WHEN convergence is clean, required behavioral coverage is complete, and final behavioral verification is current and successful,  
THE workflow  
SHALL obtain a fresh completion audit that writes nothing and re-executes the current proof commands, recorded at the current state key (§11.3), before emitting `COMPLETE`.

## CC3-23 — Spec Kit adapter boundary

THE Code Commander workflow  
SHALL use Spec Kit-style convergence through an adapter and SHALL NOT make `tasks.md`, `/speckit.implement`, or Spec Kit's implementation lifecycle a competing intent or production authority.

## CC3-24 — Diagnostic isolation

WHEN diagnosis may mutate files,  
THE workflow  
SHALL run it only in an exact, discarded copy of the current working tree, uncommitted changes included; otherwise diagnosis SHALL edit no file.

## CC3-25 — Replacement/replica proof profile

WHEN the authoritative contract explicitly defines a source implementation and a replacement or replica target,  
THE workflow  
SHALL require behavioral proof that establishes execution of the target for the behavior claimed and, when parity with a pinned source is part of the contract, SHALL establish the relevant source baseline before treating target divergence as a defect.

## CC3-26 — Early semantic-conflict check

WHEN the Semantic Contract Inventory is created or materially changed,  
THE Code Commander workflow  
SHALL identify material obligations that cannot jointly hold and SHALL obtain one grouped semantic decision before implementation proceeds.

## CC3-27 — Reciprocal-reopen conflict detection

WHEN repairing one obligation predictably reopens another obligation that had already been verified,  
THE Code Commander workflow  
SHALL evaluate whether the obligations are semantically compatible before continuing ordinary repair; if they cannot be satisfied together, it SHALL escalate the grouped conflict to human authority.

## CC3-28 — Expectation Baseline persistence

WHEN an executable behavioral expectation is first defined,  
THE workflow  
SHALL append its contract source, expected outcome and exact proof command to the append-only expectation log so later verifier changes cannot erase the original acceptance meaning.

## CC3-29 — Scalable completion audit

WHEN the final completion audit cannot be performed reliably in one fresh context because of contract or evidence size,  
THE workflow  
SHALL partition the audit across fresh read-only auditors using complete inventory coverage and mechanical aggregation in which any rejection rejects, any inconclusive result prevents acceptance, and only all-accepted partitions produce `ACCEPTED`.

# 10. Acceptance evidence

The implementation of Code Commander v3.2 is accepted by demonstrating the architecture through observable scenarios, not by checking that files or functions exist.

At minimum, the implementation must demonstrate the following.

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
| Semantic ambiguity | A deliberately ambiguous contract decision produces a compact human decision request |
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
| Operational budgets | A repair round beyond the per-claim cap is denied; a spent session budget denies further tool calls |
| Auditor command allowlist | An auditor's command that is not a current proof command is denied; a missing or unreadable verdict blocks `COMPLETE` |
| Expectation freeze | The implementer's edit to a registered proof file is denied; a Driving bullet whose expected result differs from its first expectation-log row is rejected by the audit |
| Proof before implementation | A gap's proof is recorded failing before its implementation handoff; a proof that passes before implementation is sent back to the proof author |
| Non-mutating diagnosis | A `FAILED` proof diagnosed without an exact working-tree copy edits no source file and leaves the state key unchanged |

---

# 11. Implementation constraints

Only constraints necessary to preserve the architecture are binding.

## 11.1 Single production writer

Code Commander, convergence logic, behavioral verification, and diagnosis must not directly make material production changes.

`master-coder` is the production implementation path.

- Code Commander runs in the main conversation and never enters `master-coder` or, in Claude Code, `master-coder-ICAA`.
- Each bounded unit is delegated to one implementer agent. The agent enters `master-coder` (in Claude Code, `master-coder-ICAA`; §3.5) through the host's skill-invocation tool; preloading the skill does not count as entry. In Claude Code a hook denies the implementer entering plain `master-coder` during a run.
- Implementation runs in the foreground, one implementer at a time. No implementer spawns another implementer.
- A **registered proof file** is a test or driver file listed in a claim's expectation-log row. It is either one the proof author wrote for that claim, or a **pre-written proof file**: a test the contract's phase row names as already written, for example the RED tests a test-first plan writes before any production phase. The proof author registers a pre-written proof file by its blob id without editing it, and runs it before implementation like any proof. A run supports both kinds in the same phase. Production paths are never registered. A hook denies file edits to registered proof files by the implementer, and by the proof author unless the verification ledger holds the human's approval for that file. The approval is recorded by a hook on the human's next message while the run file shows `HUMAN_DECISION`. An approved edit appends a new expectation-log row.
- Non-production proof artifacts (verification-map entries, drivers, registered tests) have one writer, the **proof author**: a fresh context briefed from the contract and the inventory entry, which reads public entry points and does not read implementation bodies. A proof drives only an existing surface or one the contract names; it never invents a production interface. It owns `AUTHORING_PROOF`, `REPAIRING_VERIFIER`, `REPAIRING_COVERAGE` and the non-production part of `PROOF_CAPABILITY`. Production seams that `PROOF_CAPABILITY` needs go to `master-coder`.
- Diagnosis and the completion auditor write nothing.

## 11.2 Persistent logical run

The workflow must persist enough state to resume the same logical run after interruption or context compaction.

The persistence design is implementation freedom, but it must preserve at least:

- contract identity;
- current convergence findings;
- current selected work unit;
- current verification-map identity or version;
- current verification outcomes needed to determine freshness;
- unresolved blocker or human decision if one exists.

The run directory is git-ignored. It holds three files, following pstack's append-only TSV practice:

- the **run file**, written only by Code Commander: phase, inventory entry status, findings by convergence round, the selected unit, and any open question or blocker;
- the **expectation log**, append-only (§3.6);
- the **verification ledger**, append-only and written only by hooks, after pstack's `ledger.tsv`: one row per verdict with the claim, the state key (§11.3), the verdict, the evidence path, the writer, and the time. A later state key voids earlier rows for that claim. Hooks also record block events, repair rounds and budget use there.

A budget stop or a reached repair cap recorded in the ledger, not yet answered by the human, is read on resume as a paused run that must ask its question, whatever the run file says. Hooks serialise their ledger appends, because parallel tool calls run hook processes at once.

After context compaction, a host session-start hook re-injects the run file's phase and any open blocker. The critical rules reach every session through the `code-commander` skill's rules that survive compaction and through that re-injection, which names this contract (the run file's `cc_contract`) and requires re-reading the run file and §3.6, §3.7 and §11.6–§11.8.

## 11.3 Evidence must be state-bound

Behavioral evidence is bound to a **state key**: the git tree id of the working tree, covering tracked files and untracked files that are not git-ignored. It is computed with a temporary git index, so it changes no ref, stash, branch or working file. The run directory and every cache or artifact a proof command writes must be git-ignored, so running a proof does not change the key. A proof that must write tracked files runs in an exact working-tree copy (§7.5) instead, and creating that copy is part of its recorded proof command; if it cannot, its result is `INCONCLUSIVE`. This replaces pstack's commit SHA, because this workflow makes no commits.

## 11.4 No framework command leakage

The normal user should not need to type Spec Kit, pstack, debugger, or `master-coder` commands.

Those may exist internally, but Code Commander owns their orchestration.

## 11.5 Verification map is subordinate to contract semantics

The behavioral-verification map may reference contract behavior, but it may not silently create new required product behavior.

If building a proof exposes ambiguity in the contract, the semantic issue must be resolved at the contract level.

---


## 11.6 Continuation capability

The continuation carrier is a deterministic stop gate that reads persisted state. It is not a model's judgement of the transcript.

The gate blocks stopping while the run file shows work remaining. It allows the stop when:

- the run file shows `COMPLETE`, `BLOCKED` or `HUMAN_DECISION`; `BLOCKED` stops only with a `blocker` that explains to the human, in at most 150 words and conceptually, what is blocked, its root cause and the smallest decision or action needed;
- the host reports background work still running, such as a background subagent whose report will arrive later; the gate records a waiting row in its ledger; or
- the run file is unchanged since the gate last blocked, which the gate records in its ledger as a no-progress stop.

`COMPLETE` is allowed only when the verification ledger holds an `ACCEPTED` audit verdict for every required partition at the current state key (§11.3, §11.7). A missing or unreadable verdict blocks `COMPLETE`.

While the time budget of §11.8 is spent, or a claim's repair-round cap is reached and not yet answered, the gate allows a stop only to wait for background work or to ask that pause's question (§11.8); neither ends the run by itself.

The gate must not end the run merely because it is already continuing from an earlier block; in Claude Code that means it does not exit early on `stop_hook_active`.

If the host stops the run despite persisted work remaining, the next session resumes from the run file rather than reconstructing the run from chat history.

If no gate is installed and verified, the workflow reports that host limitation truthfully rather than claiming uninterrupted hands-off continuation.

## 11.7 Read-only completion-audit enforcement

Completion auditors run in a fresh context with no file-writing or agent-spawning tools. In Claude Code that is a subagent `tools` allowlist that excludes Write, Edit, NotebookEdit and Agent. No native read-only flag is claimed.

The auditor may execute only the current proof command of each claim in its scope, as recorded in the expectation log (§3.6), the map's Launch, Doctor and Cleanup commands (§12.6), and `git hash-object <path>` for each registered proof file, so it can check the blob ids §3.6 requires. It may read any repository file, including implementation and proof source. A pre-execution hook in the auditor's own definition denies any other command. The installation gate must show that the installed host honours that hook, with a negative control in which an auditor's non-listed command is denied. Until that control passes, a project-level hook keyed on the auditor's agent type enforces the same allowlist.

The auditor's verdict is recorded by the host from the auditor's own result, not by the coordinating context. Re-execution, not authorship, is what makes its evidence independent: the stored commands were written by the run.

Using a different model family is optional evidence of independence, not a requirement for correctness.

## 11.8 Operational budgets

Two operational budgets are mandatory, and each is enforced by a hook rather than remembered by the model:

1. a per-claim repair-round cap, default 3. It counts repair handoffs after `DIAGNOSING`, to the implementer or the proof author, for the same claim. A repair handoff must name the claim by its inventory source reference on its own line; the hook denies a repair handoff without one;
2. one time or spend budget per logical run, read from the verification ledger and checked before every tool call. A run that keeps calling tools never reaches the stop gate, so this check cannot wait for a stop. The check never denies a write to the run file.

Reaching the repair-round cap pauses the run; it never ends it. The hook records the reached cap in the verification ledger (§11.2) and denies further repairs of that claim. The run asks the human one repair-cap question of at most 150 words that explains, conceptually, what the claim needs, what the repairs tried and the root cause they failed on, with the option to grant more repair rounds or to stop. Like the budget question it is operational and needs no contract screen. The human's answer is recorded by the hook and starts that claim's repair count afresh; the run then follows the answer.

The time budget counts active time only: a gap of more than 15 minutes between hook events is recorded in the ledger as idle and not counted, so waiting for the human, a night or one long command does not use it up. Reaching the time budget pauses the run; it never ends it. The run asks the human one budget question of at most 150 words that explains, conceptually, what the run was doing, what is done and left, and the root cause of the time spent, with the option to continue on a new budget or to stop. The budget question is operational, so it needs no contract screen. The human's answer is recorded by the hook and opens a fresh budget; the run then follows the answer. Code Commander also honors any further time, spend, turn, or host-execution budget configured by the repository or runtime.

Operational budgets are operational stops; they never define semantic correctness (§12.9).

# 12. Detailed implementation design

This section explains how to implement the architecture while leaving non-essential code structure to the implementer.

## 12.1 Code Commander entrypoint

Create one canonical Code Commander runtime entrypoint that recognizes a natural-language implementation request containing or resolving to an authoritative development contract.

The entrypoint must:

1. resolve the exact contract;
2. establish the logical run;
3. load current project state;
4. enter convergence;
5. continue through the state model until `COMPLETE` or a truthful blocker.

There must not be parallel legacy completion paths with different semantics.

The entrypoint is the Code Commander skill running in the main conversation, not a forked or background skill. Each host has its own skill (Appendix A), and each cites this contract directly. No host's skill defers to another host's skill, and a skill holds only procedure and host mechanisms, never a restatement of this contract. It is the only context that may ask the human (CC3-18). A question is written to the run file, and the turn then ends in `HUMAN_DECISION`.

## 12.2 Contract grounding

Contract grounding should use repository/project mechanisms that reliably identify the requested file and its current version.

Grounding must preserve the human-readable semantic sections of the contract.

Do not reduce the contract to regex-extracted uppercase identifiers.

Stable requirement identifiers may be used for traceability when the contract defines them, but they are references to semantics, not the semantics themselves.

Grounding must then create the Semantic Contract Inventory described in Section 3.2. The grounded contract version and inventory remain paired for the logical run; a material contract change invalidates the prior inventory.


Immediately after inventory creation, run the semantic-conflict check before any implementation unit is selected. Conflict detection should compare the actual required outcomes and allowed states, not just textual similarity.

## 12.3 Convergence adapter

Implement a convergence adapter that faithfully provides the Spec Kit-style function needed by Code Commander.

Input:

- authoritative contract;
- Semantic Contract Inventory;
- current implementation state;
- relevant plan/task artifacts only when the authoritative contract explicitly makes them part of intent.

Output:

- `MISSING`, `PARTIAL`, `CONTRADICTS`, and `UNREQUESTED` findings;
- plain-language explanation;
- source reference into the contract;
- implementation evidence supporting the finding.

The adapter must not declare behavioral truth merely from structural presence.

As in Spec Kit `converge`, a finding is identified by its source reference and gap type. Each pass re-assesses every inventory entry and every earlier finding against the current code, and appends a numbered convergence round to the run file; it never renumbers earlier rounds. No separate semantic deduplication step exists.

The adapter must not create authoritative `tasks.md` state or invoke `/speckit.implement`. Any internal work queue remains subordinate to the contract and Code Commander's orchestration.

## 12.4 Work-frontier selection

When multiple gaps remain, Code Commander selects the smallest useful independently verifiable unit that advances contract completion.

Selection should favor:

- dependency-ready work;
- meaningful behavioral boundaries;
- units that can be verified immediately after implementation.

Selection must not become an implementation plan that dictates production architecture.

## 12.5 `master-coder` handoff

The handoff package should contain:

- the plain-language contract behavior;
- the convergence finding or diagnosed production defect;
- source references;
- relevant non-goals and constraints;
- the behavioral claim that will verify the result.

`master-coder` decides the production design.

The handoff is delivered to the implementer agent (§11.1) in the foreground. It names the claim by its inventory source reference on its own line, so the per-claim repair-round cap (§11.8) can count repair handoffs.

After `master-coder` completes the bounded unit, Code Commander immediately enters focused behavioral verification.

## 12.6 Behavioral-verification map

The map follows pstack `create-verification-skill`: a project verification skill with Launch, Doctor, Drive, Evidence and Cleanup sections, and one feature file per behavior. Each feature file names the contract source reference it proves, how to reach the behavior, and "Driving" bullets that pair one exact command with its observable result. The map must answer:

- what behavior is being proved;
- which contract behavior it protects;
- how the real system is entered or driven;
- what observable proves success;
- what execution/evidence is produced.

Prefer executable drivers and direct observables.

Examples:

- CLI behavior → run the real CLI and assert observable result;
- API behavior → call the real API surface and inspect response/state;
- persistence behavior → perform the real write path and read the resulting state;
- routing behavior → drive the real routing input and observe the selected outcome;
- integrated workflow → execute the actual flow or the closest faithful isolated equivalent.

A test that only imports the target, compares filenames, asserts that test names exist, or exits green without exercising the behavior is not sufficient behavioral proof.

For each mapped behavior, establish the expected observable from the contract or existing accepted evidence before the implementation result is used to judge success. A later harness repair may alter the driver, fixture, instrumentation, or observation mechanism, but not the expected contract outcome.


Persist that initial expected outcome as the Expectation Baseline in the append-only expectation log (§3.6), so the final completion audit can compare the original expectation with the current Driving bullet.

## 12.7 Focused verification runner

After a bounded production change, determine which mapped behaviors can be affected.

Run those behaviors immediately.

As in pstack, run the map's Doctor check before the first drive and after any failed drive. A failed Doctor check makes the result `INCONCLUSIVE`, never `FAILED`.

Return exactly one evidence-backed state for each required claim:

- `VERIFIED`;
- `FAILED`;
- `INCONCLUSIVE`.

Do not accept caller-supplied success without evidence from the verification execution.

For replacement/replica contracts, the runner must additionally establish that the required target executed for the behavior under proof; import or path presence outside the proof window is insufficient.

## 12.8 Failed-proof diagnosis

Integrate `diagnose-failed-proof` as defined in §3.7, as a diagnosis-only capability. Code Commander invokes it by name after a `FAILED` proof, never by automatic triggering. The run checks at start that the project skill is present; a missing skill is a `BLOCKED` environment cause.

It should:

1. reproduce the failing claim when feasible;
2. collect the smallest useful runtime evidence;
3. distinguish product failure from verifier failure;
4. identify the causal boundary;
5. return a typed diagnosis;
6. recommend the correct repair owner.

For production defects, the diagnosis becomes input to `master-coder`.

For verifier defects, the verification capability is repaired.

For semantic ambiguity, the human is asked.

For inaccessible environments, the run becomes truthfully blocked or remains inconclusive.

Diagnostic instrumentation must not silently become permanent production behavior.

Mutating diagnostic experiments run only in an exact copy of the current working tree (§7.5) and are discarded after diagnosis. Without such a copy, diagnosis edits nothing (§3.7).

## 12.9 No-progress detection

The workflow should track whether repeated attempts are producing material progress.

Examples of progress:

- a previously failing observable changes in the predicted causal direction;
- diagnosis becomes more specific;
- a verifier defect is eliminated;
- an environment blocker is removed;
- the same behavioral claim becomes verified.

Repeated speculative code changes with the same unexplained failure are not progress.

A successful local repair is also not sufficient evidence of progress when it predictably reopens another previously verified obligation. In that pattern, Code Commander must test semantic compatibility between the obligations rather than continuing the repair cycle.

When repeated attempts fail to produce one of those evidence-based progress signals, stop autonomous repair and surface the blocker with the evidence collected.

The correctness stop condition is evidence-based non-progress, judged by the signals above. The mandatory operational budgets of §11.8 are a mechanical backstop; reaching one is reported as an operational stop, not as a finding that the product or proof is wrong.

## 12.10 Coverage reconciliation

Before the final full verification pass, compare the contract's behaviors that require executable evidence with the verification map.

The comparison must be semantic.

Do not recreate the old keyword-matching problem.

A valid mapping should be explainable in plain language:

> “This verification entry proves this contract behavior because it drives X and observes Y, which is exactly the required outcome.”

When that relationship cannot be justified, coverage is not complete.

The final completion auditor independently checks both directions: that the Semantic Contract Inventory did not omit a material contract behavior, and that every inventory item requiring executable proof has a valid verification route.

## 12.11 Final verification and completion predicate

Run the full required behavioral map on the final state.

Then evaluate completion:

```text
COMPLETE =
    convergence has no unresolved gap
    AND executable behavioral coverage is complete
    AND full behavioral verification is VERIFIED
    AND the proof applies to the current final production state
    AND the fresh completion auditor ACCEPTS the final claim
    AND no unresolved blocker exists
```

Any material production change after the full pass makes the affected final proof stale and sends the workflow back through the appropriate loop.


`COMPLETE` is a Code Commander statement about this contract's implementation and verification state. It does not, by itself, claim that a pull request has been merged, deployed, approved by an external review system, or accepted by any separate repository process that may exist.


## 12.12 Fresh completion audit

Implement one logical fresh read-only audit used only at the final completion gate and again after any material change that invalidates that gate.

For ordinary contracts, one fresh auditor may perform the complete audit.

For large contracts, partition the audit by Semantic Contract Inventory section or coherent behavior group so each fresh context can inspect its assigned material without context overload. Partitioning must cover every inventory item exactly or explicitly overlap for cross-cutting invariants; no item may be silently dropped.

Each auditor receives only the material needed for its assigned scope plus the shared global invariants:

- the exact grounded contract or relevant contract sections;
- assigned Semantic Contract Inventory entries;
- the current implementation evidence relevant to those entries;
- the final convergence findings for that scope;
- the current behavioral-verification map entries;
- the persisted Expectation Baselines;
- the final behavioral evidence.

Auditor inputs are repository files: the contract, the run file, the verification map, the expectation log, the verification ledger, and the implementation and proof source they need. A narrative written by the implementer is not an input. Each auditor re-executes the current proof commands within its scope (§11.7) and ends with one verdict line naming its partition and `ACCEPTED`, `REJECTED` or `INCONCLUSIVE`. A hook records that verdict in the verification ledger with the state key, and aggregation is mechanical.

Auditors must not receive the implementer's private reasoning as authority and must not write production code.

Each auditor checks:

1. whether its inventory scope omits a material contract behavior;
2. whether convergence plausibly left any material gap in that scope;
3. whether every required executable behavior has a valid behavioral route;
4. whether the final evidence corresponds to those routes and the current state;
5. whether any completion claim depends on a weakened expectation, stale proof, or structural proxy;
6. whether any unresolved semantic conflict remains.

Each partition returns `ACCEPTED`, `REJECTED`, or `INCONCLUSIVE`.

The logical completion audit is:
- `REJECTED` if any required partition is `REJECTED`;
- `INCONCLUSIVE` if none reject but any required partition is `INCONCLUSIVE`;
- `ACCEPTED` only if every required partition is `ACCEPTED`.

If the audit cannot be run, Code Commander may truthfully report local implementation/verification status, but final `COMPLETE` is unavailable.

## 12.13 Run persistence

Persist semantic state, not merely chat history.

The persisted record should allow a resumed Code Commander to determine:

- which contract it is executing;
- which completion gaps remain;
- whether a bounded unit is in progress;
- which behavioral claims are current;
- which evidence has become stale;
- whether the run is waiting for a human or external dependency.

Do not require the user to reconstruct the workflow manually after restart.

## 12.14 User-visible completion report

On success, keep the report concise.

It should state:

- contract executed;
- convergence result;
- final behavioral-verification result;
- final independent completion-audit result;
- whether any non-blocking issues remain.

Do not expose internal framework choreography unless the user asks.

On blocker, report:

- what is blocked;
- why;
- what evidence establishes the blocker;
- the smallest human decision or external action needed.

---

# 13. Implementation sequence

The implementation should be staged so each stage can be independently tested.

## Stage 1 — Remove competing legacy semantics

Identify and remove or disable any Code Commander runtime behavior that:

- performs heuristic requirement-token extraction as completion authority;
- accepts keyword/path proximity as behavioral proof;
- accepts caller-supplied proof success without execution evidence;
- treats import/path identity as sufficient behavioral execution;
- uses a completion terminal state inconsistent with this contract;
- bypasses `master-coder` for production edits.

Do not preserve legacy machinery merely because it already exists.

Preserve it only when it directly implements a requirement in this contract.

## Stage 2 — Implement grounding, semantic inventory, and convergence

Implement exact contract grounding, Semantic Contract Inventory generation, the early semantic-conflict check, the Spec Kit-style convergence adapter, deduplicated findings, and bounded work-frontier selection. Do not introduce `tasks.md` or `/speckit.implement` as authorities.

Acceptance target:

> A seeded contract gap is found, explained from source intent, and routed to one bounded `master-coder` unit.

## Stage 3 — Implement focused behavioral verification

Implement the project-local verification map and focused runner.

Acceptance target:

> A real changed behavior can become `VERIFIED`, while a green process that never exercises the behavior cannot.

## Stage 4 — Implement failed-proof diagnosis

Integrate `diagnose-failed-proof` and typed repair routing.

Acceptance target:

> A seeded production failure routes to `master-coder`; a seeded verifier failure does not.

## Stage 5 — Implement the outer return loop

After successful focused verification, rerun convergence automatically.

Acceptance target:

> The run repeatedly removes contract gaps without user re-prompting.

## Stage 6 — Implement proof-capability handling

Add `INCONCLUSIVE`, environment/access handling, and proof-capability repair.

Acceptance target:

> Missing proof capability cannot be mistaken for product failure or success.

## Stage 7 — Implement coverage reconciliation, final full verification, and independent acceptance

Add semantic contract-to-verification coverage reconciliation, the final full behavioral pass, Expectation Baseline comparison, and the fresh read-only completion audit with adaptive partitioning for large contracts.

Acceptance target:

> A missing verification-map entry blocks completion, and a final integration regression returns the run through repair and re-convergence.

## Stage 8 — End-to-end conformance

Run the mandatory acceptance scenarios from Section 10 against the complete workflow.

The implementation is ready only when no critical semantic, authority, loop, or verification defect remains.

---

# 14. Human Reconstruction Test target

An independent engineer reading only this contract should reconstruct the following model:

1. Code Commander is a thin run owner, not a coder or verifier.
2. The development contract defines required behavior.
3. Spec Kit-style convergence owns "what remains incomplete."
4. `master-coder` owns all production implementation.
5. pstack-style verification owns "does the real behavior work?"
6. `diagnose-failed-proof` owns "why did real proof fail?"
7. Focused verification follows each material implementation unit.
8. Failed proof enters diagnosis; missing proof enters proof-capability handling.
9. Successful repairs return outward to convergence.
10. Final completion requires both clean convergence and full current behavioral proof.
11. No structural proxy, checklist, or agent assertion may substitute for that evidence.
12. The user normally operates the whole system with one natural-language request.
13. A stable semantic inventory anchors what the grounded contract requires.
14. A verifier may not weaken an expected result after failure.
15. Final `COMPLETE` requires a fresh read-only independent completion audit.
16. Spec Kit is adapted for convergence only; it does not become a second implementation workflow.
17. Mutually incompatible obligations are surfaced before they can create repair oscillation.
18. The original expected observable survives verifier changes and remains auditable.
19. Large final audits may be partitioned for context scalability without weakening the all-or-nothing acceptance rule.
20. `COMPLETE` describes Code Commander contract completion, not merge/deployment status.

Any independent reconstruction that materially changes those points indicates a contract defect.

---

# 15. Critical audit gates

The contract and its implementation are blocked if any of these are true.

## Semantic completeness

- A competent engineer cannot explain the loops without relying on requirement IDs.
- The distinction between convergence and behavioral verification is unclear.
- The distinction between `FAILED` and `INCONCLUSIVE` is unclear.
- Ownership of production implementation is ambiguous.

## Authority separation

- Code Commander writes material production code.
- Convergence declares runtime behavioral truth.
- Behavioral verification silently changes contract semantics.
- Diagnosis becomes a competing production implementation authority.
- The final completion auditor writes production code or becomes a new product-specification authority.

## Completion integrity

- `CONVERGED` alone can produce `COMPLETE`.
- Full behavioral verification can omit a required executable contract behavior silently.
- Stale proof can survive a relevant production change.
- A task/checklist status can substitute for behavior.
- A failed behavioral expectation can be weakened by verifier repair.
- The final `COMPLETE` claim can be accepted solely by the coordinating implementation context.
- The original expected observable can be overwritten so completely that the final audit cannot tell it was weakened.

## Loop integrity

- Failed proof can trigger blind production repair without diagnosis.
- Successful debugging can bypass convergence.
- Final repair can bypass final full verification.
- Autonomous repair can continue indefinitely without meaningful progress.
- Two incompatible contract obligations can drive alternating repairs without a semantic-conflict escalation.
- A large completion audit can silently sample only part of the Semantic Contract Inventory.

## Prompting UX

- Routine framework commands are required from the user.
- The user must manually choose between convergence, debugging, or verification.
- The implementation claims guaranteed hands-off continuation without validating a supported host continuation carrier or persisted resume path.

Dismiss non-critical stylistic issues once these critical gates pass.

---

# 16. Research-alignment notes

This architecture intentionally adopts a narrow capability from each external project rather than combining their full workflows.

## GitHub Spec Kit alignment

The convergence portion follows the Spec Kit pattern of repeatedly comparing intended work with current implementation and classifying remaining work rather than treating task completion as proof.

The contract does not adopt Spec Kit's complete specification/planning command chain because an authoritative development contract already exists upstream. The integration is therefore explicitly an adapter: it borrows convergence semantics and intent-inventory discipline without making Spec Kit `tasks.md` or `/speckit.implement` authoritative.

## pstack alignment

The behavioral portion follows pstack's emphasis on:

- real-artifact and real-surface verification;
- behavior over implementation proxies;
- small verifiable units;
- explicit verification maps;
- reproduction and root-cause diagnosis before repair;
- rerunning meaningful proof after changes;
- final broad verification rather than relying only on local checks.

## Hybrid boundary

The architecture deliberately keeps:

```text
Spec Kit-style convergence = completeness
master-coder               = implementation
pstack-style verification  = behavioral correctness
diagnose-failed-proof       = causal diagnosis
Code Commander              = orchestration
```

The systems are complementary only as long as those authority boundaries remain intact.

---

# 17. Definition of done for the Code Commander v3.2 implementation

The Code Commander v3.2 implementation is complete only when all of the following are demonstrated:

- [ ] A user can start the workflow with one natural-language contract implementation request.
- [ ] The exact contract is grounded without reducing its semantics to token extraction.
- [ ] A Semantic Contract Inventory captures every material implementation/acceptance behavior with source references.
- [ ] The inventory receives an early semantic-conflict check before implementation begins.
- [ ] Convergence can identify and explain missing, partial, contradictory, and unrequested work.
- [ ] One bounded unresolved gap can be routed to `master-coder`.
- [ ] All material production changes go through `master-coder`.
- [ ] Focused behavioral verification runs after material production changes.
- [ ] Real behavioral evidence is distinguished from proxy evidence.
- [ ] Expected observables are derived from authoritative semantics before implementation results are judged and cannot be weakened after failure without semantic authority.
- [ ] The original expected observable is persisted as an Expectation Baseline and remains available to the final audit.
- [ ] `VERIFIED`, `FAILED`, and `INCONCLUSIVE` are evidence-distinct states.
- [ ] Failed proof enters diagnosis before production repair.
- [ ] Verifier defects can be repaired without unnecessary production changes.
- [ ] Production repairs rerun the same behavioral claim.
- [ ] Successful repairs return to convergence.
- [ ] Missing proof capability cannot become false success or false product failure.
- [ ] Contract-required executable behaviors cannot disappear from the verification map silently.
- [ ] Final full behavioral verification runs against the exact final state.
- [ ] Relevant production changes invalidate affected proof.
- [ ] `COMPLETE` requires current clean convergence, current full behavioral verification, and fresh independent completion acceptance.
- [ ] Large-contract completion audits can partition across fresh read-only contexts without dropping inventory coverage.
- [ ] Genuine semantic ambiguity produces a compact human decision request.
- [ ] Non-progressing autonomous repair terminates truthfully based on evidence-based lack of progress, with the hook-enforced backstops of §11.8.
- [ ] Reciprocal re-opening of already verified obligations triggers semantic compatibility analysis instead of endless repair cycling.
- [ ] The mandatory per-claim repair-round cap and session budget are enforced by hooks and pause the run with an operational question to the human (budget or repair-cap), without making either a correctness requirement.
- [ ] Mutating diagnosis runs only in an exact, discarded working-tree copy; otherwise diagnosis edits nothing.
- [ ] Replacement/replica contracts prove execution of the required target and baseline the pinned source when parity is part of the contract.
- [ ] Spec Kit convergence is integrated through an adapter only; no competing Spec Kit implementation path becomes authoritative.
- [ ] The workflow can resume the same logical run without the user reconstructing internal state.
- [ ] Independent reconstruction preserves the semantic model in Section 2.
- [ ] No critical semantic, authority, completion, loop, or verification defect remains.
- [ ] Remaining findings, if any, are non-blocking stylistic or editorial issues.

---

# 18. Final governing rule

Code Commander v3.2 should be simpler than the systems it coordinates.

It must not become another specification framework, another coding methodology, another test framework, or another debugging authority.

Its job is to keep the workflow moving through the correct specialist at the correct time until both statements are true:

> **Everything required by the contract is implemented.**

and

> **The required real behaviors work in the final implementation.**

and one logical fresh read-only completion audit—partitioned across fresh read-only auditors when necessary for context scale—independently confirms that those claims are supported by the contract, implementation, and current evidence.

Only then is the contract complete.

---

# Appendix A. Host mechanism map

Each row names the host mechanism that realises a control in this contract. The Claude Code column was checked against Claude Code 2.1.293 by probe or official documentation; the Cursor column cites the Cursor factory contract or is marked `UNVERIFIED`. A mechanism marked `UNVERIFIED` must pass an installation probe before a run relies on it. In Claude Code the run-start probe is the `start` row the hook writes to the verification ledger; without it the run stops before any work. Where a row says project-level hook, the same hook registered in user-level settings serves equally.

| Control | Clause | Claude Code | Cursor |
|---|---|---|---|
| Entry point in the main conversation | §12.1, CC3-01 | `.claude/skills/code-commander/SKILL.md`, citing this contract directly; not forked (`context: fork` runs without conversation history) | `.cursor/skills/code-commander/SKILL.md`, citing this contract directly |
| Production writer | §11.1, CC3-05 | Implementer subagent that invokes `master-coder` through the Skill tool; the optional `master-coder` entry gate, when installed, denies governed edits (Python files only) by any context that has not entered it; other production writes rely on the coordinator and proof author keeping §11.1 | Worker invoking `master-coder` (factory §4.3, §7.1); no entry gate. `UNVERIFIED` |
| Proof author | §11.1 | Fresh subagent briefed from the contract and inventory entry | Focused subagent (factory §13). `UNVERIFIED` |
| Failed-proof diagnosis | §3.7, §12.8 | Project skill `diagnose-failed-proof` (copied `systematic-debugging` Phases 1–3), invoked by name | Cursor Skill of the same name. `UNVERIFIED` |
| Diagnosis copy | §3.7, §7.5, CC3-24 | Copy of the working tree outside the checkout; a worktree from a branch or HEAD does not qualify (probe: worktrees omit uncommitted edits) | Isolated project copy (factory §13.3). `UNVERIFIED` that it includes uncommitted edits |
| Auditor that writes nothing | §11.7, CC3-22 | Subagent `tools` allowlist without Write, Edit, NotebookEdit or Agent (probe: allowlist holds under bypass mode) | Read-only subagent mode (factory §13, §14.6) |
| Auditor command allowlist | §11.7 | PreToolUse hook in the auditor's frontmatter plus a project-level hook keyed on agent type. Observed 2026-10-08 on 2.1.293 in a headless run: the frontmatter hook did not fire; the project-level hook denied a non-listed command in a live run, so it is the enforcing mechanism | `preToolUse` hook (factory §14.3). `UNVERIFIED` per subagent |
| Audit verdict recording | §11.7, §12.12 | Hook on the auditor's tool result appends to the verification ledger | `postToolUse` hook (factory §14.4). `UNVERIFIED` |
| Stop gate | §11.6 | Project `Stop` command hook reading the run file; does not exit early on `stop_hook_active` (probe: continues while tools are called; host ends after 8 consecutive blocks without tool use) | `stop` hook (factory §14.7). `UNVERIFIED` that it can continue a run |
| Per-claim repair-round cap | §11.8 | PreToolUse hook on repair handoffs to the implementer or proof author, counting the claim's source-reference line | `preToolUse` hook. `UNVERIFIED` |
| Session time or spend budget | §11.8 | PreToolUse hook on every tool call (time per logical run); `--max-budget-usd` in headless runs. Observed live: a spent budget ended the run as `BLOCKED` | `UNVERIFIED` |
| Expectation freeze | §3.6, §11.1, CC3-28 | Append-only expectation log with registered-file blob ids; PreToolUse hook denying Edit/Write on registered proof files (implementer always, proof author without a recorded approval); Bash writes are not covered, so the audit checks the blob ids |
| Human approval recording | §11.1 | `UserPromptSubmit` hook appends the human's message to the verification ledger while the run file shows `HUMAN_DECISION` (event shape captured on 2.1.293) | `UNVERIFIED` | `preToolUse` hook (factory §14.3); shell writes not covered |
| Compaction re-injection | §11.2 | `SessionStart` hook with the `compact` matcher | Always-applied Rule (factory §12.3). `UNVERIFIED` for run state |
| State key | §11.3 | `git add -A` into a temporary `GIT_INDEX_FILE`, then `git write-tree`; changes no ref, stash or working file | Same git commands |
| Competing user-level skills | §3.7 | Project-level PreToolUse hook denying the Skill tool for the competing upstream skills in every context of an active run, coordinator and subagents alike; outside a run they stay available. Replaces the repo-wide `skillOverrides` (Architect ruling 2026-10-19), which also removed them from ordinary sessions. The hook fails open like the other run gates. Observed 2026-10-19 in a live desktop session with a `BLOCKED` probe run active: denied `systematic-debugging` for the coordinator and `test-driven-development` for a subagent | `UNVERIFIED` |
| Run state, expectation log, verification ledger | §11.2, §12.13 | Three files in a git-ignored run directory; ledger after pstack `ledger.tsv` | Same files |
