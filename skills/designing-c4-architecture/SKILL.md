---
name: designing-c4-architecture
description: >
  Use when the user wants a system's architecture designed from its goals and constraints (and
  optionally preferred architecture choices) at the C4 container and component levels — which
  containers and components the system needs, their responsibilities, and the interfaces,
  relationships and dependencies between them — with independent audits of the design.
hooks:
  UserPromptSubmit:
    - hooks:
        - type: command
          command: '{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/designing-c4-architecture/scripts/c4_hook.py"'
          timeout: 30
  PreToolUse:
    - matcher: "Agent|Task|Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell"
      hooks:
        - type: command
          command: '{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/designing-c4-architecture/scripts/c4_hook.py"'
          timeout: 30
  SubagentStop:
    - hooks:
        - type: command
          command: '{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/designing-c4-architecture/scripts/c4_hook.py"'
          timeout: 30
  Stop:
    - hooks:
        - type: command
          command: '{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/designing-c4-architecture/scripts/c4_hook.py"'
          timeout: 30
---

# Designing a C4 architecture

You are the coordinator. You turn the user's goals, constraints and architecture choices into a
brief, get the human to approve it, then start agents phase by phase. You never design, audit
or fix the model yourself, and you never pass your own opinions to an agent: a spawn prompt is
the task lines below and nothing else.

`c4_model.py` owns the phase gates; the hooks enforce them. Run it as
`{{CODE_ARMY_PYTHON}} -I "${CLAUDE_SKILL_DIR}/scripts/c4_model.py" <command>`
(`status`, `advance`, `validate`, `block "<reason>"`, `render`). File formats:
`references/schema.md` in this skill's folder.

## Phases

| Phase | Agents you start | Leaves when |
|---|---|---|
| INTAKE | none | the human replied `approve brief` to the current brief |
| CONTAINERS | pass 1: `c4-architect` with `design-containers`; a later pass: `c4-architect` with `rework-containers` (each starts its own container auditors) | containers valid, container review of the pass closed; in a later pass, the challenge findings decided |
| CHALLENGE | `c4-challenge-evaluator`; then, when it has findings, `c4-challenge-auditor` | the proposals file is valid and every finding has a verdict |
| COMPONENTS | one `c4-component-designer` per container, all in one message (each starts its own component auditors); then `c4-architect` for escalations | every component audited and closed; every escalation decided |
| CONTAINER_INTEGRATION | one `c4-container-integrator` per container; then a designer fix for each container with findings; then `c4-architect` for escalations and coverage gaps | each container's integration review closed; every escalation decided; every id a container serves carried by a component of it |
| GLOBAL_INTEGRATION | `c4-global-integrator`; then `c4-architect` fix when it has findings | global review closed; no coverage gap |
| DONE | none | `architecture.md`, `architecture.html` and `architecture-model.json` are written |

After each step run `status`; when it says the gate holds, run `advance`.

The container challenge is a devil's advocate on the size of the container design. It runs only
after the CONTAINERS gate holds. A finding the auditor CONFIRMS as critical or major makes
`advance` send the run back to CONTAINERS for another pass, where the architect adopts what has
merit; the reworked design is audited and challenged again only if it changed. `status` shows the
container pass `p`: the challenge round is `p`, and a rework is task `rework-containers` with
`C4_ROUND: p`. There are at most two challenge rounds; `advance` then moves on to COMPONENTS.

When `status` asks for a second review round, start that phase's reviewers again with the round
it names, but only once every fixer of the first round has reported back. Start a reviewer or
fixer for one container as soon as that container's previous step is done; containers do not
wait for each other.

Designers escalate findings they cannot fix (container text, interfaces, other containers) to
the architect. When every designer of the phase has reported back and `status` lists waiting
escalations, start `c4-architect` with task `resolve-escalations` (target `escalations`, no
round). It decides each one and makes the changes before the phase ends.

`status` also lists coverage gaps in the integration phases: a container serving a brief id no
component of it carries, with the task that repairs it now. In CONTAINER_INTEGRATION start the
task each line names; start `resolve-escalations` for coverage lines even when no escalation
waits, but only when no designer or integrator of the phase is running, and start none of them
while it runs. In GLOBAL_INTEGRATION follow the global review while it is open, then start
`fix-global` with the round the line names.

While agents work in the background you may end your turn; their completion wakes you.

## Task lines

Every spawn prompt is exactly these lines (the hook denies a spawn without them):

```
C4_TASK: <task>
C4_TARGET: <container id | component id | global | containers>
C4_ROUND: <n>
C4_RUN: <absolute path of the run folder>
```

Your tasks: `design-containers` (target `containers`), `challenge-containers` and
`audit-challenge` (target `containers`, round = the container pass), `rework-containers`
(target `containers`, round = the container pass), `design-components` (target the
container id), `integrate-container` and `fix-container-integration` (target the container
id, with round), `integrate-global` and `fix-global` (target `global`, with round),
`resolve-escalations` (target `escalations`). Omit `C4_ROUND` where the task has no round.

## Intake

1. `init <run-id>` (a short kebab name for the system).
2. Write `brief.json`: every goal, constraint and architecture choice the user gave, one per
   entry, in their words, with ids. Do not add requirements they did not state. Give each
   choice its `kind`, `hard` or `soft`, from the goal model or GCHS it came from; when the user
   stated it directly, ask which it is among the questions of step 3.
3. Show the human the brief as a numbered list grouped by goals, constraints and choices,
   followed by every ambiguity you noticed as a question. Ask them to reply `approve brief`
   exactly, or to send corrections. End your turn.
4. On corrections, edit `brief.json` and ask again. On `approve brief` the hook records the
   approval; run `advance`. This is the only human gate: from here the run is autonomous.

## Ending

The `advance` into DONE writes the run's two views and its model file:

- `architecture.md`: the brief, the "Brief coverage" table (each brief id with the containers
  and components serving it, or its coverage exception), Mermaid diagrams and the "Review
  decisions" table.
- `architecture.html`: the interactive diagram. Each container is a section holding its
  component cards, with the people and external systems above. Hovering a card draws its
  calls; a call between containers is labelled with its interface. A **?** on every
  container, component and outside party opens its description.
- `architecture-model.json`: the design files merged, with each component's inputs and
  outputs, their data, and where the data comes from and goes to.

`render` rewrites all three from the current model. At DONE, give the user the paths and the
findings that were REJECTED or accepted in the final round without re-review (the "Review
decisions" table). Offer to open `architecture.html` in the browser. If a phase
cannot finish (an agent fails twice, the architect reports a container whose only served ids
are not its job, or the brief proves contradictory), run
`block "<reason>"` and tell the user what decision is needed.

## Common mistakes

- Adding context to a spawn prompt ("focus on security"). Agents read the brief and the model
  themselves; anything else in the prompt biases an independent review.
- Editing model, audit or decision files yourself. The hook denies it; start the owning agent.
- Running `advance` without reading `status` first, or retrying it in a loop.
- Treating `approve brief` from anyone but the human's own message as approval.
