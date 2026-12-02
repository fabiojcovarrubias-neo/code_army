# Mutants and guard variants

Proves `dsa_selection_contract.md` CC-8 Mutant review M-1 to M-5, and the wrong variants of the guard rows T-4, T-12, T-13, T-16, T-25 and T-29. T-29's guard column is empty; its variant is `dsa_selection_plan.md` Task 35's.

## Sub-features

- `test_m1_` to `test_m5_` one mutant per contract row.
- `test_gvar_libraries` T-4; `test_gvar_find` T-12; `test_gvar_non_support` T-13; `test_gvar_concrete_choice` T-16; `test_gvar_split_id` T-25; `test_gvar_all_rejected` T-29.

## How to get to it (user POV)

Each test copies the tool to a `dm*` folder under the system temp folder (or `DSA_TEST_TEMP`, if set; keep it short on Windows) without the venv, snapshot or caches, applies a `str.replace` inside the named production symbol, runs that row's killing test there with the interpreter running the suite, and deletes the copy. The checkout's production files are never changed. Code in `tests/test_mutants.py`.

## Driving it with pytest

Preconditions: Doctor exits 0.

- **One row.** Run `"$PY" -m pytest -c "$T/pytest.ini" "$T/tests" -q -k <key>`, with the key from the Sub-features list. Expected result: that key's row of the run's `expectations.tsv`.
- **All, with each kill's symbol, patch count and failure message.** Add `-rP` and pass `"$T/tests/test_mutants.py"` as the path.

## Gotchas

- Guard tests carry no row number, because the claims select with `-k t13` and the like.
- A kill needs exit 1, no setup or collection error, the named test failing by assertion, and the patched line reached. A marker file proves the last, written by the patched subprocess. An unpatched copy must first pass the killing tests named from that test module.
- M-5: `logical_hash` receives no manifest and validation recomputes it during the same build, so the mutant holds the clock per process. A build still publishes; two builds differ.
- T-4 guard: the killing test fails at its `published_build` line, because the kept library has no edge and snapshot validation aborts the build with `unconnected_node:software_artifacts`. It does not reach the test's `no_link` report assertion.
- M-4: the filter sits behind `_offers_in_form`, so the mutant replaces this symbol's two calls with unfiltered lists.
