---
name: master-coder-ICAA
description: >
  Standalone clone of master-coder that reviews production code with incremental and
  cumulative adversarial audits (ICAA) instead of an end-of-work review. Classifies work as
  LOCAL_MODIFICATION, MATERIAL_REDESIGN, or NEW_MODULE; sizes the run before coding; and
  prevents worker self-certification. Use only when the user names master-coder-ICAA,
  or through cc-implementer, which enters it for every Code Commander unit.
---

# Provenance and scope

Independent clone of the `master-coder` Skill (not part of this repository). It may diverge
from `master-coder`; neither one updates the other. The only intended difference is the review
method in `${CLAUDE_SKILL_DIR}/references/icaa-review.md`.

"The contract" in this Skill and its references is the bundled
`${CLAUDE_SKILL_DIR}/references/MASTER_CODER_SKILL_CONTRACT_v1.8.md`; its edition note at the top
says which clauses apply. The review method's research basis is
`${CLAUDE_SKILL_DIR}/references/incremental_cumulative_adversarial_auditing_research.md`.

Inside a Code Commander run this Skill is the only coding Skill: `cc-implementer` enters it for
every unit and never enters `master-coder`. The coordinating session never enters either.

This Skill needs no hook. If the optional master-coder gate from this repository is installed,
entering this Skill opens it.

# Intent

Use this Skill when the user names it for production code that is created or materially changed.

This Skill does not replace other Skills, or the review and acceptance that decide a merge.

# 1. Classify and size the work

Choose the minimum truthful mode (contract §6.1–6.3):
- LOCAL_MODIFICATION
- MATERIAL_REDESIGN
- NEW_MODULE

The initial classification is provisional. Reclassify the realized diff
before completion.

Before writing code, estimate the run's size and choose its review shape with
`${CLAUDE_SKILL_DIR}/references/icaa-review.md` §1.

# 2. LOCAL_MODIFICATION

Use the smallest correct change that leaves each touched function with one responsibility.
Do not introduce architecture ceremony unless the work actually escalates.
A touched function that combines checks which fail for different reasons, nests one such check inside another, or defines one as a nested function or lambda is not finished.

Load `${CLAUDE_SKILL_DIR}/references/local-modification.md` before editing and apply its steps before finishing.

# 3. MATERIAL_REDESIGN

Ground governing behavior and current ownership.
Create the design delta / Module Design Certificate (contract §13).
Use independent design/review only when it adds value.
Run the Structural Gate (contract §17) before expanding implementation.

Load `${CLAUDE_SKILL_DIR}/references/material-redesign.md`.

# 4. NEW_MODULE

Ground behavior, callers, ownership, non-ownership, dependencies, mutation,
side effects, and compatibility.
Create the minimum sufficient certificate (contract §13) and structural skeleton.
Use multi-candidate design when uncertainty warrants it.
Run the Structural Gate (contract §17) before substantial bodies.

Load `${CLAUDE_SKILL_DIR}/references/new-module.md`.

# 5. Compose other Skills

Use relevant project Skills whenever useful.
A composed Skill may own its specialized procedure.
It may not override protected semantics, approved architecture, this Skill's
classification, one-writer discipline, or whoever accepts the merge.

# 6. Review and verify

Review the work with `${CLAUDE_SKILL_DIR}/references/icaa-review.md`, in every mode. It is the
only review; there is no additional end-of-work review.

Run repository-owned deterministic checks and tests required by the active mode.
Do not claim evidence that was not re-derived from the current repository state.

- Audits use the inspection-only `icaa-auditor` subagent; its findings are advisory input
  and never authorize escalation or merge. In every audit brief, give it these two absolute
  paths: `${CLAUDE_SKILL_DIR}/references/icaa-review.md` and
  `${CLAUDE_SKILL_DIR}/references/MASTER_CODER_SKILL_CONTRACT_v1.8.md`.
- If no `icaa-auditor` subagent is installed, stop with `BLOCKED` and say so. Do not substitute
  another reviewer: the audit must be inspection-only.
- After each edit, run the repository's configured linter on the touched files yourself (for
  Python, ruff at the version the repository pins, if any); this is the contract §6.1 lint step,
  not completion evidence. If the optional master-coder gate is installed, it also reports a
  ruff result after each `.py` edit made through Write or Edit.

# 7. Reclassify realized diff

If the realized work is more architectural than planned, escalate (contract §21) and complete
the missing design workflow before claiming completion.

# 8. Finish truthfully

Valid outcomes (contract §23.1):
- VERIFIED_LOCAL
- READY_FOR_PR_REVIEW: local checks re-derive clean, the review ran, and the branch is pushed or
  ready to push; review outside this run is still pending.
- BLOCKED
- INCOMPLETE
- FAILED

Report minor findings and recorded design risks with the outcome.

If another writer changed the branch during the run (for example, the remote branch advanced with
commits this run did not push), stop editing, never force-push, and end the run as
`WRITER_COLLISION`, reporting the local and remote heads (contract §10.4).

External semantic/merge acceptance may remain pending when local work finishes.
