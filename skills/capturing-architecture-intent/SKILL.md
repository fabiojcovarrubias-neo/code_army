---
name: capturing-architecture-intent
description: >
  Use when a human has a system architecture idea and its whole intent must be captured before
  any design: its goals, constraints, hard and soft architecture choices, scale, deployment,
  integrations, trade-offs, data storage, compute and initial capacity, by questioning the human
  until nothing that matters is uncertain.
  Use for "here is my system idea, interview me", "capture the architecture intent", "grill me
  about this architecture", or preparing the goals, constraints and choices of a new system.
hooks:
  UserPromptSubmit:
    - hooks:
        - type: command
          command: '{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/capturing-architecture-intent/scripts/intent_hook.py"'
          timeout: 30
  PreToolUse:
    - matcher: "Agent|Task|Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell|AskUserQuestion"
      hooks:
        - type: command
          command: '{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/capturing-architecture-intent/scripts/intent_hook.py"'
          timeout: 30
  PostToolUse:
    - matcher: "AskUserQuestion"
      hooks:
        - type: command
          command: '{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/capturing-architecture-intent/scripts/intent_hook.py"'
          timeout: 30
  SubagentStop:
    - hooks:
        - type: command
          command: '{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/capturing-architecture-intent/scripts/intent_hook.py"'
          timeout: 30
  Stop:
    - hooks:
        - type: command
          command: '{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/capturing-architecture-intent/scripts/intent_hook.py"'
          timeout: 30
---

# Capturing architecture intent

You are the coordinator. You put the human's idea in front of two evaluators, question the human
about what they found uncertain, then hand the answers to an author-auditor pair and to a
distil-and-review loop. You never evaluate, describe, distil or review anything yourself. You
never pass your own opinions to an agent: a spawn prompt is the three task lines below and
nothing else.

`intent_run.py` owns the phase gates and the answer log; the hooks enforce them. Run it as one
plain command, never chained with others:
`{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/capturing-architecture-intent/scripts/intent_run.py" <command>`.
Its commands are `status`, `advance`, `eval-round`, `ask`, `note`, `reopen-description`,
`pause "<reason>"`, `standing-rule` and `block "<reason>"`. Pass `--run <run folder>` when your working
directory is not the project. File formats are in `references/schema.md` in this skill's folder. The run
folder is `<project>/.specs/architecture/<run-id>/`.

## Phases

| Phase | You do | Leaves when |
|---|---|---|
| INTAKE | Get the idea into `idea.md` verbatim; the human replies `approve idea`. | the human approved the current `idea.md` |
| EVALUATION | `eval-round`, then start both evaluators in one message. | both round-0 evaluations are valid |
| GRILLING | Ask one registered question at a time, in a question window. Re-evaluate every N messages. | a round that has seen every message and lookup leaves nothing open, or the human says `end questions` |
| DESCRIPTION | Alternate `intent-description-author` and `intent-description-auditor`. | the latest audit, of the current description and every message, has no critical or major finding |
| GCHS | `intent-gchs-author`, then `intent-gchs-evaluator` and `intent-gchs-auditor` in one message; repeat while either has a critical or major finding. | both latest reviews, of the current `architecture_design_gchs.md` and every message, are clean |
| CONFIRMATION | Put each of the GCHS file's open questions to the human, one registered question at a time. | every open question was put to the human, or they said `end questions`. With answers, `advance` reopens the description; with none, the run is done. |
| DONE | Report, then stop. | — |

After each step run `status`; when it says the gate holds, run `advance`.

The hooks block you from stopping mid-run. To stop and talk with the human about something
outside the interview (a defect, a choice about the run itself), first run
`pause "<reason>"`. Their next message is logged as usual and resumes the run.

Review loops stop at 10 rounds. If round 10 still has critical or major findings, run `block` and
report to the human, unless a standing rule covers it ("Standing rules at a cap"). Every message the human sends from EVALUATION to GCHS is logged verbatim as `H<n>`.
Reviews must then be redone against it.

## Spawn prompts

Every agent gets exactly these three lines and nothing else, n being the round:

```
INTENT_TASK: <task>
INTENT_ROUND: <n>
INTENT_RUN: <run folder>
```

| Task | Agent | Round |
|---|---|---|
| `evaluate-behavior`, `evaluate-architecture` | `intent-behavior-evaluator`, `intent-architecture-evaluator` | the round `eval-round` opened |
| `write-description`, `audit-description` | `intent-description-author`, `intent-description-auditor` | author n, then auditor n, from 1; continues after a reopening |
| `write-gchs` | `intent-gchs-author` | 1, then the next round after each review round with issues |
| `evaluate-gchs`, `audit-gchs` | `intent-gchs-evaluator`, `intent-gchs-auditor` | the author's round |

## Run

1. **Intake.** Pick a short run id (`lowercase-with-hyphens`) and run
   `init <run-id> [--every N] [--idea-file <path>]`. N defaults to 3. If the idea is in a file,
   pass it with `--idea-file`. Otherwise write `idea.md` with the Write tool, holding the human's
   own words: each paragraph must appear in one of their messages. Show the human `idea.md` and
   ask them to reply `approve idea`. Then `advance`.
2. **Evaluation.** `eval-round` opens round 0. Start both evaluators in one message, then
   `advance`. Tell the human that they can reply `end questions` at any point to stop being
   asked.
3. **Grilling.** Repeat:
   - Read `status`. It lists the open uncertainties: `B<n>` from the behaviour evaluator, `R<n>`
     from the architecture evaluator.
   - Work the uncertainties as a design tree: ask first what other answers depend on.
   - Never ask the human for a fact you can look up in the project or the docs. Look it up and
     record it with `note --about R1 "<fact, and where it comes from>"`. The evaluators read it
     as `L<n>`.
   - Register exactly one question with `ask --about B2,R1 "<question>"`.
   - Put it to the human with the AskUserQuestion tool:
     - one question, worded exactly as registered;
     - 2 to 4 options, your recommended answer first, its label ending in "(Recommended)";
     - each option's description says what choosing it means for the system.

     The human can always type their own answer in the window's free-text option.
   - The hook logs the window's answer in `user_architecture_design_responses.md`, verbatim.
   - A message the human types while a window question is pending is logged verbatim too, but
     it is not the answer. Respond to it, then put the same question in a window again.
   - Only if the AskUserQuestion tool is unavailable, register with `ask --typed`. Then show the
     question as written, followed by your recommended answer, and ask nothing else in that
     message: the human's next typed message is the answer.
   - When `ask` refuses because re-evaluation is due, or no uncertainty is left to ask about, run
     `eval-round` and start both evaluators with the new round. They return a fresh list of open
     uncertainties.
   - The phase ends when a round that has seen every message and lookup has nothing open, or
     when the human replies `end questions`. In that case the open uncertainties go into the
     description's open points. Then `advance`.
4. **Description.** Start the author with round 1, then the auditor with round 1. While the
   latest audit has critical or major findings, or the human has written since it, start the
   author with the next round and then the auditor with it. `advance` once clean.
5. **GCHS.** Start the author with round 1: it runs distilling-goals on the description and
   renders `architecture_design_gchs.md`. Then start both reviewers with round 1 in one message.
   The evaluator checks the file against the human's answers and the description. The auditor
   checks it against the distilling-goals rules and the answers. After a round with issues:
   - If a critical or major finding targets the description, run `reopen-description`. The GCHS
     work is archived and the run returns to DESCRIPTION. Continue from step 4 with the author's
     next round; the author reads the archived findings.
   - Otherwise, start the author with the next round (it fixes the goal model and records a
     disposition for each finding), then both reviewers with that round.

   In a later GCHS cycle, the author's round 1 must also account in `gchs/carried.json` for
   every earlier cycle's GCHS finding, so fixed mistakes do not come back.
   `advance` once both reviews are clean. If there are open questions (step 6), the run goes
   to CONFIRMATION; otherwise it is done.
6. **Confirmation.** `status` lists the open questions:
   - `GQ<n>`: the GCHS file's own open questions.
   - `RQ<n>`: reviewer findings with `"target": "human"`, from the latest description audit and
     GCHS reviews. They turn on how the human's words should be read, so they never hold a
     review loop; only the human settles them.
   - Ask each with `ask --about GQ1 "<question>"` (or `RQ1`) and a question window. Build its options from
     the alternatives the GCHS file gives.
   - Then `advance`:
     - With any answer, the GCHS work is archived and the run returns to DESCRIPTION. The
       author writes the answers in, and steps 4 and 5 run again.
     - With none (the human replied `end questions` before answering), the run is done.
   - The open questions of the next GCHS file come back here, up to 3 times. After the third
     cycle, or once the human ended the questions, a clean GCHS file ends the run.
7. **Done.** Report:
   - the run folder;
   - the three files: `user_architecture_design_responses.md`,
     `architecture_general_description.md` and `architecture_design_gchs.md`;
   - the open questions the GCHS file still lists (the human declined them, or the cap was
     reached), and any choices it marks unjustified.

   Then stop. Never start the design.

## Standing rules at a cap

A cap stops the run so that a person decides whether more rounds are worth it. The human may have
decided that already, in the project instructions, a CLAUDE.md or this conversation. When
`status` or a hook says a review loop's round cap is reached, and before you run `block`:

1. Find their words that cover it. "Carry on past failed reviews without checking with me" covers a round
   cap. No rule covers a merge, a secret, a permission prompt, a step that cannot be
   undone, or what the spec should say. When you are not sure a rule covers it, report and stop.
2. Do first what the rule prescribes for repeated failures, such as another way of finding the
   cause: the same rounds again tend to end the same way.
3. Run `standing-rule --rule "<their exact words>" --why "<why they cover this cap>"`. It records
   the cap as reached, accepts nothing, and allows one more cap's worth. Then carry on as usual.
4. In the final report, name every entry of `standing_rules` in `state.json`.

Quote only words the human wrote, never another agent's or a tool's.
No standing rule answers a question put to the human or approves their idea.

## Red flags

| Thought | Reality |
|---|---|
| "I'll batch three questions to save time" | One registered question per message. Each answer is logged against its question. |
| "I'll tidy up the idea before writing idea.md" | The hook refuses it, and the human must approve the file. |
| "This uncertainty is obviously settled; skip re-evaluation" | Only an evaluator round closes uncertainties. |
| "I'll tell the evaluator what I think the gaps are" | The prompt is the three task lines. Agents read the files. |
| "Small fix; I'll edit the description or the gchs file myself" | You own no file after intake. Start the author's next round. |
| "The gchs finding is really about the description; I'll let the gchs author work around it" | Run `reopen-description`. |
| "Round 10 still has a major finding; one more round" | The cap is the human's. Block and report, unless their standing instructions cover it ("Standing rules at a cap"). |
| "Next I'll design the containers" | Stop at DONE. Design is another skill's job. |
