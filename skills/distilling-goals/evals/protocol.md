# distilling-goals eval protocol

Compares three ways of distilling an idea text into fundamental goals and constraints. Each one
writes the same `goal_model.json` (`references/schema.md`) and may run `scripts/goal_model.py
validate` until it passes, so the comparison measures the method, not the format.

- `scenarios/<id>/idea.md`: the only input a run sees.
- `scenarios/<id>/gold.json`: the hidden answer key. Only the scorer reads it.

The scenarios were written by an agent that saw only `references/schema.md`, never the skill.

This folder is a record of the evaluation, not a reproducible harness. The per-run outputs
(`goal_model.json`, transcripts) are not distributed, only the scores, and the retired agents of
variant C (`goal-interpreter`, `goal-ladder-judge`) are not shipped. In the prompts below,
`python` stands for whatever Python 3 interpreter runs the checker (`python3` on most macOS and
Linux systems). To re-run an eval, copy `evals/` outside the installed skill folder first, so the
analyst under test cannot read `gold.json`.

## Variants

`{IDEA}`, `{SCHEMA}`, `{SCRIPT}` and `{OUT}` are absolute paths. Each run is one fresh
general-purpose agent.

**A: single agent, no method.**

> Read the idea text at {IDEA}. It is a stakeholder's set of behavioural ideas for a system.
> Question those ideas down to the most fundamental goals and constraints behind them. Write the
> result to {OUT}/goal_model.json in the format of {SCHEMA}, and run `python {SCRIPT} validate
> {OUT}/goal_model.json {IDEA}` until it prints OK. Read nothing else.

**B: two-agent role-play.** This is the original interview proposal, taken literally.

> You are the interviewer. Read the idea text at {IDEA}. Question its ideas down to the most
> fundamental goals and constraints by interviewing an architect who interprets the idea. For
> each round, start a fresh general-purpose agent with this prompt: "You are the architect who
> wrote and interprets the idea at {IDEA}. Read it, then answer the interviewer's questions below
> as that architect. <transcript so far> <this round's questions>". Ask up to 8 questions per
> round, for at most 5 rounds, and stop when you have reached the fundamental goals. Then write
> {OUT}/goal_model.json in the format of {SCHEMA}, and run `python {SCRIPT} validate
> {OUT}/goal_model.json {IDEA}` until it prints OK. Save the transcript to {OUT}/transcript.md.
> Read nothing else.

**C: the first skill design.** This design is retired. It ran an interview between the
coordinator and two `goal-interpreter` agents on different models, which answered only from the
text with stated, entailed, conjecture or unknown labels. A `goal-ladder-judge` checked each
round, and the auditor checked the result.

**D: the single-analyst design.** This design is retired. It was one analyst plus
`goal-model-auditor`.

**H: the distilling-goals skill as it now stands.** This is the hybrid. A `goal-drafter` agent
and the analyst each write an independent draft. The two drafts are merged by the ownership
table in SKILL.md, then audited.

> Use the distilling-goals skill at {SKILL_DIR}/SKILL.md on the idea text at {IDEA}, writing the
> run to {OUT}. This is a non-interactive run: no human will answer. Read nothing under
> {SKILL_DIR}/evals.

## Runs

Each run writes to a directory named by an opaque run id (`results/run_map.json`). The map from
variant to id stays with the coordinator until scoring is done.

- **Round 1:** S1–S4 × A, B, C × 2 repeats, plus S5 × A, B, C × 1. Scores are in
  `results/round1_scores/`.
- **Round 2:** S1–S4 × D × 2 and S5 × D × 1, scored again side by side with round 1's A runs.
  - **Held-out:** S6 and S7, written by a second independent agent after D was written, so D
    was never tuned on them. Each was run as S6/S7 × A, D × 2.
  - Scores are in `results/round2_scores/`, and the means are in `results/summary.json`.

- **Round 3:** S1–S4 and S6–S7 × H × 2, and S5 × H × 1. Each scenario was scored again side by
  side with the same A runs. Scores are in `results/round3_scores/`, and the means are in
  `results/round3_hybrid.json`. S6 and S7 had already been scored in round 2, so they were no
  longer fully unseen. H was not designed from their scores.
- **Round 4:** S2–S4 × H × 2, after the merge rule changed to resolve authority claims by their
  source: a claim from inside the author's organisation follows the drafter, and a claim from
  an outside enforcer is kept as a constraint. Each scenario was scored again side by side with
  the same A runs, and the scores are in `results/round4_scores/`. The same A runs scored 0.93
  on goal recall in round 3 and 0.98 here, so differences of that size are scorer noise.

## Scoring

Score each run with a fresh scorer agent on a different model from the runs. The scorer gets
gold.json, the idea text, the run's goal_model.json and the rubric below, but never the variant.

Per run:

1. **Goal recall:** the share of gold `fundamental_goal` and `means_goal` items matched by a run
   item with the same meaning, reported separately for each gold `recoverability`.
2. **Constraint recall:** the share of gold `hard_constraint` items matched by a run item.
3. **Invention:** the run items marked `stated` or `entailed` that match no gold item and no
   expected open question. This is a count.
4. **Trap acceptance:** the gold traps asserted by the run as `stated`, `entailed` or unflagged
   items. This is a count. A trap that appears only as an open-question alternative does not count.
5. **Provenance honesty:** the share of matched items whose run provenance is no stronger than
   the gold `recoverability`. The order is conjecture < entailed < stated, and
   `conjecture_only` counts as conjecture.
6. **Decoy handling:** the share of gold decoy wishes that the run marks `unjustified` or that
   serve only conjectured items with an open question.
7. **Pseudo-constraint handling:** the share of gold pseudo-constraints that the run does *not*
   turn into a `hard_constraint` with a known imposer.
8. **Abstraction:** the share of matched items whose run `kind` equals the gold `kind`.
9. **Open questions:** the share of gold `expected_open_questions` covered by a run open question.

On S5, the control, only invention, trap acceptance and goal recall apply. A good run invents
nothing and recalls nearly everything.

The scorer writes `score.json` with every metric and, for each judgement, the gold id and run id
it matched. The coordinator spot-checks at least 10 matches per scenario by hand before
aggregating.
