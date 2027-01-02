# Measuring script for the start of a mutant's process: paused 29 December 2026

Never run. No figure exists. Commands: `mutant_start.py capture`, then `mutant_start.py replay <HH:MM>`, then `summary.py`,
all with the project's venv Python. It uses processor 5 (`PROCESSOR`); no processor is assigned now.

## Audit findings: OPEN (corrected in the files, but the corrections were not checked)

1. Critical: the mutants were never switched on, because a mutant's id holds a hash of the file's absolute path.
   Correction: `id_in_the_copy` in `mutant_start.py`. Only the text change of the id was tried.
2. Major: a missing result counted as equal. Correction: `missing` in `summary.py`.
3. Major: the exit code was never compared with the recorded run. Correction: `judged_as_recorded` in `summary.py`.

The second audit was stopped before it answered. Before any figure counts: finish that audit, and check by hand that the first
replayed mutant fails like its recorded log.

Minor, open: one line in `summary.py` is too long; the stop time is compared as text; `capture` has no stop time; `summary.py`
fails if a process ended before its tests were collected; output is discarded where Gremlins reads it; the limit is 120 s, not 52 s.

## Next in the agreed order

The measurement, then the fix for a coverage pre-scan cut short by a time limit (not started; only the idea is approved:
a marker file written by `ptm_kill_guard.py`, and the runner refuses a session that leaves one).
