# Authoritative Semantic Model: DSA selection

> **Published copy.** This is the design record of the tool as first built in the Architect's own repository, where it lived at `.claude/dsa_selection/` beside `.claude/skills/select-algorithm/`. In this skill the tool is `dsa_selection/` beside `SKILL.md`; `<create-contract>` stands for the create-contract skill folder, whose catalogue (`catalogue/algorithms.json`) and three rule scripts (`create_contract_scripts/`) the tool now ships as pinned copies; machine paths, run ids and private project names are replaced by neutral wording. SC-4 (the work touched only allowed paths of the source repository) is not shipped, and SC-5 checks the pinned rule scripts instead of the installed create-contract folder.

## Evidence
- E-st: Architect approval of the objective, CQ-2, and the Architect's selection-process rulings of 2026-11-01, CQ-42. Highest authority here; on selection they override ontology §11's retention of several classes.
- E-st: pilot records in the session notes `pilot_eval`, 2026-11-01: 5 of 12 needs stable across wordings.
- E-st: the 11-winner replay of 2026-11-02 in `pilot_eval`: 26 of 40 comparable needs aligned; most misses trace to concepts the catalogue lacks or does not link. The Architect's pragmatist design and rulings of 2026-11-02, CQ-46; the Architect's two-design contest of 2026-11-02, CQ-48.
- E-st: reference ontology document (a project ontology document, not published), named by the Architect in CQ-1 and CQ-2; §5, §8, §11, §13 and §17 define its node types, relationships, Parquet tables and selection rules.
- E-st: catalogue `<create-contract>/data/algorithms.json`, measured 2026-10-30: 48 classes, 344 problems, 797 entries, 293 library records, no dangling relation or library id.
- E-st: create-contract's requirements block and shortlist, `references/contract-template.md` and `references/algorithm-selection.md`.

## Problem
- CRITICAL: the catalogue holds algorithm knowledge only in a form the create-contract skill reads; nothing takes a defined behaviour and returns suitable algorithms with reasons and conditions in the ontology's shape.

## Current behaviour
- MATERIAL: a first version exists: the builder, plus `find` and `select`. An agent enters the graph by word search and picks from the hits, and needs are decided independently of each other.
- MATERIAL: create-contract's own selection mechanism takes a component block and returns a shortlist; it is switched off.

## Desired behaviour
- CRITICAL: a builder turns the catalogue into a versioned snapshot of Parquet data with four node types and their relationships, as the ontology's seven section 17 tables plus one USES table (CQ-7).
- CRITICAL: the tool is a Python command line that a project skill tells Claude Code how to call (CQ-3).
- CRITICAL: the first act of a selection is to separate the behaviour into needs and rank them by importance (CQ-42).
- CRITICAL: each need is classified into one problem class AND one behavioural pattern from the ontology's closed lists, not through word search (CQ-42).
- CRITICAL: a classification always names the fittest class and pattern and says whether it is a real fit; no fit is an expected result (CQ-42).
- CRITICAL: a compound need stays whole if one class and pattern is a real fit for all of it, and is split only if none is, into separately classifiable behaviours (CQ-42, CQ-44).
- CRITICAL: fittest means across all classes, and the main agent may read any class's patterns before committing (CQ-44).
- CRITICAL: for each need these subagents serve and no others: an audit of the problem class that also checks split, rank and that the need's text states every requirement, an audit of the behavioural pattern, a KG concept judge, a KG library judge, a KG helper, a pragmatist, one design judge per design, kept for all that design's rounds, and a final judge (CQ-48); proposers never judge and judges never propose; a point the main agent disputes is unsettled, and the whole run then waits for the Architect (Architect ruling of 2026-11-01).
- CRITICAL: a need's result is decided, knowledge gap or no acceptable option; only decided adds fixed conditions; a no-fit result is evaluated and labelled but constrains nothing later (CQ-44).
- CRITICAL: a fixed term enters a later request as guaranteed or denied only when the later need operates on the same data the decision covers and the decision's recorded condition states the term's truth for it, and if either is uncertain the term stays out and reaches later steps as text; a required assumption is an obligation, not a fact, unless its truth and data scope are recorded by the main agent, citing the need or a recorded fact, and otherwise truth stays null; a denial or guarantee the need itself states goes in on any need; an inherited unresolved condition stays unresolved; the rest goes to the main agent and evaluators as text (CQ-44).
- MATERIAL: the ranking has no ties; the main agent applies audit corrections or disputes them, and a dispute is unsettled (CQ-44).
- MATERIAL: requests always give weights from the need and no problem_classes (CQ-44).
- MATERIAL: a stopped or waiting run restarts the first undecided need with fresh agents, keeps written decisions and its snapshot, and adds the Architect's ruling, which binds fresh agents and can acknowledge a named violation or stale snapshot; a stage 1 wait resumes by applying the ruling and starting at rank 1; an unacknowledged violation ends the run, keeping its record (CQ-44).
- MATERIAL: `check-record` verifies that term citations exist without judging their meaning (CQ-44); for the designs it checks the recorded fields instead of re-running `select` for the pragmatist's: designs, evaluations and a final decision exist once a need has a result; a missing pragmatist design has a reason; the pragmatist's id is no concept `select` reaches; the KG design's concept is the KG judges' eligible choice with an offered library; every version has its fields and sources; a revision keeps concept and library; each design has two evaluations, and a third exactly when the second has a critical or major failure mode; severities are the three values with reasons and each evaluation states real fit; each design keeps one judge run, distinct from the other design's, the proposers' and the final judge's; the winner has no critical failure mode, its final design is the chosen concept and library, a decided winner's final evaluation states a real fit, and a decided pragmatist winner carries every stated assumption (CQ-46, CQ-48).
- CRITICAL: a replay grades each need by the behaviour it must deliver, not by matching the winner: Meets (as well as the winner's design or better, a different or newer concept or library counting), Inferior (clearly worse, such as a requirement the winner met left out or heavy machinery gaining nothing) or Contradicts (breaks the need or a stated design condition); a difference of concept or library is never a finding (Architect direction of 2026-11-02).
- MATERIAL: the pragmatist replay names at least 8 control needs before running, whose earlier decision used a sophisticated concept the need requires, and passes when no replayed need is Inferior or Contradicts; a no-option result where a plain solution meets the need is a pragmatist failure; pragmatist briefs are kept and hold no score, ranking or trace; the main agent compares with the winners, recorded as not independent (CQ-46, Architect direction of 2026-11-02).
- MATERIAL: replay judges are two, their disagreements go to the Architect, and a silently unsafe finding by either counts until a ruling (CQ-44).
- CRITICAL: the main agent classifies, reclassifies and writes requests; the per-need subagents do only the audits, the proposals and the judging; split and ranking are not revisited, and a need that lost its fit goes on without a real fit, its result following the winner's final evaluation (CQ-44, CQ-48).
- CRITICAL: after `select`, a pragmatist that sees only the need, the fixed conditions and the ids of every concept `select` reached, eligible or rejected, and nothing from the KG side, proposes the solution an engineer would most commonly write for the need, chosen by how common it is and not by judged fit, which is none of those ids, so a rejected concept cannot return; from its knowledge or the web, it states it as a design with its own id, one library or pure Python (only when the code is simple enough to write reliably), the design as inputs to outputs, required assumptions, cost and a non-empty source list, or says with a reason that none exists; it proposes and never judges (CQ-46, CQ-48).
- CRITICAL: the KG concept judge sees the need, the fixed conditions and only the eligible concepts, and ranks them by fit to the need as specified, with no credit for elegance or simplicity and the simpler first only on equal fit, or returns none acceptable with a reason; the KG library judge then chooses the first-ranked concept's library, taking the next concept only when every option fails, and a flagged from-scratch build of the first concept meeting the `loc_budget` rule when every concept fails (CQ-48).
- CRITICAL: a KG helper that sees the need, the fixed conditions, the KG concept's row and its library, and nothing from the pragmatist, adapts that concept and library to the need as a design in the shared form, and may not replace either; its `library` field is the `option` string of the KG library judge's chosen verdict, copied exactly, with no version or note added, or null with `from_scratch` true (CQ-48, CQ-49).
- CRITICAL: each design is evaluated by its own design judge, separate from the other design's, that sees only the need, the fixed conditions and that design, on one rubric: the stated requirements it meets, the failure modes the judge finds itself, each with what it affects, a severity and a reason, and whether it is a real fit; critical means a stated requirement or fixed condition would go unmet in the use the need describes, major means all are met but one only partly or under an ungranted assumption or a stated limit is at risk, and minor is everything else (CQ-48).
- CRITICAL: each proposer revises once from its own design's evaluation, keeping concept and library, and the same judge evaluates the revision; a design whose second evaluation has a critical or major failure mode gets one more round changing only what those require, then its judge evaluates the whole design again (CQ-48).
- CRITICAL: a fresh final judge sees the need, the fixed conditions and each final design with its final evaluation, and declares the winner by fit to the need as specified, weighing capabilities against failure modes, with no credit for elegance or simplicity and the simpler winning only on equal fit; a design whose final evaluation has a critical failure mode never wins; if none can, it returns none acceptable; a lone design is judged alone (CQ-48).
- CRITICAL: the winner's concept and library are the decision; a KG winner fixes the snapshot's recorded assumptions and library facts, and a pragmatist winner fixes its final design's stated assumptions and its library facts, reaching later agents as text unless a stated assumption is a snapshot term; the record keeps every design version, every evaluation and the final decision; every later agent also reads each earlier decided need's winning final design whole, as text, as part of its fixed conditions, so later designs fit how earlier needs are built (CQ-46, CQ-48, CQ-49).
- CRITICAL: the result follows from the winner: decided when the winner's final evaluation states a real fit, whatever the classified pattern's fit; knowledge gap when it does not, or there is no winner and the pattern is not a real fit; no acceptable option when the pattern is a real fit and there is no winner, because no design reached the final judge or the final judge accepted none (CQ-44, CQ-48).
- MATERIAL: the KG library judge assesses all offered libraries; failure means a contradiction with the need or a fixed condition, such as a recorded incompatibility or a language or runtime that cannot work with an earlier decision's, and a mere ecosystem difference is not one; among non-failing libraries it chooses the best fit; natives are assessed only for a concept with no library, and a chosen native counts as its library (CQ-44).
- MATERIAL: one snapshot is used for a whole run; a tool error, absent id, stale or staleness-unknown warning, record violation or subagent failure stops the run with no retry and is never a knowledge gap (CQ-44).
- MATERIAL: `check-record` runs after each write, treats missing fields as violations, and re-runs stored requests rather than trusting stored traces (CQ-44).
- MATERIAL: a real fit means the pattern's or design's definition describes the need's behaviour, inputs and outputs, with no central requirement outside it; shared vocabulary is not enough (CQ-44).
- MATERIAL: importance means how much harm a bad decision on that need would do to the system's purpose (CQ-43).
- CRITICAL: a need with no real fit still runs traversal and evaluation on the fittest, with the result labelled a knowledge gap (CQ-43).
- MATERIAL: when all options of all concepts fail, the first-ranked concept meeting the `loc_budget` rule with a recorded estimate is recorded as a from-scratch build, flagged; if none qualifies, the need records no acceptable option (CQ-43, CQ-44).
- CRITICAL: fixed conditions are the concept's assumptions and unresolved conditions, and the library's ecosystem, version and recorded incompatibilities, together with every earlier decided need's winning final design, which later agents read whole as text (CQ-43, CQ-49).
- CRITICAL: needs are decided one at a time in importance order; decisions flow only downward and are never reopened; a later need with no good option records that result (CQ-42).
- CRITICAL: for each need, a deterministic two-hop traversal runs problem class to behavioural patterns to DSA concepts, and recorded hard contradictions are filtered before evaluation (CQ-42).
- CRITICAL: independent subagents choose the KG concept and then its library; two proposers fit designs to the need; independent judges evaluate each design; a separate final judge chooses between them (CQ-42, CQ-48).
- CRITICAL: a failed library is noted, and the next library is assessed; only when all of a concept's libraries fail does the process hop back to the behavioural pattern for the next concept and its best library (CQ-42).
- CRITICAL: each decision is written to the contract, or to a Markdown file in a test or non-contract implementation (CQ-42).
- CRITICAL: every need after the first is classified again and evaluated conditional on all earlier concept and library decisions; its earlier classification being provisional is acceptable (CQ-42).
- CRITICAL: `select` removes candidates whose hard constraints fail, keeps unknown conditions visible as unresolved, orders the rest, and returns a selection trace, taking create-contract's component shape (CQ-2, CQ-4, CQ-5).
- CRITICAL: the trace states why each candidate fits, under what conditions, which implementations exist, and which candidates were rejected and why (CQ-2).
- CRITICAL: the builder and selector follow the ontology unless a logged ruling names a departure (CQ-9, CQ-42).
- MATERIAL: the deterministic commands are proven on pre-defined intents without running create-contract (CQ-4); the process is proven by a replay whose size the Architect sets before it runs; the earlier proposal is three wordings through classification only, the full sequence once per winner, and one seeded case per rare path. It must beat 5 of 12 stable needs graded by needs met rather than by matching the winner, by agents who did not write the contract, with harness run ids reconciled, reported beside the pilot and not as like-for-like, with tokens reported and not gated, with no silently unsafe final pick, and any behaviour with no observed instance is unmet (CQ-43, CQ-44).

## Must change
- CRITICAL: word search no longer chooses or shortlists a class or pattern; it stays a lookup only (CQ-43).
- MATERIAL: the command line gains closed lists of classes and of one class's patterns, and a decision-record check (CQ-43).

## Must remain unchanged
- CRITICAL: `algorithms.json` and the create-contract skill are read, never changed; the swap into the skill is a later contract (CQ-2, CQ-5).
- CRITICAL: the host project's production code and `pyproject.toml` are not changed (CQ-2, CQ-16).

## Must never happen
- CRITICAL: a catalogue record silently disappears; each is in the ontology or in the rejection report (CQ-2).
- CRITICAL: an unknown condition is treated as satisfied (CQ-2, CQ-6).
- CRITICAL: a catalogue gap is repaired by guessing, including guessing a repository or forum origin for an unattributed claim (CQ-2, CQ-8).
- CRITICAL: a need with no real fit is presented as a fit instead of an explicit knowledge gap naming the fittest (CQ-2, CQ-42).
- CRITICAL: a lesser need changes a greater one, or a written decision is reopened (CQ-42).
- CRITICAL: an agent judges its own classification or evaluation (CQ-42).
- CRITICAL: the builder or the command line calls an LLM or the web, or loads a graph database; LLM work belongs to the skill's subagents, and only the pragmatist and the KG helper may use the web (CQ-2, CQ-42, CQ-46, CQ-48).
- CRITICAL: a pragmatist design is added to the catalogue or presented as a catalogue concept (CQ-46).
- CRITICAL: a judge prefers a design or concept for elegance or simplicity rather than fit, a proposer judges, or a judge proposes (CQ-46, CQ-48).
- CRITICAL: a judge takes a design's failure modes from its proposer instead of finding them, a design judge sees the other design or the other judge's evaluation, a design changes judge between rounds, a revision changes its concept or library, or a design with a critical failure mode in its final evaluation wins (CQ-48).
- CRITICAL: the selector rebuilds or writes the snapshot (CQ-13).
- CRITICAL: a library with a reject recommendation is offered as an implementation (CQ-12).

## Causal mechanism
- MATERIAL: `solves` links each entry to behavioural variants such as non-negative versus general shortest paths, so applicability is decided from recorded fields rather than similarity.
- MATERIAL: closed-list classification gives one checkable entry decision instead of word overlap; deciding in importance order keeps the greatest choice unconstrained by lesser ones (CQ-42).
- MATERIAL: the catalogue comes from the algorithms literature in general form and lacks much everyday engineering; a pragmatist supplies that side, a KG helper fits the KG choice to the case so both are compared fitted, and fit alone decides, so a sophisticated concept the need requires still wins (CQ-46, CQ-48).
- MATERIAL: the builder is a pure function of the catalogue, so equal input yields an equal logical content hash.

## Ownership
- CRITICAL: the builder alone owns the snapshot; the selector only reads it.
- CRITICAL: the selector alone owns hard-constraint evaluation and score computation; it interprets no free text for suitability (CQ-4).
- CRITICAL: the skill owns the sequence and the decision record; the main agent owns split, rank, classification and requests, subject to audit; the KG judges own the KG concept and library choice; the KG helper and the pragmatist own their designs; the design judges own the evaluations; the final judge owns the winner; the Architect owns unsettled disagreements (CQ-42, CQ-48).

## Mapping rulings
- CRITICAL: a problem with both exact and approximate concepts becomes one pattern per family; a problem with both streaming or online and offline concepts becomes a streaming and a batch pattern, a concept with both kinds in both; other modes stay edge properties; a request naming a split problem id means all its patterns (CQ-9, CQ-10).
- MATERIAL: kinds map to ALGORITHM, DATA_STRUCTURE, TECHNIQUE and PARADIGM, except that the five agent, LLM-program and retrieval classes map to AGENTIC_METHOD (CQ-8).
- MATERIAL: unattributed strengths and weaknesses go in strengths_catalog and weaknesses_catalog, marked unverified (CQ-8).

- CRITICAL: classes map to ProblemClass, problems to BehavioralPattern, entries to DSAConcept and libraries to SoftwareArtifact; these four record kinds are what the coverage rule counts (E-dv from ontology §4 to §7).
- CRITICAL: no concept or artifact is published unconnected: a concept solving no problem gets its own pattern from its recorded inputs and outputs; a library linked to no concept goes to the report; each rejected list item whose library has a record gets an IMPLEMENTED_BY edge with status REJECTED and its reason, whatever the library's other links (CQ-18, CQ-19).
- MATERIAL: exactness splits first, then batch and streaming within each family holding both; not_applicable concepts join every family; concepts with no batch or streaming mode join batch; a field the catalogue lacks is written UNKNOWN or NOT_APPLICABLE; the manifest timestamp stays out of the logical hash; source URLs stay unchecked with status recorded (CQ-23).
- CRITICAL: remaining design questions are settled from the reference ontology rather than asked (CQ-23).

- MATERIAL: required fields are only those fixing identity and links; rejection cascades until stable; a build validates in a temporary folder before moving it; an existing same-hash folder is kept, and a differing logical hash under one catalogue hash is an error (CQ-22, CQ-23).

- CRITICAL: the concept row keeps every catalogue field the selector reads, including original kind, which concept_type does not replace; the selector reads them from the snapshot, never the catalogue; the class row keeps its operations and aliases so a bound's name resolves before its check (CQ-5, CQ-23).

## Selection rulings
- CRITICAL: a concept supporting at least one chosen pattern is a candidate; one supporting none is rejected (CQ-18).
- CRITICAL: to substitute for the shortlist, hard constraints also include problem_classes, loc_budget, not being a concrete choice (kind other than algorithm or data structure, or class analysis_technique or design_paradigm, except that a technique in one of the five agentic classes is concrete, CQ-45), and having at least one recorded cost with all of them lower bounds or incomplete (CQ-5). Every request asks for a concrete solution, so these recorded facts contradict it within CQ-21; a requested operation with no cost record stays unresolved.
- CRITICAL: when no class and pattern is a real fit, the need is recorded as a knowledge gap naming the fittest (CQ-42).
- MATERIAL: a malformed request is a typed error distinct from a knowledge gap; if the catalogue cannot be read at selection, the answer carries a staleness-unknown warning (CQ-13, CQ-23).
- CRITICAL: select follows the ontology path from each chosen pattern's class to its patterns, then SUPPORTED_BY to concepts; a concept reached through a sibling pattern that does not support a chosen pattern is rejected with that reason, also naming any denied assumption; the agent writing the request adds the denial (CQ-18).
- MATERIAL: find returns patterns containing at least one word of the text, ranked by distinct words matched then id; no hit or an absent id is a knowledge gap; the request is the component shape plus optional patterns and assumptions_denied (CQ-17, CQ-42).
- CRITICAL: missing catalogue data leaves a hard constraint unresolved; only recorded data contradicting the request rejects (CQ-21).
- MATERIAL: the trace carries what ontology §11 step 7 lists; the selector writes nothing; it also returns the shortlist's score, tie-tolerance flag, library verdicts, warnings, native implementations and rejected libraries (CQ-5, CQ-23).
- MATERIAL: a build writes `snapshot/<catalogue-hash>/`, validates it and moves a `current` pointer last; the selector reads `--snapshot` or `current` and names it in the trace (CQ-20).
- MATERIAL: a record missing a required field or outside a vocabulary goes to the report with its edges; a dangling solves, relations or library_id reference aborts the build; a rejected-list name with no library record stays as text (CQ-22).
- CRITICAL: an assumption the request guarantees is satisfied; one it lists in assumptions_denied rejects the candidate; one it does neither to is unresolved; a free-text precondition is always unresolved (CQ-6).
- CRITICAL: a score never overrides a hard constraint; `select` orders by the request's weights over characteristic ratings, with ties by fewer unresolved conditions, then higher simplicity, then id (CQ-15); that order is evidence for the KG concept judge, not its decision (CQ-42).
- MATERIAL: a concept with no usable Python implementation stays a candidate, flagged, with native implementations listed (CQ-12).

## Critical boundary cases
- CRITICAL: Dijkstra is rejected for a behaviour with negative edge weights and kept for non-negative weights, with the trace (CQ-2).
- CRITICAL: two builds of one catalogue have identical logical content hashes, and one request on one snapshot gives an identical trace (CQ-2, CQ-14).
- MATERIAL: a bad record goes to the report and the build publishes; an unreadable catalogue or failed referential integrity exits with an error and keeps the previous snapshot (CQ-11).
- MATERIAL: no snapshot is a typed error; a differing catalogue hash answers with a stale warning naming both hashes (CQ-13).

## Quality targets
- MATERIAL: ranked reliability, auditability, simplicity; each script at most 500 lines; build at most 60 s and selection at most 2 s on this machine (CQ-14).
- MATERIAL: snapshots are git-ignored; pyarrow and duckdb are pinned under `.claude/dsa_selection` with their own virtual environment (CQ-16).

## Details settled from the ontology and the create-contract references (CQ-5, CQ-23)
- MATERIAL: find lower-cases words, splits on anything not a letter or digit, matches whole words against pattern name, definition and aliases, and ignores a fixed English stop-word list; each hit returns the pattern's id, definition and class, the class's operation names with aliases, and the union of the assumption terms of the concepts reached through that class, so the agent can write valid terms.
- MATERIAL: an existing component works unchanged; patterns is given instead of problem, and both present or both absent is a typed error; the guarantee field is assumptions_guaranteed and summary carries the behavioural description; a framework component is checked first, before any malformed-request or absent-id rule, and gets a distinct "not selected" result.
- MATERIAL: own patterns have id `<entry-id>:behaviour`; split ids are `<problem>[:exact|:approximate][:batch|:streaming]`.
- MATERIAL: the catalogue hash is SHA-256 of the file's bytes; the logical hash covers sorted table rows and the rejection report, excluding the manifest timestamp.
- MATERIAL: scores and tie tolerance use create-contract's formula; rejected candidates list every failed constraint and are ordered by score then id; unresolved candidates rank in the same list; all reached concepts rejected gives a trace with no candidates, not a knowledge gap.
- MATERIAL: a reject recommendation blocks a library everywhere; a rejected-list item blocks it for that entry only; loc_budget's effective budget is the smaller of the request's value and 500, and absent means 500; USES rows come from relations.uses only; cost bounds use create-contract's comparison.
- MATERIAL: each pre-defined intent holds find text, a select request and an expected outcome; the evaluation passes only when all match.

## Unknowns
None open. The Architect approved all points on 2026-11-01 (CQ-43, CQ-44).
