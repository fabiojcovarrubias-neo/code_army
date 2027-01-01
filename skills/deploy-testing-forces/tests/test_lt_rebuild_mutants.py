"""The mutants of the rebuild's refusals (references/schema.md "Repair one test", the rebuild
paragraph): each removes or weakens one refusal check of `lt_rebuild`, in a copy of the skill,
and must be killed by an assertion failure of the tests it names.

INTENT: Show that every refusal of `rebuild-kept` is discriminated: with the check gone, a named
    test fails on an assertion; with it present, the same tests pass.
OWNS: The mutant table (MUTANTS) and its unpatched control.
INVARIANTS: As test_lt_split_mutants.py, whose copy, patch (patch count 1 inside the symbol, a
    reach file written before the patched statement) and junit reading it reuses: the repository
    is never edited, an unreached patch fails, and only an assertion failure of every killer kills.
EXCLUDES: The checks themselves (lt_rebuild); the tests' assertions (test_lt_rebuild.py).
SOURCE_OF_TRUTH: repository policy (a mutant executes the real seam, names the
    production symbol, records a patch count, fails if the patch is not reached).
"""

from __future__ import annotations

import pytest
from test_lt_split_mutants import SKILL, Mutant, _copy, _patch, _run

T = f"{SKILL}/tests/test_lt_rebuild.py::"
SCRIPT = "lt_rebuild.py"

# Each refusal is told apart by its code (lt_rebuild REBUILD_*): a killer asserts it.
MUTANTS = [
    Mutant("not-done-accepted", SCRIPT, "_phase_errors",
           'return [] if phase == "DONE" else', "return [] if True else",
           (T + "test_a_run_that_is_not_done_is_refused",)),
    Mutant("kept-overwritten", SCRIPT, "_kept_errors",
           "if kept.exists() else []", "if False else []",
           (T + "test_a_run_holding_any_kept_file_or_folder_is_refused[kept-file]",
            T + "test_a_run_holding_any_kept_file_or_folder_is_refused[kept-folder]",
            T + "test_the_original_kept_files_are_never_overwritten")),
    Mutant("missing-record-trusted", SCRIPT, "_red_record",
           "return read_json(path) if path.is_file() else {}",
           'return read_json(path) if path.is_file() else {"outcome": "red", '
           '"digests": red_digests(lean, row["id"])}',
           (T + "test_a_missing_red_record_is_refused",)),
    Mutant("not-red-record-trusted", SCRIPT, "_record_errors",
           'red = _red_record(lean, row).get("outcome") == "red"',
           "red = bool(_red_record(lean, row))",
           (T + "test_a_red_record_that_is_not_red_is_refused",)),
    Mutant("deleted-test-file-trusted", SCRIPT, "_test_file_errors",
           "return [] if present else", "return [] if True else",
           (T + "test_a_deleted_test_file_is_refused_by_its_provenance",)),
    Mutant("test-file-unproven", SCRIPT, "_file_digest_errors",
           'files = {row["test_file"]: (recorded.get(test_file), now.get(test_file))}',
           "files = {}",
           (T + "test_a_test_weakened_before_the_rebuild_is_refused_and_no_scoped_run_starts",)),
    Mutant("conftests-unproven", SCRIPT, "_file_digest_errors",
           "for kind in (conftests, support):", "for kind in (support,):",
           (T + "test_a_changed_conftest_is_refused",)),
    Mutant("support-unproven", SCRIPT, "_file_digest_errors",
           "for kind in (conftests, support):", "for kind in (conftests,):",
           (T + "test_a_support_module_added_beside_the_tests_is_refused",)),
    Mutant("contract-entry-unproven", SCRIPT, "_entry_digest_errors",
           "same = recorded.get(entry) == now.get(entry)", "same = True",
           (T + "test_an_entry_changed_with_its_accepted_row_is_refused",
            T + "test_a_red_record_lacking_a_digest_is_refused")),
    Mutant("contract-not-projection", SCRIPT, "_contract_errors",
           'if read_json(run.folder / CONTRACT_FILE)["tests"] == projected:', "if True:",
           (T + "test_a_contract_that_is_not_the_accepted_rows_projected_is_refused",)),
    Mutant("stubs-unproven", SCRIPT, "cmd_rebuild_kept",
           '"rebuild-kept", sources):', '"rebuild-kept", sources) and False:',
           (T + "test_stubs_the_tests_are_not_red_at_are_refused",)),
    Mutant("audit-unchecked", SCRIPT, "cmd_rebuild_kept",
           "provenance_errors(run, projected) or audit_errors(run, rows, projected):",
           "provenance_errors(run, projected):",
           (T + "test_a_dropped_case_with_forged_red_records_is_refused",
            T + "test_an_always_true_assertion_with_forged_red_records_is_refused",
            T + "test_an_entry_changed_with_its_row_and_forged_red_records_is_refused",
            # Not [missing]: with the check gone, recording the absent audit raises, a crash.
            T + "test_a_final_round_with_no_clean_audit_is_refused[issues]")),
    Mutant("unprojectable-run-accepted", SCRIPT, "_projected",
           'refuse_rebuild([f"{UNPROJECTABLE}: {exc}"])', "return rows",
           (T + "test_a_run_whose_seams_have_no_resources_is_refused",)),
]


def test_every_killer_passes_on_the_unpatched_copy(tmp_path):
    killers = tuple(sorted({k for m in MUTANTS for k in m.killers}))
    outcomes = _run(_copy(tmp_path / "copy"), killers, tmp_path / "control.xml")
    assert set(outcomes.values()) == {"passed"}, outcomes


@pytest.mark.parametrize("mutant", MUTANTS, ids=[m.id for m in MUTANTS])
def test_the_mutant_is_reached_and_killed_by_an_assertion_failure(mutant, tmp_path):
    root, reach = _copy(tmp_path / "copy"), tmp_path / "reached"
    assert _patch(root / SKILL / "scripts" / mutant.script, mutant, reach) == 1
    outcomes = _run(root, mutant.killers, tmp_path / "report.xml")
    assert reach.is_file(), f"{mutant.id}: the patch was not reached"
    assert set(outcomes.values()) == {"failure"}, outcomes
