# ADR-CC-ICAA-ONLY-IMPLEMENTATION — Code Commander codes only through master-coder-ICAA

Status: ACCEPTED
Authority effect: Architect directive, 2026-11-20: every coding task of Code Commander is done by `master-coder-ICAA`. Supersedes the 2026-10-20 rule that the ICAA clone is never used by Code Commander, and the 2026-11-10 opt-in by a `SKILL: master-coder-ICAA` handoff line.

## Context

`CODE_COMMANDER_CONTRACT_V3.2.md` §3.5 and §11.1 name `master-coder` as the only production implementation path. Since 2026-11-10, a handoff could opt into `master-coder-ICAA` instead, so a run used whichever Skill the coordinator chose. The Code Commander hook barred the coordinator from `master-coder` only, not from the clone.

## Decision

In Claude Code, every Code Commander coding unit goes through `master-coder-ICAA`. `cc-implementer` enters it for every unit and never enters plain `master-coder`. The coordinating session enters neither. Cursor keeps `master-coder`, because the clone exists only as a Claude Code Skill.

## Consequences

- Contract v3.2 is amended in its header, §3.5 and §11.1 with a Claude Code binding. Elsewhere in the contract, `master-coder` means `master-coder-ICAA` on that host.
- The Code Commander hook denies the coordinator both coding Skills and denies `cc-implementer` plain `master-coder` during a run.
- Acceptance-test changes logged by this decision:
  - in `tests/unit/test_master_coder_icaa_skill.py`, `test_code_commander_never_names_icaa` becomes `test_code_commander_routes_production_code_only_through_icaa`, and `test_description_limits_use_to_explicit_request_outside_code_commander` becomes `test_description_names_both_routes_into_the_skill`;
  - in `tests/unit/test_code_commander_claude_hook.py`, the coordinator test covers both Skills, `test_implementer_may_enter_master_coder` becomes `test_implementer_may_enter_master_coder_icaa`, and a denial test is added for plain `master-coder`.
  - `test_master_coder_never_names_icaa` is unchanged: `master-coder` stays independent of its clone.
- Each unit now runs ICAA's per-segment and cumulative audits instead of one end-of-work review, so it starts more auditor agents.
