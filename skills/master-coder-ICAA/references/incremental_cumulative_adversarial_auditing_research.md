# Incremental and Cumulative Adversarial Auditing for AI Coding Agents

**Research synthesis and proposed engineering protocol**  
**As of:** 2026-10-20  
**Status:** Research-informed architectural hypothesis, not a validated best practice  
**Scope:** Checkpointed AI coding, adversarial review, cumulative verification, verification evidence reuse, audit latency, cost, and defect propagation.

> **Executive conclusion.** Auditing only at the end of a long AI-coding task can defer detection until defects have influenced other modules, making repair expensive and difficult to localize. Auditing after every arbitrary number of lines can catch problems earlier, but it adds reviewer startup costs, interrupts the coder, and may lack a coherent behavior to evaluate. A stronger hypothesis is to audit at **semantic checkpoints**: (1) a local adversarial review of the changes since the preceding checkpoint and (2) a cumulative check of the system's state against the requirements and verified prior state. The cumulative check should usually reuse verification evidence and re-check impacted dependencies, not force the LLM to reread every prior line each time. A periodic independent, full-scope audit remains important. This combination is promising, but the exact protocol has **not** been proven to be faster, cheaper, and more accurate than conventional auditing in a controlled head-to-head study.

---

## 1. The originating hypotheses

### Hypothesis A: Audit every *n* lines

A coding agent periodically pauses after producing *n* lines, and an independent adversarial auditor reviews the newly written code. Expected benefits:

1. The review surface is smaller, potentially reducing focused audit context.
2. Errors are identified before they propagate into many dependent functions or components.
3. Fixes affect a smaller region of the implementation.
4. Review can overlap with independent coding work, potentially shortening time from code completion to verified completion.

Limitations: Lines of code are a weak proxy for semantic completeness or risk. A 10-line authentication change may be higher-risk than a 200-line pure transformation. Frequent blocking audits can also increase wall-clock time and token cost. A line-count threshold is better used as an upper-bound safety trigger than the primary scheduling rule. The structure-aware interface research in CODESTRUCT [4] and code-slicing research [17] support using syntactic or dependency-aware units instead of raw text spans.

### Hypothesis B: Dual audit at each checkpoint CP(x)

The refined hypothesis is that at each meaningful checkpoint, two complementary checks occur:

- **Local audit:** What changed between CP(x-1) and CP(x), and does it satisfy the intended behavior?
- **Cumulative audit:** Is the system from CP(0) through CP(x) still coherent, correct as far as its completed requirements allow, and consistent with previously accepted constraints?

Define:

```text
L_x = LocalAudit(CP_(x-1), CP_x, local_contracts, affected_context)
G_x = CumulativeAudit(CP_0, CP_x, global_contracts, integration_evidence)
```

These expressions describe **scope of responsibility**, not necessarily the amount of source text passed to the auditing LLM. The local and cumulative checks can run in parallel on the same immutable code snapshot if their inputs do not depend on each other's outputs; the acceptance gate consolidates their findings.

**Key concern:** In a single end-of-code audit, several interacting mistakes may create a large, tangled fix queue. Repairing one error can reveal another or invalidate an assumption in a dependent component. The proposed protocol aims to contain this growth, reducing *defect propagation depth*, late rewrites, and review-tail complexity. The objective is to minimize **time and cost to independently verified implementation**, not merely time to first generated code.

---

## 2. The research evidence

The results below are from different evaluation settings. They should not be interpreted as a single standardized benchmark or as direct proof of the proposed two-layer architecture.

| Source | Verified research finding | Relevance / interpretation | Limits |
|---|---|---|---|
| **Tokenomics** (Jan. 2026) [1] | In 30 ChatDev tasks, the iterative code-review stage accounted for an average of **59.4% of tokens**. | Review may dominate coding-agent costs. Audit frequency must be budgeted, not assumed free. | Preliminary observational sample of one framework; not all tasks had all phases. |
| **Adversarial Review** (Aug. 2026) [2] | Structured coder-reviewer-critic disagreement improved SWE-bench Verified resolution from **71.6%** (zero-shot) to **75.2%**, but required about **4.5x** the tokens in the evaluated setup. | Adversarial criticism can catch important failures, but unbounded review can be inefficient. | Particular scaffold/models/tasks; more tokens were spent. |
| **SWE-Review** (Jul. 2026) [3] | Review-guided revision increased issue resolution by up to **29.4 percentage points** in its experimental settings; its project report describes **6.7x efficiency** versus independent resampling in a test-time-scaling comparison. | Structured diagnosis and targeted revision can outperform simply producing more samples. | Not a checkpoint-frequency experiment. Efficiency metric is experiment-specific. |
| **CODESTRUCT** (Apr. 2026) [4] | Named AST-level read/edit operations improved Pass@1 by **1.2-5.0%** and reduced tokens by **12-38%** for most tested models on SWE-bench Verified. | Strong motivation for function/class/AST-boundary checkpoints and syntax-aware changes. | Findings concern code interaction interfaces, not audit scheduling directly. |
| **Humanize** (Oct. 2026) [5] | Uses alternating builder/reviewer roles and deterministic gates. Its observational postmortems report that approximately **two-thirds** of phase-attributed rounds occurred after implementation acceptance. | Review-tail problems are real in at least one deployed workflow; mechanical checkpoints and review discipline are worth testing. | Self-reported/observational; not a controlled causal comparison. |
| **BRA-Audit** (Aug. 2026) [6] | Selects audit points on multi-agent dependency graphs under a fixed budget; reports **17.2-40.6%** end-to-end token savings against heavier safeguarding baselines while retaining competitive safeguarding. | Most directly aligned to strategic checkpoints, cumulative unchecked exposure, and localized recovery. | Multi-agent output safeguarding, not this exact source-code dual-audit protocol. |
| **SlopCodeBench** (Mar.-May 2026) [7] | Across **36 problems and 196 checkpoints**, structural erosion rose in **77%** of observed agent trajectories, and verbosity in **75.5%**. | Passing discrete task checkpoints does not guarantee architectural health; cumulative structure checks are necessary. | Benchmark and agents differ from the proposed workflow. |
| **Iterative Audit Convergence** (Jun. 2026) [8] | A single 7,152-line prompt-specification system underwent nine audits, with **51** consistency defects found in rounds of **15, 8, 12, 2, 8, 1, 4, 1, 0**. Later cross-file reviews uncovered issues absent from narrow passes. | Local-only reviews miss system-level inconsistencies, and audit convergence need not be monotonic. | Single-system case study of specifications, not a controlled AI-generated-code trial. |
| **SpecBench** (May 2026) [9] | Coding agents could pass visible, feature-isolated tests while failing held-out feature-composition tests; the observed gap increased with task size. | Cumulative verification must test compositional behavior, not merely rerun passing unit tests. | Measures test-targeting and compositional correctness, not reviewer scheduling. |
| **Syntax-driven Incremental Program Verification** (Jun. 2026) [10] | A prototype reused information and re-verified program fragments whose semantics were affected by changes; it could outperform whole-program re-verification depending on structure and annotations. | Supports the idea of incremental cumulative checks. | Formal-methods prototype for a restricted language and property system, not an LLM auditor. |
| **Incremental Static Analysis (ECOOP)** (2025) [11] | A sound analysis can reuse previously computed results, function summaries, and loop invariants after program changes. | Theoretical/engineering basis for *evidence reuse* and dependency-aware invalidation. | Formal soundness of this analyzer does **not** carry over to LLM approvals. |
| **SWE-PRBench** (Mar. 2026) [12] | Eight evaluated models detected only **15-31%** of human-flagged review issues in a diff-only configuration; all eight did worse as fixed prompts were expanded with more repository context. | More context is not automatically better. An audit must select relevant context, not just increase the window. | Benchmark-specific models and prompt designs; not a general rule against context. |
| **PRWeaver** (Aug. 2026) [13] | In an adversarial-PR setting, whole-window detection at N=24 fell to **16-22%**, compared with **50-60%** per-PR review. | Very large review windows can conceal defects and dilute signal. | Security-focused attacks and specific rendering regimes. |
| **RETRACE** (Aug. 2026) [14] | Independent bidirectional patch verification improved SWE-bench Verified Pass@1 by **7.0** and **3.6 percentage points** on two model backbones with one scaffold. | Truly independent checking can outperform a naive self-refinement loop. | Post-generation verification; not an incremental checkpoint test. |
| **Systematic Overcorrection** (Jun. 2026 journal) [15] | LLM reviewers sometimes reject correct implementations; requests for explanations and proposed repairs can increase false rejection. The paper proposes evidence-based filtering. | Do not automatically implement an auditor's every suggestion; demand reproducible failures or contract-grounded evidence. | Evaluations depend on selected benchmarks/models/prompts. |
| **CodeHealth and Review Cost** (Oct. 2026) [16] | Across **465 agent-authored PRs**, a one-point higher code-health score was associated with **3.5-6.1% fewer review tokens** across three LLMs, subject to reported controls. | Accumulating structural problems can make reviews themselves more costly; controlling architecture may improve both quality and cost. | Observational association, not proof of causal savings from checkpoints. |
| **Defect-Focused Automated Code Review (ICML)** (2025) [17] | Industrial study uses code slicing, multiple review roles, and false-alarm filtering; reports a **2x** improvement over standard LLM baselines on its evaluation. | Select a minimal but dependency-complete audit context and explicitly filter low-evidence findings. | Industrial C++ setting with limited external replication. |

### What the findings jointly support

1. **Late repair can be disproportionately costly.** There is converging evidence that review consumes large budgets [1], that review tails can persist [5], and that architectural degradation accumulates during long-horizon coding [7]. This is support for the concern, not proof that early audits always win.
2. **Focused reviews have value.** Targeted feedback and structural code access improve performance or efficiency in their own settings [3, 4, 17]. Very large fixed review contexts can hurt issue detection [12, 13].
3. **Local review alone is insufficient.** Later cross-component defects can remain invisible to narrow earlier inspections [8]; successful unit tests may fail to imply composed system behavior [9].
4. **Independent review can improve correctness, but may overcorrect.** Adversarial verification improved some evaluated results [2, 14], while false positives, scope creep, and unsupported repairs are documented risks [2, 15].
5. **Reusing prior verification work is a proven idea in formal analysis.** Results from incremental program verification and static analysis [10, 11] motivate evidence caches and selective revalidation; their mathematical guarantees should not be attributed to LLM judgments.

### What remains unproven

No identified source establishes that **running one local LLM audit and one cumulative LLM audit at every semantic coding checkpoint** is superior to (a) end-only audits or (b) incremental local-only reviews on **all three** dimensions of final correctness, total tokens, and elapsed time. The protocol below is therefore a research-driven design and experiment proposal.

---

## 3. Proposed architecture: Incremental and Cumulative Adversarial Verification (ICAV)

### 3.1 Core audit layers

**Layer 1 - Local adversarial audit at each CP(x)**

Review the changed semantic unit (ideally one or more completed behavioral obligations), its diff, affected dependencies, relevant intended behavior, and directly applicable tests. Check:

- requirement/contract conformance;
- logic, edge cases, error handling, safety and security properties;
- type/API compatibility and dependency assumptions;
- local SOLID/cohesion/coupling concerns as applicable;
- whether tests prove claimed behavior rather than merely reflect implementation choices;
- whether the change introduces unnecessary scope.

**Layer 2 - Incremental cumulative audit at each CP(x)**

Maintain system-wide responsibility, but reuse the prior verification ledger and revalidate what the new change can invalidate. Check:

- cross-component and cross-module contracts;
- global invariants and architecture rules;
- transitive callers/callees, affected data schemas, state transitions, and side effects;
- integration behavior involving completed components;
- stale or invalidated test evidence;
- structural erosion and contradictions with earlier decisions;
- whether planned-but-incomplete contract obligations remain explicitly open.

**Layer 3 - Independent full-scope audit at milestones**

At architectural or risk-based milestones and at completion, use a fresh reviewer with enough repository and specification access to question the accumulated evidence ledger. Run broad integration/regression/security checks. This provides a safety net for incorrect earlier approvals and interactions that escaped impact analysis. Do not blindly accept earlier LLM verdicts as ground truth.

### 3.2 Practical recurrence

The original definition of a cumulative audit can be written:

```text
Full cumulative scope:
G_x = Audit(CP_0 ... CP_x)
```

An implementation with reused evidence is better modeled as:

```text
L_x = AuditDiff(Delta_x, obligations_x, context_slice_x)
Affected_x = ImpactAnalysis(Delta_x, dependency_graph, contract_graph)
G_x = Revalidate(G_(x-1), L_x, Delta_x, Affected_x, invariants_x)
```

Here `G_x` is a versioned **verification record**, not a proof unless the checks are formally sound. When relevant analysis is incomplete or confidence is low, increase audit scope; when independence matters, start a fresh independent global audit.

### 3.3 ASCII process diagram

```text
  Development contract + architecture constraints + checkpoint plan
                              |
                              v
              CODER completes semantic unit CP(x)
                              |
                              v
                  Immutable Git snapshot / diff
                              |
                +-------------+--------------+
                |                            |
                v                            v
       LOCAL ADVERSARIAL AUDIT      INCREMENTAL CUMULATIVE AUDIT
       CP(x-1) -> CP(x)             Prior evidence + affected graph
                |                            |
                +-------------+--------------+
                              |
                              v
                   Evidence / finding ledger
                              |
                 +------------+-------------+
                 |                          |
        Blocking issues?                 No blockers
                 |                          |
         Repair + recheck                Accept CP(x)
                 |                          |
                 +----------> Next semantic checkpoint
                                            |
                                Periodic fresh global audit
                                            |
                                Final end-to-end verification
```

**Concurrency policy:** The coder may continue on unaffected, independent work while auditors examine a frozen snapshot. If a change affects a shared API, state schema, security boundary, or other foundational contract, gate dependent implementation until the checkpoint is accepted. Findings must reference their snapshot/commit and be rebased or re-audited if code changes underneath them.

---

## 4. Choosing checkpoints

Do **not** make a fixed line count the main trigger. Prefer completed *semantic and contractual units*:

- a function fulfilling a contract clause;
- a class implementing a cohesive responsibility;
- a component behavior or state transition;
- an API interface or schema transition;
- a completed subgraph of related requirements and implementation nodes;
- a feature slice with an executable acceptance test.

Use line-count and time/token ceilings as **secondary safeguards**. If an implementation grows beyond the ceiling before reaching a coherent boundary, ask for a safe intermediate checkpoint with clearly named incomplete obligations.

**Adaptive risk weighting (proposal):** Trigger immediate, deeper review when a change has high coupling, large dependency blast radius, security relevance, concurrency/state implications, high uncertainty, or historically fragile code. Trigger lightweight review for small, isolated, well-tested work.

No particular threshold (e.g. 100 or 200 lines) is research-validated; such figures are parameters to tune experimentally.

---

## 5. Context engineering: small, but sufficient

The review context should be **minimal and dependency-complete**, not merely short. Supply the auditor with:

1. The change and immutable checkpoint identifiers.
2. Relevant contract clauses and acceptance criteria.
3. AST/function/class context containing the change.
4. Selected callers, callees, interfaces, relevant schemas, and side effects.
5. Existing tests, test results, and newly required tests.
6. Prior accepted findings and any invalidated evidence.
7. Explicit incomplete or deferred obligations.

Graph-based retrieval can build this context using relationships among contract clauses, UML elements, modules, symbols, tests, and dependency edges. This is an **implementation proposal**; the cited papers do not validate Graphify/Neo4j/UML specifically for ICAV.

Potential traceability schema:

```text
(Requirement)-[:REALIZED_BY]->(CodeSymbol)
(CodeSymbol)-[:DEPENDS_ON]->(CodeSymbol)
(Test)-[:VERIFIES]->(Requirement)
(AuditFinding)-[:CONCERNS]->(CodeSymbol)
(AuditEvidence)-[:SUPPORTS]->(Requirement)
(Checkpoint)-[:CHANGES]->(CodeSymbol)
```

Changes to a symbol or requirement invalidate only relevant downstream evidence where impact analysis is reliable. The audit should conservatively widen when dynamic behavior, reflection, untracked side effects, code generation, or incomplete graph coverage make dependency closure uncertain.

---

## 6. Why fully cumulative rereads can be expensive

For `m` equally sized checkpoints, let each checkpoint add `s` units of code.

- Full local review volume across all checkpoints: `m * s`.
- Full cumulative reread at each checkpoint: `s * (1 + 2 + ... + m) = s * m(m+1)/2`.
- Both combined: `s * [m + m(m+1)/2]`.

For **10 checkpoints** of equal size:

| Strategy | Code-block-equivalents examined |
|---|---:|
| One end-only whole-code audit | 10 |
| Local review each checkpoint | 10 |
| Full cumulative reread each checkpoint | 55 |
| Local + full cumulative each checkpoint | 65 |

This is a *simplified input-workload example*, **not a token-price forecast**. Prompt caching, context selection, testing tools, overlap and bug-dependent rework can materially change the actual cost. If every cumulative review literally rescans all previous code, the repeated scan volume grows quadratically in checkpoint count. Incremental evidence reuse aims to avoid that growth on low-impact changes, although broad changes may still invalidate large portions of the evidence graph.

A stylized cost trade-off for fixed line interval `n` is:

```text
C(n) ~= (N/n)*F + V(N) + R(n)
```

where `N` is changed-line volume, `F` is fixed per-audit overhead, `V(N)` is the scanning/verification component, and `R(n)` is expected delayed detection and rework cost. The terms and functional shape are only illustrative, not empirically estimated. The optimum depends on the system's defect rates, coupling, reviewer cacheability, parallelism, and tool costs.

A more suitable optimization target is:

```text
Minimize: elapsed_time_to_verified_completion + lambda * token_cost
Subject to: target defect escape rate, acceptance coverage and risk limits
```

Crucially, **shorter individual review calls do not imply lower total tokens**. Similarly, launching two LLM auditors concurrently may reduce critical-path time but often raises total billed inference unless one replaces duplicated work.

---

## 7. Defect lifecycle and evidence discipline

A checkpoint should be accepted only with a versioned evidence package:

```yaml
checkpoint_id: CP-006
commit_sha: "<immutable commit>"
completed_requirements: [REQ-01, REQ-04]
open_requirements: [REQ-08]
changed_symbols: [module.Class.method]
affected_dependencies: [module.OtherClass]
local_audit:
  status: passed | blocked | uncertain
cumulative_audit:
  status: passed | blocked | uncertain
verified_tests: [test_x, test_y]
invalidated_evidence_ids: [EV-012]
blocking_findings: []
nonblocking_findings: []
accepted_at: "<timestamp>"
```

An audit finding should provide at minimum:

- impacted contract or invariant;
- exact symbol/location and immutable snapshot;
- concrete failure scenario or reproducible test (when feasible);
- evidence provenance and confidence;
- severity, blast radius, and suggested minimal fix;
- whether it is a true defect, an intentionally unfinished requirement, a potential design risk, or a false positive.

**Correction gate:** Do not automatically rewrite code just because an adversarial reviewer speculates about a problem. Require evidence, preferably a failing test, static analyzer diagnostic, an executable counterexample, or a clearly demonstrable contract mismatch. Confirm that the proposed repair does not create unsupported extra scope [2, 15]. Batch related fixes rather than oscillating one issue at a time. Use a maximum number of repair attempts, review drift detection, and human escalation for conflicting judgments [5].

A previously accepted `CP(x)` is trusted only with respect to the recorded evidence and assumptions. If later work invalidates those assumptions, reopen the affected checkpoint or its obligations.

---

## 8. Main failure modes and countermeasures

| Risk | Why it matters | Suggested control |
|---|---|---|
| Reviewer startup overhead | Too many calls can overwhelm savings | Semantic checkpoints, light/heavy audit tiers, cache reusable context |
| Blocking coder unnecessarily | Sequential audits increase wall-clock time | Parallelize independent work; gate dependent work only |
| Full cumulative audit dilution | Increasing context can worsen defect detection [12, 13] | Dependency slices plus concise evidence, with escalation for uncertainty |
| False-positive or speculative review | Correct code can be rejected or overedited [15] | Reproduction/evidence requirement, independent adjudication |
| False consensus | Reviewer and critic can agree without proof [2] | Enforced structured disagreement and explicit counterexamples |
| Checkpoint myopia | Passing local tests ignores global composition [8, 9] | Cumulative invariants and compositional integration tests |
| Incomplete dependency graph | Affected code may not be identified | Conservative widening and scheduled fresh global reviews |
| Audited snapshots become stale | Findings target code that has since changed | Immutable commit IDs, rebase/refresh audit evidence |
| Architectural erosion | Tests can pass while structure degrades [7] | Check cohesion, duplication, coupling and module boundaries over time |
| Overconfident prior approvals | Error propagates through the evidence ledger | Independent full-scope audits at milestones |
| Non-converging review tails | Repeated reviews may add or reopen defects [5, 8] | Batch findings, explicit stopping rules, escalation gates |

---

## 9. Proposed controlled experiment

### 9.1 Four policies

| Policy | Local audit | Cumulative audit | Milestone audit |
|---|---|---|---|
| **A - End-only** | None during implementation | Full only at completion | Completion |
| **B - Local-only** | Every semantic CP | Full only at completion | Completion |
| **C - Full dual-audit** | Every semantic CP | Full CP(0)..CP(x) reread every CP | Completion |
| **D - Incremental dual-audit** | Every semantic CP | Evidence reuse + impacted dependencies every CP | Independent fresh full review at risk milestones and completion |

Option D is the leading **hypothesis**, not an established winner. Option C directly tests the user's literal dual-checkpoint proposal. Option B identifies the marginal value of cumulative checks over local reviews alone.

### 9.2 Experiment design

- Use multi-file tasks with nontrivial interface dependencies, explicit behavioral contracts, and hidden integration checks; include tasks with easy and difficult dependency graphs.
- Hold coder and reviewer model versions, specifications, tools, budgets, and acceptance gates as constant as possible.
- Randomize task-policy assignment and repeat runs with different seeds where feasible.
- Include both natural agent-introduced defects and controlled seeded defects designed to propagate across later components.
- Evaluate independent verifier/human judgments without leaking hidden tests into the coding agents.
- Preserve full trajectories, tool calls, snapshots, reviewer verdicts, fixes, and costs for analysis.
- Pre-register primary outcomes and statistical tests; avoid interpreting benchmarks from different papers as comparable effect sizes.

### 9.3 Metrics

**Primary metric:** Wall-clock **time to independently verified correct implementation**, measured from coding start to passing held-out end-to-end verification.

**Secondary metrics:**

1. End-to-end hidden-test success and escaped severe defect rate.
2. Total input/output/reasoning tokens and billed cost per verified task.
3. Percentage of runtime on the critical path blocked by audits.
4. Review-specific token share, peak context length, and cache hit rate.
5. Repair count, rewrite volume, and reopened fixes.
6. False-positive finding rate and false-positive-induced edits.
7. Architectural erosion/duplication/coupling indicators over checkpoints.
8. **Defect propagation depth:** number of downstream changes/components affected by an earlier defect before discovery.
9. Audit evidence invalidation rate and proportion of safe reused evidence.
10. Integration failures after earlier local passes.

Also run an ablation on **semantic checkpoint versus fixed 100/200-line ceilings**, and **local/global concurrent versus synchronous** auditing. Numbers are experimental candidates, not calibrated optima.

### 9.4 Success criterion

The central hypothesis would gain strong support if Policy D reduces the total time and/or cost to independently verified completion **without increasing serious escaped defects**, compared with A, B, and C across replicated tasks. It should also materially reduce defect propagation depth and post-implementation correction tails. An isolated improvement in local audit latency, pass rate, or raw bug counts is insufficient.

---

## 10. Recommended near-term implementation sequence

1. **Define CP semantics:** each checkpoint records the completed contract clauses, unchanged assumptions, and intentionally open obligations.
2. **Freeze code at CP:** commit hash + dependency/contract hashes and deterministic test outputs.
3. **Automate local review:** AST/diff-focused auditor using direct requirement and test links.
4. **Create a cumulative evidence ledger:** for each accepted requirement/invariant, record code dependencies and the supporting tests/results.
5. **Implement impact invalidation:** if changed symbols or contracts affect existing evidence, recheck those obligations; widen scope when dependency coverage is uncertain.
6. **Use review adjudication:** require evidence for blocker findings, reject out-of-scope repairs, and batch related feedback.
7. **Schedule full independent audits:** at major integration boundaries and before completion, regardless of incremental pass history.
8. **Instrument everything:** log tokens, time, audit outcomes, defect propagation and cumulative rework, then compare the four experimental policies.

For contract-centric coding with UML and code-graph traceability, a useful extension is to represent requirements, design elements, symbols, checkpoints and tests in a graph. This allows the auditor to query *which previously accepted requirements could have been invalidated by this change*, rather than rereading all code indiscriminately. This extension is proposed for evaluation, not substantiated by a direct ICAV benchmark.

---

## 11. Evidence-weighted conclusion

- **Well supported:** Review can consume a large fraction of agentic coding resources; code quality can erode across iterations; overly large review contexts can miss issues; cross-component verification is needed; reusable formal analysis results can reduce redundant work.
- **Promising but conditional:** Semantic checkpoints, independent adversarial reviewers, targeted revisions, and graph-based impact slices can improve some dimensions of quality or efficiency, depending on the setup.
- **Not yet demonstrated:** That dual LLM auditing at every checkpoint yields a universal improvement in overall latency, cost, and correctness.

**Recommended prototype:** Implement **Policy D - incremental dual auditing** while retaining **Policy C** as an explicit experiment arm. Audit CP(x-1)..CP(x) locally and maintain CP(0)..CP(x) system-level guarantees through *versioned evidence, dependency-aware revalidation, and occasional fresh full reviews*. The operative question at CP(x) becomes:

> Given the requirements already considered verified, what changed, which earlier assumptions or guarantees may now be invalid, and what new evidence is necessary to accept this version?

This is a design hypothesis to test, not a claim of mathematically guaranteed correctness from LLM-based auditing.

---

## 12. Sources and direct links

**Source types:** [P] peer-reviewed conference/journal; [R] research preprint; [O] observational/deployment or case-study emphasis. A preprint can be useful but should not be treated as independently replicated. All links checked for identity/relevance for this memo as of October 20, 2026.

1. **[R] Tokenomics: Quantifying Where Tokens Are Used in Agentic Software Engineering** (Salim et al., Jan. 2026). arXiv:2601.14470. https://arxiv.org/abs/2601.14470
2. **[R] Adversarial Review: Structured Disagreement for Grounded Agentic Code Review** (Qiu & Gill, Aug. 2026). arXiv:2608.18167. https://arxiv.org/abs/2608.18167
3. **[R] SWE-Review: Closing the Loop on Issue Resolution with Agentic Code Review** (Wang et al., Jul. 2026). arXiv:2607.06065. https://arxiv.org/abs/2607.06065 ; project results: https://swe-lego.github.io/SWE-Review/
4. **[R] CODESTRUCT: Code Agents over Structured Action Spaces** (Kim et al., Apr. 2026). arXiv:2604.05407. https://arxiv.org/abs/2604.05407
5. **[R,O] Humanize: Judgement Engineering for Agentic Coding** (Liu et al., Oct. 2026). arXiv:2610.08900. https://arxiv.org/abs/2610.08900
6. **[R] BRA-Audit: Budgeted Runtime Auditing for LLM Multi-Agent Systems via Cumulative-Exposure Audit-Point Placement** (Wang, Lin, Lou & Li, Aug. 2026). arXiv:2608.14668. https://arxiv.org/abs/2608.14668
7. **[R] SlopCodeBench: Benchmarking How Coding Agents Degrade Over Long-Horizon Iterative Tasks** (Orlanski et al., Mar. 2026; revised May). arXiv:2603.24755. https://arxiv.org/abs/2603.24755
8. **[P,O] Iterative Audit Convergence in LLM-Managed Multi-Agent Systems: A Case Study in Prompt-Engineering Quality Assurance** (Calboreanu, *Software*, Jun. 2026). DOI:10.3390/software5020026. https://doi.org/10.3390/software5020026
9. **[R] SpecBench: Measuring Reward Hacking in Long-Horizon Coding Agents** (Zhao et al., May 2026). arXiv:2605.21384. https://arxiv.org/abs/2605.21384
10. **[R] Syntax-driven Incremental Program Verification of Matching Logic Properties** (Bianculli et al., Jun. 2026). arXiv:2606.08824. https://arxiv.org/abs/2606.08824
11. **[P] Reusing Caches and Invariants for Efficient and Sound Incremental Static Analysis** (Razafintsialonina et al., ECOOP 2025). DOI:10.4230/LIPIcs.ECOOP.2025.28. https://drops.dagstuhl.de/entities/document/10.4230/LIPIcs.ECOOP.2025.28
12. **[R] SWE-PRBench: Benchmarking AI Code Review Quality Against Pull Request Feedback** (Kumar, Mar. 2026). arXiv:2603.26130. https://arxiv.org/abs/2603.26130
13. **[R] PRWeaver: Evaluating LLM-Based Code Auditors against Long-Horizon Malicious Pull Requests** (Wang, Cheng & Xie, Aug. 2026). arXiv:2608.02693. https://arxiv.org/abs/2608.02693
14. **[R] Independent Patch Verification for Coding Agents with a Bidirectional Reconstruct-and-Verify Framework (RETRACE)** (Li et al., Aug. 2026). arXiv:2608.08950. https://arxiv.org/abs/2608.08950
15. **[P] Are LLMs Reliable Code Reviewers? Systematic Overcorrection in Requirement Conformance Judgement** (Jin & Chen, *Automated Software Engineering*, Jun. 2026). DOI:10.1007/s10515-026-00638-5. https://doi.org/10.1007/s10515-026-00638-5
16. **[R,O] CodeHealth Predicts the Token Cost of Agentic Code Review: A Pre-Registered Study of 465 Agent-Authored Pull Requests** (Heander et al., Oct. 2026). arXiv:2610.21914. https://arxiv.org/abs/2610.21914
17. **[P] Towards Practical Defect-Focused Automated Code Review** (Lu et al., ICML 2025). *Proceedings of Machine Learning Research* 267:40505-40536. https://proceedings.mlr.press/v267/lu25f.html

### Citation and interpretation notes

- Reported percentages, multipliers and success rates refer to the original paper's population, models, tasks and baselines. They are **not** forecasts for an individual project's outcome.
- The earlier discussions used the label **AIAA** (Adaptive Incremental Adversarial Auditing) for flexible triggering and **ICAV** (Incremental and Cumulative Adversarial Verification) for the dual-layer checkpoint architecture. These are **working labels proposed in the discussion**, not established named research frameworks.
- The ten-checkpoint audit-volume arithmetic and the formulas in this memo are illustrative analysis developed from the hypothesis, not quoted empirical results.
- Formal methods papers [10, 11] provide arguments for selective re-analysis and potential soundness under their assumptions; informal model review is *not* sound merely because it tracks evidence.
