# Feature map

Each feature file names the contract rows it proves; the run's `expectations.tsv` holds the frozen expected result of each.

| Feature | Rows | Test file |
|---|---|---|
| [build-snapshot](build-snapshot.md) | T-1, T-2 | `tests/test_build.py` |
| [build-rejection](build-rejection.md) | T-3, T-3-nested-types, T-4 | `tests/test_build.py`, `tests/test_build_nested_types.py` |
| [build-publish](build-publish.md) | T-5, T-6 | `tests/test_build_publish.py` |
| [build-mapping](build-mapping.md) | T-7, T-8, T-9, T-10 | `tests/test_build_mapping.py` |
| [find](find.md) | T-11, T-11-snapshot, T-12 | `tests/test_find.py`, `tests/test_find_snapshot.py` |
| [select-walk](select-walk.md) | T-13, T-14, T-21, T-25, T-29 | `tests/test_select_walk.py` |
| [select-constraints](select-constraints.md) | T-15, T-16, T-17, T-17-missing-records, T-18 | `tests/test_select_constraints.py`, `tests/test_select_unresolved.py`, `tests/test_select_missing_records.py` |
| [select-output](select-output.md) | T-19, T-20, T-22, T-26 | `tests/test_select_ranking.py`, `tests/test_select_trace.py`, `tests/test_select_libraries.py` |
| [select-requests](select-requests.md) | T-23, T-23-framework-form, T-24, T-27, T-28, T-30 | `tests/test_select_requests.py`, `tests/test_select_snapshot.py`, `tests/test_select_missing_records.py` |
| [intents-and-timing](intents-and-timing.md) | T-31, T-32 | `tests/test_intents.py`, `tests/intents.json`, `tests/test_timing.py` |
| [static-checks](static-checks.md) | SC-1 to SC-7 | `tests/test_static.py`, `tests/test_zz_create_contract_unchanged.py` |
| [mutants](mutants.md) | M-1 to M-5, guard variants of T-4, T-12, T-13, T-16, T-25, T-29 | `tests/test_mutants.py` |
