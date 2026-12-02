# Report rejected records

Proves `dsa_selection_contract.md` CC-8 T-3 (B-3, EDGE-1, EDGE-7) and T-4 (EDGE-7).

## Sub-features

- `t03` an entry with no name, or no id; an out-of-vocabulary kind; a problem with no definition; a library with no ecosystem; coverage across all four record kinds.
- `t03-nested-types` (`tests/test_build_nested_types.py`, B-3, EDGE-1) a non-string alias or assumption, or a class's operations in the wrong shape, gives `malformed_field:<field>` with its edges, and the build publishes.
- `t04` a class with no label cascading to problems, entries and libraries; a concept left with no problem getting its own pattern.

## How to get to it (user POV)

`dsa.py build` on a catalogue copy with one recorded change; read `rejection_report.json` in the published folder.

## Driving it with pytest

Preconditions: Doctor exits 0.

- **T-3.** Run `"$PY" -m pytest -c "$T/pytest.ini" "$T/tests" -q -k "t03 and not test_build_nested_types"`. Expected result: the T-3 row of the run's `expectations.tsv`.
- **T-3-nested-types.** The same command with `-k "t03 and test_build_nested_types"`. Expected result: the T-3-nested-types row.
- **T-4.** Run the same command with `-k t04`. Expected result: the T-4 row.

## Gotchas

- A class's operations live under `vocab.operations.<class id>`, not on the class record. A class's report edges name problem ids, which a split pattern id starts with.
- T-4's guard variant is applied in a later unit.
