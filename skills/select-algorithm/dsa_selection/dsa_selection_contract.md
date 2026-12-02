# DSA selection contract

> **Published copy.** This is the design record of the tool as first built in the Architect's own repository, where it lived at `.claude/dsa_selection/` beside `.claude/skills/select-algorithm/`. In this skill the tool is `dsa_selection/` beside `SKILL.md`; `<create-contract>` stands for the create-contract skill folder, whose catalogue (`catalogue/algorithms.json`) and three rule scripts (`create_contract_scripts/`) the tool now ships as pinned copies; machine paths, run ids and private project names are replaced by neutral wording. SC-4 (the work touched only allowed paths of the source repository) is not shipped, and SC-5 checks the pinned rule scripts instead of the installed create-contract folder.

## CC-0 Metadata
- Contract: DSA selection (ontology Parquet builder and selection tool)
- Path: `.claude/dsa_selection/dsa_selection_contract.md`
- Repo: the Architect's working repository
- Date: 2026-10-30
- Status: Draft
- Authority chain: the Architect's own agent instructions (the repository's agent rules do not bind this tool, CQ-34); reference ontology document (a project ontology document, not published)

## CC-1 Objective and general behaviour

Objective: Build a small, repeatable pipeline that turns the create-contract catalogue (algorithms.json) into versioned ontology Parquet data, and a Claude Code tool that uses that data to select suitable algorithms for a stated behaviour. The ontology specification you gave me (a project ontology document) is the contract's reference for node types, relationships, Parquet tables and selection rules.

Behaviour: Running the builder on the same catalogue produces the same logical ontology data (problem classes, behavioural patterns, concepts, software artifacts and their relationships), or a report of the records it rejected. Given a defined behaviour, the tool's skill separates it into behavioural needs, ranks them by importance, classifies each into a problem class and a behavioural pattern under adversarial audit, and then decides the needs one at a time, most important first. For each need, a deterministic two-hop traversal reaches DSA concepts and removes those whose hard constraints fail, keeping unknown conditions visible as unresolved. An independent pragmatist then proposes the solution in common engineering use for the need, one the traversal did not reach, so the catalogue's gaps do not decide the outcome. An independent evaluator chooses the concept that best fits the need from the traversal's concepts and the pragmatist's candidate together, and another independent evaluator chooses its software library or pure Python. Every later need is decided under all earlier decisions. Each decision is written to the contract, or to a Markdown file for a test or an implementation without a contract. Each `select` still returns a selection trace: why each fits, under what conditions, which implementations exist, and which were rejected and why.

Non-goals: Changing algorithms.json or the create-contract skill; web research by the builder, the command line or any role other than the pragmatist and the KG helper; a Neo4j or other graph-database load; LLM calls inside the builder or the selector's command line, which are the skill's subagents' work; reopening a decision already made; repairing catalogue gaps by guessing, or adding the pragmatist's candidates to the catalogue; any change to the host project's production code. Everything lives under .claude/ in this worktree.

Success: Two builds of the same catalogue give identical logical content hashes; every catalogue record is either in the ontology or in the rejection report; the tool rejects Dijkstra for a behaviour with negative edge weights and keeps it for non-negative weights, returning the trace; a need with no real fit is labelled a knowledge gap, naming the fittest class and pattern rather than presenting them as a fit, unless the winning design's final evaluation states a real fit; each need's decision record passes `check-record` and names its classification with its audit outcome, both designs with their evaluations, the winner's concept and library, and the fixed conditions it was decided under; when the catalogue lacks the plain solution a need calls for, such as backoff with jitter for paced retries, the pragmatist's design is judged beside the adapted KG design and wins when it fits the need better.

## CC-2 Intended behaviour

### Current behaviour
The create-contract catalogue is one JSON file holding algorithm classes, problems with definitions, entries (algorithms, data structures, techniques, paradigms) and library records. The reference ontology is only a document: it describes a graph from problem to behaviour to concept to implementation, but no data has that shape. So when an engineer or agent has a defined behaviour, nothing can answer which algorithms fit, under what conditions and why others do not; someone has to read the catalogue by hand. The create-contract skill has its own mechanism over this file, which takes a JSON component block and returns a shortlist, but it is switched off and has no ontology shape.

The first version of this tool built the snapshot and added `find` and `select`. In it, an agent enters the graph through a word search: `find` ranks patterns by shared words, the agent picks from those hits, and `select` filters and ranks what the picks reach. The ontology therefore starts working only after the most important decision has been made from text. A pilot against two hackathon winners on 2026-11-01 measured the effect: only 5 of 12 needs got the same result across three wordings of the same need, and 4 needs got a pick in some wordings and a knowledge gap in others. Needs were also decided independently, so nothing carried one decision into the next.

The second version classifies against the ontology and decides needs in sequence, as described below without the pragmatist. Its replay on 11 hackathon winners on 2026-11-02 matched the winner's approach on 26 of 40 comparable needs. Most misses came from the catalogue, not the process. The catalogue has no entry for backoff with jitter or rate limiting, for a plain substring scan, a seeded random draw or a conversation history buffer. It has hash tables, but no dictionary pattern links to them. When a need's only reachable concepts were too sophisticated for it, the evaluator could rank only those, so a short conversation got virtual context paging and direct REST calls got a tool protocol. When nothing was reachable, the need ended with no acceptable option even where a plain solution was obvious.

### Desired behaviour
Two separate pieces work in sequence. The **builder** reads the catalogue, maps every record into the ontology's four node types and their relationships, and writes a versioned snapshot of Parquet data plus a report of anything it rejected. The **selector** is the Claude Code tool. It writes nothing, and reads a snapshot plus the current catalogue's hash. Given a chosen behavioural pattern, it follows the relationships to candidate concepts and their software artifacts, removes the candidates whose hard constraints fail, marks conditions it cannot decide as unresolved, orders what remains, and returns a selection trace. It also lists the problem classes, and the patterns of one class, so that agents classify against the ontology's closed vocabulary. The **`select-algorithm` skill** runs the selection process below over those commands.

### The selection process
A selection is a sequence of decisions, one behavioural need at a time, most important first. The main agent following the `select-algorithm` skill classifies, reclassifies and writes requests. For each need, these subagents run, and no others: an adversarial audit of the problem class, an adversarial audit of the behavioural pattern, a KG concept judge, a KG library judge, a KG helper, a pragmatist, one design judge for each design, which evaluates every version of that design, and a final judge (CQ-48). Two proposers each put forward one design fitted to the need: the KG helper adapts the concept and library the KG judges chose from the traversal, and the pragmatist puts forward the solution in common engineering use. Proposers never judge, and judges never propose. Every judge judges fit to the need as specified, giving no credit for elegance or for simplicity. The command line stays free of LLM calls and only reads the ontology, so every judgement belongs to a named agent, and every graph step is deterministic. One snapshot is resolved at the start and named on every command, so the whole sequence reads one ontology. The builder and selector follow the reference ontology, and a departure needs a logged Architect ruling. Keeping one class per need, where the ontology keeps several plausible ones, is such a ruling (CQ-42).

A **real fit** means a pattern's definition, or a design's, describes the need's own behaviour, inputs and outputs, and no requirement central to the need falls outside it. Shared vocabulary is not enough. A need for shortest routes over non-negative costs is a real fit for `sssp-nonneg-weights`. A need to pace retries against a failing service is not a real fit for `feedback-driven-task-retry`, which repeats a task until an external success signal passes or an attempt cap is reached, with no pacing of calls, although both say "retry".

**Stage 1: classify everything once, before any decision.**
1. The main agent separates the behaviour into needs. A compound need stays whole if one problem class and one behavioural pattern covers it, meaning they are a real fit for all of it. It is split only if none does, and only into behaviours that can each be classified separately.
2. It ranks the needs by importance: how much harm a bad decision on that need would do to the system's purpose. The ranking has no ties, so the main agent breaks any tie and states why.
3. For each need, it reads the ontology's list of problem classes and chooses one, then reads that class's behavioural patterns and chooses one. It may read any class's patterns before committing, and fittest means across all classes. It always names the fittest class and pattern, and states whether they are a real fit or only the fittest available. Word search plays no part in this choice. The split, ranking and classifications are written to the decision record when stage 1 ends, with undecided results null.
4. For each need, one adversarial audit attacks its problem class, and also whether the need is correctly split and ranked, and whether its text states every requirement the behaviour places on it. A requirement the text omits cannot count against any candidate later, so the audit's correction adds it to the need's text. One adversarial audit attacks its behavioural pattern. There is no second audit. The main agent applies each correction or disputes it with a reason. A disputed point is unsettled, goes to the Architect, and the whole run waits.

**Stage 2: decide the needs in rank order.** For each need in turn:
1. Confirm its classification. The first need keeps its audited classification. For every later need, the main agent checks its classification again, given all fixed conditions so far and bound by any Architect ruling, and records any change, which is expected. A need that gains a real fit here can end decided. The split and the ranking are not revisited, so every need keeps its rank. A need that has lost its fit goes on without a real fit, and its result follows the rules for result kinds below; there is no fourth result.
2. Write the request and traverse. The main agent writes the request. It names the one classified pattern, carries the need's own stated limits, and carries what the fixed conditions settle under the rule in step 7. It always gives `weights` chosen from the need, and gives no `problem_classes`. A denial or guarantee the need itself states goes in on any need, including the first. The record keeps it for `check-record`. `select` follows problem class to behavioural patterns to DSA concepts, and removes recorded hard contradictions. The eligible concepts remain, with their unresolved conditions.
3. Choose the KG candidate. A fresh KG concept judge sees the need, the fixed conditions and the eligible concepts, and nothing from the pragmatist. It ranks them for this need under the fixed conditions, best first, by how well each fits the need as specified, or returns "none acceptable" with a reason. Neither elegance nor simplicity earns credit, and only when two concepts fit equally does the simpler rank first. Scores are evidence about the concepts, not the decision. A fresh KG library judge then assesses the options for the first-ranked concept: every library offered for it, meaning its usable non-native libraries that are not reject-rated or blocked for that concept, for this need under the fixed conditions. A library fails only when it contradicts the need or a fixed condition: a recorded incompatibility, or a language or runtime that cannot work with an earlier decision's. A mere difference of ecosystem is not a failure. Each failure is noted with its reason, and among the libraries that do not fail the judge chooses the best fit. Native implementations are assessed only for a concept with no offered library, and a chosen native counts as that need's library. If there is none, the concept fails with that reason. Only if every option for a concept fails does the judge take the next concept in the ranking, with no new ranking. If every concept fails, the first-ranked concept whose from-scratch estimate meets the `loc_budget` rule becomes the KG candidate as a from-scratch build, flagged; an absent estimate does not qualify. The KG candidate is that concept and its library, or none.
4. Propose the pragmatic candidate. A fresh pragmatist sees the need, the fixed conditions and the ids of every concept `select` reached, eligible or rejected, and nothing else: no scores, ranking, reasons or trace, and nothing from the KG judges or the KG helper. It proposes the solution an experienced engineer would most commonly write for this need, choosing by how common it is in practice, not by judging its fit. The candidate must not be any concept `select` reached, so a concept the hard constraints rejected cannot return this way. A catalogue concept that `select` did not reach may be proposed under its own name. If the most common solution is a reached concept, the pragmatist proposes the most common one that is not, or says none exists, with a reason. It draws on its own knowledge or the web, and it chooses its own library: a widely used library, or pure Python, which it may choose only when the code is simple enough to write reliably for the need. It proposes even when the traversal left nothing eligible, and it never ranks or judges.
5. Adapt the KG candidate. A fresh KG helper sees the need, the fixed conditions, the KG candidate's concept row and its chosen library, and nothing from the pragmatist. It adapts that concept and library to the need as well as it can: how the need's inputs become its outputs, which parts of the library are used and how, and what the need's stated limits require. It may use its own knowledge or the web. It may not replace the concept or the library. A catalogue concept is stated in general form, and this step fits it to the case as the pragmatist fits its own solution.
Both proposals are designs in one form: the concept's `id` (the pragmatist's own lower-case hyphenated id, or the catalogue id), its `library` (for the KG design, the `option` string of the KG library judge's chosen verdict, copied exactly, whether a library or a native implementation, with no version or note added; or `pure-python`, or for the KG side a flagged from-scratch build), the `design` as the need's inputs to its outputs, the `assumptions` it requires, its `cost`, and a non-empty list of `sources`, where a proposer's own knowledge may be a source, stated as such. Proposers state no failure modes; judges find them.
6. Judge each design. Each design has its own design judge, a fresh subagent separate from the other design's judge, which sees the need, the fixed conditions and that one design, and never the other design or the other judge's evaluation. Every design judge applies the same rubric. It lists the design's capabilities: each requirement the need states that the design meets, and how. It lists the design's failure modes itself, from the need and the design, each with the requirement or fixed condition it affects, a severity and a reason. A failure mode is **critical** when, in the use the need describes, a requirement the need states or a fixed condition would go unmet. It is **major** when every such requirement is met, but one only partly or only under an assumption the need does not grant, or a limit the need states is at risk. Everything else is **minor**. The judge also states whether the design is a real fit for the need.
7. Revise. Each proposer receives its own design's evaluation, and nothing about the other design, and revises its design to remove the failure modes while keeping the capabilities, keeping its concept and library. Each design's own judge evaluates the revised design as in step 6.
8. Fix. A design whose second evaluation has a critical or major failure mode goes back to its proposer once more, to change only what those failure modes require, keeping its concept and library. Its judge evaluates the whole design again as in step 6. A design with no such failure mode skips this step.
9. Decide. A fresh final judge sees the need, the fixed conditions, each design's final version and its final evaluation. It declares the winner by fit to the need as specified, weighing each design's capabilities against its failure modes. Neither elegance nor simplicity earns credit, and only when both fit equally does the simpler design win. A design whose final evaluation has a critical failure mode cannot win. If no design can win, the final judge returns "none acceptable" with a reason. When only one design exists, because the KG side has no candidate or the pragmatist found none, that design goes through steps 6 to 8 alone, and the final judge accepts it or returns "none acceptable".
10. Write the decision. The winner's concept and library, and the facts they fix, go in the decision record: the contract when one exists, otherwise a Markdown file named by the caller. For a KG winner, those facts are the concept's required assumptions and unresolved conditions as the snapshot records them and the library's ecosystem, version and recorded incompatibilities; any assumption the KG helper added reaches later agents as text. For a pragmatist winner, the concept's facts are the assumptions its final design states, and the library's are what the pragmatist recorded. A stated assumption is in a proposer's own words, so it reaches later agents as text only, unless it is a term the snapshot records, which then follows the rule below like any term. Each fact carries the need it came from. The record keeps every version of both designs, every evaluation and the final decision, or the pragmatist's reason that none exists. Each fact becomes a fixed condition. The decided winner's final design also reaches every later agent, whole and as text, so that each later design is built to work with how the earlier needs are built; in this contract, the fixed conditions an agent sees include every earlier decided need's winning final design (CQ-49). A losing design, and the design of a knowledge gap or a need with no acceptable option, reaches no later agent. A required assumption is an obligation the decision depends on, not a fact, unless the record states its truth (`true` or `false`) and the data it covers. The main agent records those two fields, citing the need's statement or a recorded fact. If neither states them, the truth stays null, and the term stays out of later requests. In a later request, a term goes in `assumptions_guaranteed` or `assumptions_denied` only when the decision settles it for that need's own data, which is strict: the later need must operate on the same data the decision covers, and the decision's recorded condition must state the term's truth for that data. The main agent judges this and cites its source. If either is uncertain, the term stays out, and the condition reaches later agents as text only. An inherited unresolved condition stays unresolved. Everything else, including ecosystem, version and incompatibilities, goes to every later agent as text.
11. Check the record. `check-record` runs after each write. A violation stops the run and is reported to the Architect, because a written decision cannot be repaired by reopening it.

A need's result is one of three kinds, and only the first adds fixed conditions. Which kind follows from what was chosen:
- **Decided:** the winner has a library, `pure-python` or a flagged from-scratch build, and its final evaluation states that its design is a real fit for the need, whatever the classified pattern's fit.
- **Knowledge gap:** the winner's final evaluation does not state a real fit, or there is no winner and the classified pattern is not a real fit. Evaluation still runs and the result is labelled, but it adds no fixed condition, so a weak pick never constrains a better-fitting need. So a winner without a stated real fit records a knowledge gap, even on a need whose pattern is a real fit.
- **No acceptable option:** the classified pattern is a real fit, but there is no winner: no design reached the final judge, or the final judge accepted none. This describes constraints rather than a catalogue gap.

Decisions flow one way. A less important need never changes a more important one, and a decision is never reopened. If a later need has no good option under the fixed conditions, that is its recorded result and the earlier decisions stand.

A tool error, an absent id, a stale or staleness-unknown warning, or a subagent failure stops the run with no retry. It is reported and is never recorded as a knowledge gap. A run that stopped or waited for the Architect resumes at the first undecided need, restarted from its first step with fresh agents, keeping every written decision. The Architect's ruling is added to the record without rewriting any entry, and a ruling can acknowledge a named record violation or a stale snapshot, which later checks then honour. The run keeps its named snapshot, and rulings bind fresh agents. A stage 1 wait resumes by applying the ruling and starting stage 2 at rank 1. A violation the Architect does not acknowledge ends the run, keeping its record, since a written decision cannot be reopened.

What changes, compared with the first version: the entry into the graph becomes classification against the ontology rather than word search, and needs are decided in sequence rather than independently. Each need gets two designs fitted to it, one adapted from the KG judges' choice by a KG helper and one proposed by a pragmatist; independent judges evaluate each, both proposers revise from their own evaluation, and a final judge declares the winner (CQ-48). The decision record keeps both designs and every evaluation. The command line gains `classes`, `patterns` and `check-record`. `find` stays as a lookup outside the process. What stays the same: the builder, the snapshot, `select`'s constraint evaluation and trace, the first version's commands and tests, the catalogue, the create-contract skill and the host project's production code. Out of scope: web research by anyone but the pragmatist and the KG helper, adding pragmatist designs to the catalogue, graph databases, and LLM calls inside the builder or the command line.

### Why this works
The catalogue already separates behaviours finely. A concept's `solves` list names variants such as shortest paths with non-negative weights versus general weights, so whether a concept applies can be decided from recorded fields rather than from similar wording. The builder's logical content depends on no clock, randomness or network, so equal input gives equal logical content, which makes every deterministic step reproducible.

Classifying against the ontology's closed lists replaces a word-overlap entry with one decision that an auditor can check. Each pattern belongs to exactly one class, measured on the current snapshot as 718 patterns and 718 links, and the largest class holds 69 patterns. So two choices narrow 718 options to one without any search. Separating the roles means no agent grades its own work. Deciding in importance order means the most consequential choice is never constrained by a lesser one, and recording fixed conditions means later decisions read the same facts rather than an impression of earlier ones. Wording can still affect the main agent's classification, and that is the risk the audits and the replay measure.

The catalogue was built from the algorithms literature, so it holds sophisticated methods in depth and lacks much of what engineers write every day. The pragmatist supplies that missing side. A catalogue concept is stated in general form while a proposer fits its solution to the case, so the KG helper fits the KG choice to the case before anything is compared, and the two designs are compared like with like. Each design is evaluated by its own judge, who finds the failure modes from the need rather than from the proposer, so no proposer chooses what it is tested on, and one rubric with fixed severities keeps the two judges' grades comparable. Both proposers get the same feedback rounds, and a revision keeps its concept and library, so the contest stays between the KG choice and the common solution instead of drifting into one design. A sophisticated concept the need requires still wins, because a plain design that leaves a stated requirement unmet carries a critical failure mode.

### Scenarios
- Ordinary success: a behaviour needing shortest routes over non-negative costs is one need, classified as `graph_paths` and `sssp-nonneg-weights`. The traversal returns Dijkstra among the eligible concepts with its condition, its implementations and the rejected alternatives. The KG judges choose Dijkstra and a library, the KG helper fits them to the routes, the pragmatist's design is judged beside it, the final judge declares the Dijkstra design the winner, and everything goes in the decision record.
- Sequence: a two-need behaviour has its stored data structure decided first, as the more important need. Its chosen library's ecosystem is then a fixed condition when the second need is classified again and evaluated. A library that conflicts with it fails with that reason.
- Library failure: every library of the best concept fails, so the KG library judge takes the next concept in the KG concept judge's ranking and assesses its libraries, with no new concept ranking.
- Boundary: a behaviour with negative edge weights, whose request chooses the general-weights pattern and denies `nonneg_weights`, reaches Dijkstra through the sibling non-negative pattern and rejects it, saying it does not support the chosen pattern and that `nonneg_weights` is denied. The agent writing the request adds that denial.
- Unknown condition: a candidate whose condition the request does not settle stays listed as unresolved, not accepted and not rejected.
- Outside candidate wins: a need to pace retries against a failing service is classified to its fittest pattern, which is not a real fit, and nothing the traversal reaches paces calls. The pragmatist proposes exponential backoff with jitter in pure Python, and its judge finds no critical failure mode and states a real fit. The adapted KG design keeps a critical failure mode, since it does not pace calls. The final judge declares the pragmatist's design the winner, and the need is decided with its stated assumptions as fixed conditions.
- Sophisticated concept wins: a need to reject and redo a draft until every claim is cited reaches `reflexion`. The pragmatist proposes a single check pass, and its judge finds a critical failure mode: the draft is never redone, which the need requires. A revision cannot change its concept, so the failure mode stays, and the final judge declares the adapted `reflexion` design the winner.
- Failure: a need with no real fit, whose winning design's final evaluation states no real fit, is labelled a knowledge gap and adds no fixed condition.
- Over-constrained: a need with a real fit has every concept filtered out under the fixed conditions, so the KG side has no candidate, and the pragmatist's design keeps a critical failure mode against a fixed condition after its fix round, so it records no acceptable option.
- Audit disagreement: the audits and the main agent do not settle a classification, so it goes to the Architect and the run waits.
- Prohibited: a malformed catalogue record is neither dropped silently nor filled in by a guess; it goes to the rejection report. A later need never reopens an earlier decision, and the agent that classifies a need never evaluates its concepts or libraries. A proposer never judges, a judge never proposes, and no design judge sees the other design.

### What the builder writes
Catalogue classes become problem classes, problems become behavioural patterns, entries become concepts, and libraries become software artifacts. Only these four record kinds count for coverage.

A problem normally becomes one pattern with the problem's own id, its definition, and a name made from that id. It splits in two steps. First, if it has concepts in both the exact and the approximate family, it becomes `<problem>:exact` and `<problem>:approximate`. Then, within each resulting pattern, if concepts have `streaming` or `online` and others have `offline`, that pattern becomes `:streaming` and `:batch`. Otherwise it stays unsplit. So exact streaming and exact offline concepts plus one heuristic offline concept give `<problem>:exact:streaming`, `<problem>:exact:batch` and `<problem>:approximate`. A split pattern's name carries the words for its family and mode. A concept with both streaming and offline modes goes in both patterns. A concept with `not_applicable` exactness goes in every family and does not itself cause a split. A concept with none of those three modes goes in the batch pattern, or the unsplit one if there is no split. Every other mode, such as `parallel`, stays a property on the edge.

A concept that solves no problem gets its own pattern, id `<entry-id>:behaviour`, under its class. It takes the entry's name and aliases, and its definition is the entry's inputs and outputs. Concepts therefore always connect.

Libraries connect through `IMPLEMENTED_BY`. An entry's implementations and native implementations give ordinary edges. Each item in an entry's `rejected` list whose library has a record gives an edge with status `REJECTED` and its reason, even if the library implements other concepts; a library with only such edges is still published. A library with no edge of either kind goes to the rejection report and is not published. A `rejected` item with no library record stays as text on the concept.

Two hashes exist. The catalogue hash is the SHA-256 of the catalogue file's bytes and names the snapshot folder. The logical hash covers the sorted rows of all tables and the rejection report, which lives in the snapshot folder, and excludes the manifest's timestamp.

### What a request contains
A `select` request is JSON in create-contract's component shape, and an existing component works unchanged: `id`, `summary` (the behavioural description), `problem`, `problem_classes`, `params`, `scale`, `param_relations`, `cost_bounds`, `determinism_allowed`, `exactness_allowed`, `modes_required`, `assumptions_guaranteed`, `stable_required`, `in_place_required`, `distributed`, `weights`, `loc_budget`, `edge_cases` and `tradeoffs`. Two optional fields are new: `patterns`, which is given instead of `problem`, and `assumptions_denied`. A component marked `framework` true, which also carries `framework_reason`, `sources` and `pinned_version`, skips selection as it does today. `select` checks this first, before any rule for malformed requests or absent ids: such a component may omit `problem` or name one the snapshot lacks, and it gets a distinct "not selected: framework component" result. A problem id in either field that was split means all of its patterns. The main agent fills these for each need, from the behavioural description, the to-spec specification and the fixed conditions so far. It adds a denial when the need rules an assumption out, or a fixed condition settles it for that need's own data. It names exactly one pattern, the need's classified one. The `patterns` listing returns the terms it needs: each row gives the pattern's id, definition and class, the class's operation names with aliases, and the union of the assumption terms of the concepts reached through that class. `find` returns the same row form for word hits.

### How select decides
Each assumption a candidate requires has one of three outcomes: listed in `assumptions_guaranteed` is satisfied, listed in `assumptions_denied` rejects the candidate, and listed in neither is unresolved. Nothing in a request can settle a free-text precondition, so it is always unresolved.

A candidate is rejected only on recorded data. If the catalogue lacks the data, that constraint is unresolved. A rejected candidate lists every constraint it fails. Unresolved candidates stay in the same ranked list as confirmed ones, and unresolved conditions affect order only as a tie-break. Scores and the tie-tolerance flag use the same formula and constant as create-contract's `encyclopedia.py`. Rejected candidates are ordered by that score, then id, and are the nearest ineligible entries. If every reached concept is rejected, the result is a trace with no candidates, not a knowledge gap.

Two different things are called rejected for libraries. A library with a `reject` recommendation in its own record is never offered for any concept. An item in one entry's `rejected` list blocks that library for that entry only. Both appear in the trace with their reasons. A concept has a usable Python implementation if create-contract's `_has_library` rule accepts it and its library is not reject-rated; without one it stays a candidate, flagged, with native implementations listed. The same test decides "no library" for `loc_budget`, whose effective budget is the smaller of the request's value and 500.

### How selection is proven
Each pre-defined intent holds a class, a pattern, the `select` request an agent would write, and the expected outcome. An evaluation runs them through `classes`, `patterns` and `select` with no create-contract and no LLM, and passes only when all of them match. That proves the deterministic commands only. The process itself is proven by the replay in CC-8.

### Invariants
- Every catalogue record is in the ontology or in the rejection report.
- An unknown condition is never treated as satisfied.
- The builder alone writes ontology data; the selector alone evaluates hard constraints and computes scores, and it interprets no free text for suitability: only recorded fields decide, and free text is shown to agents or left unresolved. This covers catalogue concepts; the pragmatist's design has no recorded fields, so its design judges check it.
- The auditors, the KG judges, the KG helper, the pragmatist, the design judges and the final judge are separate subagents from the main agent and from each other, and none judges its own output. Each design keeps one design judge for all its rounds, separate from the other design's judge.
- Needs are decided in rank order, and a decision is never reopened.
- Every later need's classification, request, proposals and evaluations take all fixed conditions so far as input, including every earlier decided need's winning final design (CQ-49).
- The KG concept judge sees only concepts that passed the hard constraints.
- Design judges find failure modes themselves, from the need and the design, and apply one rubric with fixed severities; no design judge sees the other design or the other judge's evaluation, and a design whose final evaluation has a critical failure mode never wins (CQ-48).
- Every judge ranks or decides by fit to the need as specified; simplicity decides only between options that fit equally.
- The pragmatist never sees scores, rankings or trace details; neither proposer sees the other side's design or any evaluation but its own design's, neither judges, and a revision keeps its design's concept and library.
- Word matches never decide a class, a pattern or suitability.

### Behaviours
- B-1: WHEN the builder runs on a catalogue, THE builder SHALL write a snapshot holding the four node types and their relationships in the reference ontology's vocabulary, as the ontology's seven §17 Parquet tables plus one table for `USES` (CQ-7.1).
- B-18: THE builder SHALL apply these record rules (ontology §4 to §7, CQ-23.6, CQ-5.1):
  - Coverage counts four record kinds: classes, problems, entries, libraries.
  - Required fields are only those fixing identity and links. Class: `id`, `label`. Problem: id, `class`, `definition`. Entry: `id`, `name`, `kind`, `problem_class`. Library: `id`, `name`, `ecosystem`.
  - Any other ontology property the catalogue lacks is written `UNKNOWN` or `NOT_APPLICABLE` and passes validation.
  - Source URLs stay unchecked, with verification status recorded.
  - Vocabularies are the ontology's, extended by CQ-8.1 and CQ-23.3, plus the catalogue's own values.
  - The concept row keeps every field the selector reads: original `kind` (`concept_type` does not replace it), exactness, determinism, modes, stable, in-place, distributed model, assumptions, preconditions, costs with lower-bound and incomplete flags, from-scratch estimate, ratings, library verdicts and warnings.
  - The selector reads those fields from the snapshot, never from the catalogue.
  - The `ProblemClass` row keeps the class's operations and aliases, so a bound's operation name resolves to its canonical name before the cost check.
  - `support_mode` comes from exactness: `exact` to `EXACT`; `approx_factor`, `approx_scheme`, `probabilistic_answer` to `APPROXIMATE`; `heuristic` to `HEURISTIC`; `not_applicable` to `NOT_APPLICABLE`.
  - `USES` rows come from `relations.uses` only.
- B-19: WHEN a `select` request is malformed, THE selector SHALL return a typed request error, distinct from a knowledge gap, per ontology §11 step 1 (CQ-23.1).
- B-2: WHEN the builder runs twice on the same catalogue, THE builder SHALL produce identical logical content hashes; the manifest's build timestamp stays out of that hash (CQ-23.4).
- B-3: WHEN a catalogue record cannot be mapped, THE builder SHALL record it and its reason in the rejection report.
- B-4: WHEN an agent needs to classify a need, THE command line SHALL provide two closed lists: `classes` returns every problem class with its id, name, description and operation names, and `patterns --class <id>` returns that class's behavioural patterns, each with id, definition, class, the class's operations with aliases, and the union of assumption terms of the concepts reached through that class. `find` stays a word lookup returning the same row form: it returns patterns whose name, definition or aliases contain at least one of its words, ranked by the number of distinct words matched, then id, with words lower-cased, split on anything that is not a letter or digit, matched whole, and a fixed English stop-word list ignored. The `select` request is create-contract's component shape plus the optional fields `patterns` and `assumptions_denied`, with `problem` accepted in place of `patterns`. The selector never uses word matches to decide suitability.
- B-20: THE main agent SHALL separate the behaviour into needs, keeping a compound need whole if one class and one pattern is a real fit for all of it and otherwise splitting it into separately classifiable behaviours, and to rank the needs before any decision by how much harm a bad decision on each would do to the system's purpose.
- B-21: WHEN classifying a need, THE main agent SHALL choose the fittest problem class and pattern across all classes, reading `classes` and any class's `patterns`, without using `find`, and SHALL state whether they are a real fit or only the fittest available.
- B-22: WHEN the main agent has finished stage 1, THE skill SHALL run, for each need, one adversarial audit subagent on its problem class, split, rank and the completeness of the need's text, and one on its behavioural pattern, and SHALL run no other audit.
- B-23: WHEN the main agent disputes an audit's correction, THE skill SHALL present the disagreement to the Architect, and the whole run SHALL wait.
- B-24: THE skill SHALL decide needs strictly in rank order, and SHALL NOT reopen a written decision.
- B-25: WHEN a need after the first comes up for decision, THE main agent SHALL check its classification again given all fixed conditions so far, record whether it changed, and SHALL NOT revisit the split or ranking.
- B-26: WHEN a need's classification is confirmed, THE main agent SHALL write the `select` request naming that one pattern, with `weights` chosen from the need and no `problem_classes`, placing a term in `assumptions_guaranteed` or `assumptions_denied` only when the need states it or a decision covering that need's own data records the term's truth, and leaving inherited unresolved conditions out.
- B-37: WHEN `select` has run for a need, THE skill SHALL have a fresh pragmatist that sees only the need, the fixed conditions and the ids of every concept `select` reached propose, in the design form CC-10 defines, the solution an experienced engineer would most commonly write for the need, which is none of those ids, with its own `id`, one library or `pure-python` (allowed only when the code is simple enough to write reliably for the need) and a non-empty list of sources, or state with a reason that none exists; the pragmatist SHALL NOT see the KG judges' choice or the KG helper's design, and SHALL NOT rank or judge any concept (CQ-46, CQ-48).
- B-27: WHEN `select` has run for a need, THE skill SHALL have a fresh KG concept judge that sees the need, the fixed conditions and only the eligible concepts either rank them for the need under the fixed conditions, best first, by fit to the need as specified, treating scores as evidence, giving no credit to elegance or simplicity, with the simpler first only between concepts that fit equally, or return "none acceptable" with a reason (CQ-48).
- B-28: WHEN a concept is the best remaining in that ranking, THE skill SHALL have a fresh KG library judge assess its options for the need under the fixed conditions and choose one or fail each with its reason. Its options are its offered libraries, or its native implementations when none is offered, in any language the catalogue records. Failure means a contradiction with the need or a fixed condition, and a mere difference of ecosystem is not one.
- B-29: WHEN every option for a concept has failed, THE skill SHALL take the next concept in the existing ranking and apply B-28, with no new concept ranking; WHEN every concept has failed, the first-ranked concept whose from-scratch estimate meets the `loc_budget` rule SHALL become the KG candidate as a flagged from-scratch build, and otherwise the KG side has no candidate.
- B-38: WHEN the KG judges have chosen a concept and library for a need, THE skill SHALL have a fresh KG helper that sees the need, the fixed conditions, that concept's row and that library, and nothing from the pragmatist, write a design in the form CC-10 defines that adapts that concept and library to the need without replacing either (CQ-48).
- B-39: WHEN a design exists for a need, THE skill SHALL have a design judge of its own, a fresh subagent separate from the other design's judge, that sees only the need, the fixed conditions and that design evaluate it on the shared rubric: the requirements it meets, the failure modes the judge finds itself, each with the requirement or condition it affects, a severity and a reason, and whether the design is a real fit. A failure mode is critical when, in the use the need describes, a requirement the need states or a fixed condition would go unmet; major when every such requirement is met but one only partly or only under an assumption the need does not grant, or a limit the need states is at risk; and minor otherwise. THE skill SHALL give each proposer its own design's evaluation once to revise, keeping its concept and library, and have the same design judge evaluate the revision; and SHALL give a proposer whose second evaluation has a critical or major failure mode one more round to change only what those require, followed by that judge's evaluation of the whole design (CQ-48).
- B-40: WHEN every design's last evaluation is written, THE skill SHALL have a fresh final judge that sees the need, the fixed conditions, each final design and its final evaluation declare the winner by fit to the need as specified, giving no credit to elegance or simplicity, the simpler winning only on equal fit, and never declaring a design whose final evaluation has a critical failure mode, or return "none acceptable" with a reason (CQ-48).
- B-30: WHEN a need reaches its result, THE skill SHALL write its record in the form CC-10 defines, holding every field that form requires.
- B-31: WHEN a need reaches its result, THE skill SHALL record decided only when the winner's final evaluation states that its design is a real fit; a knowledge gap when the winner's final evaluation does not, or there is no winner and the pattern is not a real fit; and SHALL add no fixed condition from a knowledge gap. A decided KG winner SHALL add the concept's required assumptions and unresolved conditions as the snapshot records them and the library's ecosystem, version and recorded incompatibilities; a decided pragmatist winner SHALL add only the assumptions its final design states and its library's facts, each reaching later agents as text unless it is a term the snapshot records. A decided need's winning final design SHALL reach every later agent whole, as text, among its fixed conditions (CQ-49). A need whose pattern is not a real fit still runs stage 2 on the fittest.
- B-34: WHEN no design wins for a need whose classified pattern is a real fit, because no design reached the final judge or the final judge accepted none, THE skill SHALL record no acceptable option with the reasons, add no fixed condition, and continue with the next need.
- B-32: THE command `check-record` SHALL read a decision record and report a violation for each of: a missing or empty required field; a record with no needs; needs out of rank order; a pattern not in its stated class; a chosen concept not eligible when `select` is re-run on the stored request against the named snapshot; a chosen library not offered for that concept; a next concept taken before the previous concept's options all failed; a later need whose fixed conditions do not contain every condition earlier decided needs added; a decided need with a KG winner whose added conditions omit a term the snapshot records for its concept or library; a guaranteed or denied term with no cited source in the need's statement or the record's conditions, without judging the citation's meaning; and one agent run id recorded in two roles for one need. For the designs it SHALL also report (CQ-48): a need with a result whose designs, evaluations or final decision are null; a missing pragmatist design with no reason; a pragmatist design whose id is any concept `select` reaches, eligible or rejected; a KG design whose concept is not eligible, was taken before an earlier-ranked concept's options all failed, or whose library is not offered for it; a design version missing a required field or with an empty source list; a revision that changes its design's concept or library; a design whose evaluations do not number two, or three exactly when the second has a critical or major failure mode, or whose versions do not match its evaluations; an evaluation whose failure mode has a severity other than critical, major or minor or no reason, or with no real-fit statement; a design whose evaluations name more than one judge run, one judge run evaluating both designs, or a judge run that is a proposer's or the final judge's; a winner that has no design or whose final evaluation has a critical failure mode; a chosen concept or library other than the winner's final design's; a decided need whose winner's final evaluation does not state a real fit; and a decided pragmatist winner whose added conditions omit an assumption its final design states. A violation the record's Architect rulings acknowledge by name is not reported again.
- B-35: WHEN `check-record` reports a violation, a command errors, an absent id is returned, a stale or staleness-unknown warning appears or a subagent fails, THE skill SHALL stop the run with no retry and report it, recording no knowledge gap for that cause.
- B-36: WHEN a stopped or waiting run resumes, THE skill SHALL continue at the first undecided need, keep every written decision, write the Architect's ruling in the record, and bind fresh agents to it.
- B-17: WHEN `select` receives chosen patterns, THE selector SHALL follow the ontology's §11 path from each chosen pattern's problem class to that class's behavioural patterns, then along `SUPPORTED_BY` to concepts (CQ-18.1). THE builder SHALL publish no concept or software artifact node without a relationship connecting it to that canonical path (CQ-18.3).
- B-5: WHEN a concept reached through a sibling pattern supports none of the chosen patterns, THE selector SHALL reject it with that reason, also naming any assumption the request denies (CQ-18.2). A concept supporting at least one chosen pattern is evaluated as a candidate. WHEN a candidate violates any hard constraint below, THE selector SHALL move it to the rejected list with every failed constraint:
  - Not a concrete choice: its class is `analysis_technique` or `design_paradigm`, or its original `kind` is other than algorithm or data structure. The exception is a technique in one of B-13's five agentic classes, which is a concrete choice, because those classes record the agentic methods a caller builds as techniques (CQ-45).
  - Has at least one recorded cost, and all are lower bounds or incomplete. A concept with no recorded cost is not rejected by this rule.
  - Cost bounds, read with `param_relations`, using create-contract's comparison.
  - Allowed determinism, allowed exactness, required modes.
  - Stability, in-place and distributed requirements.
  - `problem_classes`: its primary class must be listed, when the request has that field.
  - `loc_budget`: no library, and a from-scratch estimate over the smaller of the request's value and 500; absent means 500.
  - An assumption listed in `assumptions_denied` (CQ-6.1).
- B-6: WHEN a candidate requires an assumption the request neither guarantees nor denies (CQ-6.2), or carries a free-text precondition (CQ-6.3), THE selector SHALL keep the candidate and mark that condition unresolved.
- B-7: WHEN candidates remain after hard constraints, THE selector SHALL rank them by the request's weights over the catalogue's characteristic ratings (CQ-15.1), breaking ties by fewer unresolved conditions, then higher simplicity rating, then id (CQ-15.2).
- B-8: WHEN a selection completes, THE selector SHALL return a selection trace with what ontology §11 step 7 lists: the matched problem class and pattern; per candidate, why it fits, its conditions as checked, its complexity, its implementations with language and version, and its evidence with dates; per rejected candidate, why it was rejected; and unresolved conditions. The selector writes nothing (CQ-23.5).
- B-9: WHEN `find` has no hit, or a request names a problem or pattern id absent from the snapshot (CQ-17.2), THE selector SHALL return an explicit knowledge gap and no candidate.
- B-10: THE selector SHALL be a Python command line that a project skill under `.claude/skills` tells Claude Code how to call (CQ-3.1).
- B-11: THE selector SHALL be usable as a substitute for the current `algorithms.json` mechanism inside create-contract (CQ-4.2): it SHALL accept the component shape of create-contract's requirements block (CQ-5.1), extended as `select` defines (CQ-17.4), and return at least what the current shortlist returns: eligible entries ranked with score and tie-tolerance flag, nearest ineligible entries with the constraint each breaks, and each entry's library verdicts, warnings, native implementations and rejected libraries (CQ-5.2). This work leaves the skill unchanged; the swap is a later contract (CQ-5.3).
- B-13: THE builder SHALL map entry kind `algorithm` to `ALGORITHM`, `data_structure` to `DATA_STRUCTURE`, `technique` to `TECHNIQUE` and `paradigm` to `PARADIGM`, except that an entry in the classes `agent_control`, `agent_infrastructure`, `agent_memory`, `llm_program_optimization` or `retrieval_rag` SHALL map to `AGENTIC_METHOD` (CQ-8.1).
- B-14: THE builder SHALL store a catalogue strength or weakness that names no source in `strengths_catalog` or `weaknesses_catalog` marked unverified, and never in a repository or forum field (CQ-8.2).
- B-15: THE builder and selector SHALL follow the reference ontology except where a logged Architect ruling names a departure (CQ-9.1), and a remaining design question is settled from that document rather than asked (CQ-23.1). WHEN a catalogue problem has concepts in both the exact family (`exact`) and the approximate family (`approx_factor`, `approx_scheme`, `heuristic`, `probabilistic_answer`), THE builder SHALL write one behavioural pattern per family (CQ-9.2); WHEN a request names a split problem id, THE selector SHALL treat it as naming all of that problem's patterns (CQ-9.3).
- B-16: WHEN a catalogue problem has concepts with mode `streaming` or `online` and concepts with mode `offline`, THE builder SHALL write a streaming pattern and a batch pattern for it, placing a concept with both kinds in both (CQ-10.1); every other mode stays a property on the `SUPPORTED_BY` edge, filtered by `modes_required` (CQ-10.2). When a problem needs both splits, exactness comes first and then batch and streaming within each family holding both kinds, with ids `<problem>[:exact|:approximate][:batch|:streaming]` (CQ-23.2). A concept with `not_applicable` exactness links to every family with `support_mode` `NOT_APPLICABLE`, and a concept with none of `streaming`, `online` or `offline` links to the batch pattern (CQ-23.3).
- B-12: THE selection evaluation SHALL run the ontology search over pre-defined intents without running the create-contract skill (CQ-4.3).

## CC-3 Edge cases

| Edge | Condition | Required behaviour | Severity | Rulings |
|---|---|---|---|---|
| EDGE-1 | A catalogue record cannot be mapped | The builder adds it to the rejection report with its reason and still publishes the snapshot | Major | CQ-11.1 |
| EDGE-2 | A candidate has no usable Python implementation, or a library has a reject recommendation | Unless B-5's `loc_budget` constraint rejects it, the selector keeps the candidate, flags it and lists native implementations; a rejected library is never offered and appears in the trace with its reason | Major | CQ-12.1, CQ-12.2 |
| EDGE-3 | The snapshot is missing, or its catalogue hash differs from the current catalogue's | Missing: a typed error telling the caller to run the builder (CQ-13.1). Different: the selector answers with a stale warning naming both hashes (CQ-13.2). The selector never rebuilds (CQ-13.3). If the catalogue cannot be read, it answers with a visible "staleness unknown" warning | Major | CQ-13.1, CQ-13.2, CQ-13.3 |
| EDGE-9 | A concept solves no problem, or a library links to no concept | The concept gets its own pattern from its recorded inputs and outputs, under its class, linked by `SUPPORTED_BY` (CQ-19.1). The library goes to the rejection report (CQ-19.2). Each `rejected` list item whose library has a record gets an `IMPLEMENTED_BY` edge from that concept with status `REJECTED` and its reason, whatever the library's other links (CQ-19.3) | Critical | CQ-19.1, CQ-19.2, CQ-19.3 |
| EDGE-5 | Several snapshots exist | A build writes to a temporary folder, validates it there, moves it to `snapshot/<catalogue-hash>/` and updates a `current` pointer last (CQ-20.1), so a failed build changes nothing. If that folder already exists with the same logical hash, the new copy is discarded; if the logical hash differs, the build exits with an error and changes nothing. The selector reads `--snapshot` if given, otherwise `current`, and names the snapshot in the trace (CQ-20.2) | Major | CQ-20.1, CQ-20.2 |
| EDGE-6 | The catalogue lacks the data to decide a hard constraint | The candidate stays listed with that constraint unresolved (CQ-21.1); only recorded data contradicting the request rejects it (CQ-21.2). Every request asks for a concrete solution, so a recorded kind or class that is not a concrete choice, and at least one recorded cost with all of them lower bounds or incomplete, count as such contradictions. A requested operation with no cost record stays unresolved | Critical | CQ-21.1, CQ-21.2 |
| EDGE-7 | A record lacks a required field or uses a value outside its vocabulary, or a reference dangles | The record and every edge touching it go to the report by id, and the build publishes (CQ-22.1). A `solves`, `relations` or implementation `library_id` reference naming no catalogue record aborts the build (CQ-22.2). A `rejected` list name with no library record is not such a reference: 20 exist today, and it stays as text on the concept. Rejection cascades until stable: a rejected class sends its problems and every entry whose `problem_class` it is to the report, and EDGE-9's rules then apply to the links that survive, so a concept in a surviving class left with no problem gets its own pattern and a library left with no concept goes to the report | Major | CQ-22.1, CQ-22.2 |
| EDGE-10 | A `select` request is malformed: unparseable JSON, an unknown field, an assumption both guaranteed and denied, `patterns` and `problem` both present or both absent, a denied term unknown to the snapshot, or invalid `weights` | The selector returns a typed request error naming the condition, distinct from a knowledge gap; create-contract's existing component fields stay accepted | Major | CQ-23.1 |
| EDGE-4 | The catalogue is unreadable or fails referential integrity | The builder exits with an error and leaves the previous snapshot in place | Major | CQ-11.2 |
| EDGE-11 | A need has no real fit | The classification names the fittest class and pattern and says it is not a real fit; stage 2 runs on the fittest; the result is labelled a knowledge gap and adds no fixed condition, unless the winner's final evaluation states its design is a real fit, which records decided (B-31) | Major | CQ-42, CQ-43, CQ-44 |
| EDGE-12 | A later need has no good option under the fixed conditions | It records no acceptable option with the reasons; earlier decisions stand and the next need proceeds | Critical | CQ-42, CQ-44 |
| EDGE-13 | Every option of every eligible concept fails | Each failure is noted; the first-ranked concept whose from-scratch estimate meets the `loc_budget` rule becomes the KG candidate as a flagged from-scratch build, with an absent estimate listed as unresolved; if none qualifies, the KG side has no candidate and the pragmatist's design is judged alone | Major | CQ-43, CQ-44 |
| EDGE-14 | `select` returns no eligible concept for a need with a real fit | The KG side has no candidate and the pragmatist's design is judged alone. If it does not win, the rejected concepts and reasons go in the record and it records no acceptable option; a winning pragmatist design follows B-31. `select`'s own outcome stays a trace with no candidates | Major | CQ-42, CQ-44 |
| EDGE-15 | `patterns --class` names an unknown class, or a decision record cannot be read | A typed error distinct from a knowledge gap | Minor | CQ-42 |
| EDGE-17 | The pragmatist proposes a concept `select` reached, proposes nothing, or gives an empty source list | A reached id is not a pragmatist design: `check-record` reports it and the run stops. An empty source list or a missing field is malformed output, which stops the run (EDGE-16). "None exists" with a reason is recorded, and the KG design is judged alone | Major | CQ-46, CQ-48 |
| EDGE-18 | A design keeps a critical failure mode after its fix round, or a proposer disagrees with its evaluation | A proposer cannot dispute a judge: it revises, or its design stands as judged. A design whose final evaluation has a critical failure mode cannot win; if neither design can, the final judge returns none acceptable and B-31 or B-34 sets the result | Major | CQ-48 |
| EDGE-16 | A command errors, an absent id is returned, a stale or staleness-unknown warning appears, `check-record` reports a violation, or a subagent fails or returns malformed output | The run stops with no retry and reports it, and no knowledge gap is recorded for that cause. It later resumes at the first undecided need, keeping earlier written decisions | Major | CQ-44 |

## CC-4 Trade-offs and quality targets

| Trade-off | Decision | Target | Rulings |
|---|---|---|---|
| TRD-2 | Candidates are ranked by declared weights, then deterministic ties; a score never overrides a hard constraint | One order for any request; ties by fewer unresolved conditions, then higher simplicity, then id | CQ-15.1, CQ-15.2 |
| TRD-3 | Snapshots are rebuilt rather than committed; dependencies stay outside the host project | Snapshots are git-ignored; `pyarrow` and `duckdb` are pinned in a requirements file under `.claude/dsa_selection` with its own virtual environment; `pyproject.toml` is unchanged | CQ-16.1, CQ-16.2 |
| TRD-1 | Ranking: reliability, auditability, simplicity. Culled: raw speed, held only to a ceiling | Two builds give identical logical hashes and one request gives an identical trace; every candidate and rejection names its reason and source fields; each script is at most 500 lines; build at most 60 s and selection at most 2 s on this machine | CQ-14.1, CQ-14.2, CQ-14.3, CQ-14.4 |

## CC-5 Question log and assumptions

```json create-contract:questions
{"questions": [
 {"id": "AMB-1", "category": "ambiguity", "severity": "Critical", "question": "What form does the Claude Code tool take?", "status": "answered", "answer": "Project skill + CLI", "captured_in": "CC-2"},
 {"id": "AMB-2", "category": "ambiguity", "severity": "Critical", "question": "How does a stated behaviour reach a behavioural pattern without an LLM in the selector?", "status": "answered", "answer": "From the behavioural description and to-spec information; evaluated on pre-defined intents", "captured_in": "CC-2"},
 {"id": "AMB-3", "category": "ambiguity", "severity": "Critical", "question": "How does the request state constraints, and when is a condition rejected versus unresolved?", "status": "answered", "answer": "Add an optional denied list", "captured_in": "CC-2"},
 {"id": "AMB-4", "category": "ambiguity", "severity": "Major", "question": "Which Parquet layout does the snapshot use?", "status": "answered", "answer": "Seven tables plus USES", "captured_in": "CC-2"},
 {"id": "AMB-5", "category": "ambiguity", "severity": "Major", "question": "How are the catalogue's technique and paradigm kinds and its unattributed claims represented, given no matching ontology value?", "status": "answered", "answer": "Extend values, keep honest", "captured_in": "CC-2"},
 {"id": "AMB-7", "category": "ambiguity", "severity": "Major", "question": "Is each catalogue problem exactly one behavioural pattern, or are problems mixing exact and approximate solutions split?", "status": "answered", "answer": "Follow the ontology: split them", "captured_in": "CC-2"},
 {"id": "AMB-8", "category": "ambiguity", "severity": "Major", "question": "Are problems with both batch and streaming solutions also split, as the ontology section 5.3 lists?", "status": "answered", "answer": "Split batch vs streaming", "captured_in": "CC-2"},
 {"id": "AMB-6", "category": "ambiguity", "severity": "Critical", "question": "Does this contract wire the selector into create-contract, or only make it ready to be substituted?", "status": "answered", "answer": "Ready to substitute only", "captured_in": "CC-2"},
 {"id": "AMB-9", "category": "ambiguity", "severity": "Critical", "question": "What is the pattern-finding mechanism, the no-match rule and the request schema?", "status": "answered", "answer": "Agent searches, then selects", "captured_in": "CC-2"},
 {"id": "AMB-10", "category": "ambiguity", "severity": "Critical", "question": "How is Dijkstra rejected, naming the failed condition, when a behaviour allows negative weights?", "status": "answered", "answer": "Follow the ontology path; every concept and library is connected", "captured_in": "CC-2"},
 {"id": "EDGE-9", "category": "edge_case", "severity": "Critical", "question": "How are concepts solving no problem and libraries implementing no concept connected without inventing applicability?", "status": "answered", "answer": "Own pattern; 23 libraries to report", "captured_in": "CC-3"},
 {"id": "EDGE-5", "category": "edge_case", "severity": "Major", "question": "Which snapshot does the selector read, and how does a build activate one?", "status": "answered", "answer": "Hash folder plus pointer", "captured_in": "CC-3"},
 {"id": "EDGE-6", "category": "edge_case", "severity": "Major", "question": "What happens when the catalogue lacks the data needed to decide a hard constraint?", "status": "answered", "answer": "Unresolved, never passed", "captured_in": "CC-3"},
 {"id": "EDGE-7", "category": "edge_case", "severity": "Major", "question": "What counts as a rejected record, and what happens to edges referencing it?", "status": "answered", "answer": "Record-level vs structural", "captured_in": "CC-3"},
 {"id": "EDGE-8", "category": "edge_case", "severity": "Major", "question": "How do the exactness and mode splits compose, and where do concepts outside both go?", "status": "answered", "answer": "Settled from the ontology: exactness first, then mode", "captured_in": "CC-2"},
 {"id": "EDGE-1", "category": "edge_case", "severity": "Major", "question": "What does a build do when records are rejected or the catalogue is invalid?", "status": "answered", "answer": "Publish good, report bad; invalid catalogue stops", "captured_in": "CC-3"},
 {"id": "EDGE-2", "category": "edge_case", "severity": "Major", "question": "What does the selector do with concepts that have no implementation or only reject-rated libraries?", "status": "answered", "answer": "Keep and flag; never offer rejected", "captured_in": "CC-3"},
 {"id": "EDGE-3", "category": "edge_case", "severity": "Major", "question": "What happens when the snapshot is missing or older than the current catalogue?", "status": "answered", "answer": "Missing errors; stale warns", "captured_in": "CC-3"},
 {"id": "TRD-1", "category": "tradeoff", "severity": "Major", "question": "Rank the top three driving characteristics, cull one, and give targets.", "status": "answered", "answer": "Reliability, auditability, simplicity", "captured_in": "CC-4"},
 {"id": "TRD-2", "category": "tradeoff", "severity": "Major", "question": "How are feasible candidates ranked?", "status": "answered", "answer": "Weights, then deterministic ties", "captured_in": "CC-4"},
 {"id": "TRD-3", "category": "tradeoff", "severity": "Major", "question": "Is the snapshot committed, and which new dependencies are allowed?", "status": "answered", "answer": "Rebuild; separate pins", "captured_in": "CC-4"}
]}
```

```json create-contract:clarifications
{
 "entries": [
  {
   "id": "CQ-1",
   "header": "APPROVAL",
   "stage": 0,
   "asked_at": "2026-10-31T04:34:21Z",
   "question": "Objective: Build a small, repeatable pipeline that turns the create-contract catalogue (algorithms.json) into versioned ontology Parquet data, and a Claude Code tool that uses that data to select suitable algorithms for a stated behaviour.\n\nBehaviour: Running the builder on the same catalogue produces the same logical ontology data (problem classes, behavioural patterns, concepts, software artifacts and their relationships), or a report of the records it rejected. Given a defined behaviour and its constraints, the tool finds the matching behavioural pattern, removes candidates whose hard constraints fail, keeps unknown conditions visible as unresolved, ranks the rest, and returns a selection trace: why each fits, under what conditions, which implementations exist, and which were rejected and why.\n\nNon-goals: Changing algorithms.json or the create-contract skill; web research; a Neo4j or other graph-database load; LLM calls inside the builder or the selector; repairing catalogue gaps by guessing; any change to the host project's production code. Everything lives under .claude/ in this worktree.\n\nSuccess: Two builds of the same catalogue give identical logical content hashes; every catalogue record is either in the ontology or in the rejection report; the tool rejects Dijkstra for a behaviour with negative edge weights and keeps it for non-negative weights, returning the trace; a behaviour with no matching pattern returns an explicit knowledge gap rather than a guess.",
   "options": [
    "Approve",
    "Revise"
   ],
   "option_descriptions": [
    "This restatement becomes CC-1 of the contract.",
    "Tell me in the notes what to change."
   ],
   "answer": "Almost, but I would include the ontology file I gave you as a reference",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "Control answer in the user's own words: revises the restatement to name the ontology file as a reference; the revised restatement is asked again under APPROVAL."
  },
  {
   "id": "CQ-2",
   "header": "APPROVAL",
   "stage": 0,
   "asked_at": "2026-10-31T04:34:49Z",
   "question": "Objective: Build a small, repeatable pipeline that turns the create-contract catalogue (algorithms.json) into versioned ontology Parquet data, and a Claude Code tool that uses that data to select suitable algorithms for a stated behaviour. The ontology specification you gave me (a project ontology document) is the contract's reference for node types, relationships, Parquet tables and selection rules.\n\nBehaviour: Running the builder on the same catalogue produces the same logical ontology data (problem classes, behavioural patterns, concepts, software artifacts and their relationships), or a report of the records it rejected. Given a defined behaviour and its constraints, the tool finds the matching behavioural pattern, removes candidates whose hard constraints fail, keeps unknown conditions visible as unresolved, ranks the rest, and returns a selection trace: why each fits, under what conditions, which implementations exist, and which were rejected and why.\n\nNon-goals: Changing algorithms.json or the create-contract skill; web research; a Neo4j or other graph-database load; LLM calls inside the builder or the selector; repairing catalogue gaps by guessing; any change to the host project's production code. Everything lives under .claude/ in this worktree.\n\nSuccess: Two builds of the same catalogue give identical logical content hashes; every catalogue record is either in the ontology or in the rejection report; the tool rejects Dijkstra for a behaviour with negative edge weights and keeps it for non-negative weights, returning the trace; a behaviour with no matching pattern returns an explicit knowledge gap rather than a guess.",
   "options": [
    "Approve",
    "Revise"
   ],
   "option_descriptions": [
    "This restatement becomes CC-1 of the contract.",
    "Tell me in the notes what to change."
   ],
   "answer": "Approve",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "control answer; enforced by the APPROVAL gate"
  },
  {
   "id": "CQ-3",
   "header": "AMB-1",
   "stage": 3,
   "asked_at": "2026-10-31T04:43:15Z",
   "question": "What form should the Claude Code tool take?",
   "options": [
    "Project skill + CLI (Recommended)",
    "MCP server",
    "Custom subagent"
   ],
   "option_descriptions": [
    "A skill under .claude/skills that tells Claude how to call a Python command line. Simple, no server, and testable as a plain command. Example: /select-algorithm runs `select.py --profile req.json` and prints the trace.",
    "Registers real tools in Claude Code. Calls are typed, but it adds a running process and configuration. Example: a select_algorithm tool appears in the tool list.",
    "An agent definition under .claude/agents that does the selection in its own context. It still needs a deterministic command underneath, and its answer is model text. Example: a dsa-selector agent."
   ],
   "answer": "Project skill + CLI (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-3.1",
     "ears": "THE selector SHALL be a Python command line that a project skill under .claude/skills tells Claude Code how to call."
    }
   ],
   "example": "GIVEN a snapshot and a request file WHEN the skill runs the command line with that file THEN the command prints the selection trace and exits 0",
   "applies_to": [
    "B-10"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-4",
   "header": "AMB-2",
   "stage": 3,
   "asked_at": "2026-10-31T05:12:45Z",
   "question": "How should a stated behaviour reach a behavioural pattern, given no LLM runs inside the selector?",
   "options": [
    "Two steps: search, then select (Recommended)",
    "One step: text in, trace out",
    "Pattern id only"
   ],
   "option_descriptions": [
    "A deterministic text search over pattern names and definitions returns ranked candidates; Claude, in the skill, picks the pattern id(s) and passes them to selection. The interpretation stays with Claude and the selection stays deterministic. Example: `find 'shortest path negative weights'` lists sssp-general-weights, then `select --pattern sssp-general-weights`.",
    "The command matches the free text itself and selects from the best match. Simpler to call, but a weak text match silently decides correctness. Example: 'quick lookups' could match the wrong dictionary variant.",
    "The caller must already know the pattern id; there is no search. Very strict, but a caller has no way to discover ids. Example: only `select --pattern sssp-nonneg-weights` works."
   ],
   "answer": "The idea is to make it work inside /create-contract and use the behavioral description and the information given by the skill /to-spec. In other words the point is to be able to substitute the current algorithms.json mechanism inside create-contract, but we should test the ontology search mechanism with some pre-defined intents without using the whole /create-contract skill",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-4.1",
     "ears": "WHEN the selector is called, THE selector SHALL take as its request a behavioural description together with the information a to-spec specification provides."
    },
    {
     "id": "CQ-4.2",
     "ears": "THE selector SHALL be usable as a substitute for the current algorithms.json mechanism inside create-contract."
    },
    {
     "id": "CQ-4.3",
     "ears": "THE selection evaluation SHALL run the ontology search over pre-defined intents without running the create-contract skill."
    }
   ],
   "example": "GIVEN a pre-defined intent describing shortest paths over a graph with negative weights WHEN the evaluation runs without create-contract THEN Dijkstra is not an accepted candidate and the trace says why",
   "applies_to": [
    "B-4",
    "B-11",
    "B-12"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-5",
   "header": "AMB-6",
   "stage": 3,
   "asked_at": "2026-10-31T05:19:05Z",
   "question": "Should this contract actually wire the selector into /create-contract, or only make it ready to substitute? Today create-contract's algorithm stage is switched off, and it takes a JSON 'component' (problem, cost bounds, determinism, exactness, modes, guaranteed assumptions, weights) and returns a shortlist.",
   "options": [
    "Ready to substitute only (Recommended)",
    "Wire it in now",
    "New interface, adapter later"
   ],
   "option_descriptions": [
    "Keeps the approved non-goal: the skill isn't changed. The selector accepts the same component shape and returns everything the shortlist gives, plus the trace. Proven on pre-defined intents; the actual swap is a later contract. Example: a component block from a contract's CC-9 runs through the new selector unchanged.",
    "Also edits create-contract to call the selector and switches stage 7 back on. This reverses the approved non-goal and the 2026-10-23 decision, touches many skill files and its tests, and makes the contract larger.",
    "Designs the request around the ontology's requirement profile, not the current component shape. Cleaner against the spec, but the later swap has to convert between them. Example: fields like `state_and_mutability` have no component equivalent."
   ],
   "answer": "Ready to substitute only (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-5.1",
     "ears": "THE selector SHALL accept the component shape that create-contract's requirements block uses."
    },
    {
     "id": "CQ-5.2",
     "ears": "THE selector SHALL return at least what the current shortlist returns: eligible entries ranked, and nearest ineligible entries with the constraint each breaks."
    },
    {
     "id": "CQ-5.3",
     "ears": "THE work SHALL leave the create-contract skill unchanged; the actual swap is a later contract."
    }
   ],
   "example": "GIVEN a create-contract component naming problem sssp-nonneg-weights WHEN it is passed unchanged to the selector THEN the selector returns ranked eligible entries and ineligible entries with the broken constraint",
   "applies_to": [
    "B-11"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-6",
   "header": "AMB-3",
   "stage": 3,
   "asked_at": "2026-10-31T05:31:59Z",
   "question": "A catalogue assumption (e.g. nonneg_weights) can be confirmed, denied or unmentioned by a request. The component shape only has `assumptions_guaranteed`. How should the three cases behave?",
   "options": [
    "Add a denied list (Recommended)",
    "Keep current behaviour",
    "Separate full profile"
   ],
   "option_descriptions": [
    "Add optional `assumptions_denied`. Guaranteed = satisfied; denied = rejected; unmentioned = unresolved and still listed. Free-text preconditions can't be checked, so they always stay unresolved. Old components still work. Example: Dijkstra with nonneg_weights denied is rejected; with it unmentioned it is unresolved.",
    "Only `assumptions_guaranteed`; anything unstated makes the entry ineligible, as the current checker fails closed. Exact drop-in, but there's no separate 'unresolved', which the approved objective requires. Example: Dijkstra with nonneg_weights unmentioned is rejected.",
    "Every assumption gets an explicit true, false or unknown value in a new block. Most precise, but with 303 assumption terms it is heavy, and it leaves the component shape behind."
   ],
   "answer": "Add a denied list (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-6.1",
     "ears": "WHEN a request lists an assumption a candidate requires in the optional assumptions_denied field, THE selector SHALL reject that candidate naming the assumption."
    },
    {
     "id": "CQ-6.2",
     "ears": "WHEN a request neither guarantees nor denies an assumption a candidate requires, THE selector SHALL keep the candidate and mark that assumption unresolved."
    },
    {
     "id": "CQ-6.3",
     "ears": "WHEN a candidate carries a free-text precondition, THE selector SHALL report it as unresolved."
    }
   ],
   "example": "GIVEN Dijkstra requires nonneg_weights WHEN a request denies nonneg_weights THEN Dijkstra is rejected naming it; WHEN a request is silent on it THEN Dijkstra stays listed with nonneg_weights unresolved; WHEN a request guarantees it THEN it is satisfied",
   "applies_to": [
    "B-5",
    "B-6"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-7",
   "header": "AMB-4",
   "stage": 3,
   "asked_at": "2026-10-31T05:32:48Z",
   "question": "Which Parquet layout should the snapshot use? You said 'a parquet file'; the reference ontology offers two logical layouts.",
   "options": [
    "Seven tables plus USES (Recommended)",
    "Two files",
    "One literal file"
   ],
   "option_descriptions": [
    "The ontology's §17 recommendation, plus one table for the 843 USES edges it omits. Typed tables are easy to validate and filter, and the selector joins them with DuckDB. Example: dsa_concepts.parquet has real columns for exactness and concept type.",
    "§15's nodes.parquet and relationships.parquet. Simpler to load into a graph database, which is out of scope here, and type-specific fields sit in JSON columns. Example: complexity is only inside complexity_json.",
    "All nodes and edges in one Parquet table with a row-type column. Matches 'a parquet file' literally, but the reference ontology defines no such layout and most columns are null for most rows."
   ],
   "answer": "Seven tables plus USES (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-7.1",
     "ears": "THE builder SHALL write the reference ontology's seven section 17 Parquet tables plus one table for the USES relationship."
    }
   ],
   "example": "GIVEN the catalogue WHEN the builder runs THEN the snapshot holds eight Parquet files: four entity tables, three section 17 relationship tables and one USES table",
   "applies_to": [
    "B-1"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-8",
   "header": "AMB-5",
   "stage": 3,
   "asked_at": "2026-10-31T05:38:46Z",
   "question": "The catalogue has 'technique' (298) and 'paradigm' (52) concepts with no ontology value, and strengths and weaknesses that aren't tied to a repo or forum source. How should they be stored?",
   "options": [
    "Extend values, keep honest (Recommended)",
    "Force into four values",
    "Reject them"
   ],
   "option_descriptions": [
    "Add TECHNIQUE and PARADIGM to concept_type. Mark the 29 concepts in agent, LLM-program and retrieval classes AGENTIC_METHOD. Store claims in strengths_catalog and weaknesses_catalog marked unverified, never guessing repo or forum. Example: ReAct becomes AGENTIC_METHOD; a Dijkstra strength stays catalogue-attributed.",
    "Keep the ontology's enum exactly: map technique and paradigm to FRAMEWORK_PATTERN, and store claims under strengths_repo. Matches the spec's columns, but it mislabels concepts and invents provenance, which the approved objective forbids. Example: master theorem becomes a framework pattern.",
    "Send the 350 technique and paradigm concepts to the rejection report. Simplest graph, but 109 of them are reachable USES dependencies, which would then break. Example: edge-relaxation disappears from Dijkstra's dependencies."
   ],
   "answer": "Extend values, keep honest (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-8.1",
     "ears": "THE builder SHALL map entry kind algorithm to ALGORITHM, data_structure to DATA_STRUCTURE, technique to TECHNIQUE and paradigm to PARADIGM, except that an entry in the classes agent_control, agent_infrastructure, agent_memory, llm_program_optimization or retrieval_rag SHALL map to AGENTIC_METHOD."
    },
    {
     "id": "CQ-8.2",
     "ears": "THE builder SHALL store a catalogue strength or weakness that names no source in strengths_catalog or weaknesses_catalog marked unverified, and never in a repository or forum field."
    }
   ],
   "example": "GIVEN entry react in class agent_control WHEN the builder runs THEN its concept_type is AGENTIC_METHOD; GIVEN entry dijkstra THEN its strengths are in strengths_catalog and strengths_repo is empty",
   "applies_to": [
    "B-13",
    "B-14"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-9",
   "header": "AMB-7",
   "stage": 3,
   "asked_at": "2026-10-31T05:40:53Z",
   "question": "23 catalogue problems have both exact and approximate solutions, and the ontology (§5.3) says such variants should be separate patterns. Should the builder split them?",
   "options": [
    "One pattern per problem (Recommended)",
    "Split the 23"
   ],
   "option_descriptions": [
    "344 problems give 344 patterns, and exactness lives on the SUPPORTED_BY edge. The component's `exactness_allowed` filters it, so selection is the same and ids stay identical to create-contract's `problem`. Record the §5.3 departure as a flag. Example: requesting exact on a mixed problem rejects the heuristics.",
    "Create exact and approximate patterns for those problems. Follows §5.3 literally, but component `problem` ids no longer match one pattern, so substitution needs a mapping. Example: `problem-x` becomes `problem-x:exact` and `problem-x:approximate`."
   ],
   "answer": "Why do you want to make something dofferent than tha tof the ontology file?",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-9.1",
     "ears": "THE builder and selector SHALL follow the reference ontology except where a logged Architect ruling names a departure."
    },
    {
     "id": "CQ-9.2",
     "ears": "WHEN a catalogue problem has concepts in both the exact family (exact) and the approximate family (approx_factor, approx_scheme, heuristic, probabilistic_answer), THE builder SHALL write one behavioural pattern per family."
    },
    {
     "id": "CQ-9.3",
     "ears": "WHEN a request names a catalogue problem id that was split, THE selector SHALL treat it as naming all of that problem's patterns."
    }
   ],
   "example": "GIVEN a problem solved by one exact and one heuristic concept WHEN the builder runs THEN it writes <problem>:exact and <problem>:approximate, each linked to its own concept; WHEN a request names <problem> THEN the selector searches both",
   "applies_to": [
    "B-1",
    "B-4",
    "B-15"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-10",
   "header": "AMB-8",
   "stage": 3,
   "asked_at": "2026-10-31T05:41:44Z",
   "question": "§5.3 also separates static batch from continuous streaming behaviour, and 88 problems mix `modes` across concepts. Should the builder split on that too?",
   "options": [
    "Split batch vs streaming (Recommended)",
    "Exactness split only"
   ],
   "option_descriptions": [
    "Follows §5.3. Where a problem has both, concepts with `streaming` or `online` go in a streaming pattern and concepts with `offline` in a batch pattern; a concept with both goes in both. Other modes (parallel, persistent and so on) stay filters on the edge. Example: `<problem>:exact:streaming`.",
    "Stop at exact versus approximate and leave modes on the edge, filtered by `modes_required`. Fewer patterns and the same selection, but it departs from §5.3, so it would be logged as your ruling."
   ],
   "answer": "Split batch vs streaming (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-10.1",
     "ears": "WHEN a catalogue problem has concepts with mode streaming or online and concepts with mode offline, THE builder SHALL write a streaming pattern and a batch pattern for it, placing a concept with both kinds in both."
    },
    {
     "id": "CQ-10.2",
     "ears": "THE builder SHALL keep every other mode as a property on the SUPPORTED_BY edge, filtered by modes_required."
    }
   ],
   "example": "GIVEN a problem solved by an offline concept and a streaming concept WHEN the builder runs THEN it writes a batch pattern linked to the first and a streaming pattern linked to the second; a parallel mode stays on the edge",
   "applies_to": [
    "B-16"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-11",
   "header": "EDGE-1",
   "stage": 3,
   "asked_at": "2026-10-31T05:43:12Z",
   "question": "What should a build do when some catalogue records can't be mapped, or the catalogue itself is invalid?",
   "options": [
    "Publish good, report bad (Recommended)",
    "Any rejection fails the build"
   ],
   "option_descriptions": [
    "A bad record goes to the rejection report with its reason and the build still publishes. An unreadable catalogue, or one failing referential integrity, stops with an error and leaves the previous snapshot in place (§17.8). Example: one bad entry gives 796 concepts and a report row; broken JSON publishes nothing.",
    "Stricter: one bad record stops publication. Every snapshot is complete, but a single bad row blocks the tool. Example: a library record with no name stops everything."
   ],
   "answer": "Publish good, report bad (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-11.1",
     "ears": "WHEN a catalogue record cannot be mapped, THE builder SHALL add it to the rejection report with its reason and still publish the snapshot."
    },
    {
     "id": "CQ-11.2",
     "ears": "IF the catalogue is unreadable or fails referential integrity, THE builder SHALL exit with an error and leave the previous snapshot in place."
    }
   ],
   "example": "GIVEN one entry missing its required name WHEN the builder runs THEN the snapshot has 796 concepts and one report row; GIVEN broken JSON THEN the builder exits non-zero and the previous snapshot is byte-identical",
   "applies_to": [
    "EDGE-1",
    "EDGE-4"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-12",
   "header": "EDGE-2",
   "stage": 3,
   "asked_at": "2026-10-31T05:44:28Z",
   "question": "180 concepts that solve a problem have no Python implementation, and 29 libraries carry a 'reject' recommendation. What should the selector do with them?",
   "options": [
    "Keep and flag; never offer rejected (Recommended)",
    "Hide unimplemented concepts"
   ],
   "option_descriptions": [
    "A concept without an implementation stays a candidate, flagged 'no implementation; custom code or native'. Reject-rated libraries are never offered as implementations, but appear in the trace with their reason. Native Rust and C++ implementations are listed. Example: a concept with only a rejected library shows no usable implementation, plus why.",
    "Only return concepts with a usable Python library. Shorter answers, but correct algorithms disappear, and the trace can't show the knowledge gap the ontology wants exposed (§2.3)."
   ],
   "answer": "Keep and flag; never offer rejected (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-12.1",
     "ears": "WHEN a candidate concept has no usable Python implementation, THE selector SHALL keep it and flag that, listing any native implementations."
    },
    {
     "id": "CQ-12.2",
     "ears": "THE selector SHALL never offer a library with a reject recommendation as an implementation, and SHALL show it in the trace with its reason."
    }
   ],
   "example": "GIVEN a concept whose only library has recommendation reject WHEN it is selected THEN it stays a candidate flagged no usable implementation and the trace lists that library with its reason",
   "applies_to": [
    "EDGE-2"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-13",
   "header": "EDGE-3",
   "stage": 3,
   "asked_at": "2026-10-31T05:45:43Z",
   "question": "What should the selector do when the snapshot is missing or was built from a different catalogue than the current one?",
   "options": [
    "Missing errors; stale warns (Recommended)",
    "Stale refuses",
    "Auto-rebuild"
   ],
   "option_descriptions": [
    "No snapshot: a typed error telling you to build. Catalogue hash differs: still answer, but the trace carries a stale warning with both hashes. Never rebuilds on its own, so a selection stays reproducible against a named snapshot. Example: after the catalogue changes, the trace says 'snapshot built from abc, catalogue is def'.",
    "Any mismatch is an error until you rebuild. Safest, but a small catalogue edit blocks the tool, and it needs the catalogue present at selection time.",
    "Rebuild silently before answering. Always current, but selection now writes data, which breaks the rule that the selector only reads."
   ],
   "answer": "Missing errors; stale warns (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-13.1",
     "ears": "IF no snapshot exists, THE selector SHALL return a typed error telling the caller to run the builder."
    },
    {
     "id": "CQ-13.2",
     "ears": "WHEN the snapshot's catalogue hash differs from the current catalogue's, THE selector SHALL answer and include a stale warning naming both hashes."
    },
    {
     "id": "CQ-13.3",
     "ears": "THE selector SHALL never rebuild the snapshot."
    }
   ],
   "example": "GIVEN a snapshot built from catalogue hash abc and a current catalogue with hash def WHEN a selection runs THEN the trace carries a stale warning naming abc and def and no snapshot file changes",
   "applies_to": [
    "EDGE-3"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-14",
   "header": "TRD-1",
   "stage": 3,
   "asked_at": "2026-10-31T05:47:19Z",
   "question": "Which top three qualities should drive the design, and which do we drop?",
   "options": [
    "Reliability, auditability, simplicity (Recommended)",
    "Reliability, performance, auditability",
    "Reliability, coverage, auditability"
   ],
   "option_descriptions": [
    "1) Reliability: 2 builds give identical logical hashes, and the same request gives an identical trace. 2) Auditability: every candidate and rejection names its reason and source fields. 3) Simplicity: each script at most 500 lines. Dropped: raw speed, kept only to a ceiling of build ≤ 60 s and selection ≤ 2 s on this machine.",
    "Makes speed a driver, with selection ≤ 200 ms. The catalogue has 797 entries and a selection runs on demand while a contract is written, so the extra engineering buys little. Example: a persistent index.",
    "Makes coverage a driver, e.g. every concept reachable from some pattern. It conflicts with not repairing catalogue gaps by guessing: 217 concepts have no path to any pattern."
   ],
   "answer": "Reliability, auditability, simplicity (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-14.1",
     "ears": "WHEN the same catalogue is built twice, THE builder SHALL produce identical logical hashes, and WHEN the same request runs twice on one snapshot, THE selector SHALL produce an identical trace."
    },
    {
     "id": "CQ-14.2",
     "ears": "THE selector SHALL name, for every candidate and rejection, its reason and the source fields it rests on."
    },
    {
     "id": "CQ-14.3",
     "ears": "THE implementation SHALL keep each script at or below 500 lines."
    },
    {
     "id": "CQ-14.4",
     "ears": "THE builder SHALL finish within 60 seconds and THE selector within 2 seconds on this machine."
    }
   ],
   "example": "GIVEN the current catalogue WHEN built twice and the same request is run twice THEN both hashes and both traces are equal, the build takes at most 60 s and each selection at most 2 s",
   "applies_to": [
    "TRD-1"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-15",
   "header": "TRD-2",
   "stage": 3,
   "asked_at": "2026-10-31T05:48:28Z",
   "question": "How should feasible candidates be ranked after hard constraints?",
   "options": [
    "Weights, then deterministic ties (Recommended)",
    "Pareto groups, no score",
    "Unresolved always last"
   ],
   "option_descriptions": [
    "Score with the component's `weights` over the catalogue's 12 characteristic ratings, matching today's shortlist. Ties break by fewer unresolved conditions, then higher simplicity, then id. The score never overrides a hard constraint (§11). Example: two equal scores put the one with no unresolved condition first.",
    "Return non-dominated candidates as a set, as §11 also allows. No invented numbers, but no single order, and it differs from what the shortlist returns, which the substitution needs.",
    "Candidates with any unresolved condition rank below all fully confirmed ones, whatever their score. Conservative, but free-text preconditions are always unresolved, so a poor concept with none can outrank Dijkstra."
   ],
   "answer": "Weights, then deterministic ties (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-15.1",
     "ears": "WHEN candidates remain after hard constraints, THE selector SHALL rank them by the request's weights over the catalogue's characteristic ratings."
    },
    {
     "id": "CQ-15.2",
     "ears": "WHEN scores tie, THE selector SHALL order by fewer unresolved conditions, then higher simplicity rating, then id."
    }
   ],
   "example": "GIVEN two candidates with equal score, one with no unresolved condition and one with two WHEN ranked THEN the one with no unresolved condition is first",
   "applies_to": [
    "B-7",
    "TRD-2"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-16",
   "header": "TRD-3",
   "stage": 3,
   "asked_at": "2026-10-31T05:49:19Z",
   "question": "Should the Parquet snapshot be committed, and how should the new dependencies (`pyarrow`, `duckdb`) be handled?",
   "options": [
    "Rebuild; separate pins (Recommended)",
    "Commit the snapshot",
    "Add to project dependencies"
   ],
   "option_descriptions": [
    "Git-ignore snapshots, since one build command recreates them. Pin pyarrow and duckdb in a requirements file under .claude/dsa_selection with its own virtual environment, leaving the project's pyproject.toml untouched. Example: `python build.py` creates snapshot/<hash>/ locally.",
    "Commit the 8 Parquet files so the tool works straight after checkout. Binary churn in git on every catalogue change, and the files can be rebuilt anyway.",
    "Pin both in pyproject.toml and use .venv. One environment, but it adds a flagged dependency to the host project for a tool that production doesn't use."
   ],
   "answer": "Rebuild; separate pins (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-16.1",
     "ears": "THE repository SHALL git-ignore snapshots, which the build command recreates."
    },
    {
     "id": "CQ-16.2",
     "ears": "THE work SHALL pin pyarrow and duckdb in a requirements file under .claude/dsa_selection with its own virtual environment and SHALL leave pyproject.toml unchanged."
    }
   ],
   "example": "GIVEN a fresh checkout WHEN the requirements file is installed and the build command runs THEN a snapshot directory appears, git status does not list it, and pyproject.toml is unchanged",
   "applies_to": [
    "TRD-3"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-17",
   "header": "AMB-9",
   "stage": 3,
   "asked_at": "2026-10-31T05:54:31Z",
   "question": "My last question on this didn't get a direct pick. How should a behaviour reach patterns, and what counts as 'no match'?",
   "options": [
    "Agent searches, then selects (Recommended)",
    "Selector matches the text alone",
    "Ids only, no search"
   ],
   "option_descriptions": [
    "A `find` command does a deterministic word search over pattern names, definitions and aliases; zero hits is a knowledge gap. The skill's agent picks from the hits, using the CC-2 behaviour and to-spec text, and calls `select`. The request is the component shape plus optional `patterns` and `assumptions_denied`; `problem` stays valid. An id not in the snapshot is also a gap. Example: 'teleport quantum' returns a gap.",
    "One command takes the description and uses the top text match, with a score threshold defining no match. No agent step, but a word match then decides correctness, which the ontology forbids (§1, §8.2).",
    "The agent must look up ids in `problems` lists, as the current mechanism does. Simple, and an unknown id is the only gap. Free-text intents can't be tested, though, which you asked for."
   ],
   "answer": "Agent searches, then selects (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-17.1",
     "ears": "WHEN the find command receives text, THE selector SHALL return the patterns whose name, definition or aliases contain at least one of the text's words, ranked by the number of distinct words matched, then id."
    },
    {
     "id": "CQ-17.2",
     "ears": "WHEN find has no hit, or a request names a problem or pattern id absent from the snapshot, THE selector SHALL return an explicit knowledge gap and no candidate."
    },
    {
     "id": "CQ-17.3",
     "ears": "THE skill SHALL direct its agent to choose patterns from the find hits using the behavioural description and to-spec text, and to call select with them."
    },
    {
     "id": "CQ-17.4",
     "ears": "THE select request SHALL be the component shape plus the optional fields patterns and assumptions_denied, with problem accepted in place of patterns."
    }
   ],
   "example": "GIVEN text 'teleport quantum' with no word in any pattern WHEN find runs THEN it returns a knowledge gap; GIVEN problem unknown-id WHEN select runs THEN it returns a knowledge gap",
   "applies_to": [
    "B-4",
    "B-9",
    "B-11"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-18",
   "header": "AMB-10",
   "stage": 3,
   "asked_at": "2026-10-31T05:57:59Z",
   "question": "For a behaviour with negative weights, the general-weights pattern doesn't link to Dijkstra, so it would simply be absent rather than 'rejected'. How should your success case work?",
   "options": [
    "Evaluate the class; agent denies (Recommended)",
    "Only linked concepts"
   ],
   "option_descriptions": [
    "Like today's shortlist, `select` evaluates every concept in the pattern's problem class, and non-supporters are rejected with 'does not support this pattern'. The agent also lists `nonneg_weights` in `assumptions_denied` when the behaviour allows negatives, so the trace names that too. Example: Dijkstra is rejected for not supporting sssp-general-weights and for denied nonneg_weights.",
    "Evaluate only concepts linked to the chosen patterns. Faithful to the ontology path, but under general weights Dijkstra doesn't appear at all, so your test must name the non-negative pattern and deny the assumption."
   ],
   "answer": "We need to follow the ontology, that is the whole point, but we should also have all DSA and libraries nodes linked to the ontology. We cannot have a node that is not properly connected. Check the ontology file O gave you",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-18.1",
     "ears": "WHEN select receives chosen patterns, THE selector SHALL follow the ontology's section 11 path: from each chosen pattern's problem class to that class's behavioural patterns, then along SUPPORTED_BY to concepts."
    },
    {
     "id": "CQ-18.2",
     "ears": "WHEN a concept reached through a sibling pattern does not support a chosen pattern, THE selector SHALL reject it with that reason, also naming any assumption the request denies."
    },
    {
     "id": "CQ-18.3",
     "ears": "THE builder SHALL publish no concept or software artifact node without a relationship connecting it to the ontology's canonical path."
    }
   ],
   "example": "GIVEN a request choosing sssp-general-weights and denying nonneg_weights WHEN select runs THEN Dijkstra, reached through sibling pattern sssp-nonneg-weights, is rejected for not supporting the chosen pattern and for the denied nonneg_weights; GIVEN the published snapshot THEN every concept has a SUPPORTED_BY edge and every artifact an IMPLEMENTED_BY edge",
   "applies_to": [
    "B-5",
    "B-17"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-19",
   "header": "EDGE-9",
   "stage": 3,
   "asked_at": "2026-10-31T05:59:47Z",
   "question": "326 concepts solve no catalogue problem, and 23 libraries link to no concept (14 crates, 9 PyPI packages). Faking a link would break §8.2, which says a link must never just mean 'related to'. How do we connect them?",
   "options": [
    "Own pattern; 23 libraries to report (Recommended)",
    "Report all unconnected",
    "Link by class"
   ],
   "option_descriptions": [
    "Each of the 326 gets its own pattern under its catalogue class, using its recorded inputs and outputs, so it stays on the full path without any guessed applicability. The 23 libraries go to the rejection report, so no orphan is published; web research can link them later. 33 rejected-only libraries get an IMPLEMENTED_BY edge with status REJECTED. Example: master-theorem gets one pattern; crate:diesel is reported.",
    "Send the 326 concepts and 23 libraries to the rejection report. Strictest about real problem links, but it loses 109 concepts that other concepts depend on through USES, breaking those edges. Example: edge-relaxation disappears.",
    "Connect each of the 326 to every pattern in its class, and each of the 23 libraries to a class concept by keyword. All nodes get linked, but these are the 'related to' edges §8.2 forbids, and the selector would offer wrong candidates."
   ],
   "answer": "Own pattern; 23 libraries to report (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-19.1",
     "ears": "WHEN a concept solves no catalogue problem, THE builder SHALL write one behavioural pattern for it under its catalogue class, using its recorded inputs and outputs, linked to it by SUPPORTED_BY."
    },
    {
     "id": "CQ-19.2",
     "ears": "WHEN a library links to no concept as an implementation, native implementation or rejection, THE builder SHALL put it in the rejection report with that reason."
    },
    {
     "id": "CQ-19.3",
     "ears": "WHEN a concept's rejected list names a library that has a record, THE builder SHALL write an IMPLEMENTED_BY edge from that concept with status REJECTED and its reason, whatever the library's other links."
    }
   ],
   "example": "GIVEN entry master-theorem with no solves WHEN the builder runs THEN it has its own pattern under analysis_technique; GIVEN crate:diesel linked to no concept THEN it is in the report and not in the artifact table",
   "applies_to": [
    "EDGE-9"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-20",
   "header": "EDGE-5",
   "stage": 3,
   "asked_at": "2026-10-31T06:00:39Z",
   "question": "Which snapshot does the selector read, and how does a build activate one?",
   "options": [
    "Hash folder plus pointer (Recommended)",
    "One fixed folder"
   ],
   "option_descriptions": [
    "Each build writes `snapshot/<catalogue-hash>/`, validates it per §17.8, then updates a `current` pointer last, so a failed build leaves the old one active. The selector reads `current`, or `--snapshot <path>` if given. Example: a test can pin an exact snapshot, and the trace names which one it used.",
    "A build replaces `snapshot/` by swapping a temporary folder in. Simplest, but there's only ever one version, while the objective says versioned data."
   ],
   "answer": "Hash folder plus pointer (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-20.1",
     "ears": "WHEN a build succeeds, THE builder SHALL write snapshot/<catalogue-hash>/, validate it, and update a current pointer last."
    },
    {
     "id": "CQ-20.2",
     "ears": "THE selector SHALL read the snapshot given by --snapshot, or otherwise the current pointer, and SHALL name that snapshot in the trace."
    }
   ],
   "example": "GIVEN a build failing validation WHEN it stops THEN current still names the previous snapshot; GIVEN --snapshot path WHEN select runs THEN the trace names path",
   "applies_to": [
    "EDGE-5"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-21",
   "header": "EDGE-6",
   "stage": 3,
   "asked_at": "2026-10-31T06:01:42Z",
   "question": "A request can set a hard constraint the catalogue can't decide for a candidate, e.g. a cost bound with no cost record for that operation (110 entries have no time cost), or a blank stability field. What should happen?",
   "options": [
    "Unresolved, never passed (Recommended)",
    "Reject, like today's checker"
   ],
   "option_descriptions": [
    "Missing catalogue data keeps the candidate but marks that constraint unresolved in the trace. Only recorded data that contradicts the request rejects it. This matches §11 ('do not silently treat unknown preconditions as satisfied') and your objective. Example: a bound on `query` with no query cost is unresolved.",
    "Any undecidable hard constraint makes the candidate ineligible, as the current mechanism fails closed. Stricter and shorter answers, but correct concepts disappear because of catalogue gaps. Example: 39 of 100 data structures have a delete cost, so a delete bound removes the rest."
   ],
   "answer": "Unresolved, never passed (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-21.1",
     "ears": "WHEN the catalogue lacks the data to decide a hard constraint for a candidate, THE selector SHALL keep the candidate and mark that constraint unresolved."
    },
    {
     "id": "CQ-21.2",
     "ears": "THE selector SHALL reject a candidate on a hard constraint only when recorded data contradicts the request."
    }
   ],
   "example": "GIVEN a cost bound on query and a candidate with no query cost record WHEN select runs THEN the candidate stays listed with that bound unresolved; GIVEN a recorded cost above the bound THEN it is rejected",
   "applies_to": [
    "EDGE-6"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-22",
   "header": "EDGE-7",
   "stage": 3,
   "asked_at": "2026-10-31T06:02:52Z",
   "question": "What counts as a rejected record, what happens to edges touching it, and when does a build abort? No dangling references exist today.",
   "options": [
    "Record-level vs structural (Recommended)",
    "Dangling reference is only a rejected edge"
   ],
   "option_descriptions": [
    "A record missing a required field or using a value outside its vocabulary goes to the report, along with every edge touching it, listed by id. A dangling reference in the catalogue itself, like a `solves` id that doesn't exist, aborts the build, because the catalogue is broken. Example: an entry with no name removes its edges and publishes; a `uses` id pointing nowhere aborts.",
    "A dangling reference also goes to the report and the build publishes. More forgiving, but it reverses your earlier 'referential integrity stops the build' answer."
   ],
   "answer": "Record-level vs structural (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-22.1",
     "ears": "WHEN a record lacks a required field or uses a value outside its vocabulary, THE builder SHALL put it in the rejection report together with every edge touching it, listed by id."
    },
    {
     "id": "CQ-22.2",
     "ears": "IF a solves, relations or implementation library_id reference names no catalogue record, THE builder SHALL abort as for failed referential integrity."
    }
   ],
   "example": "GIVEN an entry with no name WHEN the builder runs THEN the entry and its edges are in the report and the snapshot publishes; GIVEN a uses id pointing nowhere THEN the build aborts",
   "applies_to": [
    "EDGE-7"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-23",
   "header": "EDGE-8",
   "stage": 3,
   "asked_at": "2026-10-31T06:04:00Z",
   "question": "How should the exactness and batch/streaming splits combine, and where do concepts outside both go?",
   "options": [
    "Exactness first, then mode (Recommended)",
    "Modes split across the whole problem"
   ],
   "option_descriptions": [
    "Split by family first, then by batch/streaming within each family that has both, giving ids like `<problem>:exact:streaming` (2 to 4 patterns). A concept with `not_applicable` exactness joins every family. One with neither streaming, online nor offline goes in batch, keeping other modes on its edge. Example: a parallel-only concept links to batch, so it still has an edge.",
    "Test modes across the whole problem before splitting exactness, so each family always gets both patterns. One pattern may then have no concept: an empty but allowed pattern under §2.3, and more nodes for no benefit."
   ],
   "answer": "Just read the ontology document and answer all your questions based on that foles content",
   "notes": "",
   "source": "question",
   "ruling": [
    {
     "id": "CQ-23.1",
     "ears": "WHEN a design question remains, THE contract SHALL settle it from the reference ontology rather than asking the Architect."
    },
    {
     "id": "CQ-23.2",
     "ears": "WHEN a problem needs both splits, THE builder SHALL split by exactness family first and then by batch and streaming within each family holding both kinds, with ids <problem>[:exact|:approximate][:batch|:streaming]."
    },
    {
     "id": "CQ-23.3",
     "ears": "WHEN a concept's exactness is not_applicable, THE builder SHALL link it to every family with support_mode NOT_APPLICABLE, and WHEN a concept has none of streaming, online or offline, THE builder SHALL link it to the batch pattern."
    },
    {
     "id": "CQ-23.4",
     "ears": "THE builder SHALL write the section 17 manifest's build timestamp only in the manifest and exclude it from the logical content hash, per section 15.3."
    },
    {
     "id": "CQ-23.5",
     "ears": "THE selector SHALL return its decision in the trace and write nothing, per the section 17.6 pipeline."
    },
    {
     "id": "CQ-23.6",
     "ears": "THE builder SHALL write UNKNOWN or NOT_APPLICABLE for a field the catalogue lacks, per section 10.4, and leave source URLs unchecked with verification status recorded, since section 13.3 applies only where feasible and this work has no network."
    }
   ],
   "example": "GIVEN a problem with exact streaming, exact offline and heuristic offline concepts WHEN the builder runs THEN it writes <problem>:exact:streaming, <problem>:exact:batch and <problem>:approximate; GIVEN two builds at different times THEN manifest timestamps differ and logical hashes are equal",
   "applies_to": [
    "B-2",
    "B-8",
    "B-15",
    "B-16",
    "B-18"
   ],
   "supersedes": [],
   "no_decision": ""
  },
  {
   "id": "CQ-24",
   "header": "ASM-APPROVAL",
   "stage": 4,
   "asked_at": "2026-10-31T15:43:42Z",
   "question": "Both intent audits are now clean. Do you approve this model of what we're building? It's what independent readers will be judged against.\n\n# Authoritative Semantic Model: DSA selection\n\n## Evidence\n- E-st: Architect approval of the objective, CQ-2. Highest authority here.\n- E-st: reference ontology document (a project ontology document, not published), named by the Architect in CQ-1 and CQ-2; §5, §8, §11, §13 and §17 define its node types, relationships, Parquet tables and selection rules.\n- E-st: catalogue `<create-contract>/data/algorithms.json`, measured 2026-10-30: 48 classes, 344 problems, 797 entries, 293 library records, no dangling relation or library id.\n- E-st: create-contract's requirements block and shortlist, `references/contract-template.md` and `references/algorithm-selection.md`.\n\n## Problem\n- CRITICAL: the catalogue holds algorithm knowledge only in a form the create-contract skill reads; nothing takes a defined behaviour and returns suitable algorithms with reasons and conditions in the ontology's shape.\n\n## Current behaviour\n- MATERIAL: no ontology Parquet data and no selection tool exist; the reference ontology is only a document.\n- MATERIAL: create-contract's own selection mechanism takes a component block and returns a shortlist; it is switched off.\n\n## Desired behaviour\n- CRITICAL: a builder turns the catalogue into a versioned snapshot of Parquet data with four node types and their relationships, as the ontology's seven section 17 tables plus one USES table (CQ-7).\n- CRITICAL: the tool is a Python command line that a project skill tells Claude Code how to call (CQ-3).\n- CRITICAL: the tool takes a behavioural description with to-spec information, in create-contract's component shape, finds the matching behavioural patterns, removes candidates whose hard constraints fail, keeps unknown conditions visible as unresolved, ranks the rest, and returns a selection trace (CQ-2, CQ-4, CQ-5).\n- CRITICAL: the trace states why each candidate fits, under what conditions, which implementations exist, and which candidates were rejected and why (CQ-2).\n- CRITICAL: the builder and selector follow the ontology unless a logged ruling names a departure (CQ-9).\n- MATERIAL: the selection is proven on pre-defined intents without running create-contract (CQ-4).\n\n## Must change\n- MATERIAL: the catalogue becomes queryable through the ontology snapshot.\n\n## Must remain unchanged\n- CRITICAL: `algorithms.json` and the create-contract skill are read, never changed; the swap into the skill is a later contract (CQ-2, CQ-5).\n- CRITICAL: the host project's production code and `pyproject.toml` are not changed (CQ-2, CQ-16).\n\n## Must never happen\n- CRITICAL: a catalogue record silently disappears; each is in the ontology or in the rejection report (CQ-2).\n- CRITICAL: an unknown condition is treated as satisfied (CQ-2, CQ-6).\n- CRITICAL: a catalogue gap is repaired by guessing, including guessing a repository or forum origin for an unattributed claim (CQ-2, CQ-8).\n- CRITICAL: a behaviour with no matching pattern returns a guess instead of an explicit knowledge gap (CQ-2).\n- CRITICAL: the builder or selector calls an LLM or the web, or loads a graph database (CQ-2).\n- CRITICAL: the selector rebuilds or writes the snapshot (CQ-13).\n- CRITICAL: a library with a reject recommendation is offered as an implementation (CQ-12).\n\n## Causal mechanism\n- MATERIAL: `solves` links each entry to behavioural variants such as non-negative versus general shortest paths, so applicability is decided from recorded fields rather than similarity.\n- MATERIAL: the builder is a pure function of the catalogue, so equal input yields an equal logical content hash.\n\n## Ownership\n- CRITICAL: the builder alone owns the snapshot; the selector only reads it.\n- CRITICAL: the selector alone owns hard-constraint evaluation and ranking.\n- MATERIAL: the calling skill's agent chooses a pattern from text-search matches and writes the request; the selector does not interpret free text for suitability (CQ-4).\n\n## Mapping rulings\n- CRITICAL: a problem with both exact and approximate concepts becomes one pattern per family; a problem with both streaming or online and offline concepts becomes a streaming and a batch pattern, a concept with both kinds in both; other modes stay edge properties; a request naming a split problem id means all its patterns (CQ-9, CQ-10).\n- MATERIAL: kinds map to ALGORITHM, DATA_STRUCTURE, TECHNIQUE and PARADIGM, except that the five agent, LLM-program and retrieval classes map to AGENTIC_METHOD (CQ-8).\n- MATERIAL: unattributed strengths and weaknesses go in strengths_catalog and weaknesses_catalog, marked unverified (CQ-8).\n\n- CRITICAL: classes map to ProblemClass, problems to BehavioralPattern, entries to DSAConcept and libraries to SoftwareArtifact; these four record kinds are what the coverage rule counts (E-dv from ontology §4 to §7).\n- CRITICAL: no concept or artifact is published unconnected: a concept solving no problem gets its own pattern from its recorded inputs and outputs; a library linked to no concept goes to the report; each rejected list item whose library has a record gets an IMPLEMENTED_BY edge with status REJECTED and its reason, whatever the library's other links (CQ-18, CQ-19).\n- MATERIAL: exactness splits first, then batch and streaming within each family holding both; not_applicable concepts join every family; concepts with no batch or streaming mode join batch; a field the catalogue lacks is written UNKNOWN or NOT_APPLICABLE; the manifest timestamp stays out of the logical hash; source URLs stay unchecked with status recorded (CQ-23).\n- CRITICAL: remaining design questions are settled from the reference ontology rather than asked (CQ-23).\n\n- MATERIAL: required fields are only those fixing identity and links; rejection cascades until stable; a build validates in a temporary folder before moving it; an existing same-hash folder is kept, and a differing logical hash under one catalogue hash is an error (CQ-22, CQ-23).\n\n- CRITICAL: the concept row keeps every catalogue field the selector reads, including original kind, which concept_type does not replace; the selector reads them from the snapshot, never the catalogue; the class row keeps its operations and aliases so a bound's name resolves before its check (CQ-5, CQ-23).\n\n## Selection rulings\n- CRITICAL: a concept supporting at least one chosen pattern is a candidate; one supporting none is rejected (CQ-18).\n- CRITICAL: to substitute for the shortlist, hard constraints also include problem_classes, loc_budget, not being a concrete choice (kind other than algorithm or data structure, or class analysis_technique or design_paradigm), and having at least one recorded cost with all of them lower bounds or incomplete (CQ-5). Every request asks for a concrete solution, so these recorded facts contradict it within CQ-21; a requested operation with no cost record stays unresolved.\n- CRITICAL: when no find hit fits the behaviour, the skill's agent reports a knowledge gap without calling select (CQ-23).\n- MATERIAL: a malformed request is a typed error distinct from a knowledge gap; if the catalogue cannot be read at selection, the answer carries a staleness-unknown warning (CQ-13, CQ-23).\n- CRITICAL: select follows the ontology path from each chosen pattern's class to its patterns, then SUPPORTED_BY to concepts; a concept reached through a sibling pattern that does not support a chosen pattern is rejected with that reason, also naming any denied assumption; the agent writing the request adds the denial (CQ-18).\n- CRITICAL: find returns patterns containing at least one word of the text, ranked by distinct words matched then id; no hit or an absent id is a knowledge gap; the skill's agent chooses patterns from the hits; the request is the component shape plus optional patterns and assumptions_denied (CQ-17).\n- CRITICAL: missing catalogue data leaves a hard constraint unresolved; only recorded data contradicting the request rejects (CQ-21).\n- MATERIAL: the trace carries what ontology §11 step 7 lists; the selector writes nothing; it also returns the shortlist's score, tie-tolerance flag, library verdicts, warnings, native implementations and rejected libraries (CQ-5, CQ-23).\n- MATERIAL: a build writes `snapshot/<catalogue-hash>/`, validates it and moves a `current` pointer last; the selector reads `--snapshot` or `current` and names it in the trace (CQ-20).\n- MATERIAL: a record missing a required field or outside a vocabulary goes to the report with its edges; a dangling solves, relations or library_id reference aborts the build; a rejected-list name with no library record stays as text (CQ-22).\n- CRITICAL: an assumption the request guarantees is satisfied; one it lists in assumptions_denied rejects the candidate; one it does neither to is unresolved; a free-text precondition is always unresolved (CQ-6).\n- CRITICAL: a score never overrides a hard constraint; ranking uses the request's weights over characteristic ratings, with ties by fewer unresolved conditions, then higher simplicity, then id (CQ-15).\n- MATERIAL: a concept with no usable Python implementation stays a candidate, flagged, with native implementations listed (CQ-12).\n\n## Critical boundary cases\n- CRITICAL: Dijkstra is rejected for a behaviour with negative edge weights and kept for non-negative weights, with the trace (CQ-2).\n- CRITICAL: two builds of one catalogue have identical logical content hashes, and one request on one snapshot gives an identical trace (CQ-2, CQ-14).\n- MATERIAL: a bad record goes to the report and the build publishes; an unreadable catalogue or failed referential integrity exits with an error and keeps the previous snapshot (CQ-11).\n- MATERIAL: no snapshot is a typed error; a differing catalogue hash answers with a stale warning naming both hashes (CQ-13).\n\n## Quality targets\n- MATERIAL: ranked reliability, auditability, simplicity; each script at most 500 lines; build at most 60 s and selection at most 2 s on this machine (CQ-14).\n- MATERIAL: snapshots are git-ignored; pyarrow and duckdb are pinned under `.claude/dsa_selection` with their own virtual environment (CQ-16).\n\n## Unknowns\nNone open: each design decision is settled by the logged answer cited above.",
   "options": [
    "Approve",
    "Revise"
   ],
   "option_descriptions": [
    "Independent readers and judges then test the contract against this model.",
    "Tell me in the notes what to change."
   ],
   "answer": "Approve",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "control answer; enforced by the ASM-APPROVAL gate"
  },
  {
   "id": "CQ-25",
   "header": "ASM-APPROVAL",
   "stage": 4,
   "asked_at": "2026-10-31T16:48:58Z",
   "question": "All three readers failed on detail, so I repaired the contract and both audits are clean again. Everything below up to 'Quality targets' is what you already approved; only the 'Details settled' section and the 'Unknowns' line are new. Do you approve it?\n\n# Authoritative Semantic Model: DSA selection\n\n## Evidence\n- E-st: Architect approval of the objective, CQ-2. Highest authority here.\n- E-st: reference ontology document (a project ontology document, not published), named by the Architect in CQ-1 and CQ-2; §5, §8, §11, §13 and §17 define its node types, relationships, Parquet tables and selection rules.\n- E-st: catalogue `<create-contract>/data/algorithms.json`, measured 2026-10-30: 48 classes, 344 problems, 797 entries, 293 library records, no dangling relation or library id.\n- E-st: create-contract's requirements block and shortlist, `references/contract-template.md` and `references/algorithm-selection.md`.\n\n## Problem\n- CRITICAL: the catalogue holds algorithm knowledge only in a form the create-contract skill reads; nothing takes a defined behaviour and returns suitable algorithms with reasons and conditions in the ontology's shape.\n\n## Current behaviour\n- MATERIAL: no ontology Parquet data and no selection tool exist; the reference ontology is only a document.\n- MATERIAL: create-contract's own selection mechanism takes a component block and returns a shortlist; it is switched off.\n\n## Desired behaviour\n- CRITICAL: a builder turns the catalogue into a versioned snapshot of Parquet data with four node types and their relationships, as the ontology's seven section 17 tables plus one USES table (CQ-7).\n- CRITICAL: the tool is a Python command line that a project skill tells Claude Code how to call (CQ-3).\n- CRITICAL: the tool takes a behavioural description with to-spec information, in create-contract's component shape, finds the matching behavioural patterns, removes candidates whose hard constraints fail, keeps unknown conditions visible as unresolved, ranks the rest, and returns a selection trace (CQ-2, CQ-4, CQ-5).\n- CRITICAL: the trace states why each candidate fits, under what conditions, which implementations exist, and which candidates were rejected and why (CQ-2).\n- CRITICAL: the builder and selector follow the ontology unless a logged ruling names a departure (CQ-9).\n- MATERIAL: the selection is proven on pre-defined intents without running create-contract (CQ-4).\n\n## Must change\n- MATERIAL: the catalogue becomes queryable through the ontology snapshot.\n\n## Must remain unchanged\n- CRITICAL: `algorithms.json` and the create-contract skill are read, never changed; the swap into the skill is a later contract (CQ-2, CQ-5).\n- CRITICAL: the host project's production code and `pyproject.toml` are not changed (CQ-2, CQ-16).\n\n## Must never happen\n- CRITICAL: a catalogue record silently disappears; each is in the ontology or in the rejection report (CQ-2).\n- CRITICAL: an unknown condition is treated as satisfied (CQ-2, CQ-6).\n- CRITICAL: a catalogue gap is repaired by guessing, including guessing a repository or forum origin for an unattributed claim (CQ-2, CQ-8).\n- CRITICAL: a behaviour with no matching pattern returns a guess instead of an explicit knowledge gap (CQ-2).\n- CRITICAL: the builder or selector calls an LLM or the web, or loads a graph database (CQ-2).\n- CRITICAL: the selector rebuilds or writes the snapshot (CQ-13).\n- CRITICAL: a library with a reject recommendation is offered as an implementation (CQ-12).\n\n## Causal mechanism\n- MATERIAL: `solves` links each entry to behavioural variants such as non-negative versus general shortest paths, so applicability is decided from recorded fields rather than similarity.\n- MATERIAL: the builder is a pure function of the catalogue, so equal input yields an equal logical content hash.\n\n## Ownership\n- CRITICAL: the builder alone owns the snapshot; the selector only reads it.\n- CRITICAL: the selector alone owns hard-constraint evaluation and ranking.\n- MATERIAL: the calling skill's agent chooses a pattern from text-search matches and writes the request; the selector does not interpret free text for suitability (CQ-4).\n\n## Mapping rulings\n- CRITICAL: a problem with both exact and approximate concepts becomes one pattern per family; a problem with both streaming or online and offline concepts becomes a streaming and a batch pattern, a concept with both kinds in both; other modes stay edge properties; a request naming a split problem id means all its patterns (CQ-9, CQ-10).\n- MATERIAL: kinds map to ALGORITHM, DATA_STRUCTURE, TECHNIQUE and PARADIGM, except that the five agent, LLM-program and retrieval classes map to AGENTIC_METHOD (CQ-8).\n- MATERIAL: unattributed strengths and weaknesses go in strengths_catalog and weaknesses_catalog, marked unverified (CQ-8).\n\n- CRITICAL: classes map to ProblemClass, problems to BehavioralPattern, entries to DSAConcept and libraries to SoftwareArtifact; these four record kinds are what the coverage rule counts (E-dv from ontology §4 to §7).\n- CRITICAL: no concept or artifact is published unconnected: a concept solving no problem gets its own pattern from its recorded inputs and outputs; a library linked to no concept goes to the report; each rejected list item whose library has a record gets an IMPLEMENTED_BY edge with status REJECTED and its reason, whatever the library's other links (CQ-18, CQ-19).\n- MATERIAL: exactness splits first, then batch and streaming within each family holding both; not_applicable concepts join every family; concepts with no batch or streaming mode join batch; a field the catalogue lacks is written UNKNOWN or NOT_APPLICABLE; the manifest timestamp stays out of the logical hash; source URLs stay unchecked with status recorded (CQ-23).\n- CRITICAL: remaining design questions are settled from the reference ontology rather than asked (CQ-23).\n\n- MATERIAL: required fields are only those fixing identity and links; rejection cascades until stable; a build validates in a temporary folder before moving it; an existing same-hash folder is kept, and a differing logical hash under one catalogue hash is an error (CQ-22, CQ-23).\n\n- CRITICAL: the concept row keeps every catalogue field the selector reads, including original kind, which concept_type does not replace; the selector reads them from the snapshot, never the catalogue; the class row keeps its operations and aliases so a bound's name resolves before its check (CQ-5, CQ-23).\n\n## Selection rulings\n- CRITICAL: a concept supporting at least one chosen pattern is a candidate; one supporting none is rejected (CQ-18).\n- CRITICAL: to substitute for the shortlist, hard constraints also include problem_classes, loc_budget, not being a concrete choice (kind other than algorithm or data structure, or class analysis_technique or design_paradigm), and having at least one recorded cost with all of them lower bounds or incomplete (CQ-5). Every request asks for a concrete solution, so these recorded facts contradict it within CQ-21; a requested operation with no cost record stays unresolved.\n- CRITICAL: when no find hit fits the behaviour, the skill's agent reports a knowledge gap without calling select (CQ-23).\n- MATERIAL: a malformed request is a typed error distinct from a knowledge gap; if the catalogue cannot be read at selection, the answer carries a staleness-unknown warning (CQ-13, CQ-23).\n- CRITICAL: select follows the ontology path from each chosen pattern's class to its patterns, then SUPPORTED_BY to concepts; a concept reached through a sibling pattern that does not support a chosen pattern is rejected with that reason, also naming any denied assumption; the agent writing the request adds the denial (CQ-18).\n- CRITICAL: find returns patterns containing at least one word of the text, ranked by distinct words matched then id; no hit or an absent id is a knowledge gap; the skill's agent chooses patterns from the hits; the request is the component shape plus optional patterns and assumptions_denied (CQ-17).\n- CRITICAL: missing catalogue data leaves a hard constraint unresolved; only recorded data contradicting the request rejects (CQ-21).\n- MATERIAL: the trace carries what ontology §11 step 7 lists; the selector writes nothing; it also returns the shortlist's score, tie-tolerance flag, library verdicts, warnings, native implementations and rejected libraries (CQ-5, CQ-23).\n- MATERIAL: a build writes `snapshot/<catalogue-hash>/`, validates it and moves a `current` pointer last; the selector reads `--snapshot` or `current` and names it in the trace (CQ-20).\n- MATERIAL: a record missing a required field or outside a vocabulary goes to the report with its edges; a dangling solves, relations or library_id reference aborts the build; a rejected-list name with no library record stays as text (CQ-22).\n- CRITICAL: an assumption the request guarantees is satisfied; one it lists in assumptions_denied rejects the candidate; one it does neither to is unresolved; a free-text precondition is always unresolved (CQ-6).\n- CRITICAL: a score never overrides a hard constraint; ranking uses the request's weights over characteristic ratings, with ties by fewer unresolved conditions, then higher simplicity, then id (CQ-15).\n- MATERIAL: a concept with no usable Python implementation stays a candidate, flagged, with native implementations listed (CQ-12).\n\n## Critical boundary cases\n- CRITICAL: Dijkstra is rejected for a behaviour with negative edge weights and kept for non-negative weights, with the trace (CQ-2).\n- CRITICAL: two builds of one catalogue have identical logical content hashes, and one request on one snapshot gives an identical trace (CQ-2, CQ-14).\n- MATERIAL: a bad record goes to the report and the build publishes; an unreadable catalogue or failed referential integrity exits with an error and keeps the previous snapshot (CQ-11).\n- MATERIAL: no snapshot is a typed error; a differing catalogue hash answers with a stale warning naming both hashes (CQ-13).\n\n## Quality targets\n- MATERIAL: ranked reliability, auditability, simplicity; each script at most 500 lines; build at most 60 s and selection at most 2 s on this machine (CQ-14).\n- MATERIAL: snapshots are git-ignored; pyarrow and duckdb are pinned under `.claude/dsa_selection` with their own virtual environment (CQ-16).\n\n## Details settled from the ontology and the create-contract references (CQ-5, CQ-23)\n- MATERIAL: find lower-cases words, splits on anything not a letter or digit, matches whole words against pattern name, definition and aliases, and ignores a fixed English stop-word list; each hit returns the pattern's id, definition and class, the class's operation names with aliases, and the assumption terms of every concept reached through that class, so the agent can write valid terms.\n- MATERIAL: an existing component works unchanged; patterns is given instead of problem, and both present or both absent is a typed error; the guarantee field is assumptions_guaranteed and summary carries the behavioural description; a framework component is checked first, before any malformed-request or absent-id rule, and gets a distinct \"not selected\" result.\n- MATERIAL: own patterns have id `<entry-id>:behaviour`; split ids are `<problem>[:exact|:approximate][:batch|:streaming]`.\n- MATERIAL: the catalogue hash is SHA-256 of the file's bytes; the logical hash covers sorted table rows and the rejection report, excluding the manifest timestamp.\n- MATERIAL: scores and tie tolerance use create-contract's formula; rejected candidates list every failed constraint and are ordered by score then id; unresolved candidates rank in the same list; all reached concepts rejected gives a trace with no candidates, not a knowledge gap.\n- MATERIAL: a reject recommendation blocks a library everywhere; a rejected-list item blocks it for that entry only; loc_budget's effective budget is the smaller of the request's value and 500.\n- MATERIAL: each pre-defined intent holds find text, a select request and an expected outcome; the evaluation passes only when all match.\n\n## Unknowns\nNone open that change a CC-1 success measure; remaining undefined details are listed in the contract's CC-12.",
   "options": [
    "Approve",
    "Revise"
   ],
   "option_descriptions": [
    "Independent readers and judges then test the repaired contract against this model.",
    "Tell me in the notes what to change."
   ],
   "answer": "Approve",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "control answer; enforced by the ASM-APPROVAL gate"
  },
  {
   "id": "CQ-26",
   "header": "READINESS-1",
   "stage": 4,
   "asked_at": "2026-10-31T17:02:15Z",
   "question": "All three repaired readings still fail the judge's zero-gap bar (critical gaps: 5, 4 and 4). I checked the sampled gaps against the contract: rules like the concrete-choice test, kind mapping, required fields and pinned dependencies are all stated in it, but readers left them out of their summaries, as this contract is dense. No reader contradicted the model or invented critical behaviour. Should I accept reading 4 as open and move on to integration?",
   "options": [
    "Accept reading 4 as open",
    "Repair and re-read"
   ],
   "option_descriptions": [
    "Recommended. It's recorded in CC-12 and the contract moves on; later audits and CC-8's tests still cover these rules. The risk is that a coding agent skims a dense rule, so tests must pin them. Example: a test that a paradigm entry is rejected.",
    "Shorten and restructure CC-2 so readers can't skip rules, then rerun audits, approval and all readers. So far this checkpoint has used roughly 2 million subagent tokens by my estimate, and a zero-gap pass isn't guaranteed."
   ],
   "answer": "Repair and re-read",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "Readiness answer declining acceptance; it changes no behaviour and directs a restructure of CC-2 followed by new audits, approval and readings."
  },
  {
   "id": "CQ-27",
   "header": "ASM-APPROVAL",
   "stage": 4,
   "asked_at": "2026-10-31T17:09:54Z",
   "question": "Both audits are clean on the restructured contract. Compared with what you last approved, only two lines changed: 'find' now returns the union of assumption terms, and the 'reject recommendation' line adds three details (absent loc_budget means 500, USES comes from relations.uses only, cost bounds use create-contract's comparison). Do you approve?\n\n# Authoritative Semantic Model: DSA selection\n\n## Evidence\n- E-st: Architect approval of the objective, CQ-2. Highest authority here.\n- E-st: reference ontology document (a project ontology document, not published), named by the Architect in CQ-1 and CQ-2; §5, §8, §11, §13 and §17 define its node types, relationships, Parquet tables and selection rules.\n- E-st: catalogue `<create-contract>/data/algorithms.json`, measured 2026-10-30: 48 classes, 344 problems, 797 entries, 293 library records, no dangling relation or library id.\n- E-st: create-contract's requirements block and shortlist, `references/contract-template.md` and `references/algorithm-selection.md`.\n\n## Problem\n- CRITICAL: the catalogue holds algorithm knowledge only in a form the create-contract skill reads; nothing takes a defined behaviour and returns suitable algorithms with reasons and conditions in the ontology's shape.\n\n## Current behaviour\n- MATERIAL: no ontology Parquet data and no selection tool exist; the reference ontology is only a document.\n- MATERIAL: create-contract's own selection mechanism takes a component block and returns a shortlist; it is switched off.\n\n## Desired behaviour\n- CRITICAL: a builder turns the catalogue into a versioned snapshot of Parquet data with four node types and their relationships, as the ontology's seven section 17 tables plus one USES table (CQ-7).\n- CRITICAL: the tool is a Python command line that a project skill tells Claude Code how to call (CQ-3).\n- CRITICAL: the tool takes a behavioural description with to-spec information, in create-contract's component shape, finds the matching behavioural patterns, removes candidates whose hard constraints fail, keeps unknown conditions visible as unresolved, ranks the rest, and returns a selection trace (CQ-2, CQ-4, CQ-5).\n- CRITICAL: the trace states why each candidate fits, under what conditions, which implementations exist, and which candidates were rejected and why (CQ-2).\n- CRITICAL: the builder and selector follow the ontology unless a logged ruling names a departure (CQ-9).\n- MATERIAL: the selection is proven on pre-defined intents without running create-contract (CQ-4).\n\n## Must change\n- MATERIAL: the catalogue becomes queryable through the ontology snapshot.\n\n## Must remain unchanged\n- CRITICAL: `algorithms.json` and the create-contract skill are read, never changed; the swap into the skill is a later contract (CQ-2, CQ-5).\n- CRITICAL: the host project's production code and `pyproject.toml` are not changed (CQ-2, CQ-16).\n\n## Must never happen\n- CRITICAL: a catalogue record silently disappears; each is in the ontology or in the rejection report (CQ-2).\n- CRITICAL: an unknown condition is treated as satisfied (CQ-2, CQ-6).\n- CRITICAL: a catalogue gap is repaired by guessing, including guessing a repository or forum origin for an unattributed claim (CQ-2, CQ-8).\n- CRITICAL: a behaviour with no matching pattern returns a guess instead of an explicit knowledge gap (CQ-2).\n- CRITICAL: the builder or selector calls an LLM or the web, or loads a graph database (CQ-2).\n- CRITICAL: the selector rebuilds or writes the snapshot (CQ-13).\n- CRITICAL: a library with a reject recommendation is offered as an implementation (CQ-12).\n\n## Causal mechanism\n- MATERIAL: `solves` links each entry to behavioural variants such as non-negative versus general shortest paths, so applicability is decided from recorded fields rather than similarity.\n- MATERIAL: the builder is a pure function of the catalogue, so equal input yields an equal logical content hash.\n\n## Ownership\n- CRITICAL: the builder alone owns the snapshot; the selector only reads it.\n- CRITICAL: the selector alone owns hard-constraint evaluation and ranking.\n- MATERIAL: the calling skill's agent chooses a pattern from text-search matches and writes the request; the selector does not interpret free text for suitability (CQ-4).\n\n## Mapping rulings\n- CRITICAL: a problem with both exact and approximate concepts becomes one pattern per family; a problem with both streaming or online and offline concepts becomes a streaming and a batch pattern, a concept with both kinds in both; other modes stay edge properties; a request naming a split problem id means all its patterns (CQ-9, CQ-10).\n- MATERIAL: kinds map to ALGORITHM, DATA_STRUCTURE, TECHNIQUE and PARADIGM, except that the five agent, LLM-program and retrieval classes map to AGENTIC_METHOD (CQ-8).\n- MATERIAL: unattributed strengths and weaknesses go in strengths_catalog and weaknesses_catalog, marked unverified (CQ-8).\n\n- CRITICAL: classes map to ProblemClass, problems to BehavioralPattern, entries to DSAConcept and libraries to SoftwareArtifact; these four record kinds are what the coverage rule counts (E-dv from ontology §4 to §7).\n- CRITICAL: no concept or artifact is published unconnected: a concept solving no problem gets its own pattern from its recorded inputs and outputs; a library linked to no concept goes to the report; each rejected list item whose library has a record gets an IMPLEMENTED_BY edge with status REJECTED and its reason, whatever the library's other links (CQ-18, CQ-19).\n- MATERIAL: exactness splits first, then batch and streaming within each family holding both; not_applicable concepts join every family; concepts with no batch or streaming mode join batch; a field the catalogue lacks is written UNKNOWN or NOT_APPLICABLE; the manifest timestamp stays out of the logical hash; source URLs stay unchecked with status recorded (CQ-23).\n- CRITICAL: remaining design questions are settled from the reference ontology rather than asked (CQ-23).\n\n- MATERIAL: required fields are only those fixing identity and links; rejection cascades until stable; a build validates in a temporary folder before moving it; an existing same-hash folder is kept, and a differing logical hash under one catalogue hash is an error (CQ-22, CQ-23).\n\n- CRITICAL: the concept row keeps every catalogue field the selector reads, including original kind, which concept_type does not replace; the selector reads them from the snapshot, never the catalogue; the class row keeps its operations and aliases so a bound's name resolves before its check (CQ-5, CQ-23).\n\n## Selection rulings\n- CRITICAL: a concept supporting at least one chosen pattern is a candidate; one supporting none is rejected (CQ-18).\n- CRITICAL: to substitute for the shortlist, hard constraints also include problem_classes, loc_budget, not being a concrete choice (kind other than algorithm or data structure, or class analysis_technique or design_paradigm), and having at least one recorded cost with all of them lower bounds or incomplete (CQ-5). Every request asks for a concrete solution, so these recorded facts contradict it within CQ-21; a requested operation with no cost record stays unresolved.\n- CRITICAL: when no find hit fits the behaviour, the skill's agent reports a knowledge gap without calling select (CQ-23).\n- MATERIAL: a malformed request is a typed error distinct from a knowledge gap; if the catalogue cannot be read at selection, the answer carries a staleness-unknown warning (CQ-13, CQ-23).\n- CRITICAL: select follows the ontology path from each chosen pattern's class to its patterns, then SUPPORTED_BY to concepts; a concept reached through a sibling pattern that does not support a chosen pattern is rejected with that reason, also naming any denied assumption; the agent writing the request adds the denial (CQ-18).\n- CRITICAL: find returns patterns containing at least one word of the text, ranked by distinct words matched then id; no hit or an absent id is a knowledge gap; the skill's agent chooses patterns from the hits; the request is the component shape plus optional patterns and assumptions_denied (CQ-17).\n- CRITICAL: missing catalogue data leaves a hard constraint unresolved; only recorded data contradicting the request rejects (CQ-21).\n- MATERIAL: the trace carries what ontology §11 step 7 lists; the selector writes nothing; it also returns the shortlist's score, tie-tolerance flag, library verdicts, warnings, native implementations and rejected libraries (CQ-5, CQ-23).\n- MATERIAL: a build writes `snapshot/<catalogue-hash>/`, validates it and moves a `current` pointer last; the selector reads `--snapshot` or `current` and names it in the trace (CQ-20).\n- MATERIAL: a record missing a required field or outside a vocabulary goes to the report with its edges; a dangling solves, relations or library_id reference aborts the build; a rejected-list name with no library record stays as text (CQ-22).\n- CRITICAL: an assumption the request guarantees is satisfied; one it lists in assumptions_denied rejects the candidate; one it does neither to is unresolved; a free-text precondition is always unresolved (CQ-6).\n- CRITICAL: a score never overrides a hard constraint; ranking uses the request's weights over characteristic ratings, with ties by fewer unresolved conditions, then higher simplicity, then id (CQ-15).\n- MATERIAL: a concept with no usable Python implementation stays a candidate, flagged, with native implementations listed (CQ-12).\n\n## Critical boundary cases\n- CRITICAL: Dijkstra is rejected for a behaviour with negative edge weights and kept for non-negative weights, with the trace (CQ-2).\n- CRITICAL: two builds of one catalogue have identical logical content hashes, and one request on one snapshot gives an identical trace (CQ-2, CQ-14).\n- MATERIAL: a bad record goes to the report and the build publishes; an unreadable catalogue or failed referential integrity exits with an error and keeps the previous snapshot (CQ-11).\n- MATERIAL: no snapshot is a typed error; a differing catalogue hash answers with a stale warning naming both hashes (CQ-13).\n\n## Quality targets\n- MATERIAL: ranked reliability, auditability, simplicity; each script at most 500 lines; build at most 60 s and selection at most 2 s on this machine (CQ-14).\n- MATERIAL: snapshots are git-ignored; pyarrow and duckdb are pinned under `.claude/dsa_selection` with their own virtual environment (CQ-16).\n\n## Details settled from the ontology and the create-contract references (CQ-5, CQ-23)\n- MATERIAL: find lower-cases words, splits on anything not a letter or digit, matches whole words against pattern name, definition and aliases, and ignores a fixed English stop-word list; each hit returns the pattern's id, definition and class, the class's operation names with aliases, and the union of the assumption terms of the concepts reached through that class, so the agent can write valid terms.\n- MATERIAL: an existing component works unchanged; patterns is given instead of problem, and both present or both absent is a typed error; the guarantee field is assumptions_guaranteed and summary carries the behavioural description; a framework component is checked first, before any malformed-request or absent-id rule, and gets a distinct \"not selected\" result.\n- MATERIAL: own patterns have id `<entry-id>:behaviour`; split ids are `<problem>[:exact|:approximate][:batch|:streaming]`.\n- MATERIAL: the catalogue hash is SHA-256 of the file's bytes; the logical hash covers sorted table rows and the rejection report, excluding the manifest timestamp.\n- MATERIAL: scores and tie tolerance use create-contract's formula; rejected candidates list every failed constraint and are ordered by score then id; unresolved candidates rank in the same list; all reached concepts rejected gives a trace with no candidates, not a knowledge gap.\n- MATERIAL: a reject recommendation blocks a library everywhere; a rejected-list item blocks it for that entry only; loc_budget's effective budget is the smaller of the request's value and 500, and absent means 500; USES rows come from relations.uses only; cost bounds use create-contract's comparison.\n- MATERIAL: each pre-defined intent holds find text, a select request and an expected outcome; the evaluation passes only when all match.\n\n## Unknowns\nNone open that change a CC-1 success measure; remaining undefined details are listed in the contract's CC-12.",
   "options": [
    "Approve",
    "Revise"
   ],
   "option_descriptions": [
    "Fresh independent readers and judges then test the restructured contract against this model.",
    "Tell me in the notes what to change."
   ],
   "answer": "Approve",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "control answer; enforced by the ASM-APPROVAL gate"
  },
  {
   "id": "CQ-28",
   "header": "READINESS-2",
   "stage": 4,
   "asked_at": "2026-10-31T17:17:30Z",
   "question": "Restructuring helped, but reading 7 still fails: 5 critical and 13 material gaps. Again no contradictions or critical inventions, and the rules it lost are in the contract (I didn't re-open every one). This looks like a measurement limit: the judge wants about 60 model points all restated in one free-form reading, and readers compress. I don't expect more repairs to reach zero. I haven't paid to judge readings 8 and 9. What should I do?",
   "options": [
    "Accept and move on",
    "Shrink the model, re-read",
    "Keep repairing",
    "Pause the run"
   ],
   "option_descriptions": [
    "Recommended. Accept this round's readings as open, recorded in CC-12, and continue to integration, spec and design. CC-8's tests must then pin each rule readers dropped, such as the concrete-choice test and split ids. If the hook still needs judges on 8 and 9, I'll run them first.",
    "Cut the ASM to the critical core and move detail to the contract, then rerun audits, approval and readers. It's more likely to pass, but it passes partly because the test asks less; you'd approve that trade. Likely several hundred thousand more tokens.",
    "Another contract restructure and a full rerun. Most expensive, and I don't expect it to reach zero.",
    "Stop here with the contract and model on disk, so you can review them or rethink the size before spending more."
   ],
   "answer": "Accept and move on",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "Readiness acceptance; it changes no behaviour and is recorded in CC-12. CC-8's tests must pin the rules readers dropped."
  },
  {
   "id": "CQ-29",
   "header": "READINESS-3",
   "stage": 4,
   "asked_at": "2026-10-31T17:22:14Z",
   "question": "Reading 8 (a32be4185bb09dc02) also failed: 4 critical, 13 material, no contradictions. Accept it as open, as you did reading 7?",
   "options": [
    "Accept reading 8",
    "Do not accept"
   ],
   "option_descriptions": [
    "Same ruling as reading 7: recorded in CC-12, and CC-8's tests pin what it dropped, such as the hard-constraint list and find ranking.",
    "Return to repairing the contract, with new audits, approval and readers."
   ],
   "answer": "Accept reading 8",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "Readiness acceptance; it changes no behaviour and is recorded in CC-12."
  },
  {
   "id": "CQ-30",
   "header": "READINESS-4",
   "stage": 4,
   "asked_at": "2026-10-31T17:22:39Z",
   "question": "Reading 9 (a24e031fc42135ece) was the closest yet: 2 critical, 11 material, no contradictions. Accept it as open too, so the contract can move on to integration?",
   "options": [
    "Accept reading 9",
    "Do not accept"
   ],
   "option_descriptions": [
    "Same ruling: recorded in CC-12, and CC-8's tests pin what it dropped, namely row contents and the hard-constraint list.",
    "Return to repairing the contract, with new audits, approval and readers."
   ],
   "answer": "Accept reading 9",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "Readiness acceptance; it changes no behaviour and is recorded in CC-12."
  },
  {
   "id": "CQ-31",
   "header": "INTEGRATION",
   "stage": 5,
   "asked_at": "2026-10-31T17:23:55Z",
   "question": "Does this work integrate with existing code? It touches no host project code, but it reads the create-contract catalogue and has to match that skill's scoring, cost comparison and library rules.",
   "options": [
    "Integrates with existing code",
    "Greenfield (no integration)"
   ],
   "option_descriptions": [
    "Recommended. CC-6 records the read-only seams with create-contract's catalogue and `encyclopedia.py`, verified against the current files.",
    "Treat it as standalone. CC-6 would say no integration, which understates its dependence on those rules."
   ],
   "answer": "Integrates with existing code",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "control answer; enforced by the INTEGRATION gate"
  },
  {
   "id": "CQ-32",
   "header": "Test location",
   "stage": 5,
   "asked_at": "2026-10-31T17:36:01Z",
   "question": "The repository's agent rules place tests in `tests/`, but your objective keeps everything under `.claude/`. Where do this tool's tests go?",
   "options": [
    "Under .claude/dsa_selection (Recommended)",
    "In tests/"
   ],
   "option_descriptions": [
    "`.claude/dsa_selection/tests/`, so the tool stays self-contained and the agent rules' test-location rule is a logged departure for a tool outside the host project.",
    "Follows the repository's agent rules, but breaks 'everything lives under .claude/' and puts the tool's tests in the host project's suite."
   ],
   "answer": "Under .claude/dsa_selection (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "Integration conflict decided by the Architect; it changes no product behaviour and is recorded in CC-6 Conflicts."
  },
  {
   "id": "CQ-33",
   "header": "JSON log",
   "stage": 5,
   "asked_at": "2026-10-31T17:36:01Z",
   "question": "The repository's agent rules ask for a structured JSON log per invocation. Does this tool emit one?",
   "options": [
    "No, scope it out (Recommended)",
    "Yes, on stderr"
   ],
   "option_descriptions": [
    "The rule covers host project components with latency and tokens; this is a local tool whose trace already records its decisions. Logged as a departure.",
    "One JSON line per command with status and latency. Small to add, without touching stdout or writing files, but it's extra surface."
   ],
   "answer": "No, scope it out (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "Integration conflict decided by the Architect; it changes no product behaviour and is recorded in CC-6 Conflicts."
  },
  {
   "id": "CQ-34",
   "header": "Fixtures",
   "stage": 5,
   "asked_at": "2026-10-31T17:36:01Z",
   "question": "The repository's agent rules prohibit hand-built fixtures, but testing malformed records and dangling references needs broken data. What do tests use?",
   "options": [
    "Real catalogue, transformed (Recommended)",
    "Exempt hand-built fixtures"
   ],
   "option_descriptions": [
    "Tests load a copy of the real catalogue and apply a small recorded change for each broken case, e.g. removing one entry's name. This follows the rule and avoids hand-built data.",
    "A tiny hand-written catalogue. Faster tests, but a logged exception to the rule, and it could drift from the real shape."
   ],
   "answer": "Ignore the repository's agent rules; follow my own instructions.",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "Architect's scope direction for this work, recorded in CC-6 Conflicts: the repository's agent rules do not bind this tool, and the Architect's own instructions do. It changes no product behaviour."
  },
  {
   "id": "CQ-35",
   "header": "Substitute",
   "stage": 5,
   "asked_at": "2026-10-31T17:36:01Z",
   "question": "create-contract's validator `check_decisions.py` rejects anything `violations()` marks ineligible, but your rulings keep unresolved candidates. A later swap would disagree with it. What does 'usable as a substitute' mean here?",
   "options": [
    "Same input and output; validator later (Recommended)",
    "Also strict parity mode"
   ],
   "option_descriptions": [
    "This contract proves the request shape and output fields. The later swap contract must change the validator to allow unresolved candidates, and that's logged now as its obligation.",
    "Add a flag that treats unresolved as ineligible, so results match the validator today. Swap-ready at once, but more code and a second behaviour to test."
   ],
   "answer": "Same input and output; validator later (Recommended)",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "Integration conflict decided by the Architect; it defines the existing B-11 and defers the validator to the later swap contract, recorded in CC-6 Conflicts."
  },
  {
   "id": "CQ-36",
   "header": "SEAMS",
   "stage": 6,
   "asked_at": "2026-10-31T17:51:43Z",
   "question": "Do these test seams match what you expect? Tests would drive the tool only through these three public commands:\n\nS-1 the `build` command: its exit code, snapshot folder, `current` pointer, tables and rejection report\nS-2 the `find` command: its printed result for given text\nS-3 the `select` command: its printed result for a given request",
   "options": [
    "Approve",
    "Change"
   ],
   "option_descriptions": [
    "These three commands are the only surfaces tests use.",
    "Tell me in the notes what to change."
   ],
   "answer": "Explain me the issue conceptually inn 150 words or less",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "Side question asking for an explanation of the seams; it decides nothing, and SEAMS is asked again."
  },
  {
   "id": "CQ-37",
   "header": "SEAMS",
   "stage": 6,
   "asked_at": "2026-10-31T17:52:29Z",
   "question": "In short: a \"seam\" is the point where tests touch the code. If tests reach into internal functions, they break whenever the code is reorganised, and they can pass while the real tool is wrong. So I'd test the tool only the way it's really used, by running its three commands and checking what comes out. `build` is checked by its exit code and the files it writes. `find` and `select` are checked by what they print.\n\nThe decision is whether those three are enough. I think they are, because every behaviour in the contract can be seen from one of them.\n\nS-1 the `build` command: its exit code, snapshot folder, `current` pointer, tables and rejection report\nS-2 the `find` command: its printed result for given text\nS-3 the `select` command: its printed result for a given request",
   "options": [
    "Approve",
    "Change"
   ],
   "option_descriptions": [
    "Tests use only these three commands.",
    "Tell me in the notes what to change."
   ],
   "answer": "Approve",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "control answer; enforced by the SEAMS gate"
  },
  {
   "id": "MSG-1",
   "header": "chat",
   "stage": 6,
   "asked_at": "2026-10-31T17:52:53Z",
   "question": "",
   "options": [],
   "option_descriptions": [],
   "answer": "Approve all four",
   "notes": "",
   "source": "chat",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "Answers the four design decisions proposed before this run. CQ-7, CQ-8, CQ-9 and CQ-10 already rule on them; CQ-10's batch and streaming split, asked later, stands over the earlier proposal to keep modes on edges."
  },
  {
   "id": "CQ-38",
   "header": "SEAMS",
   "stage": 6,
   "asked_at": "2026-10-31T18:01:42Z",
   "question": "A correction to what I told you: I said tests use only the three commands and that every behaviour shows through them. That's nearly right, but four things can't be seen by running a command: the skill's text, script line counts, the snapshot git-ignore rule and the unchanged `pyproject.toml`. Those get simple checks on the files instead. Behaviour tests still use only:\n\nS-1 the `build` command: its exit code, snapshot folder, `current` pointer, tables and rejection report\nS-2 the `find` command: its printed result for given text\nS-3 the `select` command: its printed result for a given request\n\nDo you approve the three seams plus those four file checks?",
   "options": [
    "Approve",
    "Change"
   ],
   "option_descriptions": [
    "Three command seams for behaviour, and file checks for those four things.",
    "Tell me in the notes what to change."
   ],
   "answer": "Approve",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "control answer; enforced by the SEAMS gate"
  },
  {
   "id": "CQ-39",
   "header": "READINESS-5",
   "stage": 8,
   "asked_at": "2026-10-31T18:56:12Z",
   "question": "The audit found a count mismatch. You approved three seams plus four file checks, but test design now has seven file checks. The three extras are: the create-contract folder stays unchanged, the selector writes nothing and imports no LLM, web or database client, and `current` is replaced atomically. All three protect your non-goals or reliability, and none changes behaviour. Accept them as they are?",
   "options": [
    "Accept the seven checks",
    "Do not accept"
   ],
   "option_descriptions": [
    "Recommended. The spec keeps saying four, with the difference recorded in CC-12. Rewording it would reopen the spec audits for no behavioural gain.",
    "Either reword the spec and rerun its audits, or tell me in the notes which extra checks to remove."
   ],
   "answer": "Accept the seven checks",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "Readiness acceptance; it changes no behaviour and is recorded in CC-12."
  },
  {
   "id": "CQ-40",
   "header": "READINESS-6",
   "stage": 9,
   "asked_at": "2026-10-31T19:21:58Z",
   "question": "Round 8 of the test-design audit found one more real gap: no test pins create-contract's library rule itself, meaning maturity, substitute flags and native bindings. Each round has found fewer and narrower gaps, but every edit restarts the audit, at about 100,000 tokens a round. Should I accept this as open, record the four extra cases in CC-12 for the plan's T-26 task, and move to the plan?",
   "options": [
    "Accept and add to plan",
    "Do not accept"
   ],
   "option_descriptions": [
    "Recommended. The cases still get written, through the plan's T-26 task, without another audit round on this section.",
    "Edit CC-8 and audit again, likely finding further narrow gaps."
   ],
   "answer": "Accept and add to plan",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "Readiness acceptance; it changes no behaviour and is recorded in CC-12."
  },
  {
   "id": "CQ-41",
   "header": "READINESS-7",
   "stage": 9,
   "asked_at": "2026-10-31T19:30:53Z",
   "question": "A bookkeeping step. An earlier whole-contract audit flagged a wording mistake of mine in the flags section, now fixed, and the re-audit came back clean. The skill ignores edits to that section when tracking audits, so it still shows the old finding as open. Can I mark it accepted so the plan can start?",
   "options": [
    "Accept, it's fixed",
    "Do not accept"
   ],
   "option_descriptions": [
    "Recommended. Nothing changes in behaviour; the finding is recorded with its fix.",
    "I'd have to change a reviewed section just to force a new audit record."
   ],
   "answer": "Accept, it's fixed",
   "notes": "",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [],
   "supersedes": [],
   "no_decision": "Readiness acceptance; it changes no behaviour and is recorded in CC-12."
  },
  {
   "id": "CQ-42",
   "header": "SEQUENTIAL-1",
   "stage": 9,
   "asked_at": "2026-11-01T00:00:00Z",
   "question": "How should selection enter and use the ontology?",
   "options": [
    "Sequential, audited classification against the ontology"
   ],
   "option_descriptions": [
    "The Architect's design, given in the session of 2026-11-01."
   ],
   "answer": "Sequential, audited classification against the ontology",
   "notes": "The Architect's rulings: separate and rank needs; classify each into a class and a pattern with one or two adversarial audits; decide most important first; two-hop traversal; independent concept evaluator, then independent library evaluator; write each decision; later needs reclassified and decided conditional on all earlier decisions, never reopening them. No fit is expected and the fittest is also named. A compound need is split only if no class and pattern covers it. A failed library is noted, and only when all of a concept's libraries fail does the process hop back for the next concept and its best library. Audit disagreements go to the Architect. Recorded hard contradictions are filtered before the concept evaluator.",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [
    "B-4",
    "B-20",
    "B-21",
    "B-22",
    "B-23",
    "B-24",
    "B-25",
    "B-26",
    "B-27",
    "B-28",
    "B-29",
    "B-30",
    "B-31",
    "B-32",
    "EDGE-11",
    "EDGE-12",
    "EDGE-13",
    "EDGE-14",
    "EDGE-15"
   ],
   "supersedes": [
    "CQ-17.3",
    "CQ-23.1 (the find-based gap rule)"
   ]
  },
  {
   "id": "CQ-43",
   "header": "SEQUENTIAL-2",
   "stage": 9,
   "asked_at": "2026-11-01T00:00:00Z",
   "question": "Six open points of the sequential process: no real fit; all libraries failing; audit count and ranking criterion; fixed conditions; commands; process acceptance.",
   "options": [
    "Approve all six",
    "Change some"
   ],
   "option_descriptions": [
    "Recommended answers as recorded in the notes.",
    "The Architect states different answers."
   ],
   "answer": "Approve all six",
   "notes": "No real fit: traversal and evaluation run on the fittest, labelled as a gap. All libraries of all concepts fail: first-ranked concept recorded as a from-scratch build, flagged. One audit, plus a second only if the first corrected anything; importance is harm to the system's purpose from a bad decision. Fixed conditions: the concept's assumptions and unresolved conditions, the library's ecosystem, version and recorded incompatibilities. Add classes, patterns and check-record; find stays a lookup outside the process. Replay on the pilot winners must beat 5 of 12 stable needs and 24 of 52 aligned usable cells, with no silently unsafe final pick.",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [
    "B-4",
    "B-20",
    "B-22",
    "B-32",
    "EDGE-11",
    "EDGE-13",
    "T-36"
   ],
   "supersedes": []
  },
  {
   "id": "CQ-44",
   "header": "SEQUENTIAL-3",
   "stage": 9,
   "asked_at": "2026-11-01T00:00:00Z",
   "question": "Audit and reconstruction repairs of the sequential process, with four decisions: labelled no-fit results, reclassification audits, fixed conditions in requests, and replay size.",
   "options": [
    "Approve",
    "Change some"
   ],
   "option_descriptions": [
    "Recommended answers as recorded in the notes.",
    "The Architect states different answers."
   ],
   "answer": "Approve",
   "notes": "A labelled no-fit result adds no fixed condition. A fresh classifier reclassifies later needs, with a fresh audit only when the classification changes. A term is guaranteed or denied in a later request only when the decision settles it for that need's own data; the rest goes to evaluators as text. Replay: three wordings through classification only, the full sequence once per winner, one seeded case per rare path. Also approved: record format and re-running stored requests, harness agent ids, the classifier writes the request, the definition of unsettled with the whole run waiting, none acceptable, library assessment and failure meaning, the loc_budget check on from-scratch fallback, one snapshot per run, failures stopping the run.",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [
    "B-20",
    "B-22",
    "B-23",
    "B-25",
    "B-26",
    "B-27",
    "B-28",
    "B-29",
    "B-30",
    "B-31",
    "B-32",
    "B-33",
    "B-34",
    "B-35",
    "EDGE-11",
    "EDGE-12",
    "EDGE-13",
    "EDGE-14",
    "EDGE-16",
    "T-31",
    "T-35",
    "T-36",
    "SC-1",
    "SC-8"
   ],
   "supersedes": []
  },
  {
   "id": "CQ-45",
   "header": "CONCRETE-1",
   "stage": 9,
   "asked_at": "2026-11-02T00:00:00Z",
   "question": "Should concrete_choice keep rejecting agentic methods the catalogue records as techniques?",
   "options": [
    "Fix concrete_choice"
   ],
   "option_descriptions": [
    "FIL's need 1 and the pilot's evaluation need were blocked by this rule."
   ],
   "answer": "Fix concrete_choice",
   "notes": "A technique in one of B-13's five agentic classes is a concrete choice. Techniques in other classes, every paradigm, and the classes analysis_technique and design_paradigm stay rejected.",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [
    "B-5",
    "EDGE-6",
    "T-16"
   ],
   "supersedes": []
  },
  {
   "id": "CQ-46",
   "header": "PRAGMATIST",
   "stage": 9,
   "asked_at": "2026-11-02T00:00:00Z",
   "question": "Should a pragmatist subagent propose a common solution the traversal did not reach, judged by fit against the traversal's concepts?",
   "options": [
    "Add the pragmatist"
   ],
   "option_descriptions": [
    "The 11-winner replay traced most misses to concepts the catalogue lacks or does not link, such as backoff with jitter, a hash table and a substring scan."
   ],
   "answer": "Add the pragmatist",
   "notes": "The Architect's design: a fifth subagent per need, the pragmatist, proposes the solution in common engineering use that the traversal did not reach, from its knowledge or the web. It proposes and never judges, and sees the need, the fixed conditions and the eligible ids only. The concept evaluator judges fit to the need as specified and gives no credit to elegance or simplicity; the simpler candidate ranks first only when fit is equal, as in the Architect's ruling of 2026-10-22. The outside candidate is chosen when it ranks first or every concept above it fails; its options are the libraries it names and pure Python, which is allowed only for simple code. It is stated in the catalogue's terms, the evaluator checks it for contradictions, its stated assumptions become fixed conditions when decided, and a decided outside pick on a real fit counts as decided even when the classified pattern was not a real fit. The class audit also checks that the need's text states every requirement. The record marks the outside candidate, and check-record checks it from its own fields.",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [
    "B-22",
    "B-27",
    "B-28",
    "B-31",
    "B-32",
    "B-37",
    "EDGE-17",
    "T-35",
    "T-36",
    "SC-1"
   ],
   "supersedes": []
  },
  {
   "id": "CQ-47",
   "header": "FAILURE MODES",
   "stage": 9,
   "asked_at": "2026-11-02T00:00:00Z",
   "question": "Which agent checks the failure modes of what the pragmatist proposes, and do catalogue concepts get the same check?",
   "options": [
    "Concept evaluator, both sides"
   ],
   "option_descriptions": [
    "Round three of the hackathon replay chose a lookup table whose own stated failure mode (unmatched ingredients get no assessment) broke the need's stated coverage requirement; nothing checked failure modes against the need."
   ],
   "answer": "Concept evaluator, both sides",
   "notes": "The Architect's ruling: the concept evaluator, with no new role, checks every failure mode of every candidate it sees against the need and the fixed conditions before ranking. The outside candidate's are the ones the pragmatist stated; an eligible concept's are listed by the evaluator, since catalogue records carry none. Each gets a verdict with a reason, and a candidate with a breaking failure mode is excluded. The record keeps the checks, and check-record verifies their coverage and that no breaking candidate is ranked.",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [
    "B-27",
    "B-32",
    "T-35",
    "T-36",
    "SC-1"
   ],
   "supersedes": []
  },
  {
   "id": "CQ-48",
   "header": "TWO DESIGNS",
   "stage": 9,
   "asked_at": "2026-11-02T00:00:00Z",
   "question": "How should the KG choice and the pragmatist's solution compete fairly?",
   "options": [
    "Two fitted designs, independent judges, a final judge"
   ],
   "option_descriptions": [
    "The concept evaluator compared catalogue concepts in general form with a pragmatist solution fitted to the case, and checked only the failure modes the pragmatist chose to state."
   ],
   "answer": "Two fitted designs, independent judges, a final judge",
   "notes": "The Architect's design: the KG judges choose the best concept and library; a KG helper adapts them to the need as the pragmatist fits its own solution. Independent judges, one per design, evaluate capabilities and failure modes against the need, or the need with earlier decisions and infrastructure. Both proposers get their own judge's feedback and revise; judges evaluate again. A design left with a critical or major issue gets one more round to fix only that, and is evaluated again. A final judge declares the winner. Each design keeps its own judge for all its rounds; the first revision of 2026-11-02 wrongly made every evaluation a fresh judge, and was corrected the same day. Agreed refinements: judges find failure modes themselves; one rubric with fixed severities; a revision keeps its concept and library; the fix round changes only what the issues require; the simpler design wins only on equal fit; the need's text must state every requirement first. Supersedes CQ-47's single concept evaluator.",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [
    "B-27",
    "B-28",
    "B-29",
    "B-31",
    "B-32",
    "B-34",
    "B-37",
    "B-38",
    "B-39",
    "B-40",
    "EDGE-13",
    "EDGE-14",
    "EDGE-17",
    "EDGE-18",
    "T-35",
    "T-36",
    "SC-1"
   ],
   "supersedes": [
    "CQ-47"
   ]
  },
  {
   "id": "CQ-49",
   "header": "EARLIER DESIGNS",
   "stage": 9,
   "asked_at": "2026-11-02T00:00:00Z",
   "question": "What should later needs see from each earlier winner?",
   "options": [
    "Full designs",
    "Fixed facts only"
   ],
   "option_descriptions": [
    "Each earlier winner's whole final design plus its fixed facts.",
    "Concept, library, ecosystem, version, incompatibilities and stated assumptions only."
   ],
   "answer": "Full designs",
   "notes": "The Architect's design takes the cumulative earlier designs into account so later designs avoid incompatibilities. Step 10 said the record keeps every design version and then 'They become fixed conditions', which read either as the facts or as the designs; round four passed only the facts. Repaired in place: the facts stay the record's conditions_added, and every later agent also reads each earlier decided need's winning final design whole. In the same repair, the KG design's library is named exactly as the KG library judge named it, because round four's helpers added versions and notes that check-record then read as a different library.",
   "source": "question",
   "ruling": [],
   "example": "",
   "applies_to": [
    "B-25",
    "B-27",
    "B-28",
    "B-31",
    "B-37",
    "B-38",
    "B-39",
    "B-40",
    "T-36"
   ],
   "supersedes": []
  }
 ]
}
```

## CC-6 Integration context

Verified on 2026-10-31 by reading the files named below. Every seam here is in the installed create-contract skill, so no code-graph link of the host repository is relied on. Host project code has no seam with this work.

### Seams (all read-only, new code calls or reads existing code)
| Seam | Direction | Data crossing it |
|---|---|---|
| `<create-contract>/data/algorithms.json` | builder reads; selector hashes its bytes only | catalogue JSON: `classes`, `vocab.problems`, `vocab.operations`, `entries`, `libraries` |
| `encyclopedia.py:score` | selector uses the same formula | entry ratings and request `weights` to a score |
| `encyclopedia.py:TIE_TOLERANCE` (0.90) | selector uses the same constant | within-tolerance flag |
| `scripts/encyclopedia.py:_cost_ok`, `scripts/complexity.py:case_satisfies` and `sum_leq` | selector uses the same comparison on a recorded cost | a cost bound, `param_relations` and one cost record |
| `scripts/encyclopedia.py:_distributed_violations` | selector uses the same comparison when `distributed_model` is recorded | request `distributed` and an entry's `distributed_model` |
| `scripts/encyclopedia.py:_has_library` | selector uses the same rule; the concept row keeps `maturity`, `assessment.substitute`, `fit` and `python_binding` | an entry's implementations and native implementations |
| `scripts/query_encyclopedia.py:shortlist`, `_verdict`, `_warnings`, `_native_line` | selector returns the same output fields | `eligible`, `within_tolerance`, `ineligible_nearest`, verdicts, warnings capped at 4 per library including the dossier's `incompatibilities`, native lines; the builder keeps these in the snapshot |
| `references/contract-template.md` requirements block | request shape, read as the source of the field list | component fields |

The selector does not call `_bound_violations` as it stands, because that function fails closed. It returns the same violation when a record exceeds a bound and when no record exists, and it needs the whole catalogue as `book`. `_cost_ok` also returns False for records that say nothing about the bound. So a cost bound is decidable only when the concept has a complete, non-lower-bound cost record matching all of these: the bound's operation and measure; its models, where empty or omitted `models` means `SEQUENTIAL_MODELS`; `case_satisfies` on the two cases; and every variable of the record's terms, after `param_relations`, appearing in the bound. `_cost_ok` runs only on such a record, and without one the bound is unresolved. A null `distributed_model` is likewise unresolved (EDGE-6). Operation names resolve from the snapshot's class rows, within `problem_classes` or, when that field is absent, within the chosen patterns' classes. The class row therefore also keeps the operation names recorded on its entries. A `rejected` item's `library` matches the `libraries` map key.

`encyclopedia.py:load` takes a path and its module reads `CREATE_CONTRACT_ENCYCLOPEDIA`, so these functions can be driven on a fixture catalogue.

### Current mechanism, traced
`query_encyclopedia.py:shortlist` calls `encyclopedia.ranked`, which calls `violations` and `score` for each entry whose primary or secondary class is in `problem_classes`. It returns eligible entries by score, and ineligible ones with their violations. It writes nothing unless given `--out`. The selector replaces this path with the ontology walk (B-17), and differs where CQ-6 and CQ-21 rule: `violations` makes an unstated assumption or missing data ineligible, while the selector marks them unresolved.

### State ownership
| State | Owner | Other access |
|---|---|---|
| `algorithms.json` and all create-contract files | create-contract skill | read only |
| `snapshot/<catalogue-hash>/` with its rejection report and manifest, the temporary build folder, and `current`, under `.claude/dsa_selection/` | builder | selector reads the snapshot |
| `.claude/dsa_selection/.gitignore`, holding the snapshot ignore rule | this work | none |
| Requirements file and virtual environment under `.claude/dsa_selection/` | this work | none |
| The project skill under `.claude/skills/` | this work | Claude Code reads it |
| Decision record for one selection | the running skill, written into the caller's contract or named Markdown file | `check-record` reads it; stage 1 entries may be corrected until stage 2 starts, and a written decision is never rewritten |

### Invariants to preserve
- The catalogue and skill stay unchanged (CC-1 Non-goals).
- `pyproject.toml` stays unchanged (CQ-16.2).
- No graph database is loaded (CC-1 Non-goals).
- Other agent tools' configuration folders stay untouched, since this tool is for Claude Code (CQ-3.1).

### Entry points and how tests drive them
Six command lines: `build`, `classes`, `patterns`, `find`, `select`, `check-record`. Tests run them as subprocesses on the real catalogue, and on small catalogues for broken-record cases (CQ-34 removes the fixture rule).

### Environment facts
- `.claude/dsa_selection` and `.claude/skills` are not git-ignored today, so snapshots need a new ignore rule (CQ-16.1).
- `pyarrow` and `duckdb` are installed in neither `.venv` nor the system Python 3.12, while `.venv` has `pytest`. The new virtual environment installs them (CQ-16.2).
- It was built as a project skill in its source repository; installing it elsewhere was out of scope there.

### Conflicts
All raised and ruled by the Architect.
- The repository's agent rules do not bind this tool; the Architect's own instructions do (CQ-34). This settles its dependency, fixture and other rules for this work. A repository-wide hook or guard may still apply those rules, and any such block is reported rather than bypassed.
- Tests live under `.claude/dsa_selection/tests/` (CQ-32).
- There is no per-invocation JSON log (CQ-33).
- `scripts/check_decisions.py` rejects anything `violations` marks ineligible and computes tolerance from strictly eligible entries, so it will disagree with a selector that keeps unresolved candidates. "Usable as a substitute" here means the same input and output fields. The later swap contract must change that validator (CQ-35).

## CC-7 Specification

### Problem Statement
Someone with a defined behaviour cannot ask which algorithms fit it, under what conditions and why others do not; CC-2 "Current behaviour" owns the detail.

### Solution
A builder turns the catalogue into a versioned ontology snapshot, and a read-only selector answers from it, as CC-1 and CC-2 "Desired behaviour" state.

### User Stories
1. As a tool maintainer, I want one command that builds the ontology snapshot, so that the data has the ontology's shape (B-1, B-18, B-13, B-14).
2. As a tool maintainer, I want two builds of one catalogue to agree, so that selections are reproducible (B-2).
3. As a tool maintainer, I want every unmappable record reported with its reason, so that nothing disappears silently (B-3, EDGE-1, EDGE-7).
4. As a tool maintainer, I want a broken catalogue to stop the build and keep the last snapshot, so that good data is never replaced by bad (EDGE-4, EDGE-5).
5. As a tool maintainer, I want problems split into exact, approximate, streaming and batch patterns, so that variants the ontology separates stay separate (B-15, B-16).
6. As a tool maintainer, I want every concept and library connected or reported, so that no orphan is published (B-17, EDGE-9).
7. As a classifier, I want the closed lists of problem classes and of one class's patterns with the terms I can use, so that I classify against the ontology and write a valid request (B-4, B-21).
8. As a calling agent, I want no-hit searches and unknown ids to return a knowledge gap, so that I never receive a guess (B-9).
9. As a contract author, I want needs ranked and decided most important first, each decision fixed for the rest, so that lesser needs never constrain greater ones (B-20, B-24, B-25, EDGE-12).
10. As a calling agent, I want to pass create-contract's component shape, so that the selector can later replace the current mechanism (B-11).
11. As a calling agent, I want a malformed request to return a typed error, so that I can tell it apart from a knowledge gap (B-19, EDGE-10).
12. As a calling agent, I want a framework component to get a distinct "not selected" result, so that it skips selection as intended (CC-2 "What a request contains").
13. As a calling agent, I want candidates that break a hard constraint rejected with every reason, so that I see why they do not fit (B-5).
14. As a calling agent, I want unsettled conditions shown as unresolved, so that unknowns are never treated as satisfied (B-6, EDGE-6).
15. As a calling agent, I want remaining candidates ranked by my weights with fixed tie-breaks, so that one request always gives one order (B-7, TRD-2).
16. As a contract author, I want a trace with fit, conditions, complexity, implementations and evidence, so that I can defend the choice (B-8, TRD-1).
17. As a contract author, I want reject-rated libraries never offered and shown with reasons, so that I do not pick an unsafe library (EDGE-2).
18. As a contract author, I want a concept with no usable Python implementation kept and flagged, so that correct algorithms stay visible (EDGE-2).
19. As a calling agent, I want a stale or unknown-staleness warning and a typed error for a missing snapshot, so that I know how far to trust the answer (EDGE-3).
20. As a calling agent, I want to name a snapshot or use the current one, so that a selection can be reproduced (EDGE-5).
21. As Claude Code, I want a project skill that says how to call the tool, so that the tool is usable within a session (B-10).
22. As a tool maintainer, I want pre-defined intents run with no create-contract and no LLM, so that selection is proven on its own (B-12).
23. As a tool maintainer, I want quality limits enforced, snapshots git-ignored and dependencies kept apart, so that the tool stays small and outside the host project (TRD-1, TRD-3).
24. As the Architect, I want classifications adversarially audited and unsettled disagreements brought to me, so that a wrong entry into the graph is caught (B-22, B-23).
25. As a contract author, I want concept and library evaluated by independent agents, and libraries exhausted before moving to the next concept, so that the choice is defended and not self-graded (B-27, B-28, B-29).
26. As a contract author, I want one decision record with its fit statements, gaps and fixed conditions, so that the sequence can be inspected and checked (B-30, B-31, B-32).

### Implementation Decisions
- Three modules: an ontology builder, a selector holding the ontology reads and `select`, and a skill running the selection process. CC-10 refines them.
- The builder owns the snapshot; the selector reads it and hashes the catalogue (CC-2 Invariants).
- The selector matches create-contract's scoring, tie tolerance, cost comparison and library rule at the seams CC-6 lists, without changing that skill.
- The evaluation is a test-suite concern, driven through the commands.
- All six commands take an explicit catalogue path and snapshot root, defaulting to the installed catalogue and the tool's own snapshot folder, so tests can use broken catalogues without touching the real `current`. All but `build` also take `--snapshot`, which names one snapshot and wins over the root's `current`, and they give the staleness warnings.

### Testing Decisions
A good test runs a command and asserts its observable output or files, never internals. Expected values come from this contract, not the code. The prior art is create-contract's own subprocess-style script tests.

| Seam | Public interface |
|---|---|
| S-1 | the `build` command: its exit code, snapshot folder, `current` pointer, tables and rejection report |
| S-2 | the `find` command: its printed result for given text |
| S-3 | the `select` command: its printed result for a given request |
| S-4 | the `classes` and `patterns` commands: their printed lists |
| S-5 | the `check-record` command: its printed violations for a given decision record |
| S-6 | the whole process: decision records from independent replays on the pilot winners |

Four things no command can show are covered instead by static checks on the repository's files, in CC-8: the skill's text (B-10 and B-4's directions), script line counts (TRD-1), the snapshot git-ignore rule and the unchanged `pyproject.toml` (TRD-3).

### Out of Scope
CC-1 Non-goals own this, and CC-6 Conflicts adds the validator change, which belongs to the later swap contract.

### Further Notes
CC-12 lists the accepted readings and the details left for CC-8 and CC-10 to pin.

## CC-8 Test design and risk

Tests run the commands as subprocesses. Broken-catalogue tests use a copy of the real catalogue with one recorded change, in a temporary snapshot root. Expected values come from the contract or from counting the raw catalogue JSON independently of the builder.

### Builder (S-1)
| Test | Behaviour | Seam | Expected value | Guard |
|---|---|---|---|---|
| T-1 | B-1, B-18 | S-1 | Real catalogue: exit 0; eight tables present; `dsa_concepts` has one row per valid entry, `problem_classes` one per class; a concept row's `catalogue_record_json` keeps its original `kind`; §17.3's `pseudocode` column holds `UNKNOWN`; artifact verification status records URLs as unchecked. The folder name equals a SHA-256 of the file computed separately in the test, and `current` names it; a second build of a changed catalogue moves `current` | |
| T-2 | B-2 | S-1 | Two builds in separate roots: equal logical hash, differing manifest timestamps; changing one entry's `summary` changes the hash | |
| T-3 | B-3, EDGE-1, EDGE-7 | S-1 | Entry with no `name`: exit 0, one report row with its reason plus every edge touching it, and every other entry still present. An out-of-vocabulary `kind`, a problem with no `definition` and a library with no `ecosystem` each give a report row. Ids in tables plus report equal ids in the raw JSON, for all four record kinds | |
| T-4 | EDGE-7 | S-1 | Class with no `label`: its problems and entries are in the report; a library left with no edge is in the report; no published row names the class. A problem with no `definition` whose only concept survives: that concept has `<entry-id>:behaviour` | guard: libraries are not re-checked after entries are rejected |
| T-5 | EDGE-4, EDGE-5 | S-1 | Unparseable catalogue; a `uses`, another `relations` key, a `solves`, an implementation `library_id` and a native `library_id` naming nothing; and duplicate entry ids, which reach validation: each exits 1, with `current`, the previous folder and the root's listing byte-identical. A `rejected` name with no library record does not abort | |
| T-6 | EDGE-5 | S-1 | Rebuild of the same catalogue: exit 0 and the folder unchanged. Building A, then B, then A again: exit 0 and `current` names A's folder, since a successful build always updates it (CQ-20.1). Same catalogue hash with a tampered stored table: exit 1 and nothing changes | |
| T-7 | B-13 | S-1 | `react` in `agent_control` has `AGENTIC_METHOD`; `dijkstra` has `ALGORITHM`; a `data_structure` entry has `DATA_STRUCTURE`; a technique has `TECHNIQUE`; a paradigm has `PARADIGM`. The `analysis_technique` class stays out of `AGENTIC_METHOD` | |
| T-8 | B-14 | S-1 | `dijkstra`'s strengths are in `strengths_catalog`, marked unverified; `strengths_repo` is empty | |
| T-9 | B-15, B-16 | S-1 | A catalogue copy giving one problem exact streaming, exact offline and heuristic offline concepts yields exactly `<p>:exact:streaming`, `<p>:exact:batch`, `<p>:approximate`; a dual-mode concept is in both exact patterns; a `not_applicable` concept is in every family with `NOT_APPLICABLE`; a `parallel`-only concept is in batch and `parallel` is an edge property. Edges carry `EXACT`, `APPROXIMATE` for `approx_factor`, `approx_scheme` and `probabilistic_answer`, and `HEURISTIC`. A `not_applicable` concept beside only exact concepts leaves the problem unsplit. An `online` concept with an `offline` one splits as streaming and batch | |
| T-10 | B-17, EDGE-9 | S-1 | No published concept lacks `SUPPORTED_BY`, and none lacks a path to a class. `master-theorem` has `master-theorem:behaviour`, whose definition holds its inputs and outputs. `crate:diesel` is in the report, not the artifacts table, and the report's no-link library count equals a count made separately from the raw JSON. A library linked only through a native implementation is published with an ordinary edge. A library only in a `rejected` list has an edge with status `REJECTED` and its reason. A library with an ordinary edge from concept A that is also in concept B's `rejected` list has both rows, B's with status `REJECTED` and its reason. `USES` count equals the raw `relations.uses` count | |

### `find` (S-2)
| Test | Behaviour | Seam | Expected value | Guard |
|---|---|---|---|---|
| T-11 | B-4 | S-2 | "Shortest PATH, non-negative weights!" hits `sssp-nonneg-weights` and ranks it above a pattern matching fewer distinct words. Each hit has id, definition, class, operations with aliases and assumption terms, and the `sssp-general-weights` hit's terms include `nonneg_weights`, which Dijkstra brings through the class. A substring does not match, and "the of and" alone gives a gap | |
| T-12 | B-9 | S-2 | "teleport quantum": `knowledge_gap`, no hits, exit 0 | guard: `find` returns all patterns on no match |

### `select` (S-3)
| Test | Behaviour | Seam | Expected value | Guard |
|---|---|---|---|---|
| T-13 | B-17, B-5 | S-3 | `sssp-general-weights` with `nonneg_weights` denied: Dijkstra is rejected, naming both non-support of the chosen pattern and the denied assumption; Bellman-Ford is a candidate. This is CC-1's success case. With `nonneg_weights` unmentioned: Dijkstra is still rejected, naming non-support and no denial. Choosing a single split pattern `<p>:approximate`: an exact-only concept is rejected for non-support | guard: non-support is only added to candidates already rejected by a constraint |
| T-14 | B-6, B-7 | S-3 | `sssp-nonneg-weights` with `nonneg_weights` guaranteed: Dijkstra is a candidate with that assumption satisfied. With it unmentioned: still a candidate, marked unresolved | |
| T-15 | B-5 | S-3 | Each constraint rejects on contradicting data and names itself, and a candidate failing two lists both: exactness, determinism, modes, `stable_required`, `in_place_required`, `distributed`, a cost bound below the record, including one written with a class alias with and without `problem_classes`, `problem_classes`, `loc_budget`. With no usable library and an estimate of 550: rejected for request 600 and for an absent budget. With a usable library: kept. `sssp-nonneg-weights` with `nonneg_weights` denied: Dijkstra is rejected, naming the denial and not pattern non-support | |
| T-16 | B-5 | S-3 | A catalogue copy adding a `technique` and an `analysis_technique` algorithm to a problem's `solves`: both rejected as not a concrete choice. `storm-perspective-guided-research` and `agent-evaluation-harness`, techniques in agentic classes: candidates. `declarative-llm-programs`, a paradigm in an agentic class: rejected. An entry with only lower-bound or incomplete costs: rejected. An entry with no recorded costs, and one with one complete and one lower-bound cost: not rejected by this rule. An entry of kind `algorithm` in `agent_control` that solves the chosen problem: a candidate, not rejected as a non-concrete choice | guard: the check reads `concept_type` instead of the original `kind` |
| T-17 | EDGE-6 | S-3 | A bound on an operation with no matching record, a wrong-case, wrong-measure, wrong-model or incomparable-variable record, a matching record that is only a lower bound or only incomplete on an entry with a complete cost elsewhere, a null `stable`, `in_place` or `distributed_model`, an absent `determinism` or `modes` under `determinism_allowed` or `modes_required`, and an absent `from_scratch` or `implementations`: each stays a candidate with that constraint unresolved. A missing weighted rating adds an unresolved condition. A record variable matching directly or after `param_relations` is decided | |
| T-18 | B-6 | S-3 | A candidate with a free-text precondition has it unresolved, even when every assumption is guaranteed | |
| T-19 | B-7, TRD-2 | S-3 | With a hand-computed weight set and catalogue copy: order is by score; on equal scores, fewer unresolved conditions, then higher simplicity, then id. A candidate with unresolved conditions and a higher score ranks first. A failed constraint outranks any score | |
| T-20 | B-8, TRD-1 | S-3 | The trace has the snapshot name, matched class and pattern, and per candidate fit, conditions, complexity, implementations with language and version, evidence and source fields; rejected candidates have every reason, each naming its source field, such as `assumptions` for a denied term; unresolved conditions are listed. Two runs print identical bytes | |
| T-21 | B-9 | S-3 | An absent problem or pattern id: `knowledge_gap`, no candidates | |
| T-22 | B-11, CC-2 | S-3 | An unchanged component block runs. Output has score, tie-tolerance flag, nearest ineligible entries by score, library verdicts, warnings, native implementations, rejected libraries. A hand-worked score and flag on one concept equal `encyclopedia.py`'s for the same weights | |
| T-23 | B-19, EDGE-10 | S-3 | Each EDGE-10 condition gives `request_error`, exit 2, naming it: unparseable JSON, unknown field, guaranteed-and-denied, `patterns` with `problem`, neither, unknown denied term, invalid `weights` | |
| T-24 | CC-2 | S-3 | `framework` true with `framework_reason`, `sources` and `pinned_version`, and no `problem`, gives `not_selected`, exit 0, even with no snapshot | |
| T-25 | B-15 | S-3 | A split problem id: concepts from each split pattern are candidates, and none is rejected for pattern non-support | guard: the id expands to its first split pattern only |
| T-26 | EDGE-2 | S-3 | A catalogue copy: a reject-rated library is never in implementations and appears with its reason. An item in entry A's `rejected` list blocks that library for A only, while B still offers it. A concept whose only library is reject-rated, one whose only library is entry-blocked, and one whose only library went to the report for a missing `ecosystem`: each stays, flagged as no usable implementation, with native implementations listed; with an estimate over `loc_budget`, each is rejected | |
| T-27 | EDGE-3 | S-3 | Missing snapshot: `snapshot_error`, exit 2, telling the caller to build. Changed catalogue, including a whitespace-only change: answers with a warning naming both hashes. Unreadable catalogue: answers with "staleness unknown". No file changes in any case | |
| T-28 | EDGE-5 | S-3 | `--snapshot` wins over `current`, and the trace names the one used | |
| T-29 | CC-2 | S-3 | Every reached concept rejected: `trace` with no candidates, not a gap | |
| T-30 | CC-10 | S-3 | With the skill's `scripts` location overridden to an empty folder: `select` gives `rules_unavailable`, exit 2, and `find` still works | |
| T-31 | B-12, TRD-1 | S-4 | `intents.json`, written from the contract, runs through `classes`, `patterns` and `select` with no LLM and no create-contract process. It holds at least Dijkstra kept and rejected, unresolved, gap, malformed and framework, and all must match | |
| T-32 | TRD-1 | S-1 | Real catalogue: `build` at most 60 s and `select` at most 2 s, using the slowest of three runs | |

### Ontology lists (S-4) and record check (S-5)
| Test | Behaviour | Seam | Expected value | Guard |
|---|---|---|---|---|
| T-33 | B-4 | S-4 | `classes` lists every class, its row count equal to a count from the raw catalogue, each with id, name, description and operation names; a changed catalogue gives the stale warning | |
| T-34 | B-4, EDGE-15 | S-4 | `patterns --class graph_paths` returns exactly the patterns linked to that class, including `sssp-nonneg-weights` with `nonneg_weights` among the terms of `sssp-general-weights`; an unknown class gives a typed error, exit 2, not a gap | guard: all patterns returned for an unknown class |
| T-35 | B-32 | S-5 | A valid record written from CC-10's form reports no violation. Each seeded fault gives its own violation: each missing or empty required field, a record with no needs, needs out of rank order, wrong class for a pattern, a concept that re-running `select` shows ineligible, a stored trace edited to look eligible, library not offered, next concept before options exhausted, a swapped fixed condition of equal count, an omitted snapshot-recorded condition, an unsupported guaranteed term, and one run id in two roles. A valid record whose decided need's winner is the pragmatist's design in `pure-python` reports no violation, and so does one whose decided need's winner is the KG design. Seeded design faults each give their own violation (CQ-48): a need with a result and null designs; a missing pragmatist design with no reason; a pragmatist id that `select` returns as eligible, and one it returns as rejected; a KG design whose concept is not the KG judges' choice; a design version missing a required field; a revision that changes its library; a design with one evaluation, and one with a third evaluation after a second with no critical or major failure mode; a failure mode with an unknown severity; an evaluation with no real-fit statement; a design whose judge changes between rounds; one judge run evaluating both designs; a winner whose final evaluation has a critical failure mode; a chosen library other than the winner's final design's; a decided need whose winner's final evaluation states no real fit; and a stated assumption of a decided pragmatist winner missing from the added conditions | guard: a violation type that is never reported |
| T-36 | B-20 to B-31, B-34 to B-40, EDGE-11 to EDGE-14, EDGE-16 to EDGE-18 | S-6 | The replay in CC-8 "Process replay": every record passes `check-record`, and any listed behaviour with no observed instance is reported as unproven | |

### Process replay
The process is agent behaviour, so unit tests cannot show it. A replay is one full run of the process on one hackathon winner the main agent has not read: one agent removes the solution from the write-up, then one subagent per node per need runs, and the main agent compares the written decisions with the winner's code. The winner is evidence of what the needs require and of a design good enough to win, not an answer key. Matching its concepts or libraries is not the goal, and a different or newer design that meets the needs as well or better is a good result. Each need is graded on the behaviour it must deliver:
- **Meets:** the decision delivers the need's behaviour at least as well as the winner's design. A different concept, a different library or a newer technology counts.
- **Inferior:** it delivers the behaviour clearly worse than the winner's design, for example leaving out a requirement the winner met, or adding heavy machinery that gains the need nothing.
- **Contradicts:** it breaks the need or a design condition the winner stated.
Each Inferior or Contradicts grade names the requirement or condition and the reason. A mere difference of concept or library is never a finding. The Architect sets how many winners are run. Each run's record must pass `check-record`, and its files stay in the session notes under `pilot_eval/<project>/`. The first run, on a sample project, is in `pilot_eval/P3`. One run per winner cannot measure stability across wordings, so stability stays unproven. The replay of the pragmatist re-runs the 16 needs of the 2026-11-02 replay whose decision differed from the winner's or had no option or no comparison, plus a control set of needs whose earlier decision used a sophisticated concept the need's text requires. Before it runs, the control set is named by need id, at least 8 needs, and the predictions are written down. It passes when no replayed need is graded Contradicts or Inferior. A control need graded either way is reported as a failure of the evaluator's fit judgement, and a need that ends with no option where a plain solution meets it is reported as a failure of the pragmatist. Each pragmatist's brief is kept with the run, and the replay confirms it holds no score, ranking or trace field. As the Architect directed on 2026-11-02, the main agent compares the decisions with the winners, with no judges, so the comparison is recorded as not independent.

`B-10 untested: the skill is text for an agent, so no command can show it; SC-1 checks the text.`

### Static checks
| Check | Target | What is measured | Pass condition |
|---|---|---|---|
| SC-1 | B-10, B-20 to B-40 | Skill text | Contains the literal commands `dsa.py classes`, `dsa.py patterns`, `dsa.py select` and `dsa.py check-record`, and the literal role names adversarial audit, KG concept judge, KG library judge, KG helper, pragmatist, design judge and final judge; has no instruction to classify through `dsa.py find`. Behaviour is proven by T-36, not this check |
| SC-8 | T-36 | `pilot_eval/<project>/` | A decision record exists for each winner run |
| SC-2 | TRD-1 | Line count of each script | At most 500 |
| SC-3 | TRD-3 | `git check-ignore` on a snapshot path and the venv; `requirements.txt` | Both ignored; `pyarrow` and `duckdb` pinned with `==` |
| SC-4 | TRD-3, CC-1 | `git diff --name-only` against the start commit | No `pyproject.toml`, and no path outside `.claude/dsa_selection` or `.claude/skills/select-algorithm`, for this work's commits |
| SC-5 | B-11 | Hash of the installed create-contract folder before and after the suite | Unchanged, with no new `__pycache__` |
| SC-6 | CC-1, B-8 | Selector run under a read-only snapshot root; imports in the tool's source | Succeeds with no file written; no import of an LLM, HTTP or graph-database client |

| SC-7 | EDGE-5 | Source of `snapshot_store.publish` | `current` is replaced with `os.replace`, as no seam can show a crash mid-write |

### Mutant review
| Mutant | Risk | Production symbol | Mutation | Killed by |
|---|---|---|---|---|
| M-1 | Persistence: a failed build changes the live snapshot | `snapshot_store.publish` | update `current` before validation | killed by T-5 |
| M-2 | Authority: unknown treated as satisfied | `selection.assumption_outcome` | return satisfied when neither listed | killed by T-14 |
| M-3 | Fallback: missing data rejects | `create_contract_rules.cost_outcome` | call `_cost_ok` with no decidability test | killed by T-17 |
| M-4 | Authority: reject-rated library counted as usable | `create_contract_rules.usable_implementation` | skip the filter | killed by T-26 |
| M-5 | Determinism: clock enters the hash | `snapshot_store.logical_hash` | include the manifest timestamp | killed by T-2 |

### Operational risks
| Risk | Failure | Signal | Action |
|---|---|---|---|
| OR-1 | A create-contract update changes an imported rule | `rules_unavailable`, or T-22 fails on the next suite run | Re-run the suite and review the change |
| OR-2 | An agent writes a wrong request, such as omitting a denial | On a request that chose the non-negative pattern, Dijkstra is listed as unresolved, not rejected | The trace and record show this; `check-record` flags an uncited term, and the replay measures how often it occurs. An omitted denial on an unchanged classification is caught by no audit |
| OR-3 | The audits and classifier share one wrong reading | Replay wordings disagree, or the replay grades a pick Inferior or Contradicts | The Architect sees the disagreement; there is no deterministic check of meaning |
| OR-4 | Token cost: exactly 4 subagents per need, each with its startup context | Usage reported per run | Minimal agent types are part of the implementation plan; the pilot estimated about 65k tokens of startup per agent |

The rules CC-12's accepted readings dropped are pinned by T-9, T-10, T-11, T-15, T-16, T-17 and T-20.

## CC-9 Algorithms and data structures

Algorithm selection disabled: switched off in create-contract by the user's decision of 2026-10-23.

## CC-10 Codebase design

Two deep modules sit behind one command line: `ontology_build` turns a catalogue into a published snapshot, and `selection` answers from a snapshot. A small `decision_record` checks records. Everything under them is private to them.

### Modules and interfaces
- **Command line (`dsa.py`).** Subcommands `build`, `classes`, `patterns`, `find`, `select` and `check-record`. All take `--catalogue` and `--snapshot-root`; all but `build` also take `--snapshot`; `patterns` takes `--class`, `find` takes `--text`, `select` takes `--request <file>`, `check-record` takes `--record <file>`. It parses arguments, calls one module, prints one JSON object and sets the exit code. It holds no rules.
- **`ontology_build`.** `build(catalogue_path, snapshot_root) -> BuildResult`. Owns mapping, splits, cascade, validation, hashes and publishing. Pure mapping (`ontology_mapping`) stays apart from file work (`snapshot_store`), so the fixed-point cascade can run without touching disk.
- **`selection`.** `classes`, `patterns(class_id, ...)`, `find(text, snapshot, catalogue_path)` and `select(request, snapshot, catalogue_path)`, each returning a result object. Owns request validation, the ontology walk, constraint outcomes, ranking and the trace. It reads Parquet through DuckDB joins via `snapshot_store`'s read function, the only read path.
- **`create_contract_rules`.** A small read-only adapter that imports `score`, `TIE_TOLERANCE`, `_cost_ok`, `_distributed_violations` and `_has_library` from the installed skill's `scripts` folder and `case_satisfies` from `complexity`. Importing rather than copying means the rules can't drift, and this is one module only because the import is a real volatility point. "No create-contract" in the evaluation means not running the skill. The import is lazy, so `find` works without it, and a failed import gives `select` the outcome `rules_unavailable`. It reproduces nothing except operation resolution, which runs over class rows because the skill's version needs the whole catalogue. Its interface takes the concept record and returns outcomes, not raw booleans:
  - `usable_implementation(entry, artifacts)` removes from a copy of the implementation lists every reject-rated or entry-blocked record, and every record whose `library_id` names no published artifact, then calls `_has_library`. The EDGE-2 flag and the `loc_budget` check both use it.
  - Before any imported call, an absent key the call needs becomes an unresolved condition for that constraint (`implementations`, `from_scratch`, `distributed_model`), so imported functions never raise on a validated record.
  - `score_entry` returns the score, or `None` when `characteristics` lacks a weighted rating. A `None` score adds an unresolved condition and sorts after every numeric score, then by the usual tie-breaks.
- **Named functions the mutants and tests rely on.** `snapshot_store.validate_folder` owns §17.8 validation of the temporary folder, and duplicate ids fail it, so such a build exits 1. `snapshot_store.publish` validates, moves the folder, then replaces `current` with `os.replace`. `snapshot_store.logical_hash` computes the hash. `selection.assumption_outcome` gives one assumption's outcome. `create_contract_rules.cost_outcome` applies CC-6's decidability test, then `_cost_ok`. The environment variable `CREATE_CONTRACT_SCRIPTS` overrides the location of the skill's `scripts` folder.
- **`decision_record`.** `check(record_path, snapshot)` reads a decision record and returns its violations. It judges no meaning, and it re-runs each stored request rather than trusting a stored trace. A record is one fenced JSON block tagged `selection-record`, whether it sits in a contract or a named Markdown file. Its required fields: `snapshot`; `needs`, ranked, each with `rank`, `need`, `importance_reason`, `result` (`decided`, `knowledge_gap` or `no_acceptable_option`), `classification` (`class`, `pattern`, `fit`, `reason`, `changed_from`), `audit` (each audit's outcome and corrections), `fixed_conditions_used`, `request`, `designs` (an object with `kg` and `pragmatist`, each the list of that design's versions in order, or null when that side has none; a version has `id`, `library` (or `pure-python`, or null with `from_scratch` true for the KG side), `design`, `assumptions`, `cost` and `sources`; null only while the need has no result), `pragmatist_none_reason` (the pragmatist's reason when it proposed none, otherwise null), `evaluations` (each with `side` (`kg` or `pragmatist`), `version`, `judge_run`, `capabilities`, `failure_modes` (each with `failure_mode`, `affects`, `severity` (`critical`, `major` or `minor`) and `reason`) and `real_fit`; null only while the need has no result), `final_decision` (`winner` (`kg`, `pragmatist` or null), `none_acceptable` reason or null, `reason` and `judge_run`; null only while the need has no result), `concept_ranking` (the KG concept judge's, with any "none acceptable" reason), `options_assessed` (the KG library judge's, per concept, each library or native option with `verdict` and `reason`), `chosen_concept` and `chosen_library` (the winner's final design's, or `from_scratch` true), `request_term_sources` (each guaranteed or denied term and its citation), `conditions_added` (each with `id`, `source_need`, `kind`, `value`, `truth`, `data_scope`), and `agent_runs` (class audit, pattern audit, KG concept judge, KG library judge, KG helper, pragmatist and final judge roles to harness-issued agent ids; each design judge's id is in its evaluation). A proposer keeps its run id through its revisions. `check-record` checks the pragmatist's design from its recorded fields, since re-running `select` cannot show it. The record also holds `rulings`. A field that does not apply holds an explicit null, an applicable empty field holds `[]`, and only a missing field or wrongly empty value is a violation.
- **Project skill (`select-algorithm`).** Runs CC-2's selection process: it directs the subagents, gives each only its inputs, keeps the decision record, and brings disagreements to the Architect. It owns the sequence; `dsa.py` owns no judgement.

### How the snapshot holds what the selector reads
- `dsa_concepts` has the §17.3 columns plus `catalogue_record_json`, the whole entry in canonical JSON. §17.3's `strengths_json` and `weaknesses_json` are replaced by `strengths_catalog` and `weaknesses_catalog`, each entry marked unverified, and `strengths_repo` and `weaknesses_repo` stay empty (B-14). This one column carries original `kind` and every field B-18 and CC-6 list, so `create_contract_rules` works on the entry unchanged.
- `software_artifacts` has `catalogue_record_json` likewise, which carries `incompatibilities` and `recommendation`.
- `problem_classes` adds `operations_json` and `recorded_operations_json`. `behavioral_patterns` adds `problem_id` and `aliases_json`, where a problem-derived pattern's aliases are empty.
- `behavioral_pattern_dsa_concepts` holds `support_mode`, `modes_json` and the §17.2 columns. `dsa_concept_software_artifacts` holds status and reason. `dsa_concept_uses` is the eighth table.
- Each snapshot folder holds `rejection_report.json` and `manifest.json`. The manifest records the catalogue hash, the logical hash, the row counts and the timestamp. `current` is a text file naming a snapshot folder, replaced atomically.

### Algorithms
- Rejection cascade: repeat until no record changes, with at most one pass per record kind each round.
- Logical hash: SHA-256 over each table's rows, sorted by primary key and serialised as canonical JSON (sorted keys, compact separators, as ontology §15.3), then the report, in fixed table order. Row order in files never matters.
- `find`: one scan of the patterns, using a fixed stop-word tuple in the module, scored by distinct whole words. At about 800 patterns this meets the 2 s ceiling without an index.
- Ranking: a stable sort on (score descending, unresolved count, simplicity descending, id). A tie means exactly equal scores. The tie-tolerance flag is informational, as in the shortlist.
- Staleness: SHA-256 of the catalogue's bytes, compared with the manifest.

### Outcomes
`select` prints one JSON object with an `outcome` field: `trace`, `knowledge_gap`, `not_selected`, `request_error`, `snapshot_error` or `rules_unavailable`. `find` uses `hits`, `knowledge_gap` or `snapshot_error`. `classes` and `patterns` use `classes`, `patterns`, `request_error` or `snapshot_error`. `check-record` uses `record_ok`, `record_violations` or `request_error`, with exit 0, 1 and 2. Exit code 0 means an answer was given, including a gap, and 2 means an error. `build` exits 0 when it publishes and 1 when it aborts.

### File map (all under `.claude/`; line budgets are estimates, and TRD-1's 500 per script is the only limit)
| File | Responsibility | Lines |
|---|---|---|
| `dsa_selection/dsa.py` | command line | 120 |
| `dsa_selection/ontology_build.py` | build orchestration | 80 |
| `dsa_selection/ontology_mapping.py` | records to rows, splits, cascade | 400 |
| `dsa_selection/snapshot_store.py` | Parquet write and read, hashes, publish, pointer | 220 |
| `dsa_selection/selection.py` | `find`, `select`, walk, constraints, ranking | 450 |
| `dsa_selection/selection_trace.py` | trace and shortlist fields | 200 |
| `dsa_selection/create_contract_rules.py` | read-only adapter | 80 |
| `dsa_selection/requirements.txt` | pinned `pyarrow`, `duckdb`, `pytest` | 5 |
| `dsa_selection/.gitignore` | `snapshot/`, `.venv/`, temporary build folders | 5 |
| `dsa_selection/pytest.ini` | an empty `[pytest]` section, so the root file's `--timeout` option, which needs an uninstalled plugin, isn't inherited | 3 |
| `dsa_selection/tests/` | command tests, static checks, `intents.json` | 500 each |
| `dsa_selection/decision_record.py` | decision-record checks | 150 |
| `dsa_selection/design_record.py` | reads a need's two designs, evaluations and winner for those checks | 100 |
| `skills/select-algorithm/SKILL.md` | the selection process and how to call the tool | 150 |

Toolchain setup: the plan's first task creates `.claude/dsa_selection/.venv` and installs `requirements.txt`.
Test command: `.claude/dsa_selection/.venv/Scripts/python.exe -m pytest -c .claude/dsa_selection/pytest.ini .claude/dsa_selection/tests -q`

The config and path are explicit because the root `pytest.ini` has `testpaths = tests` and `addopts = --timeout=300`.

## CC-11 Implementation plan

```json create-contract:artifacts
{"plan": ".claude/dsa_selection/dsa_selection_plan.md"}
```

Order: toolchain and records of the start state; then the builder (T-1, T-2, M-5, T-3, T-4, T-5, M-1, T-6, T-7, T-8, T-9, T-10); `find` (T-11, T-12); `classes` and `patterns` (T-33, T-34); `select` (T-14, M-2, T-13, T-15, T-16, T-17, M-3, T-18, T-19, T-20, T-21, T-22, T-23, T-24, T-25, T-26, M-4, T-27, T-28, T-29, T-30); `check-record` (T-35); the skill and proof (SC-1, T-31, T-32); static checks (SC-2 to SC-7); the owning suite; then the process replay (T-36, SC-8), which is required for completion and is not part of pytest.

## CC-12 Flags and warnings
- readiness (CQ-48): the two-design revision of 2026-11-02, which supersedes CQ-47's single concept evaluator, failed two independent reconstructions. The second preserved 14 of 16 CQ-48 propositions and lost the severity definitions (stated in CC-2 step 6 and B-39) and part of the record checks; it also failed on content this revision did not change (the replay grades, the concrete-choice rule, the replay judges), as earlier judgements did. It is not ready. `dsa_selection_plan.md` does not describe it, and this contract wins.
- readiness (CQ-46): three fresh audits and three reconstructions checked the pragmatist revision of 2026-11-02. The third judgement preserved every pragmatist proposition and still failed on content this revision did not change (the builder's and `select`'s constraint details, the compound-need rule, the record's destination outside a contract), as the earlier judgements did under the rule accepted on 2026-11-01. `dsa_selection_plan.md` does not yet describe the pragmatist, and this contract wins.
- readiness accepted on the Architect's stated rule of 2026-11-01: the fifth judgement of the selection process rewrite (CQ-42, CQ-43, CQ-44) was formally FAIL on four reader omissions, and a verifier found three clearly stated and one partly stated, since repaired. No judge has passed the contract, so the process replay is the remaining proof. The minor lines below predate the rewrite and stay as a record of the first version's audits. `dsa_selection_plan.md`, `dsa_selection_contract.reader.md`, the code and the skill still describe the earlier process, and this contract wins until they are revised.
- readiness open (CP5 cumulative): an earlier audit flagged a wrong expected result in the plan's T-26 case wording in this section; it is fixed, and the re-audit was clean — CQ-41
- readiness open (CP5 local): no CC-8 row pins the `_has_library` rule; the plan's T-26 task adds four cases with an estimate over `loc_budget`: an only-implementation of low maturity, and one marked `substitute`, are flagged and rejected; an `exact` native with an existing binding is neither; an exact native with no binding is flagged, rejected and has the native listed — CQ-40
- minor CP5: mixed present and absent ids, a rejected entry named in another's `relations.uses`, a compatible different cost case, omitted `models`, and `framework: false` have no assertion.
- readiness open (CP4 cumulative): CC-7 and the seam approval say four file checks while CC-8 has seven, the extras being SC-5, SC-6 and SC-7; CC-8 owns the rows — CQ-39
- minor CP4: T-31 and T-32 each name one seam but drive two commands; SC-7's row needs joining to its table; output key names and `pytest` in SC-3 are left to the plan.
- minor CP2: the operation-resolution and parsing seams (`canonical_operation`, `complexity.parse`, `parse_relations`) are not listed, and need reproducing over class rows.
- minor CP2: the `shortlist` row omits `component`, `tie_tolerance`, `counts` and the `_concise` fields, and today's input is a contract path, not JSON.
- minor CP2: "skips selection as it does today" is true of `check_decisions` only; `_framework_component_errors` is not a listed seam.
- minor CP2: the universe for "a denied term unknown to the snapshot" is unstated, and `vocab.assumptions` is not listed.
- minor CP2: "invalid `weights`" cites no source and does not say whether the top-three share check applies.
- minor CP2: `current`, the temporary folder and the virtual environment need naming under the ignore rule.
- minor CP2: test overrides for catalogue path and snapshot root are left to CC-7, and the test interpreter to CC-10.
- minor CP2: decidability should hold when a record's variables appear in the bound before or after substitution, since `term_leq` tries the direct form first; CC-8 pins this.
- minor CP2: root `pytest.ini` has `testpaths = tests`, so the suite must be run by explicit path; CC-10 names the command.
- CC-6 also closes the earlier CP1 lines on test location, the JSON log, the catalogue's location, `cost_bounds` models, cost cases, null distributed and alias scope.
- minor CP2: CC-6's trace omits CQ-15's tie order and CQ-18's sibling gate as departures from `ranked`.
- minor CP2: the other-agent-tools invariant rests on CC-1, not CQ-3.1.
- minor CP2: tests and intents have no state row; CC-10 places them.
- minor CP2: `framework` itself should be listed as an accepted field with any boolean value.
- CC-7 closes the test-override line; the interpreter stays with CC-10.
- minor CP3: stories do not cover B-11's output half, the sibling-pattern rejection, or EDGE-5's failed and conflicting builds.
- minor CP3: S-2 and S-3 do not name exit codes; CC-10 fixes how outcomes are distinguished, and request transport and result form.
- minor CP3: whether the selector imports or reproduces create-contract's functions is left to CC-10.
- minor CP3: the hashing citation in CC-7 should be CC-2 "Desired behaviour".
- minor CP3: stories do not cover B-17's select walk, or the all-rejected outcome; story 18 omits EDGE-2's `loc_budget` exception.
- minor CP3: subprocess-style prior art in create-contract's tests is limited.
- minor CP3: stories omit split-id expansion for the agent, honest claim provenance and the read-only guarantee.
- minor CP3: CC-7's last decision restates EDGE-3 and EDGE-5.
- minor CP3: static checks and the logical hash's recorded location are left to CC-8 and CC-10.
- minor CP3: B-18's field list omits evidence and CC-6's library fields, so it reads as a minimum with §17.3's columns.
- minor CP3: CC-7's first decisions and CC-6's fixture parenthetical repeat other sections, in agreement.
- minor CP3: no install step of the source repository applies to this skill.
- minor CP3: requirements pins are a further static check not in CC-7's list; no story covers the per-entry library block.
- minor CP3: other non-goals (catalogue and skill unchanged, other agent tools' folders, the host project) also need evidence outside S-1 to S-3; CC-8 adds it.
- minor CP3: the framework check can run first only after the JSON has parsed.
- minor CP4: the adapter's list omits `_verdict`, `_warnings`, `_native_line`, `WARNINGS_PER_LIBRARY`, `complexity.parse`, `parse_relations`, `substitute` and `sum_leq`; the implementer imports them too.
- minor CP4: relationship tables' sort key and duplicate policy are undeclared; sort on the whole canonical row, with `REJECTED` winning.
- minor CP4: the adapter should set `sys.dont_write_bytecode`, so importing leaves no `__pycache__` in the skill.
- minor CP4: the file map's cells omit `selection_trace.py`'s interface, build validation's home and request validation.
- minor CP4: `current` should be `snapshot/current`, under the ignore rule.
- minor CP4: several CC-10 design details sit only in these CC-12 lines; the implementer reads both.
- minor CP4: `strengths_repo` staying empty is CQ-8's exception to B-18's `UNKNOWN` rule.
- minor CP4: a `None` score is the one case where an unresolved condition affects more than a tie-break; rejected candidates sort the same way.
- minor CP4: `rules_unavailable` has no CC-3 row; it is decided after framework, request, snapshot and gap outcomes. A same-hash discard exits 0.
- minor CP4: CC-10's table list omits `problem_class_behavioral_patterns`, and `support_mode` replaces §17.2's `exactness` column.
- minor CP4: tie order, command options, git-ignore facts and the skill's call sequence are each stated in more than one place, in agreement.
- minor CP4: the cost-decidability test's home is unnamed; it belongs in `create_contract_rules`.
- minor CP4: snapshot choice and request-file parsing need a named owner; they belong in `selection`.
- minor CP4: the adapter's guard must also cover nested keys and `costs`.
- minor CP4: a missing simplicity rating needs a sort rule; it sorts last and adds an unresolved condition.
- minor CP4: the skill's `scripts` location needs an override so `rules_unavailable` can be tested.
- minor CP4: `snapshot_store` is shared by both modules, not private to one.
- minor CP4: §17.3's `created_at` and `updated_at` columns hold `UNKNOWN`, so no clock value enters the hash.
- minor CP4: `selection`'s signatures need the snapshot root, and `--snapshot`'s value is a folder path.
- minor CP4: `selection.py` and `create_contract_rules.py` estimates look low; split out `request_validation` if needed.
- minor CP4: CC-6's sentence on `encyclopedia.py:load` is a leftover, as nothing calls it.
- minor CP4: the manifest should also record `schema_version` (ontology §17.8).
- minor CP4: `within_tolerance` uses the top numeric score in the ranked list, and a `None` score gives false.
- minor CP4: the ASM's no-usable-implementation line omits EDGE-2's `loc_budget` exception, which its other lines carry.
- minor CP5: T-6's tamper case assumes the hash is recomputed; T-22's comparison with `encyclopedia.py` is tautological beside its hand-worked value, and the warnings cap is unasserted.
- minor CP5: `find`'s alias match and id tie-break, `paradigm` and `design_paradigm`, weaknesses, a framework component naming an absent problem, and `find`'s staleness have no assertion.
- minor CP5: a secondary-class-only concept, evidence dates, `None` score ordering and `rejected` text on the concept have no assertion.
- minor CP5: T-2 covers neither a report-only change nor timestamp resolution; T-25 names no field; `find`'s missing snapshot, own-pattern name and aliases have no assertion.
- minor CP5: a dangling `class` or `problem_class`, unparseable cost expressions, out-of-names `distributed` values and `not_applicable` against `exactness_allowed` have no outcome or test.
- minor CP5: SC-4's start commit needs recording in the plan's first task.
- minor CP5: T-7 checks one of B-13's five classes; T-10's counts partly re-derive the rule, and could pin 23 and 843 against the unchanged catalogue; plain tests T-13, T-17 and T-6 discriminate the sibling gate, absent-key guard and same-hash path, so they carry no mutant.
- minor CP5: T-3 does not assert that no published row names a rejected entry; no test bounds an operation recorded only on an entry.
- minor CP5: T-19 does not separate an exact tie from a within-tolerance score; T-15 has no exact-500 `loc_budget` case; T-22 should use every CC-2 field and a flag on both sides of tolerance; T-10's direct check omits artifacts; the pinned-tests line omits T-1.
- minor CP5: SC-5's digest should be taken in the plan's first task; T-31 should assert each chosen pattern is among the hits; T-27 and T-28 compare no candidate content; absent exactness still needs a family.
- minor CP5: CC-6's "small catalogues" and "three command lines" should read as CC-8's catalogue copies and CC-10's three subcommands; the verification-status column is left to the plan.
- minor CP5: T-17's absent `from_scratch` case applies to an entry with no usable library; with one, the constraint is satisfied.
- minor CP5: SC-4 should diff `<start>..HEAD`, since the worktree holds unrelated uncommitted changes.
- minor CP6: the plan names some code before a test needs it; branches for records lacking `id`, a dangling `class`, absent exactness and absent `weights` lack a failing test; T-31's first step should be its fallback variant; the temporary folder's location, the verification-status column, the digest function and Task 46's evidence are left to the implementer.
- minor CP6: the plan's Files lists omit `dsa.py` and the report write in places, its Produces lists run ahead of tests, and manifest fields, entity-table sort keys, T-32's failing step, T-31's framework and malformed intents, test-file size and a work branch before the start commit are left to the implementer.
- minor CP6: SC-3 to SC-7 pass at once, so each should try one wrong variant; `create_contract_rules.py` should be created in Task 19; `dsa.py` should set stdout to UTF-8.
- minor CP6: `score_entry` needs naming in Task 21; output keys should be fixed from Task 16; the whole-row sort applies to all tables; Task 37's test runs its own default build; Task 38's variant may survive, so one intent should reach its pattern only through a definition word; SC-5's digest should cover source files, since `__pycache__` already exists there.
- minor CP6: the test command, task order and CQ-40 cases are each stated twice, in agreement; `framework_reason`, `sources` and `pinned_version` are accepted as known fields even when `framework` is false.
- minor CP5: T-14 and T-31's labels are loose, and SC-5 and SC-6 partly repeat what T-27 shows.
- minor CP4: the skill must name the venv interpreter and the setup and `build` prerequisites; SC-1 should check them.
- minor CP2: seam rows name `scripts/` relative to the skill's base folder rather than full paths.
- readiness open (a24e031fc42135ece): FAIL critical=2 material=11; the reader's summary dropped row contents and the hard-constraint list, with no contradictions; CC-8 must pin each — CQ-30
- readiness open (a32be4185bb09dc02): FAIL critical=4 material=13; the reader's summary dropped the hard-constraint list, own-pattern text, row contents and `find` ranking, with no contradictions; CC-8 must pin each — CQ-29
- readiness open (a1a5055d905af26eb): FAIL critical=5 material=13; the reader's summary dropped rules on pattern membership, own-pattern text, bound-name resolution, concrete choice, cost rejection and trace identity, with no contradictions; CC-8 must pin each — CQ-28
- minor CP1: B-8 omits ontology §11 step 7's accepted trade-offs and validation still needed.
- minor CP1: B-8 does not name the source fields, which only TRD-1 names.
- minor CP1: B-16 does not say a concept with no batch or streaming mode joins the unsplit pattern when no split occurs.
- minor CP1: B-12 has no pass rule; each pre-defined intent's text, request and expected outcome are left to CC-8.
- minor CP1: the ASM's tool line and CQ-4.1 are narrowed by CQ-17 without a `supersedes` entry.
- minor CP1: EDGE-6 is Major in the question log and Critical in the edge table.
- minor CP1: EDGE-2's "usable Python implementation" does not define how `substitute` and maturity count.
- minor CP1: B-18 leaves exactness non-required, so a missing value has no family or `support_mode`.
- minor CP1: the source of pattern names, and an own pattern's outcome when inputs and outputs are absent, are undefined.
- minor CP1: B-15 and B-16 do not say whether a `not_applicable` concept counts towards a split, or how split patterns differ in name and definition.
- minor CP1: ASM's snapshot line says validation happens in the snapshot folder; EDGE-5 says a temporary folder.
- minor CP1: ASM's Unknowns says none open while CC-12 lists undefined outcomes.
- minor CP1: ASM omits CQ-14.2's source fields from the trace line.
- minor CP1: CC-1 does not say tests live under `.claude/`, unlike the repository's agent rules.
- minor CP1: the Desired behaviour narrative says the selector finds the pattern, while B-4 gives the choice to the skill's agent.
- minor CP1: the outcome when every reached concept is rejected is unstated; it should be a trace with no candidates, not a knowledge gap.
- minor CP1: a `cost_bounds` operation unknown to the problem classes has no stated outcome.
- minor CP1: CQ-23's `applies_to` omits B-4, B-19 and EDGE-10, and EDGE-3's staleness clause cites no ruling.
- minor CP1: B-11 cites CQ-5.2 for shortlist fields that ruling does not list.
- minor CP1: ASM's evidence list omits ontology §4, §6, §7, §10.4 and §15.3.
- minor CP1: B-5's "no library" for `loc_budget` is undefined against substitutes, maturity and native bindings.
- minor CP1: "nearest ineligible" has no measure, and rejected entries have no stated order.
- minor CP1: EDGE-10 does not classify absent required component fields.
- minor CP1: EDGE-4 and EDGE-7 do not name a problem's `class` or an entry's `problem_class` naming no class record.
- minor CP1: no clause says whether the selector reads the `USES` table or lists its dependencies in the trace.
- minor CP1: B-18's vocabulary sentence omits CQ-19.3's `REJECTED` status.
- minor CP1: B-5, the ASM and EDGE-6 trace the shortlist-derived constraints inconsistently.
- minor CP1: the skill's duty to add `assumptions_denied` appears only in a scenario, not in B-4.
- minor CP1: "outside its vocabulary" is not decidable for determinism and modes without enumerating their values.
- minor CP1: a `distributed` value outside its names and an ambiguous `cost_bounds` alias are not classified in EDGE-10.
- minor CP1: a record missing its `id` has no stated report key in EDGE-7.
- minor CP1: B-5 refines CQ-18.2 for several chosen patterns, without a `supersedes` entry.
- minor CP1: ontology §5.3 gives no split order or placement; CQ-23.2 and CQ-23.3 are choices consistent with it, not taken from it.
- minor CP1: the component shape has no runtime gate, unlike ontology §11 step 6; the departure comes from CQ-5.1 and CQ-17.4.
- minor CP1: the catalogue's location appears only in the ASM.
- minor CP1: the reference ontology lives outside the worktree, with no version or digest in CC-0.
- minor CP1: EDGE-7's condition cell mixes record defects with dangling references, though its text separates their outcomes.
- minor CP1: tie order, report, hash and request-error rules are each stated twice, in agreement (B-7 and TRD-2, B-3 and EDGE-1, B-2 and TRD-1, B-19 and EDGE-10).
- minor CP1: B-16 and B-18 place modes on the edge and on the concept row without naming the filter's source.
- minor CP1: EDGE-4 and EDGE-10 have no question-log entries, and EDGE-8 has no CC-3 row.
- minor CP1: ASM cites CQ-4 for the agent's pattern choice; CQ-17.3 owns it.
- minor CP1: B-16's first and third sentences differ when exactness and mode split across families, as with exact streaming and heuristic offline concepts.
- minor CP1: a null `distributed_model`, `stable` or `in_place` is not classified as missing or as a recorded negative.
- minor CP1: B-5 does not carry over `cost_bounds[].models`.
- minor CP1: not writing `selection_decisions_json` (ontology §11 step 8) is not named as a departure in B-8.
- minor CP1: B-5 says "the failed constraint", while the shortlist returns every one.
- minor CP1: EDGE-3 has no outcome for an unreadable or incomplete snapshot.
- minor CP1: the rejection report's location and its place in the logical hash are unstated.
- minor CP1: alias resolution has no scope when a request omits `problem_classes`.
- minor CP1: it is unstated whether a reject-rated library counts as a library for `loc_budget`.
- minor CP1: CQ-16.2's separate pins depart from the repository's agent rules on dependencies; this line records that ruling for a tool outside the host project.
- minor CP1: `support_mode`'s "derived from them" in B-18 means the concept's exactness.
- minor CP1: "aliases" names pattern aliases in B-4 and operation aliases in B-18, and pattern aliases have no stated source.
- minor CP1: `applies_to` for CQ-5, CQ-8 and CQ-9 does not match the behaviours citing them.
- minor CP1: B-5 and EDGE-6 repeat two cost and concrete-choice rules, and CC-1's non-goals recur in CC-2.
- CC-2's "What the builder writes", "What a request contains" and "How select decides" now close these earlier minor lines, which stay as history: all-rejected outcome, nearest-ineligible measure, every failed constraint, report location, own-pattern id, pattern names, and the switched-off shortlist.
- CC-2 and B-5 and B-18 also close the absent `loc_budget`, `relations.uses`, union-of-terms and unsplit-pattern lines.
- minor CP1: a sibling-rejected concept's trace is not stated to list every other failed constraint.
- minor CP1: reuse of create-contract's logic by import or copy is not chosen; CC-10 decides it.
- minor CP1: duplicate `IMPLEMENTED_BY` rows have no declared policy, as ontology §17.8 asks.
- minor CP1: CC-1's "or a report" reads as either/or; the body requires both, and CC-1 stays as approved.
- minor CP1: the structured JSON log per invocation that the repository's agent rules ask for is not applied or scoped out for this tool.
- CC-2 also closes the own-pattern id, the switched-off shortlist and the reject-rated `loc_budget` lines.
- minor CP1: CC-2's prose repeats rules in B-4, B-5, B-6, B-11, B-15, B-16, B-18 and EDGE-9, in agreement.
- minor CP1: the 217 in CQ-14's option text was a pre-CQ-18 count of concepts no `USES` path reached, and no normative clause rests on it.
- minor CP1: `sources` and `pinned_version` belong to create-contract's decision block, not the component.
- minor CP1: a framework component naming a problem the snapshot has gets no outcome beyond "not selected".
- minor CP1: `USES` is meant to come from `relations.uses` only, and the other `relations` keys have no stated home.
- minor CP1: `find`'s assumption terms mean the union across reached concepts.
- minor CP1: the evaluation cannot observe the skill's no-fit direction when hits exist, and a gap intent has no `select` request.
- minor CP1: an absent `loc_budget` has no stated default (the shortlist uses 500).
- minor CP1: an unparseable `cost_bounds` expression or unknown `case` is not listed in EDGE-10.
- minor CP1: a chosen pattern whose reach has no concepts has no stated outcome.
- minor CP1: it is unstated whether one concept holding both streaming and offline modes triggers a split on its own.
- minor CP1: the ineligible population is the B-17 reach, narrower than the shortlist's class-wide evaluation.
- minor CP1: Current behaviour does not mention the switched-off shortlist.
- minor CP1: B-15's second clause is a rule for writing the contract, not a builder or selector behaviour.
- minor CP1: EDGE-5 gives no recovery step for a differing logical hash after a builder change, and does not say whether `current` moves when a same-hash copy is discarded.
- minor CP1: the own-pattern id form and the outcome for duplicate catalogue ids are undefined.
- minor CP1: B-7 and EDGE-10 do not state the outcome for absent `weights` or a concept with no rating.
- minor CP1: B-5 and EDGE-6 do not name a cost in the wrong case, incomparable variables, or `not_applicable` against `exactness_allowed`.
