# goal_model.json and brief.json

## goal_model.json

```json
{
  "system": {"name": "Clinic Booker", "description": "One sentence, from the idea text."},
  "wishes": [
    {"id": "W1", "text": "Patients get an SMS reminder the day before.",
     "quote": "send patients a text the day before their appointment",
     "serves": ["M1"], "unjustified": false},
    {"id": "W2", "text": "Patients with a past no-show get a second reminder on the day.",
     "quote": "Patients who missed an appointment before should get a second, stronger reminder",
     "serves": ["M1"], "unjustified": false}
  ],
  "architecture_choices": [
    {"id": "A1", "kind": "hard", "text": "Send the texts through Twilio's Programmable Messaging API.",
     "artifact": "Twilio Programmable Messaging API",
     "evidence": ["through Twilio's Programmable Messaging API"],
     "serves": ["M1"], "unjustified": false},
    {"id": "A2", "kind": "soft",
     "text": "Reminders escalate by attendance history: a past no-show adds a stronger reminder on the morning of the appointment.",
     "evidence": ["Patients who missed an appointment before should get a second, stronger reminder on the morning itself"],
     "left_open": ["what makes the second reminder stronger", "how far back a missed appointment counts"],
     "serves": ["M1"], "unjustified": false}
  ],
  "items": [
    {"id": "F1", "kind": "fundamental_goal",
     "text": "Clinic chairs are not left empty by missed appointments.",
     "provenance": "entailed",
     "evidence": ["no-shows are killing our schedule"],
     "inference": "Reminders exist to cut no-shows; empty chairs are the stated pain.",
     "refines": [], "stop_reason": "valued_in_itself"},
    {"id": "M1", "kind": "means_goal", "text": "Patients remember their appointments.",
     "provenance": "conjecture", "evidence": [],
     "inference": "Most likely reason for the reminder; alternative in Q1.",
     "refines": ["F1"]}
  ],
  "authority_claims": [
    {"quote": "legal says we must keep everything for ten years",
     "imposed_by": "unknown", "consequence_if_violated": "unknown",
     "classified_as": "open_question", "item": null, "question": "Q2"}
  ],
  "open_questions": [
    {"id": "Q1", "question": "Is the reminder meant to cut no-shows or to cut late arrivals?",
     "alternatives": ["cut no-shows", "cut late arrivals"], "affects": ["M1"]},
    {"id": "Q2", "question": "Who requires ten-year retention, for which records, and what happens if we keep less?",
     "alternatives": ["a statutory medical-records rule", "an internal legal preference"], "affects": []}
  ]
}
```

### Fields

- `wishes`: every behavioural idea in the input, one per entry, in input order. `quote` is a
  verbatim span of the input. `serves` lists the item ids the wish is a means to. A wish with no path
  to a fundamental goal has `"serves": []`, `"unjustified": true` and a `"reason"`.
- `architecture_choices`: every place the input prescribes *how* the system is built inside, in
  input order. A choice is always explicit in the text; never infer one.
  - `kind` `hard`: a clearly defined model, framework, algorithm, library, service or piece of
    code, to be used as is or adapted only to integrate with the rest of the architecture.
    `artifact` names it as specifically as the text does.
  - `kind` `soft`: an explicit, non-trivial mechanism or behaviour (its parts, rules, inputs or
    steps) that leaves much open. `left_open` lists the points the design must still settle; at
    least one.
  - `evidence`: verbatim substrings of the input; at least one.
  - `serves`, `unjustified`, `reason`: as for wishes. A choice whose only reason is imitation,
    taste or fashion is unjustified.
  - **Choice, wish or constraint.** A wish says what the system does or offers someone; a choice
    says how it does it inside. One sentence can carry both: record the wish and the choice. A
    `hard_constraint` limits every solution (what it may touch, store, send or run on), or is
    imposed by a body with power over the author; a choice is a pick of what to build with.
    "Group IT allows only Azure" is a constraint; "let's run the reminders on Azure Functions" is
    a hard choice. A choice backed only by someone's opinion ("our consultant recommends Kafka")
    is still recorded as a choice, and its `authority_claims` entry points at an open question.
- `items[].kind`:
  - `fundamental_goal`: valued in itself for this system; asking "why" again leaves the system's
    control or only restates it.
  - `means_goal`: wanted because it serves another item; `refines` is non-empty.
  - `hard_constraint`: a limit that a solution must not violate. It is imposed by the author
    themselves, or by a body with power over the author (a regulator, an insurer, a contract,
    a parent organisation). An opinion or a fashion ("best practice", "the board wants to
    see") is not a constraint: it is an `authority_claims` entry pointing at an open question.
  - `preference`: a soft quality that is traded off, not met or failed.
  - `domain_assumption`: a fact about the world that the design relies on and that the system
    does not make true.
- `items[].provenance`:
  - `stated`: an `evidence` quote says it directly.
  - `entailed`: `evidence` quotes plus one `inference` step that a careful reader could not deny.
  - `conjecture`: a plausible reading the text does not force. Every conjecture is either matched
    by the competing alternative in an open question, or says in `inference` why no plausible
    alternative exists.
- `evidence`: verbatim substrings of the input (whitespace differences allowed). `stated` and
  `entailed` items need at least one.
- `refines`: the ids of the items this item serves. A fundamental goal has `[]` and a
  `stop_reason`: `valued_in_itself`, `outside_system_control` or `no_further_evidence`.
- `authority_claims`: every input sentence that justifies something by someone else's authority
  ("legal requires", "the CEO wants", "the standard says"). `classified_as` is `hard_constraint`
  (with `item` and a known `imposed_by`; `consequence_if_violated` may say "implied: enforcement
  by <imposer>"), `open_question` (with `question`) or `preference` (with `item`).
- `open_questions`: what the text leaves open, with the competing readings. `affects` lists item,
  wish or choice ids.
- Ids are unique across `items` and `architecture_choices`.

## brief.json

This is the input of `designing-c4-architecture`. `scripts/goal_model.py brief` derives it:

- `goals`: every `fundamental_goal`, `means_goal` and `preference`. A conjecture has its text
  prefixed with `[conjecture: confirm] `.
- `constraints`: every `hard_constraint`.
- `choices`: every architecture choice. Its text is prefixed `[hard choice: use as is] ` or
  `[soft choice; left open: <left_open joined by "; ">] `, and an unjustified choice is prefixed
  `[unjustified: confirm] ` before that. `kind` is the goal model's `hard` or `soft`;
  designing-c4-architecture requires it. `strength` is `mandatory` for a justified hard choice and
  `revisable` otherwise; the human may change it at C4 intake.

Ids are renumbered to `G<n>`, `C<n>` and `A<n>` in goal-model order. The goal-model id is kept in the text
as a `(from F1)` suffix.
