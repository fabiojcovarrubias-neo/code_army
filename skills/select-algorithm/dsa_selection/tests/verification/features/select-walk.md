# Select: the ontology walk

Proves `dsa_selection_contract.md` CC-8 T-13 (B-17, B-5), T-14 (B-6, B-7), T-21 (B-9), T-25 (B-15) and T-29 (CC-2).

## Sub-features

- `t13` a concept reached through a sibling pattern is rejected for non-support, naming a denial if any; one split pattern rejects a concept of the other family; every reached concept lands as candidate or rejected.
- `t14` a guaranteed assumption is satisfied; an unmentioned one is unresolved.
- `t21` an absent problem or pattern id, alone or beside a present one, gives a knowledge gap.
- `t25` a split id, through `problem` or `patterns`, means all its patterns.
- `t29` every reached concept rejected, or a chosen pattern with no concepts, gives a trace with no candidates.

## How to get to it (user POV)

`dsa.py select --request <file> --catalogue <file> --snapshot-root <folder>` after `dsa.py build`, then read the printed JSON and the exit code.

## Driving it with pytest

Preconditions: Doctor exits 0.

- **T-13.** Run `"$PY" -m pytest -c "$T/pytest.ini" "$T/tests" -q -k t13`. Expected result: the T-13 row of the run's `expectations.tsv`.
- **T-14, T-21, T-25, T-29.** The same command with `-k t14`, `-k t21`, `-k t25`, `-k t29`. Expected result: each claim's row.

## Gotchas

- T-13 (per CC-8), T-25 and T-29 are guard rows: their wrong variants are applied in the mutant unit.
- `global-min-cut` is the split id used because each family has a concept the other lacks, so expanding to either first pattern alone fails.
- All key names below the plan's top-level keys are this proof's reading, listed in `tests/select_support.py`.
