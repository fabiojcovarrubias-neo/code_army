---
name: select-algorithm
description: Use when a defined behaviour needs algorithms, data structures or agentic methods chosen, with the library for each. Separates the behaviour into ranked needs, classifies them against the DSA ontology, and decides them most important first with independent subagents, writing a decision record.
---

# Select an algorithm

You classify, reclassify, write requests and keep the decision record. These fresh subagents serve each need and no others: the problem class adversarial audit, the behavioural pattern adversarial audit, the KG concept judge, the KG library judge, the KG helper, the pragmatist, one design judge per design, and the final judge. Proposers never judge, and judges never propose. Each receives only the inputs named here. `dsa.py` reads the ontology and judges nothing.

The tool ships inside this skill: `T` is this skill's base directory (the folder holding this SKILL.md, which `${CLAUDE_SKILL_DIR}` names) plus `/dsa_selection`, and `PY` is the interpreter of the venv inside it. Shell variables do not survive between tool calls, so begin every shell command with both assignments (the Windows form of `PY` in a comment):

```bash
T="${CLAUDE_SKILL_DIR}/dsa_selection"
PY="$T/.venv/bin/python"   # Windows: PY="$T/.venv/Scripts/python.exe"
```

Every command below prints one JSON object with an `outcome` field.

## Set up

If `$PY` does not exist, build the venv from `requirements.txt` (Python 3.12):

```bash
python3.12 -m venv "$T/.venv"   # Windows: py -3.12 -m venv "$T/.venv"
"$PY" -m pip install -r "$T/requirements.txt"
```

On Windows without long paths enabled, `$T` must stay under about 130 characters: snapshot files sit about 125 characters below it, and a longer path fails with `build_error` or `snapshot_error` (`[WinError 3]`). The default install location is well inside that.

A published snapshot ships with the tool, built from the bundled catalogue `$T/catalogue/algorithms.json`. Run `"$PY" "$T/dsa.py" build` only if `$T/snapshot/current` is missing or you replaced that catalogue; it publishes a new snapshot and updates `current`.

Read `$T/snapshot/current` once. Pass that name as `--snapshot <name>` on every command, so the whole run reads one ontology.

The decision record goes in the contract, or in a Markdown file the caller names for a test or an implementation without a contract. Its form is `$T/dsa_selection_contract.md` CC-10, `decision_record`: one fenced `selection-record` JSON block.

## Stage 1: classify everything before any decision

Classify from the behaviour and any to-spec text, reading these lists:

```bash
"$PY" "$T/dsa.py" classes --snapshot <name>
"$PY" "$T/dsa.py" patterns --class <class-id> --snapshot <name>
```

Then:

1. Separate the behaviour into needs. A compound need stays whole if one class and one pattern is a real fit for all of it. Split it only if none is, into behaviours that can each be classified separately.
2. Rank the needs by how much harm a bad decision on each would do to the system's purpose. No ties: break any tie and say why.
3. Choose patterns from the lists, not by word search: for each need, the fittest problem class and behavioural pattern across all classes, reading any class's patterns before committing.
4. State the fit. A real fit means the pattern's definition describes the need's own behaviour, inputs and outputs, with no central requirement outside it. Shared vocabulary is not enough. If nothing is a real fit, still name the fittest and say so: that need is a knowledge gap with the fittest labelled.

**Adversarial audits**, one of each per need:

- **Problem class audit** (fresh subagent). Input: the behaviour, this need, its class, its rank, this behaviour's split and ranked needs (never another behaviour's), and `classes` with each class's `operations` removed from the copy you give it. It attacks the class, whether the need is correctly split and ranked, and whether the need's text states every requirement the behaviour places on it. A missing requirement cannot count against any candidate later, so its correction adds it to the text.
- **Behavioural pattern audit** (fresh subagent). Input: this need, its pattern and that class's `patterns`, with `assumption_terms` and `operations` removed from each row of the copy you give it, since it judges definitions. It attacks the pattern.

There is no second audit. Apply each correction or dispute it with a reason. A disputed point is unsettled: **present it to the Architect and wait.**

Write the split, ranking and classifications to the record, with undecided results null.

## Stage 2: decide the needs in rank order

Never reopen a written decision. A less important need never changes a more important one.

For each need, in rank order:

**1. Confirm the classification.** The first need keeps its audited classification. For every later need, check its classification again from the need and all fixed conditions so far, bound by any Architect ruling, and record any change. The split and ranking stay as they are. A need that lost its fit goes on without a real fit; its result follows the winner's final evaluation.

**2. Write the request and traverse.** Write one JSON file outside the repository:

```json
{
  "id": "route_costs",
  "summary": "the need",
  "patterns": ["sssp-general-weights"],
  "assumptions_guaranteed": ["no_negative_cycles"],
  "assumptions_denied": ["nonneg_weights"],
  "weights": {"performance": 1}
}
```

- Name exactly one pattern, the classified one. Give no `problem_classes`.
- Choose `weights` from the need, with keys and the weighting rule from `${CLAUDE_SKILL_DIR}/references/tradeoffs.md`.
- Fill every field the need constrains: `cost_bounds`, `param_relations`, `exactness_allowed`, `determinism_allowed`, `modes_required`, `stable_required`, `in_place_required`, `distributed`, `loc_budget`. Field forms are in `${CLAUDE_SKILL_DIR}/references/request-fields.md`. Write each cost bound's `expr` as a sum of monomials, such as `V log V + E log V`, never a parenthesised sum such as `(V + E) log V`; that file lists the whole bound grammar.
- Add to `assumptions_denied` or `assumptions_guaranteed` a term the need itself states.
- Add a term from a fixed condition only when the later need operates on the same data the decision covers and the recorded condition states the term's truth for that data. If either is uncertain, leave it out, and it reaches later agents as text. An inherited unresolved condition stays unresolved.
- Cite each guaranteed or denied term's source in the record's `request_term_sources`, not in the request file.

```bash
"$PY" "$T/dsa.py" select --request <request-file> --snapshot <name>
```

This is the two-hop traversal, class to patterns to DSA concepts, and it removes recorded hard contradictions. Note every id it reached: the `eligible` ids and the `ineligible_nearest` ids.

**What you hand to subagents.** `select`'s output and the record stay as they are; only the copies you hand over are trimmed.

- Pass JSON compact, with no indentation.
- Give the fixed conditions one per line: `n<source need> <kind>: <value>`, adding `truth` and `data_scope` when recorded. After them, give each earlier decided need's winning final design whole, headed `n<source need> design:`, since a later design must work with how earlier needs are built (`$T/dsa_selection_contract.md` CQ-49).
- Give each catalogue row to the KG judges and the KG helper without `source_fields`, without conditions whose outcome is `satisfied` (every eligible row passed them), without `complexity` `terms` and `model`, and with `evidence` reduced to `verified_at` and a count of sources.
- Also leave `warnings`, `rejected_libraries` and `native` out of the rows the KG concept judge gets; only the KG library judge and the KG helper use them.

**3. KG concept judge** (fresh subagent). Input: the need, the fixed conditions and only the `eligible` rows, never the rejected ones and nothing from the pragmatist. It answers with the ranking only, best first by fit to the need as specified, or "none acceptable" with a reason. Elegance and simplicity earn nothing; only between concepts that fit equally does the simpler rank first. Scores are evidence, not the decision.

**4. KG library judge** (fresh subagent). Input: the need, the fixed conditions and the first-ranked concept's row. It assesses every option and chooses the best fit among those that do not fail. It answers with each option's verdict, and a reason only for an option that fails.

- The options are the concept's offered libraries. Native implementations are assessed only for a concept with no offered library, and a chosen native counts as that need's library.
- An option fails only by contradicting the need or a fixed condition: a recorded incompatibility, or a language or runtime that cannot work with an earlier decision's. A mere difference of ecosystem is not a failure. Note each failure with its reason.
- If every option fails, take the next concept in the existing ranking with no new ranking. If every concept fails, the first-ranked concept whose from-scratch estimate meets the `loc_budget` rule becomes the KG candidate as a flagged from-scratch build; an absent estimate does not qualify. If none qualifies, the KG side has no candidate.

**5. Pragmatist** (fresh subagent; it may run beside steps 3 and 4). Input: the need, the fixed conditions and the reached ids only. Give it no scores, ranking, reasons, trace or anything from the KG side, and keep its brief with the run. It proposes the solution an experienced engineer would most commonly write for this need, chosen by how common it is in practice, not by judging fit: a standard-library construct, a common pattern or a widely used library, from its own knowledge or the web. The design must be none of the reached ids; a catalogue concept the traversal did not reach may be proposed under its own name. It chooses its own library, or `pure-python` only when the code is simple enough to write reliably for the need. If no common solution exists outside the reached ids, it gives a reason, recorded as `pragmatist_none_reason`. It proposes even when nothing is eligible, and it never ranks or judges.

**6. KG helper** (fresh subagent). Input: the need, the fixed conditions, the KG candidate's concept row and its chosen library, and nothing from the pragmatist. It adapts that concept and library to the need as well as it can, from its own knowledge or the web: how the need's inputs become its outputs, which parts of the library are used and how, and what the need's stated limits require. It may not replace the concept or the library.

Both proposers answer in one form: `id` (the pragmatist's own lower-case hyphenated id, or the catalogue id), `library` (for the KG helper, the `option` string of the KG library judge's chosen verdict, copied exactly (a library or a native), with no version or note; or `pure-python`, or null with `from_scratch` true for a KG from-scratch build), `design` (the need's inputs to its outputs), `assumptions`, `cost` and a non-empty `sources` list (a proposer's own knowledge may be a source, stated as such). Proposers state no failure modes. A missing field or an empty source list is malformed output: stop.

**7. Design judges** (one fresh subagent per design, kept for all that design's rounds, never the other design's judge). Input: the need, the fixed conditions and one design, never the other design or the other judge's evaluation. Every judge applies the same rubric:

- `capabilities`: each requirement the need states that the design meets, and how.
- `failure_modes`: found by the judge itself from the need and the design, never from a proposer's list, each with `failure_mode`, `affects` (the requirement or fixed condition), `severity` and `reason`. `critical`: in the use the need describes, a stated requirement or a fixed condition would go unmet. `major`: every such requirement is met, but one only partly or only under an assumption the need does not grant, or a limit the need states is at risk. `minor`: everything else.
- `real_fit`: whether the design describes the need's own behaviour, inputs and outputs, with no central requirement outside it.

Run the rounds for each design:

1. A judge evaluates version 1.
2. Its proposer receives that evaluation, and nothing about the other design, and revises to remove the failure modes while keeping the capabilities, the concept and the library. Its judge evaluates version 2.
3. Only if version 2's evaluation has a `critical` or `major` failure mode, its proposer gets one more round to change only what those require, keeping concept and library. Its judge evaluates the whole of version 3.

Rounds 2 and 3 continue the same proposer and the same judge with `SendMessage`, never fresh agents: send the proposer only its new evaluation, and the judge only the new version. Never send the need, the fixed conditions or the rubric again. `SendMessage` is required: if this host lacks it, stop and report; never substitute fresh agents.

**8. Final judge** (fresh subagent). Input: the need, the fixed conditions, each design's final version and its final evaluation. It declares the winner, `kg` or `pragmatist`, by fit to the need as specified, weighing capabilities against failure modes. Elegance and simplicity earn nothing; only when both fit equally does the simpler win. A design whose final evaluation has a `critical` failure mode cannot win. If none can, it returns "none acceptable" with a reason. A lone design, when one side has none, goes through steps 7 and 8 alone.

Record every version under `designs.kg` and `designs.pragmatist`, every evaluation under `evaluations` with its `side`, `version` and `judge_run`, and the final judge's answer under `final_decision`. `chosen_concept` and `chosen_library` are the winner's final design's.

**9. Write the decision.** The result follows from the winner:

| `result` | When | Adds fixed conditions |
|---|---|---|
| `decided` | the winner's final evaluation states `real_fit` true, whatever the classified pattern's fit | yes |
| `knowledge_gap` | the winner's final evaluation does not state a real fit, or there is no winner and the pattern is not a real fit | no |
| `no_acceptable_option` | the pattern is a real fit and there is no winner: no design reached the final judge, or it accepted none | no |

A decided need adds these to `conditions_added`, each with its source need. For a KG winner: the concept's required assumptions and unresolved conditions as the snapshot records them, and the library's ecosystem, version and recorded incompatibilities; any assumption the KG helper added reaches later agents as text. For a pragmatist winner: its final design's stated assumptions, which reach later requests only as text unless one is a term the snapshot records, and its library's facts. A required assumption is an obligation, not a fact, unless you record its `truth` and `data_scope`, citing the need or a recorded fact. Otherwise its truth stays null. Every later agent reads these fixed conditions, and the decided winner's final design whole, as text (CQ-49). A losing design, or one from a knowledge gap or no-option need, reaches no later agent.

Record the audits', KG judges', KG helper's, pragmatist's and final judge's agent ids in `agent_runs`; each design judge's id goes in its evaluation. A proposer keeps its id through its revisions. No agent run may hold two roles, and each design keeps one judge, distinct from the other design's.

**10. Check the record.**

```bash
"$PY" "$T/dsa.py" check-record --record <record-file> --snapshot <name>
```

## When to stop

Stop with no retry, report it, and record no knowledge gap for that cause, when:

- `check-record` prints `record_violations` or `request_error`;
- a command prints `snapshot_error`, `request_error`, `rules_unavailable` or an absent-id `knowledge_gap` (`rules_unavailable`, or `check-record`'s `request_not_runnable: rules_unavailable`, is a setup fault: `$T/create_contract_scripts/` is missing or changed, not a record defect);
- any command warns `stale_snapshot` or `staleness_unknown`;
- a subagent fails or returns malformed output.

To resume, restart the first undecided need from its first step with fresh agents, keeping the record and the snapshot. Add the Architect's ruling to `rulings` without rewriting any entry; a ruling can acknowledge a named violation or stale snapshot. Rulings bind fresh agents. A stage 1 wait resumes by applying the ruling and starting at rank 1. A violation the Architect does not acknowledge ends the run, keeping its record.

## Report

Give the caller the ranked needs, each need's class, pattern, fit, concept and library, every unresolved condition, and each gap or no-option result. Say which results are knowledge gaps, because their labelled pick is not a decision, and which winners are the pragmatist's designs, because the catalogue does not hold them.
