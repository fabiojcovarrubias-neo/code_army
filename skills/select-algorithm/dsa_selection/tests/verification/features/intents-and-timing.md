# Intents and timing

Proves `dsa_selection_contract.md` CC-8 T-31 (B-12, TRD-1) and T-32 (TRD-1).

## Sub-features

- `t31` each intent in `tests/intents.json` matches through `find` and `select`, under an audit hook that ends the process on any socket or process-start event.
- `t32` on the real catalogue, the slowest of three `build` runs is at most 60 s and of three `select` runs at most 2 s.

## How to get to it (user POV)

`dsa.py find --text <text>` and `dsa.py select --request <file>`, then read `outcome`, `hits`, `eligible`, `ineligible_nearest` and the exit code. `dsa.py build` for timing.

## Driving it with pytest

Preconditions: Doctor exits 0.

- **T-31.** Run `"$PY" -m pytest -c "$T/pytest.ini" "$T/tests" -q -k t31`. Expected result: the T-31 row of the run's `expectations.tsv`.
- **T-32.** The same command with `-k t32`. Expected result: the T-32 row.

## Gotchas

- Inner loops may leave T-32 out with `-k "not timing"`, which matches `test_timing.py`. The owning suite and `-k t32` still run it, and those are the only runs that count for the claim.
- T-32 measures wall-clock time including interpreter start, so a heavily loaded machine can fail it; re-run alone before calling it a product failure.
- `dijkstra-kept` reaches its pattern only through the definition word `parent`, which is what fails if `find` stops reading definitions.
