# Run files

All paths are relative to the run folder `.c4_design/<run-id>/`. Every file is JSON (UTF-8).
`c4_model.py validate` checks all of it; this page is what each writer needs to produce.

Element ids (actors, external systems, containers, interfaces, components) are lower-kebab-case
and unique across the whole model. Brief ids are `G<n>` goals, `C<n>` constraints, `A<n>`
architecture choices.

## brief.json — coordinator, INTAKE only

```json
{
  "system": {"name": "Trip Booker", "description": "Lets travellers book and pay for trips."},
  "goals": [{"id": "G1", "text": "A traveller can book a trip in under 3 minutes."}],
  "constraints": [{"id": "C1", "text": "Card data never touches our servers (PCI scope)."}],
  "choices": [{"id": "A1", "text": "PostgreSQL for transactional data.", "kind": "hard"}]
}
```

Each choice's `kind` is `hard` (a named model, framework, algorithm, library, service or piece of
code, used as is) or `soft` (a mechanism with much left open). A brief from distilling-goals
already carries it; otherwise the human settles it at intake. Other keys, such as distilling-goals'
`strength`, are kept as written. Approved by the human replying `approve brief`; any later edit
voids the approval. Only intake requires `kind`, so briefs written before it still validate later.

## model/context.json and model/containers.json — c4-architect

```json
{"actors": [{"id": "traveller", "name": "Traveller", "description": "Books trips."}],
 "external_systems": [{"id": "stripe", "name": "Stripe", "description": "Card payments."}]}
```

```json
{
  "containers": [
    {"id": "web-app", "name": "Web App", "technology": "React SPA",
     "responsibility": "Booking UI.", "serves": ["G1"], "data_owned": []}
  ],
  "interfaces": [
    {"id": "booking-api", "provider": "booking-service", "consumers": ["web-app"],
     "kind": "sync-api", "description": "REST: create and read bookings.", "serves": ["G1"]}
  ],
  "coverage_exceptions": [{"id": "C9", "reason": "Organisational constraint; no container carries it."}]
}
```

Interface `kind`: `sync-api`, `async-event`, `data-store`, `file`, `ui`, `other`. Every
interaction between elements goes through an interface: the provider offers it, the
consumers use it. A person using a UI is a consumer of a `ui` interface. Every brief id is
served by some container or has a coverage exception with a reason. Each id a container
serves must be carried, on its own `serves`, by at least one component of that container by
the end of CONTAINER_INTEGRATION, and still at the end of GLOBAL_INTEGRATION; those two gates
enforce it, `validate` does not. A coverage exception never excuses an id still on a
container's `serves`. Routes: the designer adds the id to a component that delivers it, adds or
extends a component, or escalates; the architect carries it on a component of the container
once its integration review has closed, moves it to a container whose components carry it,
removes it (with a coverage exception where no container serves it any longer), or adds the
interface a fix needs.

## model/components/<container>/<component>.json — c4-component-designer

```json
{
  "id": "booking-controller", "container": "booking-service", "name": "Booking Controller",
  "technology": "FastAPI router", "responsibility": "Validates and routes booking requests.",
  "serves": ["G1"],
  "implements": ["booking-api"],
  "relations": [
    {"to": "booking-repository", "kind": "calls", "description": "Persists the booking."},
    {"to": "payment-events", "kind": "publishes-to", "description": "Announces a paid booking."}
  ],
  "inputs": [
    {"name": "booking-request", "from": "booking-page", "description": "The booking to make.",
     "data": [{"name": "trip_id", "type": "string"},
              {"name": "payment_token", "type": "string", "description": "Stripe card token."}]}
  ],
  "outputs": [
    {"name": "booking", "to": "booking-repository", "description": "The booking to store.",
     "data": [{"name": "trip_id", "type": "string"}, {"name": "status", "type": "string"}]}
  ]
}
```

`implements` lists interfaces the component's own container provides. A relation targets
either a component in the same container or an interface of another container (or external
system) that the component's container consumes. Never target another container's component.
Relation `kind`: `calls`, `publishes-to`, `subscribes-to`, `reads`, `writes`, `uses`.

`inputs` and `outputs` list the data the component receives and sends: a `name`, a
`description`, the other end (`from` for an input, `to` for an output) and the `data` fields,
each with a `name`, a `type` and an optional `description`. The other end is a component, a
person or an external system; data sent to several ends gets one entry per end, under the same
name. A component has at least one input or output.
An output to a component needs that component's input of the same name, from the sender, with
the same data fields (names and types), and the reverse. Pairs inside one container must match
when the container's design closes; pairs between containers when global integration closes
(`validate --level global`). Until then, an end in another container may name the interface
the data crosses, because that container's components may not exist yet.

**Flow content rule.** A flow records only the data a component's existing responsibility and
relations already say it receives or sends: its name, its ends, a description of what the data
is, and its fields. Nothing else goes into a flow or a field description: no behaviour, rules,
limits, policies, error handling, retries, timings, configuration, logging or UI behaviour, and
no field that no design text implies. A flow never contradicts the component's own text. When
data a component needs is missing, the fix is the missing flow or field; a gap that only new
behaviour would close is a design finding, fixed in the design text by its owner or reported,
never written into a flow.

## architecture-model.json — written by `render` and at DONE

The design files merged as written: `{"context": <context.json>, "containers":
<containers.json>, "components": {<container id>: {<component id>: <component file>}}}`.

## Reviews — auditors and integrators

`audits/containers/<container>.r<n>.json`, `audits/components/<component>.r1.json`,
`integration/<container>.r<n>.json`, `integration/global.r<n>.json`:

```json
{
  "target": "booking-service", "round": 1, "verdict": "FINDINGS",
  "findings": [
    {"id": "F1", "severity": "critical", "refs": ["C1", "booking-api"],
     "issue": "Card numbers pass through booking-api.",
     "evidence": "containers.json booking-api description: 'accepts card details'.",
     "proposal": "Use Stripe Elements in web-app; booking-api receives only a payment token."}
  ]
}
```

`verdict` is `PASS` with an empty `findings` list, or `FINDINGS`. Severity: `critical` breaks a
goal, constraint or choice; `major` leaves one unmet or the model inconsistent; `minor` is a
quality issue.

## Decisions — whoever owns the fix

`decisions/containers.r<n>.json` (architect), `decisions/components/<component>.r1.json`
(designer), `decisions/integration/<container>.r<n>.json` (designer),
`decisions/global.r<n>.json` (architect):

```json
{
  "round": 1,
  "dispositions": [
    {"review": "audits/containers/booking-service.r1.json", "finding": "F1",
     "decision": "ACCEPTED", "rationale": "C1 is binding.", "change": "booking-api takes a token."}
  ]
}
```

Every finding of the round's reviews needs one disposition: `ACCEPTED`, `PARTIAL` or `REJECTED`,
always with a rationale. `review` is the review file's path relative to the run folder.

A designer whose finding needs a change it does not own (a container's text, an interface,
another container's components) adds `"escalate": "architect"` to that disposition, marks it
`PARTIAL` or `REJECTED`, and says in `change` exactly what the architect should change.

## decisions/escalations.<phase>.json — c4-architect

`<phase>` is `components` or `container_integration`. One decision per escalated disposition in
that phase's `decisions/components/` or `decisions/integration/` files:

```json
{"dispositions": [
  {"decisions": "decisions/integration/booking-api.r1.json", "finding": "F1",
   "decision": "ACCEPTED", "rationale": "The container text must match the components.",
   "change": "booking-api responsibility now says: confirm while status is held."}
]}
```

## Container challenge — after the CONTAINERS gate

`challenge/containers.c<k>.json` (c4-challenge-evaluator) is a review file with target
`containers` and round `k`. Each finding also has `sources`, a non-empty list of
`{"url", "title", "published", "supports"}`, and `keeps`, how every brief id the affected
containers serve stays met. Severity on the challenge scale: `critical`, a container can be
removed or merged into another; `major`, a container can be replaced by a managed service,
platform feature or library the brief allows, or an interface or data path removed; `minor`, a
smaller simplification. Every brief item, hard and soft choices included, stays met in each case.

`challenge/containers.c<k>.audit.json` (c4-challenge-auditor), needed when there are findings:

```json
{"round": 1, "verdicts": [
  {"finding": "F1", "verdict": "CONFIRMED", "severity": "major", "reason": "Source and brief agree."}
]}
```

`decisions/challenge.c<k>.json` (c4-architect, in the next container pass): a decisions file with
one disposition per finding the audit CONFIRMED as critical or major, `review`
`challenge/containers.c<k>.json`.

Challenge round `k` follows container pass `k`. A CONFIRMED critical or major finding sends the
run back to CONTAINERS for pass `k+1`, whose audit rounds are `2k+1` and `2k+2`; otherwise the
run goes to COMPONENTS. A pass whose `model/context.json` and `model/containers.json` are
unchanged from those challenged is not audited again and goes to COMPONENTS; any edit is audited
in rounds `2k+1` and `2k+2` and challenged again within the cap. A pass that ACCEPTED or PARTIAL a
finding but left the design unchanged does not pass the gate. There are at most two challenge rounds, so at most three
container passes.

## Review rounds

Each container pass and each integration check gets at most two rounds. After round 1's decisions, a round
2 review of every target is required when any critical or major finding was ACCEPTED or
PARTIAL; otherwise the stage is complete. Round 2's decisions close the stage regardless.
Components get one audit each, closed by its decisions file when it has findings.
