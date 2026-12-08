"""Tests of how a design spreads the contract's tests across test files.

A live run put all 23 tests of a 12-behaviour spec in one file, which passed the 500-line limit
code-commander's coding skill enforces on an edited file. These tests drive `tf_run.py advance` on a
real run folder, as test_tf_run.py does, and reuse its helpers.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import test_tf_run  # noqa: E402
import tf_formats  # noqa: E402
from test_tf_run import PLAN, accept, design, refused, state, to_design  # noqa: E402

# test_tf_run's fixtures, bound here so pytest finds them for this module's tests.
project = test_tf_run.project
run_folder = test_tf_run.run_folder

LIMIT = tf_formats.MAX_TESTS_PER_FILE


def fill_one_file(run_folder: Path, count: int) -> None:
    """Accept the designs of T1..T<count>, all in tests/test_cart.py."""
    for n in range(1, count + 1):
        accept(run_folder, design(f"T{n}", test_name=f"test_total_{n}"), f"design/T{n}/r1.json")


def test_a_test_file_takes_tests_up_to_the_limit(run_folder):
    to_design(run_folder, plans=(PLAN,) * (LIMIT + 1))
    fill_one_file(run_folder, LIMIT)
    assert state(run_folder)["phase"] == "DESIGN"
    assert state(run_folder)["item"] == f"T{LIMIT + 1}"


def test_a_design_is_refused_when_its_test_file_already_holds_the_limit(run_folder):
    to_design(run_folder, plans=(PLAN,) * (LIMIT + 1))
    fill_one_file(run_folder, LIMIT)
    item = f"T{LIMIT + 1}"
    out = refused(run_folder, f"design/{item}/r1.json", design(item, test_name="test_total_last"))
    assert f"already holds {LIMIT} tests" in out and "TF_TASK: write-design" in out


def test_the_next_test_is_accepted_in_another_file(run_folder):
    to_design(run_folder, plans=(PLAN,) * (LIMIT + 1))
    fill_one_file(run_folder, LIMIT)
    item = f"T{LIMIT + 1}"
    accept(run_folder, design(item, test_file="tests/test_cart_empty.py"), f"design/{item}/r1.json")
    assert state(run_folder)["phase"] == "TESTS"


def test_the_schema_states_the_per_file_limit():
    schema = (Path(__file__).resolve().parents[1] / "references" / "schema.md").read_text(
        encoding="utf-8")
    design_rules = schema.split("## Design", 1)[1].split("## Check", 1)[0]
    assert f"{LIMIT} tests" in design_rules


# ---------------------------------------------------------------- no reachable kill

NO_KILL = "the rule's only operator mutant is observable through T2's seam, not this test's"


def test_a_required_test_may_record_no_reachable_kill_with_a_reason(run_folder):
    to_design(run_folder)
    accept(run_folder, design("T1", expected_kills=[], no_kill_reason=NO_KILL), "design/T1/r1.json")
    contract = json.loads((run_folder / "test_contract.json").read_text(encoding="utf-8"))
    assert contract["tests"][0]["no_kill_reason"] == NO_KILL
    assert contract["tests"][0]["expected_kills"] == []
    cc = (run_folder / "cc_contract.md").read_text(encoding="utf-8")
    assert f"No mutant is reachable through this test: {NO_KILL}" in cc
    assert "must kill these mutants" not in cc


@pytest.mark.parametrize("overrides, reason", [
    ({"expected_kills": [], "no_kill_reason": " "}, "no_kill_reason: must be a non-empty string"),
    ({"no_kill_reason": NO_KILL}, "no_kill_reason: only when expected_kills is empty"),
    ({"expected_kills": []}, "expected_kills: must not be empty"),
])
def test_no_kill_reason_needs_a_reason_and_no_kills(run_folder, overrides, reason):
    to_design(run_folder)
    assert reason in refused(run_folder, "design/T1/r1.json", design("T1", **overrides))
