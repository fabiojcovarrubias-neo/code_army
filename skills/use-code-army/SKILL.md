---
name: use-code-army
description: >
  Use when a human wants to go from a system architecture idea to a C4 container and component
  design in one run: their intent captured by interview first, then the architecture designed
  from it. Use for "use code army", "take my idea all the way to an architecture", "interview
  me and then design the containers and components", or when a finished
  capturing-architecture-intent run should be handed to designing-c4-architecture.
hooks:
  PreToolUse:
    - matcher: "Skill"
      hooks:
        - type: command
          command: '{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/use-code-army/scripts/code_army_hook.py"'
          timeout: 30
---

# Using code army

You call two skills, in order: `capturing-architecture-intent` interviews the human and writes
their goals, constraints and architecture choices; `designing-c4-architecture` designs the
containers and components from them. Each runs exactly as written, with its own phases, agents,
hooks and rules. You add nothing to them and change nothing in them.

This skill's only hook keeps the order: it refuses to load `designing-c4-architecture` until the
interview run is DONE.

## Run

1. **Interview.** Load `capturing-architecture-intent` with the Skill tool and run it to DONE
   with a short run id (`lowercase-with-hyphens`), or the one the human names. When it says
   "Then stop", give its report and go on to step 2 in the same turn.
2. **Design.** Load `designing-c4-architecture` with the Skill tool and run it to DONE with the
   same run id. At its intake, write `brief.json` from the goals, constraints and architecture
   choices in the interview's `.specs/architecture/<run-id>/architecture_design_gchs.md`, then
   follow its intake as written: the human approves the brief.
3. **Report** the interview's folder and its three files, and the design's `architecture.md`,
   `architecture.html` and `architecture-model.json` with its review decisions.

## Red flags

| Thought | Reality |
|---|---|
| "The interview said stop at DONE, so I'm finished." | Under this skill, DONE starts the design. |
| "I'll read a skill's SKILL.md instead of loading it." | Its hooks would never register. Load it with the Skill tool. |
| "I'll add or change a hook so one of the skills works better here." | Each skill's hooks belong to that skill. Never add, change or work around them. |
| "I'll start the design while the interview is still running." | The hook refuses it. Finish the interview first. |
