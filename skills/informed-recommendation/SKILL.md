---
name: informed-recommendation
description: >
  Use when the user wants the best next course of action for the current session: whether the
  session has drifted from its objective, what to do to get back on track, or what the most
  logical next step is, decided by independent evaluator-auditor subagent pairs and reported in
  150 words or less. Use for "informed recommendation", "are we drifting", "what should we do
  next", "is this session still on track", or "check the session and recommend".
hooks:
  UserPromptSubmit:
    - hooks:
        - type: command
          command: '{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/informed-recommendation/scripts/ir_run.py" hook'
          timeout: 30
  PreToolUse:
    - matcher: "Edit|Write|MultiEdit|NotebookEdit|Bash|PowerShell"
      hooks:
        - type: command
          command: '{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/informed-recommendation/scripts/ir_run.py" hook'
          timeout: 30
---

# Informed recommendation

Judge the current session against its objective and give the user the best course of action.
You coordinate; the `ir-evaluator` and `ir-auditor` subagents do the judging. Never judge the
drift or pick the recommendation yourself.

`IR` below means `{{CODE_ARMY_PYTHON}} -I "{{CLAUDE_DIR}}/skills/informed-recommendation/scripts/ir_run.py"`.
Run every `IR` command from the project root, the folder the session started in, through
Bash: `IR` finds this session's run by the `CLAUDE_CODE_SESSION_ID` that Claude Code sets
there. Each session has its own run, so several sessions can use this skill in one folder.

## The gate

The hooks act only on this session's run. They deny every Edit, Write, MultiEdit and
NotebookEdit outside `.informed_recommendation/` until the run is closed. Do not
change project files by any other means (Bash, PowerShell, scripts) while a run is open. A
denied call is the gate working: finish the flow, never work around it.

## Pairs

A pair is one task done by `ir-evaluator` and checked by `ir-auditor`:

1. Start a fresh `ir-evaluator` with `TASK: <task>`, `RUN_DIR: <run dir>` and, for a revision,
   `AUDIT: <last audit file>`. It writes `<run dir>/<task>.md`.
2. Start a fresh `ir-auditor` with `TASK`, `RUN_DIR` and `ROUND: <n>`. It writes
   `<run dir>/<task>_audit_<n>.md`, ending `VERDICT: PASS` or `VERDICT: REVISE`.
3. On `REVISE`, go back to step 1 with that audit. Stop at `PASS` or after round 3. At round 3
   carry each open critical or major finding into the report as one short caveat.

Give the agents only these lines, never your own view of the session. Tasks are defined in
`references/tasks.md`; the agents read it.

## Flow

1. `IR init`, adding `--objective "<text>"` when the user stated the objective with the
   invocation. Then, as a separate Bash call (a hook records this session's transcript path on
   the call after `init`), `IR digest`; it writes `<run dir>/session_digest.md` from this session's transcript.
2. Run the `drift` pair.
   - If `drift.md` says `OBJECTIVE: UNCLEAR`, ask the user its question with AskUserQuestion,
     record the answer with `IR objective "<answer>"`, and run the `drift` pair again.
3. If `drift.md` says `DRIFT: CRITICAL_OR_MAJOR`:
   1. Run the `correction` pair.
   2. Write the report from `drift.md` and `correction.md`: the drift, the issues it caused,
      and the recommended course of action. Record it with `IR report <file> --branch drift`.
   3. Show the report to the user word for word, ask whether they approve the course of
      action, and end your turn. Do not ask with AskUserQuestion: the gate opens only on the
      user's next message.
   4. On the user's reply, close the run and act:

      | The user | Close with | Then |
      |---|---|---|
      | approves | `IR close --outcome approved` | execute the course of action |
      | gives another plan | `IR close --outcome other_plan` | execute their plan |
      | does neither | `IR close --outcome wait` | wait for their instructions |

4. If `drift.md` says `DRIFT: NONE_MAJOR`:
   1. Run the `next_step` pair.
   2. If `next_step.md` says `CONFIDENCE: UNCERTAIN`, run the `research` pair, then the
      `reasoning` pair.
   3. Write the report from the last of those files: the situation and your recommendation.
      Record it with `IR report <file> --branch advice`, which closes the run, and show it to the
      user word for word. Nothing is executed on this branch.

## The report

At most 150 words, conceptual: what is happening and why it matters, not file-by-file detail.
Write it to `<run dir>/report_draft.md`; the gate denies a draft anywhere else. `IR report`
refuses a longer one; shorten it and record it again.

## Executing a course of action

Plan it with `/writing-plans`, answer questions about the codebase's structure with
`/graphify`, and write or change code with `/master-coder-ICAA`.

## Commands

| Command | Does |
|---|---|
| `IR init [--objective T] [--replace]` | starts a run; `--replace` abandons an active one |
| `IR digest` | writes `session_digest.md` from this session's transcript |
| `IR objective "<text>"` | records the objective the user confirmed |
| `IR report <file> --branch drift\|advice` | records the report (≤150 words) |
| `IR close --outcome approved\|other_plan\|wait` | closes a drift run after the user replied |
| `IR status` | prints the run's state |

A refused command prints `refused: <reason>` and exits 1. Fix the cause; never edit run files
by hand to get past it.
