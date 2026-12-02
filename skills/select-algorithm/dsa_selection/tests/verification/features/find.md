# Find patterns by words

Proves `dsa_selection_contract.md` CC-8 T-11 (B-4) and T-12 (B-9).

## Sub-features

- `t11` word rule, ranking by distinct words then id, hit payload, whole-word match, stop words, split-pattern names, pattern aliases.
- `t11-snapshot` (`tests/test_find_snapshot.py`, EDGE-3) no snapshot gives `snapshot_error` exit 2, not a gap; a differing catalogue hash answers with a stale warning naming both; an unreadable catalogue answers with a staleness-unknown warning; `--snapshot` wins over `current`.
- `t12` text with no word in any pattern gives a knowledge gap with no hits.

## How to get to it (user POV)

`dsa.py find --text "<words>" --catalogue <file> --snapshot-root <folder>` after `dsa.py build`, then read the printed JSON and the exit code.

## Driving it with pytest

Preconditions: Doctor exits 0.

- **T-11.** Run `"$PY" -m pytest -c "$T/pytest.ini" "$T/tests" -q -k "t11 and not test_find_snapshot"`. Expected result: the T-11 row of the run's `expectations.tsv`.
- **T-11-snapshot.** The same command with `-k "t11 and test_find_snapshot"`. Expected result: the T-11-snapshot row.
- **T-12.** The same command with `-k t12`. Expected result: the T-12 row.

## Gotchas

- T-12 is a guard row: its wrong variant, `find` returning all patterns on no match, is applied in the mutant unit.
- The hit keys `id`, `definition`, `class`, `operations` and `assumption_terms` are this proof's reading of CC-2's words, since CC-12 leaves output key names open.
- The `test_find_snapshot.py` proofs are guards, written after `find` existed; their wrong variants were run on temp copies of the tool and each failed. `--snapshot` is given a folder path.
- `graph_paths` has no `vocab.operations` entry, so operation aliases are proved on `ds_dictionary`.
