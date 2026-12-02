# Select: requests, snapshots and the imported rules

Proves `dsa_selection_contract.md` CC-8 T-23 (B-19, EDGE-10), T-24 (CC-2), T-27 (EDGE-3), T-28 (EDGE-5) and T-30 (CC-10).

## Sub-features

- `t23` each EDGE-10 condition gives `request_error`, exit 2, naming it.
- `t23-framework-form` (`tests/test_select_missing_records.py`) `framework` given as text gives `request_error`, exit 2, with condition `malformed_field`.
- `t24` a framework component gives `not_selected`, exit 0, before any other rule and with no snapshot.
- `t27` missing snapshot, stale catalogue including whitespace, unreadable catalogue; no file changes.
- `t28` `--snapshot` wins over `current`, and the trace names the one used.
- `t30` an empty scripts folder gives `rules_unavailable` after every other outcome; `find` still works.

## How to get to it (user POV)

`dsa.py select --request <file> --catalogue <file> --snapshot-root <folder> [--snapshot <folder>]`, then read `outcome` and the exit code.

## Driving it with pytest

Preconditions: Doctor exits 0.

- **T-23.** Run `"$PY" -m pytest -c "$T/pytest.ini" "$T/tests" -q -k "t23 and not test_select_missing_records"`. Expected result: the T-23 row of the run's `expectations.tsv`.
- **T-23-framework-form.** The same command with `-k "t23 and test_select_missing_records"`. Expected result: the T-23-framework-form row.
- **T-24, T-27, T-28, T-30.** The same command with `-k t24`, `-k t27`, `-k t28`, `-k t30`. Expected result: each claim's row.

## Gotchas

- Absent `weights`, an unknown characteristic name and the top-three share check are deliberately not asserted; the contract leaves them open.
- T-27 and T-28 need no start-state or timing machinery: `build_support.tree` compares every byte. T-30 sets `CREATE_CONTRACT_SCRIPTS` for one child process.
