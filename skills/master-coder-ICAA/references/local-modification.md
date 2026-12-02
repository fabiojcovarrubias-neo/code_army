# LOCAL_MODIFICATION

Procedure for a change whose architectural meaning stays stable.

SOURCE_OF_TRUTH: the contract, `references/MASTER_CODER_SKILL_CONTRACT_v1.8.md`, §6.1 `LOCAL_MODIFICATION` and its local quality obligation (§77.8). Paths are relative to the skill folder.

1. Understand the requested behavior and identify the current owner.
2. Confirm the mode is `LOCAL_MODIFICATION`.
3. Make the smallest valid change.
4. For every function or method whose body the diff adds or changes, apply the contract §6.1 local quality obligation: run the repository's configured linter on the touched files with its configuration and thresholds unchanged (for Python, `ruff check <touched files>` at the version the repository pins, if any; skip this part only when the repository has no linter for the language, and say so), state each touched function's one responsibility, and separate every function that combines independent checks, nests one inside another's control structure, or defines one as a nested function or lambda. A note that it stays combined does not resolve the finding. An unresolved finding ends `INCOMPLETE`.
5. Review the change with `references/icaa-review.md`; run the tests and verification the mode requires.
6. Reclassify the realized diff before completion.

Do not open multi-candidate design, a skeleton, or architecture-review ceremony for this mode; the ICAA review is the only review. Escalate when the realized diff changes ownership, public surface, dependencies, mutation, or side effects. Silent downgrade is prohibited.
