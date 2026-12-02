# Select: ranking, trace and library output

Proves `dsa_selection_contract.md` CC-8 T-19 (B-7, TRD-2), T-20 (B-8, TRD-1), T-22 (B-11, CC-2) and T-26 (EDGE-2) with CC-12's CQ-40 cases.

## Sub-features

- `t19` order by score, fewer unresolved, higher simplicity, id; a `None` score last; a failed constraint outranks any score.
- `t20` snapshot, class, pattern; per candidate fit, conditions, complexity, implementations, evidence, source fields; per rejection every reason with its source field; identical bytes on two runs.
- `t22` a component block with every CC-2 field; score and tolerance flag on both sides; nearest ineligible order; verdicts, warnings capped at 4, native lines, rejected libraries.
- `t26` reject-rated and entry-blocked libraries; no usable implementation flagged, and rejected over `loc_budget`; low maturity, substitute and native bindings.

## How to get to it (user POV)

`dsa.py select --request <file> --catalogue <file> --snapshot-root <folder>` after `dsa.py build`, then read the rows of `eligible` and `ineligible_nearest`.

## Driving it with pytest

Preconditions: Doctor exits 0.

- **T-19.** Run `"$PY" -m pytest -c "$T/pytest.ini" "$T/tests" -q -k t19`. Expected result: the T-19 row of the run's `expectations.tsv`.
- **T-20, T-22, T-26.** The same command with `-k t20`, `-k t22`, `-k t26`. Expected result: each claim's row.

## Gotchas

- T-26 is M-4's killer.
- T-22 uses a real problem, because the template's example problem `set-similarity-estimation` is not in the catalogue and would give a gap.
- T-19's and T-26's RED shows as fixture errors, because each module's fixture runs `select` once for all its tests.
