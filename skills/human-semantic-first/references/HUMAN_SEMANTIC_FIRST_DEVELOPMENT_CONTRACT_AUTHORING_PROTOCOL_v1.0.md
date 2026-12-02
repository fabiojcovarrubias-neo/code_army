# HUMAN-SEMANTIC-FIRST DEVELOPMENT CONTRACT AUTHORING PROTOCOL
**Version:** 1.0  
**Status:** Normative  
**Audience:** Coding agents, requirements agents, reviewers, and human technical leads  
**Purpose:** Define how development contracts must be written, reconstructed, audited, and accepted so that they preserve human intent while remaining precise enough for AI-assisted implementation and verification.

---

## 1. Why this protocol exists

A development contract is not merely a list of instructions for a coding agent.

Its first job is to transmit an accurate mental model of the intended system change. Its second job is to convert that mental model into requirements that can be implemented and verified.

A contract can be technically detailed and still fail at the first job. This happens when the document becomes dominated by requirement IDs, acronyms, exception tables, provenance rules, cross-references, governance mechanics, or compressed terminology. A model may be able to parse each local statement while still reconstructing the wrong global behavior.

This protocol prevents that failure by requiring the contract to be built in this order:

> **Human intent → semantic model → human-readable contract → atomic requirements → verification → implementation**

The order is normative. Formal controls may refine the semantic model, but they must never replace it.

---

## 2. Core principle

### Human-Semantic-First Principle

Every development contract MUST remain independently understandable by a competent engineer who did not participate in its creation.

After reading the contract, that engineer should be able to explain:

1. what the relevant system currently does;
2. what problem exists;
3. why the problem matters;
4. what behavior must change;
5. what behavior must remain unchanged;
6. what is explicitly outside scope;
7. the causal path from input or trigger to expected outcome;
8. important normal, boundary, and failure cases;
9. who or what owns each important decision or output;
10. how success will be demonstrated.

Formal identifiers, schemas, state tables, mutation matrices, acceptance codes, audit procedures, and governance records MAY be added, but they MUST NOT be the only representation of intended behavior.

---

## 3. Mental model for the authoring agent

Think of the contract as having two layers.

### Layer A — Semantic layer

This is the explanation a strong engineer would give another strong engineer at a whiteboard.

It answers:

- What world are we operating in?
- What currently happens?
- What is going wrong?
- What should happen instead?
- Why should it happen that way?
- What must never change accidentally?

### Layer B — Control layer

This converts the semantic layer into things that can be checked.

It contains:

- atomic requirements;
- invariants;
- tests;
- traces;
- mutation targets;
- acceptance evidence;
- implementation constraints;
- audit and governance mechanics.

The control layer exists to protect the semantic layer.

**The control layer MUST NOT redefine the product behavior independently.**

If a control-layer rule cannot be traced to an understandable semantic statement, the contract is incomplete or over-specified.

---

## 4. Authoritative Semantic Model

Before drafting the full contract, the authoring agent MUST create a compact **Authoritative Semantic Model (ASM)**.

The ASM is the reference representation of intent. It is deliberately shorter than the final contract.

It MUST contain, when applicable:

### 4.1 Problem
What observable or architectural problem is being solved?

### 4.2 Current behavior
What does the relevant subsystem do today?

### 4.3 Desired behavior
What should it do after the change?

### 4.4 Must change
Which behaviors are intentionally different?

### 4.5 Must remain unchanged
Which behaviors are protected from regression?

### 4.6 Must never happen
Which outcomes would violate the intended behavior?

### 4.7 Causal mechanism
Why should the proposed behavioral change produce the intended result?

### 4.8 Ownership
Which component or subsystem owns each important decision, state transition, or emitted result?

### 4.9 Critical boundary cases
Which edge, ambiguity, error, or recovery cases define the semantic boundary?

### 4.10 Unknowns
Which material decisions are not established by authoritative evidence?

The authoring agent MUST NOT silently resolve an unknown by inventing a plausible answer.

If a material ambiguity cannot be resolved from authoritative project evidence, it MUST be recorded as unresolved.

---

## 5. Evidence discipline before writing

The authoring agent MUST distinguish three categories of information.

### 5.1 Established
Directly supported by authoritative project evidence.

### 5.2 Derived
A necessary consequence of established information.

Derived conclusions MUST be explainable.

### 5.3 Proposed
A design choice introduced by the authoring agent.

Proposals MUST be labeled as proposals and MUST NOT be presented as pre-existing requirements.

The agent MUST NOT convert:
- an implementation convenience,
- an inferred architectural preference,
- a common software pattern,
- a previous model's suggestion,
- or a missing decision

into a binding requirement without authority.

When source documents conflict, the conflict MUST be surfaced before the contract pretends there is one coherent answer.

### 5.4 Source authority

When several sources disagree, the agent MUST establish or request an authority order rather than choosing the most convenient statement.

A source-authority record SHOULD identify, when applicable:
- governing human decision;
- approved behavioral specification;
- accepted contract or architecture decision;
- executable behavior that is intentionally being preserved;
- tests and traces;
- historical notes or model-generated commentary.

Tests and existing code are evidence of current behavior; they are not automatically evidence of desired behavior.

If the authority order is unknown and the conflict could change required behavior, the contract MUST remain blocked on that semantic decision.

---

## 6. Required structure of a Human-Semantic-First contract

The following order SHOULD be used unless a documented reason requires a variation.

### 6.1 Purpose and intent

Explain the work in ordinary technical prose.

Answer:
- What problem are we solving?
- Why does it matter?
- What does success mean?

Do not start with requirement IDs, implementation instructions, governance rules, schemas, or audit mechanics.

### 6.2 System context and actors

Identify only the components, users, stores, services, or external systems needed to understand the behavior.

For each important actor, explain its role in plain language before introducing internal identifiers.

### 6.3 Current behavioral model

Describe the current system as a causal sequence.

Prefer:

> “When X occurs, component A observes Y, decides Z, and passes the result to B. The current defect occurs because…”

over:

> “A1 → R3 → E7 except under G2.”

The reader should be able to visualize the current system without opening the code.

### 6.4 Desired behavioral model

Describe the target system in the same conceptual vocabulary used for current behavior.

Explicitly identify:
- what changes;
- what remains unchanged;
- what is outside scope.

### 6.5 Why the change works

Explain the causal mechanism.

Do not merely say what will be changed. Explain why that change is expected to solve the stated problem and how it interacts with surrounding behavior.

### 6.6 Concrete scenarios

Include a small set of representative scenarios that expose the semantics.

Where relevant, include:
1. ordinary success;
2. an important boundary case;
3. an ambiguous-input case;
4. a failure or recovery case;
5. a prohibited behavior.

Scenarios illustrate rules. They MUST NOT become the sole definition of those rules.

### 6.7 Behavioral invariants

State truths that must remain valid.

Every invariant MUST correspond to a concept already explained in the semantic sections.

An invariant MUST NOT introduce a new product decision by stealth.

### 6.8 Atomic requirements

Only after the semantic model is clear may the agent translate it into formal requirements.

Each requirement MUST express one principal obligation whenever practical.

Prefer this structure:

> **WHEN** `<trigger or context>`,  
> **THE** `<responsible system/component>`  
> **SHALL** `<observable required behavior>`.

For unconditional requirements:

> **THE** `<responsible system/component>`  
> **SHALL** `<observable required behavior>`.

Requirements SHOULD be:
- necessary;
- unambiguous;
- singular;
- feasible;
- verifiable;
- consistent with the semantic layer.

A requirement that bundles unrelated obligations SHOULD be split.

A requirement that adds speculative detail MUST be rewritten or marked as a proposal.

### 6.9 Acceptance evidence

For each critical requirement, define evidence that could prove or disprove compliance.

Prefer:
- deterministic tests;
- traces;
- state-transition evidence;
- observable outputs;
- invariant checks;
- property tests;
- mutation kills;
- reproducible scenarios.

“Agent says complete” is never acceptance evidence.

A checklist of actions is not a substitute for evidence of behavior.

### 6.10 Implementation constraints

Include constraints only when architecture, compatibility, safety, performance, maintainability, migration strategy, or explicit project policy genuinely requires them.

Do not prescribe implementation merely because one approach is convenient.

### 6.11 Governance and audit mechanics

Place requirement IDs, provenance records, audit packet formats, review procedures, matrices, and other machine-oriented controls after the semantic specification.

These mechanisms MAY strengthen verification.

They MUST NOT become the primary explanation of behavior.

---

## 7. Anti-compression rules

The authoring agent MUST protect meaning from excessive abstraction.

### 7.1 Acronyms

Define an acronym at first use.

Do not require the reader to remember many acronyms when ordinary language would remain clearer.

### 7.2 Internal IDs

Requirement IDs are references, not language.

Do not write primary explanations such as:

> “R17 owns E4 under G2 unless X9 applies.”

Write the behavior in prose and attach IDs secondarily.

### 7.3 Cross-reference chains

A reader SHOULD NOT need to follow a chain of references across multiple sections to discover the meaning of a primary behavior.

Critical semantics MUST be locally understandable.

### 7.4 Tables

Use tables for comparison, indexing, or compact reference.

Do not place the only explanation of a complex causal behavior inside a table.

### 7.5 Symbolic notation

Use notation when it improves precision.

Always explain the semantic meaning in ordinary technical language first.

### 7.6 Invented terminology

Do not create a new named concept merely to compress a sentence.

Create terminology only when:
- the concept recurs;
- it has a stable meaning;
- the name reduces rather than increases cognitive load.

### 7.7 Dense exception language

If a sentence contains multiple nested exceptions, rewrite it as:
1. the default rule;
2. explicit exception conditions;
3. examples of each important boundary.

### 7.8 Layering and document size

Do not solve uncertainty by continually enlarging the main contract.

Keep the semantic narrative compact enough that a reader can hold the important behavioral model in working context.

Move bulky supporting material to clearly labeled appendices when it does not need to be understood simultaneously with the core behavior, for example:
- exhaustive test inventories;
- long evidence logs;
- provenance records;
- generated trace dumps;
- large mutation matrices.

An appendix MAY support a rule, but critical product semantics MUST remain in the main semantic layer.

Avoid duplicating the same rule in several places with slightly different wording. Duplication creates opportunities for semantic divergence.

### 7.9 Stable vocabulary

Use one primary term for one semantic concept.

If the source material contains synonyms, aliases, or historical names, define the preferred term and list aliases once.

Do not alternate terminology in a way that makes one concept appear to be several concepts or several concepts appear to be one.

---

## 8. Traceability without destroying readability

Every formal element MUST trace backward to semantic intent.

At minimum, each critical atomic requirement MUST identify:
- the semantic behavior it protects;
- the acceptance evidence that verifies it.

A lightweight traceability table MAY be used:

| Requirement | Semantic intent | Acceptance evidence |
|---|---|---|
| R-01 | Plain-language behavior | Test/trace/property |

Traceability MUST be one-way protective:

> semantic intent → formal requirement → evidence

A later formal artifact MUST NOT silently change the earlier semantic intent.

If the formalization reveals that the semantic statement is ambiguous, the semantic layer MUST be repaired explicitly.

---

## 9. Ambiguity protocol

The agent MUST distinguish between normal implementation freedom and semantic ambiguity.

### 9.1 Acceptable implementation freedom

Two implementations may differ internally while producing the same required behavior.

This is not a contract defect.

### 9.2 Semantic ambiguity

Two competent engineers could implement materially different externally relevant behavior while both reasonably claiming compliance.

This IS a contract defect unless the variation is intentionally allowed.

For each material ambiguity, record:

- the ambiguous concept;
- interpretation A;
- interpretation B;
- behavioral consequence;
- whether authoritative evidence resolves it;
- required resolution.

The agent MUST NOT hide ambiguity by choosing the interpretation it prefers.

---

## 10. Human Reconstruction Test

The contract MUST pass a Human Reconstruction Test (HRT) before it is considered implementation-ready.

The purpose of the HRT is not to determine whether another LLM can summarize the document.

The purpose is to determine whether the contract successfully transmits the intended behavioral model to an independent reader.

### 10.1 Separation of roles

Use separate roles:

- **Author** — creates the ASM and contract.
- **Reconstructor** — sees only the contract and reconstructs the system.
- **Judge** — compares the reconstruction against the approved ASM.

The author MUST NOT certify its own semantic fidelity.

When tooling permits, use separate model instances or model families.

For high-criticality work, use multiple independent reconstructors.

### 10.2 Reconstructor context

The reconstructor receives:
- the contract;
- the reconstruction instructions.

The reconstructor MUST NOT receive:
- the ASM;
- the expected answers;
- the author's private explanation;
- implementation code;
- previous audit conclusions.

### 10.3 Required reconstruction

The reconstructor MUST independently state:

1. **Problem** — what is being solved and why.
2. **Current behavior** — relevant actors, sequence, state, and failure.
3. **Desired behavior** — target causal sequence.
4. **Changes** — behavior that must change.
5. **Invariants** — behavior that must remain unchanged.
6. **Non-goals** — explicitly excluded behavior.
7. **Ownership** — component responsibility for important decisions and outputs.
8. **Scenarios** — newly generated success, edge, failure/recovery, and prohibited cases.
9. **Counterfactual implementations** — plausible implementations that look partially compliant but violate the actual semantics.
10. **Ambiguities** — places where materially different implementations remain possible.
11. **Acceptance model** — what evidence would demonstrate successful implementation.
12. **Plain-language teach-back** — a concise explanation without requirement IDs or governance acronyms.

The reconstructor MUST mark unsupported details as UNKNOWN or AMBIGUOUS rather than filling them with assumptions.

### 10.4 Implementation-prediction probe

After reconstructing the contract, the reconstructor SHOULD describe the behavioral algorithm or state transitions it would implement without seeing the source code.

The purpose is to detect contracts whose prose sounds consistent while still permitting divergent programs.

For high-criticality changes this probe is REQUIRED.

### 10.5 Context isolation

The reconstruction MUST run in a fresh context that does not contain the authoring discussion or ASM.

Do not reuse a conversation in which the reconstructor has already seen:
- the intended answer;
- prior contract versions;
- reviewer conclusions;
- implementation details that reveal the target behavior.

The HRT measures what the contract communicates by itself. Hidden conversational knowledge invalidates that measurement.

### 10.6 Reconstruction determinism and variance

When the runtime exposes randomness controls, use a low-variance configuration suitable for evaluation.

Even then, do not assume a single run is representative for a high-criticality contract.

Where critical behavior is at stake, repeat reconstruction independently and treat material disagreement as evidence, not noise.

---

## 11. Semantic comparison

The Judge receives:
- the approved ASM;
- the reconstructor output.

The Judge SHOULD NOT need the original contract for the primary fidelity comparison.

This prevents the judge from merely matching wording in the source document.

The Judge compares each authoritative semantic proposition and classifies it as:

- **PRESERVED** — reconstruction retains the intended meaning;
- **DISTORTED** — related concept is present but materially changed;
- **MISSING** — intended concept is absent;
- **CONTRADICTED** — reconstruction asserts incompatible behavior.

The Judge also identifies:

- **INVENTED** — reconstruction contains a material behavioral proposition unsupported by the ASM.

---

## 12. Criticality classes and acceptance

Before HRT evaluation, authoritative semantic propositions MUST be classified.

### 12.1 Critical

A misunderstanding could cause:
- wrong externally visible behavior;
- wrong ownership;
- wrong state transition;
- loss or corruption of data;
- failure of a core invariant;
- unsafe behavior;
- a regression the contract specifically exists to prevent.

Pass condition:
- every critical proposition is PRESERVED;
- zero critical propositions are DISTORTED;
- zero critical propositions are MISSING;
- zero critical propositions are CONTRADICTED;
- zero critical INVENTED propositions are accepted.

### 12.2 Material

A misunderstanding could alter meaningful behavior or acceptance but would not reverse a core architectural or behavioral invariant.

Pass condition:
- no material contradictions;
- any missing or distorted material proposition MUST be repaired or explicitly accepted by the responsible human authority.

### 12.3 Explanatory

Background or rationale whose compression does not change required behavior.

Minor wording loss is acceptable if the behavioral model remains intact.

---

## 13. Reconstruction stability

For high-criticality contracts, one successful reconstruction is insufficient.

Run at least three independent reconstructions when practical, with at least two distinct model families or materially different evaluator configurations.

Compare whether the reconstructors independently agree on:

- actors;
- states;
- triggers;
- ownership;
- transitions;
- outputs;
- invariants;
- boundaries;
- prohibited behavior.

Differences in wording are irrelevant.

Material differences in behavioral models are evidence that the contract is not semantically stable.

Do not average away disagreement.

Investigate it.

### 13.1 Evaluator calibration

The HRT evaluator itself MUST be periodically validated.

Maintain a small calibration set containing:
- contracts known to be semantically clear;
- contracts with seeded ambiguity;
- contracts with a seeded contradiction;
- contracts with a missing critical invariant;
- contracts with an unsupported invented requirement.

Before relying on a new judge model, prompt, or major evaluator version for high-criticality work, verify that it detects the seeded defects and does not reject the known-clear controls without evidence.

A judge that cannot reliably distinguish these cases MUST NOT be treated as an acceptance authority.

### 13.2 Judge independence

Prefer a judge model that did not author the contract.

When practical:
- use a different model family;
- randomize the order of proposition checks where order could bias judgment;
- hide author/model identity;
- do not tell the judge that the contract is expected to pass.

### 13.3 Disagreement rule

If qualified judges materially disagree about a critical proposition:
- do not vote the issue away;
- inspect the underlying semantic statement;
- repair the contract or ASM until the disagreement is explainable and resolved.

Consensus is useful evidence but is not proof of correctness.

### 13.4 Human escalation

An LLM-based HRT is a scalable semantic transmission test, not a replacement for human authority.

Escalate to the responsible human when:
- the ASM itself is disputed;
- source authority conflicts;
- a critical ambiguity represents a product or architecture decision;
- calibrated judges continue to disagree;
- the repair would change intended behavior rather than merely clarify it.

---

## 14. Quantitative diagnostics

Metrics MAY support the decision, but they MUST NOT replace critical proposition checks.

### 14.1 Semantic Reconstruction Fidelity

Let the ASM contain propositions \(g_1 \ldots g_n\), each with criticality weight \(w_i\).

\[
SRF =
\frac{\sum_i w_i \cdot preserved(g_i)}
{\sum_i w_i}
\]

Use SRF diagnostically.

A high SRF does not override a critical contradiction.

### 14.2 Semantic Contradiction Rate

\[
SCR =
\frac{\text{contradicted ASM propositions}}
{\text{ASM propositions}}
\]

Critical SCR MUST equal zero.

### 14.3 Semantic Invention Rate

\[
SIR =
\frac{\text{unsupported material reconstructed propositions}}
{\text{material reconstructed propositions}}
\]

Any critical invention blocks acceptance.

### 14.4 Reconstruction disagreement

Record material disagreements across independent reconstructors.

Do not collapse them into a mean score.

---

## 15. Required audit passes before acceptance

The final contract MUST be audited from three distinct perspectives.

### Audit A — Semantic completeness

Ask:

- Can the reader reconstruct current and desired behavior?
- Is the causal mechanism understandable?
- Are changes, invariants, and non-goals explicit?
- Are ownership boundaries clear?
- Are important edge and failure cases present?
- Are unknowns visible rather than silently guessed?

### Audit B — Requirements quality

Ask:

- Is every critical obligation necessary?
- Is each requirement singular enough to test?
- Is it unambiguous in context?
- Is it verifiable?
- Does any requirement add unsupported behavior?
- Do requirements conflict?
- Does every critical requirement trace to semantic intent?

### Audit C — Agent execution and verification

Ask:

- Could a coding agent know what behavior to implement?
- Could it distinguish mandatory behavior from implementation freedom?
- Is required evidence observable?
- Can the agent falsely claim completion without producing evidence?
- Do tests or traces actually discriminate correct from superficially plausible behavior?
- Are implementation constraints truly necessary?

The audits SHOULD be performed independently when the tooling permits.

A single authoring pass followed by self-approval is insufficient for high-criticality contracts.

---

## 16. Repair loop

If an audit or HRT finds a defect, repair the earliest layer where the defect originates.

### If intent is unclear:
Repair the ASM.

### If intent is clear but the contract transmits it poorly:
Repair the semantic prose.

### If semantics are clear but requirements are weak:
Repair the atomic requirements.

### If requirements are sound but evidence is inadequate:
Repair the acceptance design.

Do NOT patch a semantic defect only by adding more audit machinery.

After a material semantic repair, rerun the affected HRT and downstream traceability checks.

Stop the loop when:
- no critical semantic defects remain;
- no critical requirements defect remains;
- no critical verification gap remains;
- remaining issues are genuinely non-blocking editorial improvements.

---

## 17. Prohibited failure modes

A contract MUST NOT be accepted if it exhibits any of the following.

### 17.1 Formalism-first specification

The reader encounters IDs, rules, matrices, or governance constructs before understanding the behavior.

### 17.2 Verification layer as communication layer

Tests, mutation rules, audit packet fields, or evidence tables are expected to explain the product behavior.

### 17.3 Local correctness without global coherence

Individual clauses look valid, but their interaction does not form one clear system model.

### 17.4 Hidden design invention

The agent fills a missing decision with a plausible implementation and writes it as a requirement.

### 17.5 Acronym dependency

Primary behavior cannot be explained without decoding project-specific acronyms.

### 17.6 Cross-reference dependency

Critical behavior is only discoverable by resolving a chain of references.

### 17.7 Example overfitting

Examples define the behavior more strongly than the general rule, encouraging an implementation that passes examples but violates intent elsewhere.

### 17.8 Checklist acceptance

Completion is accepted because the agent reports that required steps were performed.

### 17.9 Self-certified reconstruction

The authoring model summarizes its own contract and declares it understandable.

### 17.10 Score masking

A high average quality or readability score is used to ignore a critical semantic contradiction.

### 17.11 Over-specification

The contract dictates unnecessary implementation details and thereby reduces safe implementation freedom.

### 17.12 Specification bloat

Additional rules are added merely to appear rigorous, even though they increase cognitive load without protecting behavior.

---

## 18. Example of preferred transformation

### Weak form

> `RC2_FIX3_EMISSION_OWNERSHIP`: authoritative emitter SHALL preserve AS2-compatible presentation binding where `producer_identity_valid=True`, except under DCA-owned exclusion semantics satisfying two-axis applicability.

This may be formally precise to insiders while remaining hard to reconstruct.

### Human-Semantic-First form

**Intent**

When the system generates a clarification that should be shown to the user, exactly one component must remain responsible for ensuring that it reaches presentation.

**Current failure**

A clarification can be generated correctly but disappear before presentation when ownership changes between processing stages.

**Desired behavior**

If the component that generated the clarification remains the legitimate owner of that output, the clarification must reach the user unchanged. Another component may suppress it only when the explicitly defined exclusion conditions actually apply.

**Prohibited behavior**

A valid clarification must not disappear merely because control passed through another subsystem.

**Atomic requirement**

WHEN a valid clarification has been generated and its producer remains the authoritative emitter,  
THE presentation path  
SHALL deliver that clarification unless an explicitly defined exclusion condition is satisfied.

Only after this semantic explanation should internal IDs and subsystem-specific terms be attached.

---

## 19. Default reconstruction prompt

Use the following prompt for the independent reconstructor.

### HUMAN RECONSTRUCTION TEST — INDEPENDENT READER

You are an independent senior software engineer encountering this development contract for the first time.

Your task is NOT to summarize the document.

Your task is to reconstruct the behavioral model of the system solely from information contained in the contract.

Do not assume access to the author's intentions, previous conversations, source code, external documentation, or implicit project conventions.

Do not fill gaps with what you believe the system probably does.

When the document does not uniquely determine something important, mark it UNKNOWN or AMBIGUOUS.

Reconstruct:

1. the problem being solved and why it matters;
2. the current system behavior;
3. the desired system behavior;
4. behavior that must change;
5. behavior that must remain unchanged;
6. explicit non-goals;
7. ownership of important decisions and outputs;
8. one new ordinary success scenario;
9. one new important edge case;
10. one new failure or recovery scenario;
11. one new prohibited-behavior scenario;
12. at least three plausible implementations that could superficially appear compliant while violating the intended behavior;
13. every place where two competent engineers could reasonably implement materially different behavior;
14. the evidence you believe should demonstrate success;
15. the behavioral algorithm or state transitions you would implement;
16. a final plain-language teach-back without internal requirement IDs or governance acronyms.

For each ambiguity, provide:
- interpretation A;
- interpretation B;
- behavioral consequence;
- severity: CRITICAL, MATERIAL, or MINOR.

Your reconstruction must represent what the contract actually communicates, not what you think the author probably intended.

---

## 20. Default semantic judge prompt

Use the following prompt after reconstruction.

### HUMAN RECONSTRUCTION TEST — SEMANTIC JUDGE

You receive:

A. an Authoritative Semantic Model approved as the intended behavior;  
B. an independent reconstruction produced from the development contract.

Do not judge writing style.

Determine whether the contract successfully transmitted the intended behavioral model.

For each proposition in the Authoritative Semantic Model:

1. classify its criticality as provided;
2. classify the reconstruction as:
   - PRESERVED;
   - DISTORTED;
   - MISSING;
   - CONTRADICTED;
3. explain the smallest material semantic difference, if any.

Then identify every material proposition in the reconstruction that is unsupported by the Authoritative Semantic Model and classify it as INVENTED.

Finally report:

- critical contradictions;
- critical omissions;
- critical distortions;
- critical inventions;
- material disagreements;
- whether independent implementation based on the reconstruction would be behaviorally equivalent to the ASM.

PASS is permitted only when all critical propositions are preserved and no critical invented behavior remains.

Do not compensate for a critical failure with an average score.

---

## 21. Coding-agent operating procedure

When instructed to create or revise a development contract, the coding agent MUST follow this sequence:

1. Gather authoritative evidence.
2. Identify contradictions and unknowns.
3. Draft or update the ASM.
4. Write the semantic layer.
5. Add representative scenarios.
6. Define invariants.
7. Translate semantics into atomic requirements.
8. Define acceptance evidence.
9. Add only necessary implementation constraints.
10. Add traceability and governance controls.
11. Run semantic-completeness audit.
12. Run requirements-quality audit.
13. Run agent-execution/verification audit.
14. Run independent HRT reconstruction.
15. Compare reconstruction against ASM.
16. Repair the earliest defective layer.
17. Repeat affected checks.
18. Declare implementation-ready only when blocking defects are absent.

The agent MUST preserve already validated sections when a revision request explicitly limits the scope of changes.

The agent MUST NOT append corrections at the bottom if the correction logically belongs inside an existing section, unless the governing process explicitly requires an amendment log.

---

## 22. Definition of done

A Human-Semantic-First development contract is implementation-ready only when all of the following are true:

- [ ] The ASM exists and represents the approved intent.
- [ ] Current behavior is understandable.
- [ ] Desired behavior is understandable.
- [ ] The causal mechanism is explained.
- [ ] Changes are explicit.
- [ ] Invariants are explicit.
- [ ] Non-goals are explicit.
- [ ] Critical ownership is explicit.
- [ ] Important boundary and failure cases are represented.
- [ ] Material unknowns are surfaced rather than guessed.
- [ ] Critical requirements are atomic enough to verify.
- [ ] Critical requirements trace to semantic intent.
- [ ] Critical requirements have observable acceptance evidence.
- [ ] Implementation constraints are justified.
- [ ] Governance machinery does not carry unique product semantics.
- [ ] Independent reconstruction preserves every critical semantic proposition.
- [ ] No critical contradictions remain.
- [ ] No critical semantic inventions remain.
- [ ] High-criticality work has stable reconstruction across independent readers.
- [ ] Audit findings contain no critical semantic, requirements, or verification gap.
- [ ] Remaining issues are non-blocking editorial or stylistic improvements.

---

## 23. Research basis

This protocol incorporates findings from recent requirements-engineering and LLM-evaluation research, especially the following themes:

1. **Requirement quality is multidimensional.** Unambiguity, verifiability, and singularity are useful local properties, but context is required for broader correctness and completeness.
   - *From issue titles to requirements: an empirical study of large language models and prompt engineering strategies*, Requirements Engineering, 2026. DOI: 10.1007/s00766-026-00462-z.

2. **More elaborate prompting can create tradeoffs.** Additional detail may improve one quality property while harming another, including singularity; apparent rigor therefore should not be equated with better requirements.
   - Same study above.

3. **Formalization remains error-prone at semantic boundaries.** Recent work translating natural-language requirements to temporal logic reports residual errors in quantifier selection, temporal granularity, and multi-clause scoping, supporting human-in-the-loop checks for high-assurance use.
   - *Automatic translation of natural language requirements into CTL specifications using Large Language Models: A multi-approach evaluation*, Journal of Systems and Software, 2026.

4. **LLM conformance judgments can systematically overcorrect.** LLM reviewers can incorrectly report violations of correct implementations, so a contract must not rely on a model's unsupported compliance assertion.
   - Jin & Chen, *Are LLMs reliable code reviewers? systematic overcorrection in requirement conformance judgement*, Automated Software Engineering, 2026. DOI: 10.1007/s10515-026-00638-5.

5. **LLM judges have systematic biases and require calibrated evaluation design.** Recent surveys emphasize length, position, self-preference, reproducibility, uncertainty, and the value of ensembles or multi-agent evaluation.
   - Nadăş, *Large language models as judges: recent advances in LLM-based evaluation, critique, preference modeling, and feedback for text and code*, Artificial Intelligence Review, 2026. DOI: 10.1007/s10462-026-11652-0.

6. **Detailed judge instructions alone do not guarantee construct fidelity.** Evaluation prompts should therefore use explicit propositions and observable classifications rather than vague global scores.
   - Murugadoss et al., *Evaluating the Evaluator: Measuring LLMs' Adherence to Task Evaluation Instructions*, AAAI 2025. DOI: 10.1609/aaai.v39i18.34157.

7. **Complex multi-requirement software tasks benefit from dependency-aware evaluation.** Interactive evaluation research models requirements as dependency graphs and reveals weaknesses missed by static benchmarks.
   - Rontogiannis et al., *Interactive Evaluation of Large Language Models for Multi-Requirement Software Engineering Tasks*, AAAI 2026. DOI: 10.1609/aaai.v40i39.40564.

8. **Ambiguous requirements measurably degrade code generation and can yield divergent implementations.** The effect persists even for advanced models, supporting explicit ambiguity detection rather than assuming the coding agent will resolve the intended meaning.
   - Yang et al., *Assessing the Impact of Requirement Ambiguity on LLM-based Function-Level Code Generation*, 2026, arXiv:2604.21505.

9. **Structured context before execution improves software-agent task formulation.** Recent work on contextual problem-statement enhancement supports separating task-semantic preparation from implementation execution.
   - Suri et al., *CodeScout: Contextual Problem Statement Enhancement for Software Agents*, Findings of ACL 2026. DOI: 10.18653/v1/2026.findings-acl.2032.

10. **Long-horizon agent context can suffer context explosion and semantic drift.** Stable task semantics should be protected from noisy historical context and unnecessary accumulation.
   - Liu et al., *Context as a Tool: Context Management for Long-Horizon SWE-Agents*, Findings of ACL 2026. DOI: 10.18653/v1/2026.findings-acl.1032.

These findings support the architecture used here:

> preserve human semantic structure first, formalize second, verify independently, and never allow aggregate scores or machine-oriented controls to hide a critical semantic failure.

---

## 24. Final governing rule

When precision and readability appear to conflict, do not choose one.

First explain the behavior so a competent human can reconstruct it.

Then formalize the same behavior so a machine can verify it.

If the formalization cannot be traced back to the human-understandable semantic model, the formalization is not yet trustworthy.
