"""The approved split of one entry by a scoped deploy run (Code Commander contract v3.2 §3.6.1
"Changing entries"; references/schema.md "Scoped deploy run", "A split"): the Architect's ruling
is checked and recorded at `init`, and the tests written for it are accepted only when they moved
the source test unchanged: (a) its table rows exactly, (b) its `then` and assertions, (c) its
function body apart from name and table, (d) its contract entry replaced in place and every
other entry unchanged. Every refusal names its code; the mutants of test_lt_split_mutants.py
remove each check and are killed here.

The DONE run is reached through the production clean path, once per module, and copied."""

from __future__ import annotations

import ast
import hashlib
import json
import shutil

import lt_split
import pytest
from conftest import init_run, make_split_project, reach_done, split_write, state_of, write_files
from conftest import write_json as write_doc
from lt_contract import project_rows
from tf_loop import GateError

SOURCE_FILE = "tests/test_split_rejections.py"
REJECTED, ACCEPTED = "(10, 0, ValueError), (-1, 2, ValueError)", "(10, 1, [10]), (0, 3, [0, 0, 0])"
BODY = (
    "    if isinstance(expected, type):\n        with pytest.raises(expected):\n"
    "            split_bill(total_cents, people)\n    else:\n"
    "        assert split_bill(total_cents, people) == expected\n"
)


def ruling(**changes: object) -> dict:
    """The Architect's ruling: T3's four edges split into rejected (T5) and accepted (T6) ones."""
    doc = {"source": "T3",
           "tests": [{"id": "T5", "cases": ["(10, 0, ValueError)", "(-1, 2, ValueError)"]},
                     {"id": "T6", "cases": ["(10, 1, [10])", "(0, 3, [0, 0, 0])"]}],
           "approval": {"quote": "Yes, split T3 into the rejected and the accepted edges.",
                        "message_id": "cmsg_split_01", "time": "2026-12-24T09:00:00Z"}}
    return dict(doc, **changes)


def split_source(first: str = REJECTED, second: str = ACCEPTED, body: str = BODY,
                 second_body: str | None = None) -> str:
    """T3's file as the author writes the split: two tests, each with its part of the table."""
    head = '@pytest.mark.parametrize("total_cents, people, expected", [\n    {}])\n'
    return ("import pytest\n\nfrom billing.split import split_bill\n\n\n"
            + head.format(first) + "def test_edges_rejected(total_cents, people, expected):\n"
            + body + "\n\n" + head.format(second)
            + "def test_edges_accepted(total_cents, people, expected):\n"
            + (second_body or body))


def split_rows(**t5: object) -> list[dict]:
    t3 = next(r for r in split_write()["tests"] if r["id"] == "T3")
    return [dict(dict(t3, id="T5", test_name="test_edges_rejected", title="rejected edges",
                      boundaries=["BD1", "BD3"]), **t5),
            dict(t3, id="T6", test_name="test_edges_accepted", title="accepted edges",
                 boundaries=["BD2", "BD4"])]


@pytest.fixture(scope="module")
def done_project(tmp_path_factory):
    with pytest.MonkeyPatch.context() as monkeypatch:
        folder = init_run(make_split_project(tmp_path_factory.mktemp("done") / "p"), monkeypatch)
        reach_done(folder)
    return folder.parents[1]


@pytest.fixture
def parent(done_project, tmp_path):
    project = tmp_path / "p"
    shutil.copytree(done_project, project)
    folder = project / ".lean_tests" / "r1"
    write_doc(folder / "state.json", dict(state_of(folder), project=project.as_posix()))
    return folder


def opened(parent, doc: dict | None = None, entries: tuple[str, ...] = ("T3",)) -> dict:
    path = write_doc(parent.parent / "ruling.json", doc or ruling())
    return lt_split.open_split(str(path), list(entries), parent, parent.parents[1])


def refusal(parent, doc: dict, entries: tuple[str, ...] = ("T3",)) -> str:
    with pytest.raises(GateError) as caught:
        opened(parent, doc, entries)
    return str(caught.value)


def moved(parent, source: str, rows: list[dict] | None = None) -> list[str]:
    split = opened(parent)
    write_files(parent.parents[1], {SOURCE_FILE: source})
    return lt_split.moved_errors(split, rows or split_rows(), parent.parents[1])


# ---------------------------------------------------------------- the ruling at init


def test_open_split_records_the_ruling_its_digest_and_the_approval(parent):
    split = opened(parent)
    raw = (parent.parent / "ruling.json").read_bytes()
    assert split["ruling"] == ruling() and split["approval"] == ruling()["approval"]
    assert split["sha256"] == hashlib.sha256(raw).hexdigest()
    assert split["source"] == "T3" and list(split["tests"]) == ["T5", "T6"]


@pytest.mark.parametrize("approval", [
    {"quote": "", "message_id": "cmsg_split_01", "time": "2026-12-24T09:00:00Z"},
    {"quote": "   ", "message_id": "cmsg_split_01", "time": "2026-12-24T09:00:00Z"},
    {"message_id": "cmsg_split_01", "time": "2026-12-24T09:00:00Z"},
    {"quote": "Yes.", "message_id": "", "time": "2026-12-24T09:00:00Z"},
    {"quote": "Yes.", "message_id": "cmsg_split_01", "time": ""},
    None,
], ids=["empty-quote", "blank-quote", "no-quote", "no-message-id", "no-time", "no-approval"])
def test_a_missing_or_empty_approval_is_refused(parent, approval):
    assert "SPLIT_APPROVAL" in refusal(parent, ruling(approval=approval))


@pytest.mark.parametrize(("tests", "code"), [
    ([{"id": "T5", "cases": ["(10, 0, ValueError)"]},
      {"id": "T6", "cases": ["(10, 1, [10])", "(0, 3, [0, 0, 0])"]}], "SPLIT_LOST"),
    ([{"id": "T5", "cases": ["(10, 0, ValueError)", "(-1, 2, ValueError)"]},
      {"id": "T6", "cases": ["(10, 0, ValueError)", "(10, 1, [10])", "(0, 3, [0, 0, 0])"]}],
     "SPLIT_DUPLICATED"),
    ([{"id": "T5", "cases": ["(10, 0, ValueError)", "(-1, 2, ValueError)", "(99, 0, ValueError)"]},
      {"id": "T6", "cases": ["(10, 1, [10])", "(0, 3, [0, 0, 0])"]}], "SPLIT_ADDED"),
], ids=["lost", "duplicated", "added"])
def test_a_ruling_that_does_not_partition_the_source_table_is_refused(parent, tests, code):
    assert code in refusal(parent, ruling(tests=tests))


def test_a_ruling_names_cases_by_literal_value_in_any_spelling(parent):
    tests = [{"id": "T5", "cases": ["(10,0,ValueError)", "( -1, 2, ValueError )"]},
             {"id": "T6", "cases": ["(10, 1, [10])", "(0,3,[0,0,0])"]}]
    assert opened(parent, ruling(tests=tests))["tests"]["T5"] == [
        "(10, 0, ValueError)", "(-1, 2, ValueError)"]


@pytest.mark.parametrize(("doc", "entries"), [
    (ruling(), ("T4",)),
    (ruling(), ("T3", "T4")),
    (ruling(source="T9"), ("T9",)),
    (ruling(tests=[{"id": "T5", "cases": ["(10, 0, ValueError)"]}]), ("T3",)),
    (ruling(tests=[{"id": "T4", "cases": ["(10, 0, ValueError)", "(-1, 2, ValueError)"]},
                   {"id": "T6", "cases": ["(10, 1, [10])", "(0, 3, [0, 0, 0])"]}]), ("T3",)),
    (ruling(tests=[{"id": "T5", "cases": ["(10, 0, ValueError)", "(-1, 2, ValueError)"]},
                   {"id": "T5", "cases": ["(10, 1, [10])", "(0, 3, [0, 0, 0])"]}]), ("T3",)),
    (ruling(tests=[{"id": "T5", "cases": []},
                   {"id": "T6", "cases": ["(10, 1, [10])", "(0, 3, [0, 0, 0])"]}]), ("T3",)),
], ids=["entries-not-the-source", "more-entries", "source-not-an-entry", "one-new-test",
        "new-id-taken", "new-id-twice", "no-cases"])
def test_a_ruling_must_split_the_one_scoped_entry_into_fresh_tests(parent, doc, entries):
    assert "SPLIT_RULING" in refusal(parent, doc, entries)


def test_a_cut_id_is_no_fresh_id(parent):
    write_doc(parent / "state.json", dict(state_of(parent), cut=["T5"]))
    assert "SPLIT_RULING" in refusal(parent, ruling())


def test_a_source_without_one_literal_table_cannot_be_split(parent):
    """T1 is a property test: it has no table rows to move."""
    doc = ruling(source="T1", tests=[{"id": "T5", "cases": ["(7, 3)"]},
                                     {"id": "T6", "cases": ["(1, 1)"]}])
    assert "SPLIT_RULING" in refusal(parent, doc, ("T1",))


def test_a_source_that_drifted_from_its_contract_entry_cannot_be_split(parent):
    project = parent.parents[1]
    drifted = (project / SOURCE_FILE).read_text(encoding="utf-8").replace("(0, 3, [0, 0, 0])",
                                                                         "(0, 3, [0, 0, 1])")
    write_files(project, {SOURCE_FILE: drifted})
    assert "SPLIT_RULING" in refusal(parent, ruling())


def test_cases_given_by_pytest_param_id_resolve_to_their_rows():
    """A case is named by its literal value or by its `pytest.param` id."""
    decorator = ast.parse('@pytest.mark.parametrize("a", [pytest.param(1, id="one"), 2])\n'
                          "def test_x(a):\n    assert a\n").body[0].decorator_list[0]
    table = decorator.args[1]
    assert lt_split.resolve_cases(["one", "2"], table) == ["pytest.param(1, id='one')", "2"]


# ---------------------------------------------------------------- moved unchanged (the write round)


def test_a_split_moved_unchanged_passes(parent):
    assert moved(parent, split_source()) == []


def test_the_new_tests_may_sit_in_another_order_and_name_their_cases_differently(parent):
    assert moved(parent, split_source("(-1, 2, ValueError), (10,0,ValueError)")) == []


@pytest.mark.parametrize(("first", "second", "code"), [
    ("(10, 0, ValueError)", ACCEPTED, "SPLIT_LOST"),
    (REJECTED, "(10, 1, [10]), (0, 3, [0, 0, 0]), (10, 0, ValueError)", "SPLIT_DUPLICATED"),
    (REJECTED + ", (99, 0, ValueError)", ACCEPTED, "SPLIT_ADDED"),
    ("(11, 0, ValueError), (-1, 2, ValueError)", ACCEPTED, "SPLIT_ADDED"),
    ("(10, 0, ValueError), (10, 1, [10])", "(-1, 2, ValueError), (0, 3, [0, 0, 0])",
     "SPLIT_ASSIGNMENT"),
], ids=["dropped-case", "duplicated-case", "added-case", "altered-case", "against-the-ruling"])
def test_table_rows_lost_duplicated_added_altered_or_misassigned_are_refused(
        parent, first, second, code):
    assert code in "\n".join(moved(parent, split_source(first, second)))


def test_an_altered_then_literal_is_refused(parent):
    rows = split_rows(then=["the stated outcome, mostly"])
    assert any(e.startswith("SPLIT_THEN") for e in moved(parent, split_source(), rows))


def test_an_altered_assertion_is_refused(parent):
    weakened = BODY.replace("== expected", "is not None")
    errors = moved(parent, split_source(second_body=weakened))
    assert any(e.startswith("SPLIT_ASSERTION") for e in errors), errors


def test_a_changed_body_is_refused_apart_from_its_assertions(parent):
    changed = "    people = abs(people)\n" + BODY
    errors = moved(parent, split_source(body=changed))
    assert any(e.startswith("SPLIT_BODY") for e in errors), errors
    assert not any(e.startswith("SPLIT_ASSERTION") for e in errors), errors


@pytest.mark.parametrize("t5", [{"rules": ["R3", "R4"]}, {"seam": "billing.split.other"},
                                {"boundaries": ["BD1"]}, {"boundaries": ["BD1", "BD3", "BD9"]},
                                {"test_file": "tests/test_split_moved.py"}],
                         ids=["rules", "seam", "boundary-lost", "boundary-added", "test-file"])
def test_a_new_row_differs_from_the_source_row_only_in_id_name_title_and_boundaries(parent, t5):
    errors = moved(parent, split_source(), split_rows(**t5))
    assert any(e.startswith("SPLIT_ROW") for e in errors), errors


def test_a_new_test_without_one_literal_table_is_refused(parent):
    source = split_source().replace('@pytest.mark.parametrize("total_cents, people, expected", [\n'
                                    f"    {ACCEPTED}])\n", "")
    errors = moved(parent, source)
    assert any(e.startswith("SPLIT_BODY") for e in errors), errors


# ---------------------------------------------------------------- the contract at the merge


def merged_contract(parent) -> tuple[dict, dict, dict]:
    """The DONE contract, the split record and the contract a correct merge leaves."""
    before = json.loads((parent / "test_contract.json").read_text(encoding="utf-8"))
    split = opened(parent)
    evaluation = json.loads((parent / state_of(parent)["evaluation"]).read_text(encoding="utf-8"))
    new = project_rows(split_rows(), evaluation)
    tests = [e for t in before["tests"] for e in (new if t["id"] == "T3" else [t])]
    return before, split, dict(before, tests=tests)


def test_the_source_entry_replaced_in_place_passes(parent):
    before, split, after = merged_contract(parent)
    assert lt_split.contract_errors(before, after, split) == []


def test_another_entry_changed_is_refused(parent):
    before, split, after = merged_contract(parent)
    after["tests"][0] = dict(after["tests"][0], then=["something weaker"])
    errors = lt_split.contract_errors(before, after, split)
    assert any(e.startswith("SPLIT_OTHER_ENTRY") for e in errors), errors


@pytest.mark.parametrize("change", ["source-kept", "appended", "rules"])
def test_the_entries_are_the_source_replaced_in_place_and_nothing_else(parent, change):
    before, split, after = merged_contract(parent)
    t3 = next(t for t in before["tests"] if t["id"] == "T3")
    if change == "source-kept":
        after["tests"].append(t3)
    elif change == "appended":
        new = [t for t in after["tests"] if t["id"] in ("T5", "T6")]
        after["tests"] = [t for t in after["tests"] if t not in new] + new
    else:
        after["rules"] = after["rules"][:-1]
    errors = lt_split.contract_errors(before, after, split)
    assert any(e.startswith("SPLIT_CONTRACT") for e in errors), errors

