# Static checks

Proves `dsa_selection_contract.md` CC-8 SC-1 (B-10, B-4), SC-2 (TRD-1), SC-3 (TRD-3), SC-5 (B-11), SC-6 (CC-1, B-8) and SC-7 (EDGE-5).

## Sub-features

- `test_sc1_` the skill names `find`, `select`, the venv interpreter, `requirements.txt` and `build`, tells the agent to choose patterns, add denials and report a gap without calling `select`; a default-root build serves a bare `find`.
- `test_sc2_` each script at the tool's top level is at most 500 lines.
- `test_sc3_` `git check-ignore` matches a snapshot path and the venv; requirements are pinned with `==`.
- SC-4 (this work touched only allowed paths of its source repository) is not shipped: it read that repository's history, which an installed copy does not have.
- `test_sc5_` the bundled create-contract rules in `create_contract_scripts/` keep their pinned SHA-256 values before and after the tool runs; no `__pycache__` appears beside them.
- `test_sc6_` `select` succeeds under a root with writes denied and changes no watched tree; no script imports an LLM, HTTP or graph-database client.
- `test_sc7_` `snapshot_store.publish` replaces `current` with `os.replace` and never writes it directly.

## How to get to it (user POV)

These read files or run git and `dsa.py`; there is no other surface. Code in `tests/test_static.py` and `tests/test_zz_create_contract_unchanged.py`.

## Driving it with pytest

Preconditions: Doctor exits 0.

- **SC-1.** Run `"$PY" -m pytest -c "$T/pytest.ini" "$T/tests" -q -k test_sc1_`. Expected result: the SC-1 row of the run's `expectations.tsv`.
- **SC-2, SC-3, SC-5 to SC-7.** The same command with `-k test_sc2_`, `-k test_sc3_`, `-k test_sc5_` through `-k test_sc7_`. Expected result: each claim's row.

## Gotchas

- SC-5's module name makes it run last in the owning suite, which is what makes it "after the suite"; alone, it drives the commands itself.
- SC-6 enforces read-only with an NTFS deny entry through `icacls` on Windows, or by clearing write mode bits elsewhere, removed afterwards, and first shows that writes are refused. "No file written" means equal path, mtime and hash over the root, the inputs, the working and temp folder and a fresh copy of the scripts with the catalogue and the pinned rules.
