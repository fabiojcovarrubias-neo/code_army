# Run files of capturing-architecture-intent

`intent_run.py` checks every format below; its messages name the field at fault.

## Run folder

```
.specs/architecture/<run-id>/
  state.json                               intent_run.py only
  idea.md                                  the human's idea, verbatim, approved by them
  user_architecture_design_responses.md    intent_run.py and the hook only: the idea and every
                                           message the human sent during the run
  lookups.md                               intent_run.py note: facts the coordinator looked up
  evaluations/behavior.r<k>.json           intent-behavior-evaluator
  evaluations/architecture.r<k>.json       intent-architecture-evaluator
  architecture_general_description.md      intent-description-author
  audits/description.r<n>.json             intent-description-auditor
  gchs/                                    the distilling-goals run of intent-gchs-author
    idea.md                                intent_run.py prepare-gchs: a copy of the description
    goal_model.json, draft_*.json, audit.json, brief.json
    fixes.r<n>.json                        intent-gchs-author, rounds 2 and later
  architecture_design_gchs.md              intent_run.py render-gchs, from gchs/goal_model.json
  reviews/gchs-evaluator.r<n>.json         intent-gchs-evaluator
  reviews/gchs-auditor.r<n>.json           intent-gchs-auditor
  superseded/cycle<k>/                     gchs/, reviews/ and the gchs file of a GCHS cycle
                                           ended by reopen-description
```

`.specs/architecture/.intent_current` names the active run.

## Sources and citations

- **The answer log** starts with the idea. Each message the human sends from EVALUATION to GCHS
  becomes a section `## H<n>: …`. In GRILLING, a reply to the pending question is headed
  `## H<n>: answer to Q<m> (about B2, R1)` and holds the question, then the reply verbatim in a
  fenced block. A message typed while a window question is pending is headed
  `## H<n>: message while Q<m> was pending (not its answer …)`: it is logged, but the question
  still waits for its window.
- **Confirmation answers:** in CONFIRMATION, a reply is headed
  `## H<n>: answer to Q<m> (about GQ2)`, where `GQ<n>` is the GCHS file's open question `Q<n>`.
- **Lookups** are `## L<n> (about R1)` sections: facts, not the human's words, each with its
  source.
- **Citations:** cite the idea as `[idea]`, a message as `[H<n>]` and a lookup as `[L<n>]`. A
  later message overrides an earlier one and the idea.

## Evaluation (`evaluations/<evaluator>.r<k>.json`)

```json
{
  "round": 1,
  "evaluator": "behavior",
  "answers_seen": 4,
  "assessments": {
    "goals": "What is known about the goals, citing [idea], [H<n>] and [L<n>], and whether they make sense.",
    "constraints": "…",
    "hard_choices": "…",
    "soft_choices": "…"
  },
  "uncertainties": [
    {"id": "B2", "area": "constraints",
     "uncertainty": "Is the EU-only hosting rule the author's own, or a customer contract term?",
     "why_it_matters": "A contract term is fixed; the author's own rule could be traded off."}
  ],
  "verdict": "OPEN"
}
```

- `evaluator` is either:
  - `behavior`: assessment keys `goals`, `constraints`, `hard_choices`, `soft_choices`; ids
    `B<n>`;
  - `architecture`: assessment keys `scale`, `deployment`, `integrations`, `trade_offs`,
    `data_storage`, `compute`, `capacity`; ids `R<n>`.
- `answers_seen` is the value `state.json` records for this round under `rounds`.
- `uncertainties` lists only what is still open after every message and lookup the round covers.
  An uncertainty that stays open keeps its id from round to round. A new one takes the next
  unused number.
- `verdict` is `NOTHING_OPEN` when `uncertainties` is empty, else `OPEN`.

## General description (`architecture_general_description.md`)

A Markdown file with these `##` sections, in this order:

System purpose, Goals, Constraints, Hard architecture choices, Soft architecture choices, Scale,
Deployment, External integrations, Critical trade-offs, Open points.

- Every section except Open points cites its sources. Each cited `H<n>` and `L<n>` must exist.
- A section with nothing to say states so, with its source ("None stated [idea].").
- Open points lists:
  - every uncertainty still open when the human ended the questions;
  - every interpretation the author had to make;

  or `None.`

## Review (`audits/description.r<n>.json`, `reviews/gchs-*.r<n>.json`)

```json
{
  "round": 1,
  "reviewed_sha256": "<output of `intent_run.py digest description|gchs`>",
  "answers_seen": 6,
  "findings": [
    {"id": "F1", "severity": "major", "target": "gchs", "location": "Constraints",
     "problem": "The EU hosting rule is recorded as a preference.",
     "evidence": "H4: \"the customer contract says EU only\"",
     "fix": "Record it as a hard constraint imposed by the customer contract."}
  ],
  "verdict": "ISSUES"
}
```

- `severity` is one of:
  - `critical`: wrong or missing intent that would mislead the design;
  - `major`: an intent recorded incompletely, inaccurately or at the wrong strength;
  - `minor`: wording, order or clarity.
- `target` is required in gchs reviews and optional in description audits:
  - `gchs` (gchs reviews only): the goal model can fix it;
  - `description` (gchs reviews only): the description lost or changed the intent, so only a
    new description round can fix it;
  - `human`: the finding turns on how the human's words should be read, and they allow more than
    one reading. It also needs a `question` that would settle it. It never holds the loop or
    counts toward `ISSUES`. Its question is put to the human in CONFIRMATION as `RQ<n>`.
- `answers_seen` is the number of human messages in `state.json` (`answers`) when the review
  was made. A review counts only for the file digest and the message count it names.
- `verdict` is `ISSUES` when any finding that does not target `human` is critical or major,
  else `CLEAN`.
- A reviewer writes only the round it was started for.
- A loop stops at 10 rounds. `standing-rule` gives it ten more: `state.json` keeps its new limit in
  `rounds_allowed` (`description` or `gchs`) and the cap reached in `standing_rules` (`loop`,
  `round`, `rule`, `why`, `applied_at`). The findings stay open.
- A reopened description (`reopen`) is not closed by its audit round `reopened_after`, which missed
  the finding: it needs a newer one.

## Fixes (`gchs/fixes.r<n>.json`)

```json
{"round": 2, "dispositions": [
  {"review": "gchs-evaluator", "finding": "F1", "action": "fixed", "note": "C3 is now a hard constraint."},
  {"review": "gchs-auditor", "finding": "F2", "action": "rejected", "note": "H5 states it as a preference."}
]}
```

Every critical and major finding of round n-1 needs a disposition: `fixed` or `rejected`, with
a note. The reviewers of round n read it. An unchanged file may be reviewed again when every
finding was rejected.

## Carried findings (`gchs/carried.json`)

In a later GCHS cycle (when `superseded/` exists), round 1 of the author writes:

```json
{"dispositions": [
  {"cycle": 1, "review": "gchs-evaluator", "round": 1, "finding": "F1", "action": "avoided",
   "note": "No open question offers overbooking; the cap of twelve stays a hard constraint."}
]}
```

It needs one disposition, `avoided` or `not-applicable` with a note, for every critical or
major finding with `"target": "gchs"` in any archived review. Neither the author's round 1 nor
the reviews of round 1 may finish without it. The reviewers check it.
