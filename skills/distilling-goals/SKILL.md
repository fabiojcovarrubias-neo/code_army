---
name: distilling-goals
description: >
  Use when a set of behavioural ideas, feature wishes or a product brief for a system must be
  questioned down to its fundamental goals and hard constraints, and its architecture choices
  recorded, before design: "what are the real goals behind these features", "turn this idea
  into goals and constraints", "which architecture choices does this brief make", preparing
  the brief for designing-c4-architecture, or when the ideas arrive as a one-off text and no
  stakeholder is available to interview.
---

# Distilling goals

A feature wish is a proposed means. This skill turns a set of wishes into the fundamental goals
and hard constraints behind them, and records the architecture choices the text makes, each
classed hard or soft. It builds two independent drafts and merges them, with each
part of the result taken from the draft that the evaluation showed does that part better:

- **The goal drafter** is a single agent with a short brief. It finds more goals, including
  ones that can only be guessed, and places them at the right level. It ties features to goals
  and rejects opinions dressed up as constraints.
- **Your analysis** follows the rules below. It finds every hard constraint, labels provenance
  honestly, and raises the open questions that matter.

Evidence for the split is in `${CLAUDE_SKILL_DIR}/evals/protocol.md` and
`${CLAUDE_SKILL_DIR}/evals/results/`; the research is in `${CLAUDE_SKILL_DIR}/references/research.md`.
Do not stage an interview with agents playing the author. With only a written text, an agent that
has read the same text holds no new information, and both interview designs scored worse than a
single agent.

Formats are in `${CLAUDE_SKILL_DIR}/references/schema.md` (pass this path as `SCHEMA`). The
checker is `${CLAUDE_SKILL_DIR}/scripts/goal_model.py`; it needs only the Python 3 standard
library. Before step 2, find a working Python 3 interpreter (`python3`, `python`, or `py -3` on
Windows) and build `SCRIPT` as that interpreter followed by the quoted checker path, for example
`python3 "${CLAUDE_SKILL_DIR}/scripts/goal_model.py"`. Use `SCRIPT` for every checker command
below; the drafter runs it verbatim.

## Run

1. **Intake.** Create the run folder (default `goals/<system-slug>/`) and copy the idea text to
   `idea.md` unchanged.
2. **Start the drafter.** Start the `goal-drafter` agent in the background with `IDEA`,
   `SCHEMA`, `SCRIPT` and `OUT: <run>/draft_drafter.json`. Do not read its draft until yours
   is written.
3. **Your draft.** Write `draft_analyst.json` and validate it:
   - List every wish (one behavioural idea each, with a verbatim quote), every rule the author
     sets, every architecture choice, and every claim justified by someone else's authority.
   - For each wish, climb its ladder in a scratch file. Rung 1 asks what the wish makes
     possible, or prevents, and for whom. Each later rung asks why the rung below matters to
     the proposer. Label each rung `stated`, `entailed` or `conjecture`. Never stop because a
     rung is a guess: record the conjecture and its strongest alternative, then keep climbing.
   - Sweep the text one category at a time:
     - who uses or is affected by the system;
     - quality expectations;
     - limits on the solution;
     - legal or regulatory duties;
     - what must never go wrong;
     - facts the ideas rely on.
4. **Merge.** When both drafts validate, write `goal_model.json` by the merge table below, then
   validate it.
5. **Audit.** Start `goal-model-auditor` with `model: "sonnet"` and `IDEA`, `GOAL_MODEL` and
   `SCHEMA`. For each finding, either fix it or keep your version and write the reason in
   `audit.json`. Validate again.
6. **Hand-off.** Run `<SCRIPT> brief goal_model.json idea.md --out brief.json`. `brief.json`
   is the input format of the `designing-c4-architecture` skill; if that skill is not installed,
   `brief.json` and the report are the end product. Report:
   - the fundamental goals and hard constraints, each with its provenance;
   - the conjectures to confirm;
   - the open questions;
   - the architecture choices, hard and soft, with what each soft choice leaves open;
   - the wishes and choices found unjustified;
   - the authority claims left open.

   If the human is present, they confirm or correct. Edit `goal_model.json` and regenerate the
   brief. A conjecture nobody confirmed keeps its `[conjecture: confirm]` marker.

## Merge table

Match items across the drafts by meaning, not wording.

| Part of the model | Taken from | Rule |
|---|---|---|
| Fundamental goals, means goals, preferences, domain assumptions; their `kind` and `refines` | drafter | Keep the drafter's items and levels. Add an item only your draft has when it is `stated` or `entailed`, at the level the drafter's structure implies. Never add a conjecture only your draft has. |
| Wish `serves` and `unjustified` | drafter | Keep the drafter's verdict for each wish. |
| Hard constraints | both | Take the union, except when the drafts disagree about a claim. Then resolve by the claim's source, as the next row says. |
| Authority claims | by source | If the claim comes from **inside the author's own organisation** (the board, executives, head office, group functions), the **drafter's** classification stands unchanged. If it comes from **an outside enforcer** (a law or regulator, an inspector, a contract, an insurer, a lender), it is a hard constraint if either draft made it one. If the author states it as their own rule limiting the solution, it is a hard constraint; a "must" on a feature stays a wish. |
| `provenance`, `evidence`, `inference` of a matched item | both | Take the **weaker** label (conjecture < entailed < stated) and the union of the quotes. |
| Architecture choices | both | Take the union, with the union of `evidence` and `left_open`. Keep the drafter's `serves` and `unjustified`. If the drafts disagree on hard or soft, record it soft and add an open question asking whether it is to be used as is. If one draft has a choice and the other a constraint, apply the constraint test under "Architecture choices". |
| Open questions | both | Take the union, merging duplicates. Every conjecture keeps an open question that names its alternative. |

## Labels

- `stated`: a quote says it directly.
- `entailed`: quotes plus one step that no careful reader would deny.
- `conjecture`: the most sensible reading, where others are possible.

A confident reading is still a conjecture. "Our members keep cancelling" states the
cancellations. It does not state *why* a loyalty badge would stop them.

## Stopping a ladder

- `valued_in_itself`: the next "why" only restates the rung, or rises to a goal every
  business shares ("make money", "grow", "succeed"). The fundamental goal is the rung
  **below** that generic goal.
- `outside_system_control`: the next rung depends on things the system cannot influence.
- `no_further_evidence`: the next "why" has no reading better than any other. Use this only
  when even a conjecture would be arbitrary, never just because the text is silent.

Then check the level. If you can still ask "why would they want that?" of a fundamental goal,
and the text or an obvious answer goes higher, it is a means goal. Means goals promoted to
fundamental are the most common error.

## Wishes that serve no goal

Ask of each wish: "If it were dropped, which goal would go less well met?"

- Some goal would suffer, even a conjectured one: the wish serves that goal. A conjectured
  link gets an open question.
- Nothing would suffer: mark the wish `unjustified` and say why. This is the right call when
  the text's only reason is imitation ("competitor Y has one"), taste ("it would look
  slick"), fashion ("everyone is doing blockchain"), or no reason at all.

Do not mark a wish unjustified just because its purpose is a conjecture.

## Constraints and authority claims

Judge a claim by what is said, not only by who says it.

- **The author's own rule**, phrased as a requirement or a prohibition ("must", "never", "has
  to", "keep X out": "invoices stay in the current ledger", "no customer data leaves the EU"),
  is a `hard_constraint` imposed by the author, even if no reason is given. Its reason can be
  an open question. A wish or a limit of taste ("I'd like", "I don't want more than",
  "keep it simple") is a `preference`.
- **A "must" on a feature is still a wish.** When the author insists on something the system
  should *do or offer* ("tenants must upload two photos", "mobile ticketing is a must"), the
  "must" stresses a proposed means; it does not limit the solution. Record it as a wish that
  serves its goal, not as a `hard_constraint`. Test: does the sentence limit how *any*
  solution may work (what it may touch, store, send, or run on)? Then it is a constraint. Does
  it name a feature? Then it is a wish, and any doubt about its scope is an open question.
- **An enforced rule from a body with power over the author** is a `hard_constraint` even when
  the consequence is not spelled out. Examples:
  - a regulation or an inspector's requirement;
  - an insurer's condition of cover;
  - a contract term;
  - a lender's or payment provider's condition;
  - a parent organisation's security or IT policy.

  Put the imposer in `imposed_by`. The consequence may be implied ("enforcement by the
  regulator").
- **A wish or an opinion is not a constraint, even from a powerful body.** Record it as an
  authority claim pointing at an open question, and leave the wish it supports as a choice for
  the human. This covers:
  - opinions and fashions: "best practice", "industry standard", "our consultant recommends";
  - a powerful body's *wish*: "the investors would like to see", "the CEO wants";
  - a rule whose only stated reason is an opinion: "group policy says every app needs a
    loyalty scheme, it's best practice".

## Architecture choices

A choice is any place the text prescribes *how* the system is built inside, rather than what it
offers or what it must not violate. Record only what the text makes explicit; never infer a
choice from a wish. The fields are in `${CLAUDE_SKILL_DIR}/references/schema.md`.

- **Hard:** a clearly defined model, framework, algorithm, library, service or piece of code, to
  be used as is or adapted only to integrate with the rest ("send the texts through Twilio",
  "route with OR-Tools' vehicle-routing solver", "use the scoring formula in the attached
  spreadsheet"). Name the `artifact` as specifically as the text does.
- **Soft:** an explicit, non-trivial mechanism or behaviour with much left open ("a triage score
  that weighs urgency, tenant vulnerability and contractor availability", "use machine learning
  to predict demand"). List in `left_open` what the design must still settle.
- **Hard or soft:** would two competent teams build the same thing from the text, apart from the
  glue that connects it? Then it is hard. Would they each have to decide how it works? Then it is
  soft.
- **Choice or wish:** a wish says what the system does or offers someone; a choice says how it
  does it inside. One sentence can carry both: record the wish and the choice.
- **Choice or constraint:** a sentence that limits every solution (what it may touch, store,
  send or run on), or a rule from a body with power over the author, is a `hard_constraint`.
  The author's pick of what to build with is a choice, even when they say "must".
- **Justification:** ask of each choice, as of a wish, which goal would go less well met without
  it. A choice whose only reason is imitation, taste or fashion is `unjustified`, and it reaches
  the brief marked for the human to confirm. A choice backed only by someone's opinion ("our
  consultant recommends Kafka") stays a choice, with its authority claim pointing at an open
  question.

## Common mistakes

| Mistake | Correction |
|---|---|
| Stopping a ladder at the first uncertain rung | Record the conjecture and its alternative, then keep climbing. |
| A means goal recorded as fundamental | Ask why once more. If the answer is obvious and specific, climb. |
| Marking a plausible feature unjustified because its purpose is a guess | Unjustified means nothing would suffer without it, not that the purpose is unconfirmed. |
| Demoting the author's own "must" to a preference, or raising their "I'd like" to a constraint | A must or a never that limits the solution is a hard constraint; a wish is a preference. |
| Turning a "must" on a feature into a constraint ("mobile ticketing is a must") | The feature is a wish serving its goal; the "must" is emphasis, not a limit. |
| Accepting "industry standard" or "the investors would like" as a constraint | Open question; the wish stays a choice. |
| Recording a named library or algorithm as a wish, or as a constraint the author set | It is a hard architecture choice, unless a body with power over the author imposes it. |
| Calling a loosely described mechanism hard because it names a technique ("machine learning") | It is soft; list what is left open. |
| Inferring a choice the text does not make ("they will need a queue") | Choices are explicit only; a design need you infer belongs to C4 design, not here. |
| Recording a confident reading as `stated` | Stated needs a quote that says it. |
| Staging an interview with agents playing the author | It adds cost and no information. Analyse the text yourself, then audit. |
| Reading the drafter's draft before writing your own | The drafts must be independent, or the merge adds nothing. |
