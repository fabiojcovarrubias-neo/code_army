# informed-recommendation tasks

The six tasks a pair can be given, what the `ir-evaluator` writes for each, and what the
`ir-auditor` checks. Paths are relative to `RUN_DIR`.

Every run folder holds `state.json` (its `objective` is the one the user stated or confirmed,
or `null`; with `objective_assumed` true it is only the likeliest reading: judge it against the
user's words like any other claim) and
`session_digest.md`: the session's user messages, the user's answers to
questions and plan approvals, assistant text, tool calls and tool errors, as numbered entries
`[n]`. Cite evidence as `[n]` with a short quote. Claims about
code or files are checked against the repository itself (read-only: `git status`, `git diff`,
`git log`, reading files), never taken from the digest alone.

## Severity

| Severity | A drift is this severe when |
|---|---|
| critical | the objective was abandoned or blocked; an instruction or constraint the user gave was broken; or the drift damaged code, architecture or data in a way that must be undone |
| major | substantial effort or a change went to something the objective does not need (scope creep, a side quest, rework of something unasked), or the deviation will cost rework later |
| minor | a short detour with no lasting effect |

## drift → `drift.md`

1. State the session's objective. Use `state.json`'s `objective` when it is set; otherwise
   derive it from the user's own messages, the latest ones weighing most when the user changed
   course. It is `CLEAR` when one objective can be stated that the user's words support, and
   `UNCLEAR` when they conflict or say too little; then write the one question that would
   settle it.
2. List every drift: work, a change or a decision that does not serve that objective. Give each
   its severity, its evidence, and any damage it left in the repository.
3. Begin the file with two lines:
   `OBJECTIVE: CLEAR` or `OBJECTIVE: UNCLEAR`, and
   `DRIFT: CRITICAL_OR_MAJOR` (at least one critical or major drift) or `DRIFT: NONE_MAJOR`.
   When the objective is unclear, judge the drifts against the likeliest reading and say so.

**Audit:** the objective is supported by the user's words; no drift is invented (each piece of
evidence exists and says what is claimed); none is missed (read the digest yourself); each
severity follows the table; the damage claimed is in the repository.

## correction → `correction.md`

The course of action that puts the session back on its objective and, where the drift damaged
code or architecture, leaves them clean. Number the steps; tie each to the drift it answers;
name what to keep, what to undo and what to redo. Name every step that discards work as such,
and say how the work can be restored. Add nothing the objective does not need.

Begin the file with one line: `FIX: WITHIN_THE_CONTRACT` or `FIX: CHANGES_CONTRACT_OR_TRADEOFF`.
It is the second when a step changes what a contract requires or the design it sets, or makes a
critical trade-off (it gives up correctness, safety, data or performance the objective or a
contract relies on). Name the contract clause or the trade-off then. When in doubt it is the
second. The size of the fix does not matter, but every step names the test or check that will
confirm it. Mark each step that needs an approval of its own (a merge nobody approved, a
secret, a permission prompt, a step that cannot be undone, such as discarding work that nothing
can restore): it is left out until the user gives it, and the rest must hold without it.

**Audit:** every critical and major drift is answered; each step is concrete and feasible in
this repository; nothing discards work silently; no new scope; the result would meet the
objective; the `FIX` line is true of every step, checked against the contracts themselves, since a
fix within the contract may go ahead without the user; every step that needs its own approval is
marked.

## solution → `solution.md`

Run when `correction.md` changes the contract or makes a critical trade-off, or when it or
`drift.md` has a finding still open after its last round; that finding is in the
`correction_audit_<n>.md` or `drift_audit_<n>.md` with the highest number, which both agents read. Look for the best solution in the relevant official
documentation, relevant recent research publications and recent relevant discussions in
developers' forums, with the sources and the privacy rule of `research` below. It is acceptable
only when it answers the drift and the open findings and weakens neither the design the contract
sets nor the performance.

Begin the file with one line: `SOLUTION: FOUND`, followed by the course of action as in
`correction` and why it keeps the contract and the performance; or `SOLUTION: NOT_FOUND`,
followed by what was searched, the options and what each would weaken, and the question for the
user.

**Audit:** the checks of `correction` and of `research`; a `SOLUTION: FOUND` is checked against
the contract clauses and the performance it claims to keep; a `SOLUTION: NOT_FOUND` missed no
acceptable option its own sources show.

## next_step → `next_step.md`

Where the work stands against the objective, the most logical next course of action and why,
and the alternatives weighed. Begin the file with `CONFIDENCE: CLEAR_AND_RELIABLE` or
`CONFIDENCE: UNCERTAIN`. It is `UNCERTAIN` when the choice rests on facts neither the session
nor the repository settles (a library's behaviour or version, current practice, an external
service) or when two options are close; then list those open questions.

**Audit:** the situation matches the digest and the repository; the recommendation serves the
objective and follows from the situation; a `CLEAR_AND_RELIABLE` verdict does not hide an open
question.

## research → `research.md`

Answer `next_step.md`'s open questions from current sources: official documentation first, then
recent publications, then recent developer forums. For each finding give the source URL, its
date, its kind (official, publication, forum) and what it settles. Prefer the newest source
that applies to the versions this repository pins. Never put the user's name, project or other
personal details in a search or a URL.

**Audit:** spot-check the sources (they exist and say what is claimed); every open question is
answered or marked unanswered; forum claims are not presented as official; the versions match.

## reasoning → `reasoning.md`

Weigh `research.md`'s findings against the situation in `next_step.md` and decide the best
course of action: what to do, why it beats the alternatives, and its risks.

**Audit:** the decision follows from the findings without overstating them; the alternatives
were weighed; it serves the objective.

## Audit file → `<task>_audit_<n>.md`

List findings as critical, major or minor, each with its evidence. Critical: the file is wrong
in a way that would mislead the user's decision. Major: a missing drift, step or question, or a
claim without evidence. Minor: anything else. End with `VERDICT: PASS` when no critical or
major finding is open, otherwise `VERDICT: REVISE`.
