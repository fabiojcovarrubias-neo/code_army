# Build a snapshot

Proves `dsa_selection_contract.md` CC-8 T-1 (B-1, B-18) and T-2 (B-2).

## Sub-features

- `t01` folder name, `current`, eight tables, manifest, concept and class rows, `catalogue_record_json`, `UNKNOWN` columns, unchecked URLs, operations, a changed catalogue moving `current`.
- `t02` equal logical hash across builds, differing timestamps, a changed `summary` changing the hash.

## How to get to it (user POV)

`dsa.py build --catalogue <file> --snapshot-root <folder>` prints one JSON object and exits 0 on publishing.

## Driving it with pytest

Preconditions: Doctor exits 0.

- **T-1.** Run `"$PY" -m pytest -c "$T/pytest.ini" "$T/tests" -q -k t01`. Expected result: the T-1 row of the run's `expectations.tsv`.
- **T-2.** Run the same command with `-k t02`. Expected result: the T-2 row.

## Gotchas

- A broken `build` makes the session fixture `real_root` fail, so its dependents show as ERROR rather than FAILED.
