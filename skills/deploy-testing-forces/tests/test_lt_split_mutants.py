"""The mutants of the split's refusals (task requirement 4; references/schema.md "Scoped deploy
run", "A split"): each removes or weakens one check of `lt_split` or its wiring in `lt_scope`, in
a copy of the skill, and must be killed by an assertion failure of the tests it names.

INTENT: Show that every refusal of a split is discriminated: with the check gone, a named test
    fails on an assertion; with it present, the same tests pass.
OWNS: The mutant table (MUTANTS: id, script, production symbol, find, replace, killers), the
    copy, the patch with its reach statement, the nested pytest run and its junit reading, the
    unpatched control.
INVARIANTS: The repository is never edited: each mutant patches a copy under the test's tmp
    folder. A mutant's `find` occurs exactly once in its script and inside its symbol (the patch
    count, 1); a reach statement is inserted before the statement holding the patch, and a mutant
    whose reach file is not written fails, never counts as killed. A kill is an assertion failure
    of every killer (a crash in the test body, an `error`, a skip or a pass is not a kill). The
    control runs every killer on the unpatched copy and must pass.
EXCLUDES: Every check itself (lt_split, lt_scope); the tests' own assertions (test_lt_split.py,
    test_lt_split_run.py).
SOURCE_OF_TRUTH: repository policy (a mutant executes the real seam, names the
    production symbol, records a patch count, fails if the patch is not reached).
"""

from __future__ import annotations

import ast
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import NamedTuple

import pytest

SKILLS = Path(__file__).resolve().parents[2]
SKILL, PASS1 = "deploy-testing-forces", "testing-forces"
NOT_COPIED = shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc", "references")
NESTED_TIMEOUT = 1800  # seconds for one nested pytest session (it builds a DONE run first)
# pytest's junit message of an assertion failure starts "assert" or, when the assert carries a
# message, "AssertionError"; a `pytest.raises` that saw no raise, "Failed: DID NOT RAISE".
ASSERTED = ("assert", "AssertionError", "Failed: DID NOT RAISE")  # junit messages of a kill
U = f"{SKILL}/tests/test_lt_split.py::"
R = f"{SKILL}/tests/test_lt_split_run.py::"


class Mutant(NamedTuple):
    id: str
    script: str
    symbol: str
    find: str
    replace: str
    killers: tuple[str, ...]


MUTANTS = [
    Mutant("dropped-case", "lt_split.py", "partition_errors",
           "for c in source if taken[c] < source[c]]",
           "for c in source if taken[c] < source[c] and False]",
           (U + "test_table_rows_lost_duplicated_added_altered_or_misassigned_are_refused"
            "[dropped-case]",
            U + "test_a_ruling_that_does_not_partition_the_source_table_is_refused[lost]")),
    Mutant("duplicated-case", "lt_split.py", "partition_errors",
           "for c in source if taken[c] > source[c]]",
           "for c in source if taken[c] > source[c] and False]",
           (U + "test_table_rows_lost_duplicated_added_altered_or_misassigned_are_refused"
            "[duplicated-case]",
            U + "test_a_ruling_that_does_not_partition_the_source_table_is_refused[duplicated]")),
    Mutant("added-case", "lt_split.py", "partition_errors",
           "for c in taken if c not in source]", "for c in taken if c not in source and False]",
           (U + "test_table_rows_lost_duplicated_added_altered_or_misassigned_are_refused"
            "[added-case]",
            U + "test_table_rows_lost_duplicated_added_altered_or_misassigned_are_refused"
            "[altered-case]")),
    Mutant("misassigned-case", "lt_split.py", "moved_errors",
           'if Counter(cases) != Counter(split["tests"].get(tid, []))]',
           'if Counter(cases) != Counter(split["tests"].get(tid, [])) and False]',
           (U + "test_table_rows_lost_duplicated_added_altered_or_misassigned_are_refused"
            "[against-the-ruling]",)),
    Mutant("altered-then-literal", "lt_split.py", "_row_errors",
           'errors = [] if row.get("then") == split["then"] else [',
           "errors = [] if True else [",
           (U + "test_an_altered_then_literal_is_refused",)),
    Mutant("altered-assertion", "lt_split.py", "_function_errors",
           'errors = [] if _assertions(function) == split["assertions"] else [',
           "errors = [] if True else [",
           (U + "test_an_altered_assertion_is_refused",)),
    Mutant("changed-body", "lt_split.py", "_function_errors",
           'return errors + ([] if _shape(function) == split["shape"] else [',
           "return errors + ([] if True else [",
           (U + "test_a_changed_body_is_refused_apart_from_its_assertions",)),
    Mutant("changed-row", "lt_split.py", "_row_errors",
           'if k not in (*MOVABLE, "then")', 'if False and k not in (*MOVABLE, "then")',
           (U + "test_a_new_row_differs_from_the_source_row_only_in_id_name_title_and_boundaries"
            "[rules]",)),
    Mutant("empty-approval", "lt_split.py", "_approval_errors",
           "            or not approval[key].strip()]", "            ]",
           (U + "test_a_missing_or_empty_approval_is_refused[empty-quote]",)),
    Mutant("another-entry-changed", "lt_split.py", "contract_errors",
           'for t in after["tests"] if t["id"] in old and t != old[t["id"]]]',
           'for t in after["tests"] if t["id"] in old and t != old[t["id"]] and False]',
           (U + "test_another_entry_changed_is_refused",)),
    Mutant("source-not-replaced-in-place", "lt_split.py", "contract_errors",
           "errors = [] if ids == expected else [", "errors = [] if True else [",
           (U + "test_the_entries_are_the_source_replaced_in_place_and_nothing_else[appended]",)),
    Mutant("write-round-unchecked", "lt_scope.py", "write_errors",
           'errors += lt_split.moved_errors(scope["split"], rows, run.project)',
           "errors += []",
           (R + "test_a_write_round_that_does_not_move_the_source_unchanged_is_refused"
            "[dropped-case]",)),
    Mutant("source-file-unwatched", "lt_scope.py", "outside_changes",
           "for key in lt_kept.statement_changes(was, current)]",
           "for key in lt_kept.statement_changes(was, was)]",
           (R + "test_a_module_level_change_in_the_sources_file_blocks_the_merge",)),
    Mutant("merge-unchecked", "lt_scope.py", "merge",
           "lt_split.contract_errors(done, done_contract, split)", "[]",
           (R + "test_a_merge_changing_more_than_the_source_entry_blocks",)),
    Mutant("merge-move-unchecked", "lt_scope.py", "merge",
           "lt_split.moved_errors(split, rows, run.project)", "[]",
           (R + "test_an_edit_to_a_moved_test_after_the_write_round_blocks_at_merge"
            "[altered-assertion]",
            R + "test_an_edit_to_a_moved_test_after_the_write_round_blocks_at_merge"
            "[dropped-case]")),
]


def _copy(root: Path) -> Path:
    for name in (SKILL, PASS1):
        shutil.copytree(SKILLS / name, root / name, ignore=NOT_COPIED)
    (root / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    return root


def _patch(script: Path, mutant: Mutant, reach: Path) -> int:
    """Apply the mutant and insert the reach statement before the statement holding it; returns
    the patch count, asserted to be 1 inside the symbol."""
    text = script.read_text(encoding="utf-8")
    count = text.count(mutant.find)
    assert count == 1, f"{mutant.id}: patch count {count}, not 1"
    symbol = next((n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef)
                   and n.name == mutant.symbol), None)
    assert symbol is not None, f"{mutant.id}: no symbol {mutant.symbol}"
    line = text[:text.index(mutant.find)].count("\n") + 1
    assert symbol.lineno <= line <= symbol.end_lineno, f"{mutant.id}: find outside its symbol"
    holder = min((s for s in ast.walk(symbol) if isinstance(s, ast.stmt) and s is not symbol
                  and s.lineno <= line <= s.end_lineno), key=lambda s: s.end_lineno - s.lineno)
    lines = text.replace(mutant.find, mutant.replace).split("\n")
    lines.insert(holder.lineno - 1, " " * holder.col_offset
                 + f"__import__('pathlib').Path(r'{reach}').write_text('reached')")
    script.write_bytes("\n".join(lines).encode("utf-8"))  # bytes: no newline translation
    return count


def _run(root: Path, killers: tuple[str, ...], report: Path) -> dict[str, str]:
    """Each killer's junit outcome: failure (an assertion failed, or `pytest.raises` saw no
    raise), crash (any other exception in the test body, which junit also writes as a failure),
    error, skipped or passed."""
    subprocess.run([sys.executable, "-m", "pytest", *killers, "-q", "-p", "no:cacheprovider",
                    "-c", str(root / "pytest.ini"), "--junitxml", str(report)], cwd=root,
                   capture_output=True, text=True, timeout=NESTED_TIMEOUT)
    outcomes = {}
    for case in ET.parse(report).getroot().iter("testcase"):
        tags = {child.tag: child for child in case}
        outcome = next((t for t in ("failure", "error", "skipped") if t in tags), "passed")
        if outcome == "failure" and not tags["failure"].get("message", "").startswith(ASSERTED):
            outcome = "crash"
        outcomes[(case.get("classname"), case.get("name"))] = outcome
    return {k: outcomes.get(_junit_key(k), "not collected") for k in killers}


def _junit_key(killer: str) -> tuple[str, str]:
    """A killer's junit (classname, name): its file's dotted path less `.py`, and its test, so
    two files' tests of the same name never meet."""
    path, name = killer.split("::", 1)
    return path.removesuffix(".py").replace("/", "."), name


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
