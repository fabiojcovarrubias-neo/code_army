# Select: hard constraints and what stays unresolved

Proves `dsa_selection_contract.md` CC-8 T-15 and T-16 (B-5), T-17 (EDGE-6) and T-18 (B-6).

## Sub-features

- `t15` each constraint rejects on contradicting data and names itself; a candidate failing two lists both; a bound with a class alias resolves; `loc_budget` caps at 500.
- `t16` a recorded non-concrete kind or class, and only lower-bound or incomplete costs, reject; an `agent_control` algorithm stays a candidate.
- `t17` missing or wrong-typed data stays a candidate with that constraint unresolved, including wrong-typed ratings, cost case and model, `distributed_model`, `python_binding` and `assessment`.
- `t17-missing-records` (`tests/test_select_missing_records.py`) empty `modes` under `modes_required`, and an offered record whose `library` cannot be listed, which is `library_record` unresolved and absent from `implementations`.
- `t18` a free-text precondition is always unresolved.

## How to get to it (user POV)

`dsa.py select --request <file> --catalogue <file> --snapshot-root <folder>` after `dsa.py build`, then read `eligible`, `ineligible_nearest` and `unresolved`.

## Driving it with pytest

Preconditions: Doctor exits 0.

- **T-15.** Run `"$PY" -m pytest -c "$T/pytest.ini" "$T/tests" -q -k t15`. Expected result: the T-15 row of the run's `expectations.tsv`.
- **T-16, T-17, T-17-missing-records, T-18.** The same command with `-k t16`, `-k "t17 and not test_select_missing_records"`, `-k "t17 and test_select_missing_records"`, `-k t18`. Expected result: each claim's row.

## Gotchas

- T-16 is a guard row: its wrong variant, reading `concept_type` for `kind`, is applied in the mutant unit. T-17 is M-3's killer.
- Every T-17 bound is one the record would fail if `_cost_ok` ran, so an unresolved result cannot come from the bound being met.
- A `characteristics` value that is not a mapping is reported by the builder and never reaches the selector, so it is not a T-17 case.
- A copied concept is asserted published exactly as written (`select_support.built_copy`), so a change the builder dropped fails the fixture.
