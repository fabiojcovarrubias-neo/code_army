# Abort and republish

Proves `dsa_selection_contract.md` CC-8 T-5 (EDGE-4, EDGE-5) and T-6 (EDGE-5).

## Sub-features

- `t05` unparseable and absent catalogues, dangling references, duplicate ids: exit 1 with the root byte-identical; a `rejected` name with no record does not abort.
- `t06` same-catalogue rebuild leaves the folder unchanged; A, B, A leaves `current` on A; a tampered stored table exits 1.

## How to get to it (user POV)

`dsa.py build` against a root already holding a snapshot; compare the whole tree before and after.

## Driving it with pytest

Preconditions: Doctor exits 0.

- **T-5.** Run `"$PY" -m pytest -c "$T/pytest.ini" "$T/tests" -q -k t05`. Expected result: the T-5 row of the run's `expectations.tsv`.
- **T-6.** Run the same command with `-k t06`. Expected result: the T-6 row.

## Gotchas

- Roots are copied from the session's real build, so these tests never rebuild it.
