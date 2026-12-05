---
name: use-code-army
description: >
  Use when a human wants to go from a system architecture idea to a C4 container and component
  design in one run: their intent captured by interview first, then the architecture designed
  from it. Use for "use code army", "take my idea all the way to an architecture", "interview
  me and then design the containers and components", or when a finished
  capturing-architecture-intent run should be handed to designing-c4-architecture.
---

# Using code army

You chain two skills: `capturing-architecture-intent` interviews the human and distils their
goals, constraints and choices; `designing-c4-architecture` designs the containers and components
from them. You own only the handoff between them. Each skill keeps its own phases, agents, hooks
and rules while it runs; follow it as written, except where this file says otherwise.

The handoff script owns the mapping and the checks. Run it as one plain command:
`{{CODE_ARMY_PYTHON}} -I "${CLAUDE_SKILL_DIR}/scripts/code_army_handoff.py" <command>`, with
`preflight [--capture <run-id>]`, `brief <run-id>` or `check <run-id>`. It writes nothing.

## Why the handoff needs care

| Gap between the skills | How it is closed |
|---|---|
| The design reads only `brief.json` (goals, constraints, choices); the capture ends in a goal model with more in it. | `brief` derives the brief from the capture's checked `gchs/goal_model.json`, never from a `gchs/brief.json` that may be stale. Domain assumptions become constraints marked `[domain assumption: the design relies on it]`. Open questions travel as `open_questions`, with the brief ids they affect. `source` names the capture run and the digests of its goal model and gchs file. |
| The human never approved the brief, only the idea and their answers. | Only the human's own `approve brief` approves it, as designing-c4-architecture requires. The approval binds the brief's digest, so it binds the exact capture output in `source`. |
| Each skill's hooks hold the session while its run is mid-phase. | `preflight` refuses to start while a run of either skill is mid-phase. `brief` refuses a capture that is not DONE. A DONE capture's hooks do nothing, and they keep its folder read-only. |
| A skill's hooks register only when it is loaded with the Skill tool, and stay fixed for the session. | Load both skills with the Skill tool, never by reading their files. This skill declares no hooks of its own, so no hook ever runs twice. |
| A skill's own hooks did not run for the agents it starts (their tool calls and stops, observed on Claude Code 2.1.332); settings, managed-policy and plugin hooks do. | Its gates on agent tool calls and agent stops hold only where such a hook wires them. `preflight` reports, for each skill, whether the user and project settings files do (it reads no managed-policy or plugin hooks). This skill never wires or changes them: that is the skills' owner's decision. It reports the gap instead. |
| Two run folders. | One run id for both: `.specs/architecture/<run-id>/` for the capture, `.c4_design/<run-id>/` for the design. |

## Run

1. **Preflight.** Pick a short run id (`lowercase-with-hyphens`), or take the one the human
   names. Run `preflight --capture <run-id>`. On exit 1, tell the human which run is in the way
   and stop: never block or finish another run yourself. Its last line says where to begin:
   start the capture, resume it, hand it off, or resume the design. Keep its two
   `subagent gates` lines for the report; they never stop the run.
2. **Capture.** Load `capturing-architecture-intent` with the Skill tool and run it with this
   run id until its phase is DONE. When it says "Then stop", give its report and go on to step
   3 in the same turn. You still never design anything yourself.
3. **Handoff.** Run `brief <run-id>`. On exit 1, report the reasons and stop. Load
   `designing-c4-architecture` with the Skill tool. At its intake:
   - Step 1: `init <run-id>`.
   - Step 2: write `.c4_design/<run-id>/brief.json` with the Write tool, holding the `brief`
     output exactly. Do not reword, add or drop anything. Run `check <run-id>`; it must say
     `brief.json is the capture's brief` before you show it.
   - Step 3: show the brief as that skill says. Its ambiguities are the `to settle at intake`
     lines of `check`:
     - `unjustified choice` lines only (a choice marked `[unjustified: confirm]`): ask whether
       to keep it (remove the marker) or drop it. When `check` lists none, there is none to ask
       about.
     - `conjecture` and `open question` lines: no question. The human already declined them at
       capture, or the cap was reached. Say that the design takes those entries as written
       unless they correct them now.

     Ask them to reply `approve brief` exactly, or to send corrections. End your turn.
4. **Corrections.** Edit `brief.json` as they say, never its `source`. Drop an open question
   they answer. Run `check` again: its `differs` line is the record of what intake changed.
   Ask for `approve brief` again.
5. **Design.** After `approve brief`, run designing-c4-architecture to its DONE.
6. **Report:**
   - the capture folder and its three files;
   - the design's `architecture.md`, `architecture.html` and `architecture-model.json`, with its
     review decisions;
   - the output of `check <run-id>`: approval, and what intake changed against the capture;
   - preflight's `subagent gates` lines. For a skill whose gates are not wired, partly wired or
     unknown, say which of its agents' events ran without its hook checks.

## Red flags

| Thought | Reality |
|---|---|
| "The capture already has `gchs/brief.json`; I'll copy that." | It may predate the last fix round, and it drops domain assumptions and open questions. Use `brief`. |
| "The human approved the idea and answered every question, so the brief is approved." | Only their `approve brief` approves it. |
| "I'll re-ask the open questions at intake." | They declined them, or the cap was reached. Show them; take corrections if they offer them. |
| "Another run is mid-phase; I'll block it so we can start." | That run belongs to the human. Report it and stop. |
| "I'll read designing-c4-architecture's SKILL.md instead of loading it." | Its hooks would never register, and no gate would hold, not even in the main session. |
| "The gates aren't wired for subagents; I'll add the hooks to the agent files or settings." | Those belong to the skills. Report the gap; never change them. |
| "The capture said stop at DONE, so I'm finished." | Under this skill, DONE starts the handoff. |
