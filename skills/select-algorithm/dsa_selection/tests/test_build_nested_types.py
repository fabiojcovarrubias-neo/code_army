"""CC-8 row T-3, records with a wrong nested type, driven through `dsa.py build` (seam S-1).

Expected from B-3, EDGE-1 and CC-1's prohibition that a malformed catalogue record is neither dropped
silently nor filled in by a guess. B-18's required-field list governs a field the catalogue lacks, so
it does not cover a field present in the wrong form. The reason text `malformed_field:<field>` is not
in the contract; it follows the builder's `missing_field:<field>` form and the run's recorded decision.
"""
import json

import pytest

from build_support import (BP_C, C_A, CONCEPTS, PC, PC_BP, USES, assert_every_record_accounted_for,
                           entry, published_build, report, report_row)
from conftest import table

NON_STRING_ITEMS = [pytest.param(7, id="number"), pytest.param(None, id="null")]
OPERATIONS_CLASS = "ds_dictionary"
WRONG_OPERATIONS = [
    pytest.param("not a mapping", id="operations_not_a_mapping"),
    pytest.param({"search": "not a mapping"}, id="operation_not_a_mapping"),
    pytest.param({"search": {"definition": "d", "aliases": "find"}}, id="aliases_not_a_list"),
    pytest.param({"search": {"definition": "d", "aliases": [7]}}, id="alias_not_a_string"),
]


def assert_entry_reported_with_its_edges(root, catalogue_path, real_catalogue, field):
    row = report_row(root, "entry", "dijkstra")
    assert row["reason"] == f"malformed_field:{field}"

    dijkstra = entry(real_catalogue, "dijkstra")
    edges = {(e["table"], e["from"], e["to"]) for e in row["edges"]}
    for used in dijkstra["relations"]["uses"]:
        assert (USES, "dijkstra", used) in edges
    for item in dijkstra["implementations"]:
        assert (C_A, "dijkstra", item["library_id"]) in edges
    for problem in dijkstra["solves"]:
        assert any(t == BP_C and f.startswith(problem) and d == "dijkstra" for t, f, d in edges), problem

    published = {r["dsa_concept_id"] for r in table(root, CONCEPTS)}
    assert published == {e["id"] for e in real_catalogue["entries"]} - {"dijkstra"}
    assert not [r for r in table(root, BP_C) if r["dsa_concept_id"] == "dijkstra"]
    assert_every_record_accounted_for(root, json.loads(catalogue_path.read_text(encoding="utf-8")))


@pytest.mark.parametrize("item", NON_STRING_ITEMS)
def test_t03_entry_with_a_non_string_alias_is_reported_with_its_edges(tmp_path, real_catalogue, catalogue_copy, item):
    path = catalogue_copy(lambda data: entry(data, "dijkstra")["aliases"].append(item))
    root = published_build(path, tmp_path / "snapshot")
    assert_entry_reported_with_its_edges(root, path, real_catalogue, "aliases")


@pytest.mark.parametrize("item", NON_STRING_ITEMS)
def test_t03_entry_with_a_non_string_assumption_is_reported_with_its_edges(tmp_path, real_catalogue, catalogue_copy, item):
    path = catalogue_copy(lambda data: entry(data, "dijkstra")["assumptions"].append(item))
    root = published_build(path, tmp_path / "snapshot")
    assert_entry_reported_with_its_edges(root, path, real_catalogue, "assumptions")


@pytest.mark.parametrize("operations", WRONG_OPERATIONS)
def test_t03_class_with_wrong_shaped_operations_is_reported_with_its_edges(tmp_path, real_catalogue, catalogue_copy, operations):
    def change(data):
        data["vocab"]["operations"][OPERATIONS_CLASS] = operations

    path = catalogue_copy(change)
    root = published_build(path, tmp_path / "snapshot")
    row = report_row(root, "class", OPERATIONS_CLASS)
    assert row["reason"] == "malformed_field:operations"

    edges = {(e["table"], e["from"], e["to"]) for e in row["edges"]}
    problems = [p for p, v in real_catalogue["vocab"]["problems"].items() if v["class"] == OPERATIONS_CLASS]
    assert problems
    for problem in problems:
        assert any(t == PC_BP and f == OPERATIONS_CLASS and d.startswith(problem) for t, f, d in edges), problem

    assert OPERATIONS_CLASS not in {r["problem_class_id"] for r in table(root, PC)}
    assert len(report(root)) > 1
    assert_every_record_accounted_for(root, json.loads(path.read_text(encoding="utf-8")))
