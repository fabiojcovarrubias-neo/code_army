"""Boundary binding on the test source (schema "Boundary binding"): one call's arguments, with one
parametrize row or one @example, must supply a boundary's values together."""

from __future__ import annotations

import pytest
from conftest import make_split_project, split_evaluation, split_write, write_files
from lt_source_checks import boundary_bindings

HEAD = "import pytest\nfrom hypothesis import example, given, strategies as st\n\n"
HEAD += "from billing.split import split_bill\n\n\n"


def bind(project, rows=None, evaluation=None):
    return boundary_bindings(project, rows or split_write()["tests"], evaluation or split_evaluation())  # noqa: E501


def only_bd1(evaluation: dict) -> dict:
    evaluation["boundaries"] = [b for b in evaluation["boundaries"] if b["id"] == "BD1"]
    return evaluation


def claim_bd1_in(project, source: str, kind: str = "table"):
    """T3 rewritten as `source` (its function `test_edges`), claiming BD1 alone."""
    write_files(project, {"tests/test_split_rejections.py": HEAD + source})
    rows = split_write()["tests"]
    rows[2].update(boundaries=["BD1"], kind=kind)
    return bind(project, rows, only_bd1(split_evaluation()))


@pytest.fixture
def project(tmp_path):
    return make_split_project(tmp_path / "p")


def test_every_boundary_of_the_split_project_binds_jointly(project):
    bindings, errors = bind(project)
    assert errors == []
    assert {bid: b["binding"] for bid, b in bindings.items()} == {
        "BD1": "joint", "BD2": "joint", "BD3": "joint", "BD4": "joint"}
    assert bindings["BD1"]["test"] == "T3"


def test_a_renamed_test_parameter_binds_through_the_call(project):
    source = ('@pytest.mark.parametrize("total, n", [(10, 0)])\n'
              "def test_edges(total, n):\n    with pytest.raises(ValueError):\n"
              "        split_bill(total, n)\n")
    bindings, errors = claim_bd1_in(project, source)
    assert errors == [] and bindings["BD1"]["binding"] == "joint"


def test_values_split_across_two_rows_are_refused(project):
    source = ('@pytest.mark.parametrize("total_cents, people, expected", [(10, 1, [10]), (0, 0, ValueError)])\n'  # noqa: E501
              "def test_edges(total_cents, people, expected):\n    split_bill(total_cents, people)\n")  # noqa: E501
    _, errors = claim_bd1_in(project, source)
    assert any("BD1" in e and "not found" in e for e in errors)


def test_stacked_parametrize_rows_combine_as_a_product(project):
    source = ('@pytest.mark.parametrize("total", [10, 20])\n@pytest.mark.parametrize("people", [0])\n'  # noqa: E501
              "def test_edges(total, people):\n    with pytest.raises(ValueError):\n"
              "        split_bill(total, people)\n")
    bindings, errors = claim_bd1_in(project, source)
    assert errors == [] and bindings["BD1"]["binding"] == "joint"


def test_a_literal_bound_to_the_wrong_argument_is_refused(project):
    source = "def test_edges():\n    with pytest.raises(ValueError):\n        split_bill(0, 10)\n"
    _, errors = claim_bd1_in(project, source)
    assert any("BD1" in e for e in errors)


def test_keyword_literals_bind_by_name(project):
    source = ("def test_edges():\n    with pytest.raises(ValueError):\n"
              "        split_bill(people=0, total_cents=10)\n")
    bindings, errors = claim_bd1_in(project, source)
    assert errors == [] and bindings["BD1"]["binding"] == "joint"


def test_a_boundary_claimed_by_a_property_without_an_example_is_refused(project):
    source = ("@given(st.integers(0, 10), st.integers(0, 5))\n"
              "def test_edges(total, people):\n    split_bill(total, people)\n")
    _, errors = claim_bd1_in(project, source, kind="property")
    assert any("BD1" in e and "not found" in e for e in errors)


def test_one_example_on_a_property_binds_and_two_half_examples_do_not(project):
    joint = ("@given(st.integers(0, 10), st.integers(0, 5))\n@example(10, 0)\n"
             "def test_edges(total, people):\n    split_bill(total, people)\n")
    bindings, errors = claim_bd1_in(project, joint, kind="property")
    assert errors == [] and bindings["BD1"]["binding"] == "joint"
    split = ("@given(st.integers(0, 10), st.integers(0, 5))\n@example(10, 1)\n@example(0, 0)\n"
             "def test_edges(total, people):\n    split_bill(total, people)\n")
    _, errors = claim_bd1_in(project, split, kind="property")
    assert any("BD1" in e for e in errors)


def test_an_example_maps_onto_the_parameters_given_fills(project):
    source = ("@given(people=st.integers(0, 5))\n@example(people=0)\n"
              '@pytest.mark.parametrize("total", [10])\n'
              "def test_edges(total, people):\n    split_bill(total, people)\n")
    bindings, errors = claim_bd1_in(project, source, kind="property")
    assert errors == [] and bindings["BD1"]["binding"] == "joint"


def test_a_packed_row_is_accepted_by_presence_and_flagged(project):
    source = ('@pytest.mark.parametrize("args, expected", [((10, 0), ValueError)])\n'
              "def test_edges(args, expected):\n    with pytest.raises(expected):\n"
              "        split_bill(*args)\n")
    bindings, errors = claim_bd1_in(project, source)
    assert errors == [] and bindings["BD1"]["binding"] == "presence"


def test_presence_needs_every_value_as_a_literal(project):
    source = ('@pytest.mark.parametrize("args", [(10, 5)])\n'
              "def test_edges(args):\n    split_bill(*args)\n")
    _, errors = claim_bd1_in(project, source)
    assert any("BD1" in e for e in errors)


def test_true_is_not_one(project):
    evaluation = only_bd1(split_evaluation())
    evaluation["boundaries"][0]["args"] = {"total_cents": 10, "people": 1}
    write_files(project, {"tests/test_split_rejections.py": HEAD + (
        "def test_edges():\n    assert split_bill(10, True) == [10]\n")})
    rows = split_write()["tests"]
    rows[2]["boundaries"] = ["BD1"]
    _, errors = bind(project, rows, evaluation)
    assert any("BD1" in e for e in errors)


def test_a_boundary_on_a_second_seam_binds_to_that_seams_call(project):
    second = {"name": "billing.split.round_cents", "path": "src/billing/split.py",
              "symbol": "round_cents", "signature": "def round_cents(value)"}
    evaluation = split_evaluation()
    evaluation["seams"].append(second)
    evaluation["boundaries"] = [{"id": "BD5", "rule": "R1", "seam": second["name"],
                                 "args": {"value": 7}, "expect": "7"}]
    rows = split_write()["tests"]
    rows[0].update(boundaries=["BD5"], stubs=rows[0]["stubs"] + [
        {"path": second["path"], "symbol": "round_cents", "signature": second["signature"]}])
    header = "from billing.split import round_cents, split_bill\n\n\n"
    write_files(project, {"tests/test_split_properties.py": header + (
        "def test_shares_sum_to_total():\n    assert split_bill(7, 1) == [round_cents(3)]\n")})
    _, errors = bind(project, rows, evaluation)
    assert any("BD5" in e for e in errors)
    write_files(project, {"tests/test_split_properties.py": header + (
        "def test_shares_sum_to_total():\n    assert split_bill(3, 1) == [round_cents(7)]\n")})
    bindings, errors = bind(project, rows, evaluation)
    assert errors == [] and bindings["BD5"]["binding"] == "joint"


@pytest.mark.parametrize("store", ["people = 1", "people += 1", "for people in (1, 2):\n        pass",  # noqa: E501
                                   "(people := 1)", "del people\n    people = 1"])
def test_a_parameter_reassigned_before_the_call_does_not_bind(project, store):
    source = ('@pytest.mark.parametrize("total_cents, people", [(10, 0)])\n'
              f"def test_edges(total_cents, people):\n    {store}\n    split_bill(total_cents, people)\n")  # noqa: E501
    bindings, errors = claim_bd1_in(project, source)
    assert bindings.get("BD1", {}).get("binding") != "joint", bindings
