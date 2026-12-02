# MATERIAL_REDESIGN

Procedure for the same component when an important architectural property changes.

SOURCE_OF_TRUTH: the contract, `references/MASTER_CODER_SKILL_CONTRACT_v1.8.md`, §6.2 `MATERIAL_REDESIGN`. Paths are relative to the skill folder.

1. Ground the governing behavior and the current subsystem.
2. Write the design delta: the Module Design Certificate fields (contract §13) that the change affects, and the affected symbols (contract §17.3).
3. Use independent design review only when it adds value.
4. Run the Structural Gate (contract §17) before expanding implementation.
5. Implement and review with `references/icaa-review.md`; the accepted design delta is CP(0).
6. Reclassify the realized diff (contract §21) and verify.

Re-open the affected design boundary. Do not redesign the surrounding system from zero, and do not finish as `LOCAL_MODIFICATION` when the realized diff moved an architectural property.
