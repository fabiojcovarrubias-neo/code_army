# ICAA review

The review method of master-coder-ICAA. It replaces master-coder's end-of-work review
(the contract, `references/MASTER_CODER_SKILL_CONTRACT_v1.8.md`: §20 code-quality verification,
§17.3 certificate-drift comparison); it is not run in addition to it.

SOURCE_OF_TRUTH: the design decisions recorded in this file, based on
`references/incremental_cumulative_adversarial_auditing_research.md` §3, §7.
Mechanical obligations stay with SKILL.md §6 (the repository's configured linter, owning suite,
contract §6.1 inspection, contract §21 reclassification). Any review that runs after this one,
such as a pull-request review, is unchanged.

Paths in this file are relative to the skill folder.

## Parameters

| Parameter | Value |
|---|---|
| `SMALL_RUN_MAX_LINES` | 100 |
| `RUN_MAX_LINES` | 500 |
| `FILE_MAX_LINES` | 500 |
| `MAX_CODING_CHECKPOINTS` | 4 |
| `SMALL_RUN_MAX_AUDIT_ROUNDS` | 10 |

A line is a production line added or removed in the diff from the run's base (`git diff --numstat`),
excluding `tests/`, docs and fixtures.

## 1. Size the run before writing code

1. Estimate the run's production lines and record the estimate.
2. Above `RUN_MAX_LINES`: split the work into separate runs of at most `RUN_MAX_LINES` each
   and plan only the first one now.
3. At most `SMALL_RUN_MAX_LINES`: use the small-run review (§3).
4. Otherwise: use the checkpoint review (§4).

Compare the estimate with the realized diff at every checkpoint and before finishing.
A small run whose realized diff passes `SMALL_RUN_MAX_LINES` switches to the checkpoint review;
its current state becomes CP(0). The switch is one-way. A run whose realized diff passes
`RUN_MAX_LINES` stops expanding, finishes `INCOMPLETE`, and names the remainder as the next run.

A run `lt-author` enters is reviewed as a tests-first run (§2): the small-run review whatever its
size, never switching, since a checkpoint closes a complete obligation, which a stub cannot, and
only §3 never reports a fix made after the last audit as audited. Its stub lines still count
against `RUN_MAX_LINES`. If an auditor denies the scope, the run finishes `BLOCKED` with the
denial as an open finding; it never falls back to the checkpoint review.

## 2. What an audit looks for

Each audit is one fresh `icaa-auditor` subagent call (§4 step 4 names the one exception). Its
rubric is master-coder's review rubric: contract §9.7 and §20, §6.1 one-responsibility, and §17.3
certificate drift where a certificate or design delta exists. Give the auditor the absolute paths
of this file and of the contract (SKILL.md §6 names both), the diff text of the segment, the
governing clauses and obligations, and `git status`. Never give it the implementer's narrative or
the verdict of an earlier audit.

Only critical and major findings are fixed.

- **Critical:** breaks a contract, invariant or correct behaviour (namespace ownership,
  security, data loss, an ungrounded user-facing claim).
- **Major:** violates a binding master-coder obligation (contract §6.1 one-responsibility, a §20 item
  with an architectural consequence, certificate or mode drift, missing intent
  documentation), a test that does not prove its claimed behaviour, or a touched file longer
  than `FILE_MAX_LINES`.
- **Minor:** no architectural or behavioural consequence. Report it at completion; never fix
  it inside the review.

A finding blocks only when it names the file and symbol and either quotes the clause it breaks
or cites a failing test or analyzer diagnostic. A finding without a location is recorded as a
design risk and reported. The worker never lowers an auditor's severity; it may dispute a
finding only with evidence.

**Tests-first scope.** The brief of a run `lt-author` enters names `LT_RUN` (a deploy-testing-forces
run folder) and `TREE` (the absolute root of the audited work tree). Before grading, confirm all
of these; if any fails, report "tests-first scope denied" with the failed check as a critical
finding and grade nothing more (the run finishes `BLOCKED`, §1). A brief without `LT_RUN` is not
a tests-first run: grade the full rubric, with no denial.
- `LT_RUN` is `<TREE>/.lean_tests/<run_id>`, and its `state.json` has that `run_id`, phase `WRITE`
  and `project` equal to `TREE` (slashes normalized), and every file of the diff exists under
  `TREE` with the diff's post-image text;
- every stub file (each seam `path` of the accepted evaluation `state.json` names) is stub-only:
  each function or method the diff adds or changes passes `_is_stub_body`, and each class
  `_is_stub_class`, the stub rule of the deploy-testing-forces gate (the installed
  `{{CLAUDE_DIR}}/skills/testing-forces/scripts/tf_code_checks.py`); every default
  value is a literal or a name; at module level the diff adds only docstrings, imports,
  `if TYPE_CHECKING:` blocks of imports and `__all__`. Conftests, test files and their support
  modules are graded below but never stub-checked: the root conftest's Hypothesis profile is
  required module-level code.

In a confirmed tests-first run, grade every file of the diff (stubs, root conftest, tests) on this
rubric, with one split. A test that no implementation satisfying the spec `state.json` names
(`spec`, relative to `project` unless absolute) can pass is critical: setup it cannot reach, an input the spec
rules out, an assertion the spec contradicts. Whether a test is strong enough (a passing cheat, a
lost clause, a boundary, redundancy, or any other strength obligation of the lean-tests schema)
is never a finding here: the deploy-testing-forces gate and its batched `lt-auditor` audit own it.

A file over `FILE_MAX_LINES` is fixed by writing it more efficiently, never by splitting a
cohesive unit for the count: a line limit is an inspection signal, and worsening the design to
meet it is itself a major finding. If that is impossible, stop with `BLOCKED` and report the
file. An existing file already over the limit that the run edits without growing is reported as
pre-existing and is not rewritten: rewriting it would change code outside the run's scope.

Fixes follow SKILL.md: no added scope, no speculative fallback, RED test first for a behaviour
finding. Escalation through contract §21 takes precedence over the review.

## 3. Small-run review

1. Write the whole change.
2. Audit the diff from the base; fix its critical and major findings.
3. Repeat until an audit returns no critical or major finding, at most
   `SMALL_RUN_MAX_AUDIT_ROUNDS` audits.
4. If the last permitted audit still returns a critical or major finding, the outcome is
   `INCOMPLETE`; fixes made after it are not reported as audited.

## 4. Checkpoint review

CP(0) is the base the run starts from: the accepted skeleton or design delta, or the current
state when a run switches in. A coding checkpoint CP(k) closes a semantic unit: at least one
complete obligation with its tests. Plan at most `MAX_CODING_CHECKPOINTS` coding checkpoints
of roughly equal size.

A segment is the diff between two checkpoints. Each segment is audited exactly once:

| At | Local segment | Cumulative segment |
|---|---|---|
| CP(1) | CP(0)→CP(1) | the same segment: one audit |
| CP(k), k ≥ 2 | CP(k-1)→CP(k) | CP(0)→CP(k) |
| CP(n+1) | CP(n)→CP(n+1) | CP(0)→CP(n+1) |

At each coding checkpoint CP(k):

1. Record the checkpoint (§5) and run the repository's configured linter and the checkpoint's
   tests.
2. Reclassify the diff from CP(0) (SKILL.md §7). Escalation is sticky; follow §18 of the
   contract and reopen the checkpoints whose symbols the new design changes.
3. Audit the local segment; fix its critical and major findings.
4. Audit the cumulative segment, which now contains those fixes; fix its findings.
   If the host can send a follow-up message to a finished subagent, continue the same auditor,
   so the cumulative audit continues the local one. Otherwise start a fresh auditor and give it
   the local audit's findings list, without its verdict, as context.
5. Code the next part. The fixes from step 4 fall inside the next segments and are audited there.

After the last coding checkpoint CP(n), if its cumulative audit led to fixes, record CP(n+1)
with only those fixes. Audit CP(n)→CP(n+1) and then CP(0)→CP(n+1) with a fresh auditor, fix
the last critical and major findings, and finish. No segment is audited twice.

## 5. Recording a checkpoint

Record a tree id of the whole working tree without a commit, a ref or the stash. This needs a
git work tree with at least one commit and a POSIX shell (Git Bash on Windows). `<scratchpad>` is
any temporary folder outside the repository.

```bash
index="<scratchpad>/icaa.index"
GIT_INDEX_FILE="$index" git read-tree HEAD &&
  GIT_INDEX_FILE="$index" git add -A &&
  GIT_INDEX_FILE="$index" git write-tree
```

The diff of a segment is `git diff <tree-a> <tree-b>`. After each audit, recompute the tree id;
a change means an auditor wrote, which is a protocol anomaly to report. Keep findings in the
session scratchpad; never commit them and never cite them as completion evidence.
