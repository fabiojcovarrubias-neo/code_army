# Map records to the ontology

Proves `dsa_selection_contract.md` CC-8 T-7 (B-13), T-8 (B-14), T-9 (B-15, B-16) and T-10 (B-17, EDGE-9).

## Sub-features

- `t07` concept types, including all five agentic classes.
- `t08` catalogue claims marked unverified, repository fields empty.
- `t09` exact, approximate, streaming and batch splits with literal ids, names and support modes.
- `t10` every concept and artifact connected, own patterns, 23 no-link libraries, `REJECTED` edges, 843 `USES` edges.

## How to get to it (user POV)

`dsa.py build`, then read the Parquet tables in the published folder.

## Driving it with pytest

Preconditions: Doctor exits 0.

- **T-7.** Run `"$PY" -m pytest -c "$T/pytest.ini" "$T/tests" -q -k t07`. Expected result: the T-7 row of the run's `expectations.tsv`.
- **T-8.** The same command with `-k t08`. Expected result: the T-8 row.
- **T-9.** The same command with `-k t09`. Expected result: the T-9 row.
- **T-10.** The same command with `-k t10`. Expected result: the T-10 row.

## Gotchas

- The pins 23 and 843 hold for the unchanged catalogue; a catalogue update means re-measuring them (plan Task 13), through a superseding proof.
