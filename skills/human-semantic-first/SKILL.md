---
name: human-semantic-first
description: >
  Use when writing, revising, patching, reviewing or declaring ready any development contract,
  requirements spec or implementation plan meant for a coding agent — including "just fix the
  clause", "append a rule", "keep it tight", or when asked to say a contract is
  implementation-ready.
---

# Human-Semantic-First contract authoring

Governing protocol: `${CLAUDE_SKILL_DIR}/references/HUMAN_SEMANTIC_FIRST_DEVELOPMENT_CONTRACT_AUTHORING_PROTOCOL_v1.0.md`.
Read it in full before the first step. This skill holds procedure and Claude Code mechanisms
only; the protocol is the authority and wins on any conflict.

**Readiness is decided by an independent reader, never by the author.** You may not write
"ready", "can start", or "safe to begin" for any part of a contract you authored until an
independent reconstruction has been judged against the semantic model (§10–§12).

## Steps (§21)

1. **Evidence.** List every source with its authority rank (§5.4). Tag each fact you will use
   ESTABLISHED, DERIVED or PROPOSED (§5). Every design choice of yours is PROPOSED, even an obvious one.
2. **ASM.** Write the Authoritative Semantic Model (§4) to `<contract-stem>.asm.md` beside the
   contract, with each proposition marked CRITICAL, MATERIAL or EXPLANATORY (§12). Put every
   unknown, conflict and PROPOSED decision in one batch for the human; each carries your
   recommendation. You may draft against an unapproved ASM; the HRT judge waits for approval (§11).
3. **Contract, in §6 order.** The contract is these parts, in this order: purpose; actors; current
   behaviour as a causal sequence; desired behaviour with what changes, what stays the same and what is
   out of scope; why the change works; scenarios; invariants; atomic WHEN/THE/SHALL requirements;
   acceptance evidence; necessary constraints; IDs, traceability and governance last. Each
   requirement names the semantic statement it protects (§8).
4. **Audits A, B, C (§15)** run as separate fresh subagents. Each gets the contract and its audit questions.
5. **HRT (§10).** Spawn a fresh `general-purpose` reconstructor whose prompt is §19 verbatim plus
   the contract path, and the instruction to read only that file. Then spawn a fresh judge with
   §20 verbatim, the ASM path and the reconstruction text — not the contract. For a
   high-criticality contract, run three reconstructors, at least one on a different `model` (§13).
6. **Repair the earliest defective layer (§16)**, rerun the affected checks, stop per §16 and §22.

## Revising an existing contract

A divergence between implementers is a semantic defect (§9.2). Repair it where it originates:
rewrite the ambiguous clause in place and define its terms in prose. A new rule that overrides an old
one, or a new audit field, leaves the defect in place (§16, §21). If the human asks for append-only, say
that the contract stays ambiguous and ask them to choose; do not comply silently.

## Red flags — stop

| Thought | Reality |
|---|---|
| "Slice 1 is ready, the rest is blocked" | Partial readiness is still self-certification (§17.9). Report HRT-pending. |
| "This choice is obvious, it's a requirement" | It is PROPOSED until a human approves it (§17.4). |
| "Keep it tight — skip the current-behaviour section" | Short is fine; the causal model is not optional (§6.3). |
| "Add R-18 that overrides R-04" | That is a patch, not a repair (§16). |
| "I re-read it; it's clear" | The author never judges fidelity (§10.1). |
| "Reconstructor can see the ASM, it's faster" | That invalidates the test (§10.2, §10.5). |
