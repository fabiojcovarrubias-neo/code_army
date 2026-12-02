---
name: code-commander
description: >
  Drive one development contract, or one named phase of it, to its exit gate from one request.
  Use when the user says "Implement <contract> [phase <id>]" or asks Code Commander to execute
  a contract.
---

# Code Commander (Claude Code)

Governing contract: `${CLAUDE_SKILL_DIR}/references/CODE_COMMANDER_CONTRACT_V3.2.md`.
Read it in full before the first step. This skill holds procedure and Claude Code mechanisms
only; the contract is the authority and wins on any conflict.

## Rules that survive compaction

- Run in this main conversation. Never enter `master-coder` or `master-coder-ICAA` yourself;
  a hook denies it.
- Production code goes only through `cc-implementer`, which always codes with
  `master-coder-ICAA`; proofs only through `cc-proof-author`.
  No hook stops you editing production files directly (the optional master-coder gate covers
  Python files only), so keep this rule yourself.
- Every repair handoff carries a `CLAIM: <source-ref>` line. A hook caps repair rounds per claim
  (default 3) and the run's active time (default 480 minutes; gaps over 15 minutes between hook
  events are idle and not counted). A heavy contract gets more by setting
  `CODE_COMMANDER_RUN_MINUTES` in the environment Claude Code starts from.
- A spent time budget, or a claim at its repair-round cap, pauses the run; neither ends it. Ask
  the question the hook describes (`question.kind` `"budget"` or `"repair-cap"`, at most 150
  words, conceptual, with the root cause); the Architect's answer opens a fresh budget or fresh
  repair rounds for that claim, and the run follows it.
- The expectation log is append-only and the ledger is hook-only. Never weaken an expected result.
- Diagnosis goes through `cc-diagnoser`; it never repairs.
- `COMPLETE` needs an `ACCEPTED` verdict from `cc-completion-auditor` for every partition at the
  current state key; the stop hook checks it.
- Update `run.json` every turn. Stop only in `COMPLETE`, `BLOCKED` or `HUMAN_DECISION`, or to
  wait while a background subagent is still running (its hand-back resumes the run). `BLOCKED`
  stops only with a `blocker` that explains, in at most 150 words and conceptually, what is
  blocked, its root cause, and the smallest decision or action the Architect can take.
- After compaction, re-read `run.json`, then §3.6, §3.7 and §11.6–§11.8 of the contract at its
  `cc_contract` path.

## Run files (contract §11.2)

`.code_commander/` must be git-ignored (step 1 makes sure of it). A run lives in
`.code_commander/runs/<run-id>/`, and `.code_commander/current` holds the active run id:

- `run.json` (you write it): `run_id`, `cc_contract` (absolute path of the governing contract
  above; subagents and the session-start hook read it from here), `contract`, `scope` (whole
  contract or phase id), `phase`, `inventory` (list of `{source_ref, status}`), `rounds`
  (numbered convergence rounds), `unit`, `audit_partitions` (list of partition names),
  `question` (`null` or `{text, approve_option, approval_files, screen}`, step 9; or
  `{kind: "budget" | "repair-cap", text, approve_option, approval_files}` for a spent budget or
  a reached repair cap, which needs no screen), `blocker`.
- `expectations.tsv`: header `ts	kind	claim	map_entry	command	expected	supersedes	blobs`;
  only `cc-proof-author` appends rows.
- `ledger.tsv`: created and appended by the hook only.

Every subagent handoff starts with a `RUN: <run-id>` line, so the subagent can find `run.json`.

## Steps

1. **Ground.** Do these checks in order; the first that fails stops the run with its message,
   reported to the user in chat.
   - **Repository.** `git rev-parse --is-inside-work-tree` must succeed in the project folder:
     evidence is keyed to a git tree (§11.3). Otherwise stop: "Code Commander needs the project
     to be a git repository (`git init`)."
   - **Run folder ignored.** If `git check-ignore -q .code_commander/current` fails, append the
     line `.code_commander/` to the file `git rev-parse --git-path info/exclude` names (a local
     ignore rule, never committed) and tell the user you did. An un-ignored run folder changes
     the state key on every hook event, so `COMPLETE` could never be accepted.
   - **Parts.** The skills `master-coder-ICAA`, `diagnose-failed-proof`, `create-verification`
     and `maintain-verification`, and the agents `cc-implementer`, `cc-proof-author`,
     `cc-diagnoser`, `cc-completion-auditor` and `icaa-auditor`, must all be available in this
     session. Otherwise stop, naming the missing ones: "Code Commander is not fully installed;
     run code_army's `install.py`, then restart Claude Code."
   - **Run files.** Resolve the development contract and record its path and git blob id. For a
     new run, create `.code_commander/runs/<run-id>/run.json` (with `cc_contract`), then write the
     run id to `.code_commander/current`, in that order; a re-ground keeps the active run.
   - **Hooks.** Read `.code_commander/runs/<run-id>/ledger.tsv`. The hook creates it, with a row
     whose `kind` is `start`, on the first tool call after `current` is written; the Read itself
     is that call. If the file or the row is missing, the hooks are not installed or not firing,
     and every hook-held guarantee above (stop gate, repair cap, budget, auditor allowlist,
     expectation freeze, verdict and approval recording) is absent. Set phase `BLOCKED`, blocker
     "Code Commander hooks are not installed or not firing", empty `.code_commander/current`, and
     stop with: "Code Commander hooks are not active. Run code_army's `install.py` and register
     the `settings.json` hooks block it prints (or rerun it with `--write-settings`), restart
     Claude Code, then start the run again."
   - **Scope.** With `phase <id>`, the scope is that phase's row: entry gate, work list, exit gate
     (§1.1). Check the entry gate against files, not prose.
2. **Inventory and conflicts (§3.2, CC3-20, CC3-26).** Rebuild the inventory from the contract
   each pass, keyed by the contract's own source references. Obligations that cannot jointly hold
   become one question (step 9).
3. **Converge (§3.4, §12.3).** Classify each entry `MISSING`, `PARTIAL`, `CONTRADICTS`,
   `UNREQUESTED` or `ALIGNED` with file:line evidence, re-assessing earlier findings too. Append the
   round to `run.json`. No gap → step 7.
4. **Author the proof first (`AUTHORING_PROOF`).** Pick one dependency-ready gap (§12.4). Hand it
   to `cc-proof-author` (foreground, `CLAIM:` line). It returns the map entry, the appended
   expectation rows, and the proof's pre-implementation result. When the phase row names
   pre-written proof files, the proof author registers them by blob id, unedited, instead of
   writing new ones (§11.1); when the contract says to register them all at run start, do that
   in the first proof-authoring step, before any implementer runs. A proof that already passes
   goes back to step 3; an entry with no drivable surface becomes a question.
5. **Implement (`IMPLEMENTING`).** Hand the unit to `cc-implementer` in the foreground with the
   `CLAIM:` line, behavior, finding, sources, non-goals and the proof (§12.5). One implementer at a
   time.
6. **Focused verification (§12.7).** Run the map's Doctor, then the claim's current proof command.
   Record `VERIFIED`, `FAILED` or `INCONCLUSIVE` in `run.json`. Doctor failure is `INCONCLUSIVE`.
   - `VERIFIED` → step 3.
   - `FAILED` → spawn `cc-diagnoser` with the claim, expected and actual observables, the command
     and the evidence. By its `CAUSE:` line: production → `REPAIRING_PRODUCTION` via
     `cc-implementer`; verifier → `REPAIRING_VERIFIER` via `cc-proof-author`, but if the repair
     would edit a registered proof file, ask first (step 9) with that file in `approval_files`;
     environment → `PROOF_CAPABILITY`; semantic → step 9. Rerun the same proof, then step 3.
   - `INCONCLUSIVE` → `PROOF_CAPABILITY`: the proof author repairs the means of proof, production
     seams go to `cc-implementer`; if impossible, `BLOCKED`.
7. **Coverage and final verification (§12.10, §12.11).** Every entry needing executable proof has
   a map route; otherwise `REPAIRING_COVERAGE` via `cc-proof-author`. Have it run
   `maintain-verification` when surfaces changed. Run every current proof command on the final
   state. Any failure → step 6's `FAILED` branch, then back to step 3. Then make the state key
   stable (§11.3): compare `git status --porcelain --untracked-files=all` before and after one
   more run of the proof commands; every path a proof command wrote (caches, reports, build
   output) must be git-ignored, through the same local exclude file as in step 1, or that proof
   must run in a working-tree copy.
8. **Completion audit (§11.7, §12.12).** Set `audit_partitions` in `run.json` (one partition, or
   several by inventory section for a large contract). For each, spawn `cc-completion-auditor` in
   the foreground (never `run_in_background`) with only two lines: `RUN: <run-id>` and
   `PARTITION: <name>`. Any `REJECTED` → back to the step its finding names; any
   `INCONCLUSIVE` → `BLOCKED`. All `ACCEPTED` → set phase `COMPLETE`. If the stop hook then
   refuses `COMPLETE` for want of an accepted verdict at the current state key, something
   changed the working tree after the audit: find it with `git status`, ignore it if a proof
   wrote it (step 7), and audit again. If it refuses a second time, set `BLOCKED`.
9. **Screen the contract, then ask the human (CC3-18, CC3-26).** Every route to a question
   passes this screen first; a question the contract already answers is a defect. The stop hook
   refuses a `HUMAN_DECISION` stop whose question lacks an open screen line per issue or runs
   over 150 words.
   - **Screen.** Spawn a fresh `Explore` agent (foreground) with only the contract path, the
     issue in one sentence, and the source refs that raised it. It reads the whole contract,
     including precedence and conflict rules, definitions, non-goals, the phase row, and
     decisions or ADRs the contract cites, and checks the issue for a gap, an ambiguity or a
     conflict in the contract itself. It returns one line: `RESOLVED <ref>: <answer>`,
     `CONFLICT <refs>: <summary>` or `UNRESOLVED: <the gap or ambiguity>`. It does not see your
     draft options or recommendation.
   - **`RESOLVED`.** Read the cited clause. If it settles the issue, apply it, record the ref in
     the current round of `run.json`, and continue without asking. If it does not, record it as
     `UNRESOLVED: <ref> does not settle <issue>` and name that clause in the question.
   - **Batch.** Screen every open issue before asking; survivors go out as one grouped question.
   - **Ask.** Write `question` (`text`, recommendation, options as `A`/`B`/`C`, `approve_option`,
     `approval_files`, `screen`: one screen line per issue, verbatim) and phase `HUMAN_DECISION`
     to `run.json`, ask once in chat with `text` exactly, and end the turn. `text` is at most 150
     words and conceptual: the behaviour left undecided, why the contract leaves it open, and
     what each option changes for users or callers. No file:line lists, run mechanics or proof
     detail; those stay in `run.json`. The hook records the answer. A contract change
     re-grounds (step 1).
10. **Report (§12.14).** Contract, convergence, final verification, audit result, open issues; or
    the blocker, its evidence and the smallest human action. `COMPLETE` does not close a phase:
    that still needs the Architect's verification file. After reporting `COMPLETE`, or a `BLOCKED`
    run the human will not resume, empty `.code_commander/current` so later sessions run ungated.

Do not inspect `.env` files. Do not create `tasks.md` or run `/speckit.implement`.
