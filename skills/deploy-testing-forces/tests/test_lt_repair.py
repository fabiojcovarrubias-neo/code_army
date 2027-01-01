"""`lt_run.py repair-test` on a DONE run whose stubs the code has replaced (Code Commander contract
v3.2 §3.6.1 "a test fix or suite improvement", §3.6.3 item 5, §4.3 "Fixing a test found wrong";
references/schema.md "Repair one test"). DONE keeps each unit's stubs; the step rewrites one test,
or writes one suite-improvement test and adds its entry, and accepts it only when it fails at its
kept stub in a working-tree copy, passes on the real code and, for a fix, keeps every literal
expected value, table row and `then` literal of its contract entry. Every refusal leaves the
project's tests and `test_contract.json` as they were. Runs reach DONE through the production
clean path; the checks are real pytest runs."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from conftest import (
    STUB,
    STUB_SOURCE,
    TEST_FILES,
    init_run,
    lt_cli,
    make_split_project,
    reach_done,
    state_of,
    write_files,
    write_json,
)

CONTRACT = "test_contract.json"
SPLIT = "src/billing/split.py"
REAL_CODE = (
    "def split_bill(total_cents, people):\n"
    "    if type(total_cents) is not int or type(people) is not int:\n"
    "        raise TypeError('whole cents and people')\n"
    "    if people < 1 or total_cents < 0:\n"
    "        raise ValueError('out of domain')\n"
    "    base, extra = divmod(total_cents, people)\n"
    "    return [base + 1] * extra + [base] * (people - extra)\n"
)
TYPES = "tests/test_split_types.py"
PROPERTIES = "tests/test_split_properties.py"
TYPES_HEAD = "import pytest\n\nfrom billing.split import split_bill\n\n\n"
TYPES_TABLE = '[(1.5, 2), ("1", 2), (True, 2), (10, 2.0), (10, False)]'
# The same table and expectation, driven by keyword: a fix that changes only how the test drives.
TYPES_BY_KEYWORD = (
    TYPES_HEAD + f'@pytest.mark.parametrize("total, people", {TYPES_TABLE})\n'
    "def test_non_int_raises_type_error(total, people):\n"
    "    with pytest.raises(TypeError):\n"
    "        split_bill(total_cents=total, people=people)\n"
)
NEW_TEST = "tests/test_split_more.py"
NEW_TEST_SOURCE = (
    TYPES_HEAD + "def test_one_person_gets_the_whole_total():\n"
    "    assert split_bill(25, 1) == [25]\n"
)


@pytest.fixture(scope="module")
def done_project(tmp_path_factory):
    """One project brought to DONE through the production clean path (real gate, real red
    checks), copied for each test: why, each DONE costs a dozen pytest processes."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        folder = init_run(make_split_project(tmp_path_factory.mktemp("done") / "p"), monkeypatch)
        reach_done(folder)
    return project_of(folder)


@pytest.fixture
def built(done_project, tmp_path):
    """A copy of the DONE run whose unit the builder has since replaced by the real code."""
    project = tmp_path / "p"
    shutil.copytree(done_project, project)
    folder = project / ".lean_tests" / "r1"
    state = state_of(folder)
    write_json(folder / "state.json", dict(state, project=project.as_posix()))
    write_files(project, {SPLIT: REAL_CODE})
    return folder


def project_of(folder: Path) -> Path:
    return folder.parents[1]


def cli(folder: Path, *argv: str) -> tuple[int, str]:
    return lt_cli("--run", str(folder), *argv)


def design(folder: Path, text: str = "drive the seam by keyword; keep every expectation") -> Path:
    path = folder.parent / "fix-design.md"
    path.write_text(text, encoding="utf-8")
    return path


def open_repair(folder: Path, test_id: str, *extra: str) -> tuple[int, str]:
    return cli(folder, "repair-test", test_id, "--design", str(design(folder)), *extra)


def repair_doc(rows: list[dict] | None = None, outcome: str = "VERIFIED_LOCAL") -> dict:
    doc = {"round": 1, "icaa_outcome": outcome, "icaa_open": [], "icaa_audits": 1,
           "evaluation_defects": []}
    if rows is not None:
        doc["tests"] = rows
    return doc


def submit(folder: Path, files: dict[str, str], doc: dict | None = None) -> tuple[int, str]:
    """The author's edit of the project and its repair file, then `advance`."""
    write_files(project_of(folder), files)
    round_no = state_of(folder)["repair"]["round"]
    write_json(folder / "repair" / f"r{round_no}.json", dict(doc or repair_doc(), round=round_no))
    return cli(folder, "advance")


def contract_bytes(folder: Path) -> bytes:
    return (folder / CONTRACT).read_bytes()


def text_of(folder: Path, rel: str) -> str:
    return (project_of(folder) / rel).read_text(encoding="utf-8")


def new_row(test_id: str = "T5", test_file: str = NEW_TEST,
            test_name: str = "test_one_person_gets_the_whole_total") -> dict:
    return {"id": test_id, "rules": ["R4"], "kind": "example", "title": "one person pays all",
            "seam": "billing.split.split_bill", "given": "one person", "when": "split_bill(25, 1)",
            "then": ["returns [25]"], "anti_gaming": [], "boundaries": [], "test_file": test_file,
            "test_name": test_name, "stubs": [dict(STUB)], "in_process": True}


def assert_refused_unchanged(folder: Path, code: int, out: str, contract: bytes,
                             files: dict[str, str], why: str) -> None:
    """A refusal: exit 1 naming why, the run back in DONE with the refusal recorded, the project's
    tests as they were and the contract byte-identical."""
    assert code == 1 and why in out, out
    state = state_of(folder)
    assert state["phase"] == "DONE" and state["repairs"][-1]["outcome"] == "refused", state
    assert contract_bytes(folder) == contract
    for rel, text in files.items():
        assert text_of(folder, rel) == text, rel


# ---------------------------------------------------------------- the kept stubs


def test_done_keeps_each_units_stub_after_the_code_replaces_it(built):
    kept = built / "kept" / "stubs" / SPLIT
    assert text_of(built, SPLIT) == REAL_CODE
    assert kept.read_text(encoding="utf-8") == STUB_SOURCE


def test_a_missing_kept_stub_is_a_refusal_and_opens_nothing(built):
    (built / "kept" / "stubs" / SPLIT).unlink()
    code, out = open_repair(built, "T4")
    assert code == 1 and "stub" in out and SPLIT in out, out
    assert state_of(built)["phase"] == "DONE" and "repair" not in state_of(built)


def test_repair_test_runs_only_on_a_done_run(tmp_path, monkeypatch):
    folder = init_run(make_split_project(tmp_path / "p"), monkeypatch)
    code, out = open_repair(folder, "T4")
    assert code == 1 and "DONE" in out and state_of(folder)["phase"] == "EVALUATE", out


def test_a_fix_names_an_entry_of_the_contract(built):
    code, out = open_repair(built, "T9")
    assert code == 1 and "T9" in out and state_of(built)["phase"] == "DONE", out


# ---------------------------------------------------------------- a test fix


def test_status_hands_the_fix_to_a_fresh_author_with_its_design(built):
    code, out = open_repair(built, "T4")
    assert code == 0, out
    code, out = cli(built, "status")
    assert "lt-author" in out and "LT_TASK: repair-test" in out and "LT_ITEM: T4" in out, out
    out_line = next(line for line in out.splitlines() if line.startswith("LT_OUT: "))
    assert out_line.endswith("repair/r1.json")
    kept_design = Path(state_of(built)["repair"]["design"])
    assert (built / kept_design).read_text(encoding="utf-8").startswith("drive the seam")


def test_a_fix_that_keeps_its_expectations_is_accepted(built):
    contract = contract_bytes(built)
    assert open_repair(built, "T4")[0] == 0
    code, out = submit(built, {TYPES: TYPES_BY_KEYWORD})
    assert code == 0, out
    state = state_of(built)
    assert state["phase"] == "DONE" and state["repairs"][-1]["outcome"] == "accepted", state
    assert text_of(built, TYPES) == TYPES_BY_KEYWORD and contract_bytes(built) == contract


@pytest.mark.parametrize(("changed", "why"), [
    (TYPES_BY_KEYWORD.replace("(1.5, 2)", "(1.5, 3)"), "table row"),
    (TYPES_BY_KEYWORD.replace("pytest.raises(TypeError)", 'pytest.raises(TypeError, match="c")'),
     "expected value"),
], ids=["table-row", "raises-argument"])
def test_a_fix_that_changes_a_literal_expected_value_is_refused(built, changed, why):
    """Both edits still fail at the stub and pass on the real code: only "no weaker" refuses."""
    contract = contract_bytes(built)
    assert open_repair(built, "T4")[0] == 0
    code, out = submit(built, {TYPES: changed})
    assert_refused_unchanged(built, code, out, contract, {TYPES: TEST_FILES[TYPES]}, why)


def test_a_fix_that_changes_an_explicit_example_is_refused(built):
    contract = contract_bytes(built)
    assert open_repair(built, "T1")[0] == 0
    changed = TEST_FILES[PROPERTIES].replace("@example(7, 3)", "@example(8, 3)")
    code, out = submit(built, {PROPERTIES: changed})
    assert_refused_unchanged(built, code, out, contract, {PROPERTIES: TEST_FILES[PROPERTIES]},
                             "example")


def test_a_contract_entry_whose_then_drifted_refuses_the_fix(built):
    contract = json.loads(contract_bytes(built))
    contract["tests"][3]["then"] = ["anything at all"]
    write_json(built / CONTRACT, contract)
    drifted = contract_bytes(built)
    assert open_repair(built, "T4")[0] == 0
    code, out = submit(built, {TYPES: TYPES_BY_KEYWORD})
    assert_refused_unchanged(built, code, out, drifted, {TYPES: TEST_FILES[TYPES]}, "then")


def test_a_fix_restoring_a_drifted_literal_needs_no_question(built):
    """The test on disk drifted from its entry; the fix that restores the entry's value passes."""
    write_files(project_of(built), {TYPES: TYPES_BY_KEYWORD.replace("(10, False)", "(10, None)")})
    assert open_repair(built, "T4")[0] == 0
    code, out = submit(built, {TYPES: TYPES_BY_KEYWORD})
    assert code == 0 and state_of(built)["repairs"][-1]["outcome"] == "accepted", out


def test_a_fix_that_passes_at_its_kept_stub_is_refused(built):
    contract = contract_bytes(built)
    assert open_repair(built, "T4")[0] == 0
    never_calls = TYPES_BY_KEYWORD.replace("split_bill(total_cents=total, people=people)",
                                           "raise TypeError(total, people)")
    code, out = submit(built, {TYPES: never_calls})
    assert_refused_unchanged(built, code, out, contract, {TYPES: TEST_FILES[TYPES]}, "kept stub")


def test_a_fix_that_fails_on_the_real_code_is_refused(built):
    contract = contract_bytes(built)
    assert open_repair(built, "T4")[0] == 0
    wrong_call = TYPES_BY_KEYWORD.replace("split_bill(total_cents=total, people=people)",
                                          "split_bill(10, 2)")
    code, out = submit(built, {TYPES: wrong_call})
    assert_refused_unchanged(built, code, out, contract, {TYPES: TEST_FILES[TYPES]}, "real code")


def test_a_repair_that_changes_production_code_is_refused(built):
    contract = contract_bytes(built)
    assert open_repair(built, "T4")[0] == 0
    code, out = submit(built, {TYPES: TYPES_BY_KEYWORD, SPLIT: REAL_CODE + "# touched\n"})
    restored = {TYPES: TEST_FILES[TYPES], SPLIT: REAL_CODE}
    assert_refused_unchanged(built, code, out, contract, restored, SPLIT)


def test_a_new_file_elsewhere_is_named_and_never_deleted(built):
    """Another writer's file outside the kept tests' folders is not the round's to remove."""
    contract = contract_bytes(built)
    assert open_repair(built, "T4")[0] == 0
    code, out = submit(built, {TYPES: TYPES_BY_KEYWORD, "docs/note.txt": "another writer\n"})
    assert code == 1 and "docs/note.txt" in out and contract_bytes(built) == contract, out
    assert text_of(built, "docs/note.txt") == "another writer\n"
    assert text_of(built, TYPES) == TEST_FILES[TYPES] and state_of(built)["phase"] == "DONE"


def test_a_new_import_that_shadows_a_name_a_sibling_uses_is_refused(built):
    """T2 calls max and min; an import binding `max` to len would make T2 pass for anything."""
    contract = contract_bytes(built)
    assert open_repair(built, "T1")[0] == 0
    shadowed = TEST_FILES[PROPERTIES].replace("from billing.split import split_bill\n",
                                              "from billing.split import split_bill\n"
                                              "from builtins import len as max\n")
    code, out = submit(built, {PROPERTIES: shadowed})
    assert_refused_unchanged(built, code, out, contract, {PROPERTIES: TEST_FILES[PROPERTIES]},
                             "max")


def test_an_improvement_in_a_production_module_is_refused(built):
    """A suite improvement's test file is a test file, never the real code it would then edit."""
    contract = contract_bytes(built)
    assert open_repair(built, "T5", "--improve")[0] == 0
    row = new_row(test_file=SPLIT)
    code, out = submit(built, {SPLIT: REAL_CODE + "\n\ndef test_one_person_gets_the_whole_total"
                               "():\n    assert split_bill(25, 1) == [25]\n"}, repair_doc([row]))
    assert_refused_unchanged(built, code, out, contract, {SPLIT: REAL_CODE}, "test file")


def test_a_fix_that_rebinds_an_imported_name_is_refused(built):
    """Imports are outside the test function too: rebinding a name siblings use is a change."""
    contract = contract_bytes(built)
    assert open_repair(built, "T4")[0] == 0
    rebound = TYPES_BY_KEYWORD.replace("from billing.split import split_bill",
                                       "from billing.split import split_bill as split_bill")
    code, out = submit(built, {TYPES: rebound})
    assert_refused_unchanged(built, code, out, contract, {TYPES: TEST_FILES[TYPES]}, "split_bill")


def test_a_kept_stub_lost_during_the_round_is_a_refusal(built):
    """A failure inside the checks is the round's refusal, never a run left in REPAIR."""
    contract = contract_bytes(built)
    assert open_repair(built, "T4")[0] == 0
    (built / "kept" / "stubs" / SPLIT).unlink()
    code, out = submit(built, {TYPES: TYPES_BY_KEYWORD})
    assert code == 1 and state_of(built)["phase"] == "DONE" and contract_bytes(built) == contract
    assert text_of(built, TYPES) == TEST_FILES[TYPES], out


def test_a_repair_that_changes_the_test_configuration_is_refused(built):
    contract = contract_bytes(built)
    config = text_of(built, "pyproject.toml")
    assert open_repair(built, "T4")[0] == 0
    code, out = submit(built, {TYPES: TYPES_BY_KEYWORD, "pyproject.toml": config + "# touched\n"})
    assert code == 1 and "pyproject.toml" in out and contract_bytes(built) == contract, out
    assert state_of(built)["phase"] == "DONE" and text_of(built, TYPES) == TEST_FILES[TYPES]


def test_a_fix_that_changes_a_sibling_test_in_its_file_is_refused(built):
    """T1 and T2 share a file: repairing T1 never licenses an edit of T2."""
    contract = contract_bytes(built)
    assert open_repair(built, "T1")[0] == 0
    sibling_weakened = TEST_FILES[PROPERTIES].replace("<= 1\n", "<= 1 or True\n")
    code, out = submit(built, {PROPERTIES: sibling_weakened})
    assert_refused_unchanged(built, code, out, contract, {PROPERTIES: TEST_FILES[PROPERTIES]},
                             "test_shares_sum_to_total")


def test_a_repair_file_that_is_not_an_object_is_a_refusal(built):
    contract = contract_bytes(built)
    assert open_repair(built, "T4")[0] == 0
    write_files(project_of(built), {TYPES: TYPES_BY_KEYWORD})
    (built / "repair" / "r1.json").write_text("[]", encoding="utf-8")
    code, out = cli(built, "advance")
    assert_refused_unchanged(built, code, out, contract, {TYPES: TEST_FILES[TYPES]}, "object")


def test_a_non_verified_icaa_outcome_is_refused(built):
    contract = contract_bytes(built)
    assert open_repair(built, "T4")[0] == 0
    code, out = submit(built, {TYPES: TYPES_BY_KEYWORD}, repair_doc(outcome="INCOMPLETE"))
    assert_refused_unchanged(built, code, out, contract, {TYPES: TEST_FILES[TYPES]}, "INCOMPLETE")


def test_block_during_a_repair_ends_it_refused_and_restores_the_test(built):
    contract = contract_bytes(built)
    assert open_repair(built, "T4")[0] == 0
    write_files(project_of(built), {TYPES: "half written\n"})
    code, out = cli(built, "block", "the design contradicts itself")
    assert_refused_unchanged(built, code, out, contract, {TYPES: TEST_FILES[TYPES]},
                             "the design contradicts itself")


# ---------------------------------------------------------------- the pair's fix digest


def test_a_fix_digest_that_does_not_match_the_design_is_refused(built):
    code, out = open_repair(built, "T4", "--fix-digest", "0" * 64)
    assert code == 1 and "digest" in out and state_of(built)["phase"] == "DONE", out


def test_a_fix_digest_matching_the_design_opens_the_repair(built):
    path = design(built)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    code, out = cli(built, "repair-test", "T4", "--design", str(path), "--fix-digest", digest)
    assert code == 0 and state_of(built)["repair"]["fix_digest"] == digest, out


# ---------------------------------------------------------------- a suite improvement


def test_an_improvement_adds_its_entry_and_leaves_the_others(built):
    before = json.loads(contract_bytes(built))
    assert open_repair(built, "T5", "--improve")[0] == 0
    assert "LT_TASK: improve-test" in cli(built, "status")[1]
    code, out = submit(built, {NEW_TEST: NEW_TEST_SOURCE}, repair_doc([new_row()]))
    assert code == 0, out
    after = json.loads(contract_bytes(built))
    assert after["tests"][:-1] == before["tests"]
    added = after["tests"][-1]
    assert (added["id"], added["risk"], added["behaviour"]) == ("T5", "medium", "R4")
    assert added["then"] == ["returns [25]"] and "forces" in added
    assert {k: v for k, v in after.items() if k != "tests"} == \
        {k: v for k, v in before.items() if k != "tests"}


def test_an_improvement_entry_is_then_kept_for_a_later_fix(built):
    assert open_repair(built, "T5", "--improve")[0] == 0
    assert submit(built, {NEW_TEST: NEW_TEST_SOURCE}, repair_doc([new_row()]))[0] == 0
    assert open_repair(built, "T5")[0] == 0
    code, out = submit(built, {NEW_TEST: NEW_TEST_SOURCE.replace("[25]", "[26]")})
    assert code == 1 and "expected value" in out, out


def test_a_fix_may_not_change_a_module_level_table_its_test_uses(built):
    """An improvement keeps its table in a module constant; a later fix that drops a row of it
    still fails at the stub and passes on the real code, and is refused as weaker."""
    table = 'BAD = [(1.5, 2), (None, 2)]\n\n\n'
    source = (TYPES_HEAD + table + '@pytest.mark.parametrize("total, people", BAD)\n'
              "def test_bad_types(total, people):\n    with pytest.raises(TypeError):\n"
              "        split_bill(total, people)\n")
    row = dict(new_row(), rules=["R6"], test_name="test_bad_types", then=["raises TypeError"])
    assert open_repair(built, "T5", "--improve")[0] == 0
    assert submit(built, {NEW_TEST: source}, repair_doc([row]))[0] == 0
    assert open_repair(built, "T5")[0] == 0
    code, out = submit(built, {NEW_TEST: source.replace(", (None, 2)]", "]")})
    assert code == 1 and "BAD" in out and text_of(built, NEW_TEST) == source, out


def test_an_improvement_may_not_reuse_an_entrys_id(built):
    code, out = open_repair(built, "T3", "--improve")
    assert code == 1 and "T3" in out and state_of(built)["phase"] == "DONE", out


def test_an_improvement_row_must_carry_the_id_it_was_opened_for(built):
    contract = contract_bytes(built)
    assert open_repair(built, "T5", "--improve")[0] == 0
    code, out = submit(built, {NEW_TEST: NEW_TEST_SOURCE}, repair_doc([new_row("T6")]))
    assert code == 1 and "T5" in out and contract_bytes(built) == contract, out
    assert not (project_of(built) / NEW_TEST).exists()


def test_an_improvement_tracing_to_no_rule_of_the_contract_is_refused(built):
    contract = contract_bytes(built)
    assert open_repair(built, "T5", "--improve")[0] == 0
    row = dict(new_row(), rules=["R9"])
    code, out = submit(built, {NEW_TEST: NEW_TEST_SOURCE}, repair_doc([row]))
    assert code == 1 and "R9" in out and contract_bytes(built) == contract, out


def test_an_improvement_that_passes_at_its_kept_stub_is_refused_and_removed(built):
    contract = contract_bytes(built)
    assert open_repair(built, "T5", "--improve")[0] == 0
    vacuous = TYPES_HEAD + "def test_one_person_gets_the_whole_total():\n    assert [25] == [25]\n"
    code, out = submit(built, {NEW_TEST: vacuous}, repair_doc([new_row()]))
    assert code == 1 and "kept stub" in out and contract_bytes(built) == contract, out
    assert not (project_of(built) / NEW_TEST).exists()
    refused = list((built / "repair").rglob("test_split_more.py"))
    assert refused and refused[0].read_text(encoding="utf-8") == vacuous


# ---------------------------------------------------------------- the run-start probe


def test_capabilities_name_commands_that_really_dispatch(built):
    """Each capability's command is run on a DONE run with an id it must refuse: a real command
    answers with the skill's own refusal (exit 1), never argparse's misuse (exit 2)."""
    code, out = lt_cli("capabilities")
    assert code == 0, out
    caps = json.loads(out)
    repair = caps["repair_one_test"]
    assert repair["command"] == "repair-test" and repair["contract_entry_write"] is True
    assert set(repair["checks"]) == {"kept_stub_red", "real_code_green", "no_weaker"}
    assert caps["kept_stubs"] is True
    code, out = cli(built, repair["command"], "T99", "--design", str(design(built)))
    assert code == 1 and "T99" in out, out
    code, out = cli(built, repair["command"], "T1", "--improve", "--design", str(design(built)))
    assert code == 1 and "T1" in out, out
