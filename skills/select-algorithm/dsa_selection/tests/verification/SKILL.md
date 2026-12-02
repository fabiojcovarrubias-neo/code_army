---
name: verify-dsa-selection
description: Verify the DSA selection tool (dsa_selection_contract.md, CC-8 T-n rows) by running its `build`, `find` and `select` commands as subprocesses through pytest in the tool's own venv. Reach for it when proving or re-checking a T-n row in a Code Commander run. Lives inside the tool's folder, so it is not loaded as a skill of its own.
---

# Verify the DSA selection tool

The surface is one command line, `dsa.py`, driven only as a subprocess by `tests/conftest.py:run`. There is no server. `T` is the tool folder (the select-algorithm skill's `dsa_selection/`) and `PY` its venv interpreter: `"$T/.venv/bin/python"`, or `"$T/.venv/Scripts/python.exe"` on Windows. Set both at the start of every command.

## Launch

`"$PY" -m pip install -q -r "$T/requirements.txt"` exits 0. If the venv is absent, first run `python3.12 -m venv "$T/.venv"` (Windows: `py -3.12 -m venv "$T/.venv"`).

## Doctor

Read-only; exits 0 when the venv imports the three packages and the bundled catalogue and rules exist:

`"$PY" -c "import pyarrow, duckdb, pytest, pathlib, sys; t = pathlib.Path(sys.argv[1]); sys.exit(0 if (t / 'catalogue' / 'algorithms.json').is_file() and (t / 'create_contract_scripts' / 'encyclopedia.py').is_file() else 1)" "$T"`

## Drive

One command per contract row, listed in `features/README.md`. Always pass `-c "$T/pytest.ini"` and the explicit path, so no `pytest.ini` or `conftest.py` of an enclosing project applies (CC-10). On Windows, if the system temp folder is deep, set `DSA_TEST_TEMP` to a short folder for the mutant copies.

## Evidence

pytest stdout and exit code of the Drive command. Tests use temporary snapshot roots under pytest's basetemp, which keeps the last three sessions; the real `snapshot/` folder is never touched. Proof standard: each test runs a command and asserts its printed result or published files. Expected values come from the contract or from counting the raw catalogue JSON.

Save a proof transcript to `.code_commander/runs/<run id>/evidence/<row>.txt` (git-ignored). Cleanup never touches that folder.

## Cleanup

`"$PY" -c "import shutil, sys; shutil.rmtree(sys.argv[1] + '/.pytest_cache', ignore_errors=True)" "$T"` exits 0. It removes the pytest cache only. The venv, any `snapshot/` folder and the evidence folder stay.
