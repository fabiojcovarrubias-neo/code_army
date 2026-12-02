"""CC-8 rows T-13, T-14, T-21, T-25 and T-29: the ontology walk through `dsa.py select` (seam S-3).

Expected values come from B-5, B-6, B-9, B-15, B-17, CC-2 "How select decides" and the raw catalogue:
dijkstra solves sssp-nonneg-weights and sssp-unweighted and requires nonneg_weights; bellman-ford
solves sssp-general-weights and sssp-nonneg-weights and requires nothing; global-min-cut splits into
:exact (global-min-cut-repeated-st) and :approximate (karger-contraction-min-cut).
T-13, T-25 and T-29 are guard rows; their wrong variants are applied in the mutant unit.
"""
import pytest

from build_support import BP_C, PC_BP
from conftest import table
from select_support import (ASSUMPTION, DENIED, DENIED_TERM, NOT_SUPPORTED, SSSP_GENERAL, SSSP_NONNEG,
                            UNKNOWN_ID, add_problem, answered, assert_no_candidates, built_copy, candidate,
                            conditions_of, failed, ids, rejected, request_for, select, unresolved_terms,
                            violation_of)

SPLIT_PROBLEM = "global-min-cut"
EXACT_ONLY = "global-min-cut-repeated-st"
APPROXIMATE_ONLY = "karger-contraction-min-cut"


def class_concepts(root, problem_class):
    """Every concept on any pattern of the class, read from the published walk tables."""
    patterns = {r["behavioral_pattern_id"] for r in table(root, PC_BP) if r["problem_class_id"] == problem_class}
    return {r["dsa_concept_id"] for r in table(root, BP_C) if r["behavioral_pattern_id"] in patterns}


def test_t13_dijkstra_under_general_weights_with_the_denial_names_non_support_and_the_denial(real_root):
    out = answered(request_for(problem=SSSP_GENERAL, assumptions_denied=[DENIED_TERM]), real_root)
    dijkstra = rejected(out, "dijkstra")
    assert {NOT_SUPPORTED, DENIED} <= failed(dijkstra)
    assert DENIED_TERM in violation_of(dijkstra, DENIED)["reason"]
    assert "dijkstra" not in ids(out["eligible"])
    assert "bellman-ford" in ids(out["eligible"])


def test_t13_dijkstra_under_general_weights_with_nothing_denied_names_non_support_only(real_root):
    out = answered(request_for(problem=SSSP_GENERAL), real_root)
    assert failed(rejected(out, "dijkstra")) == {NOT_SUPPORTED}
    assert "dijkstra" not in ids(out["eligible"])
    assert "bellman-ford" in ids(out["eligible"])


def test_t13_every_concept_reached_through_the_class_lands_as_candidate_or_rejected(real_root):
    out = answered(request_for(problem=SSSP_GENERAL), real_root)
    assert set(ids(out["eligible"])) | set(ids(out["ineligible_nearest"])) == class_concepts(real_root, "graph_paths")
    assert not set(ids(out["eligible"])) & set(ids(out["ineligible_nearest"]))
    assert ids(out["eligible"]) == ["bellman-ford"]


def test_t13_a_single_split_pattern_rejects_an_exact_only_concept_for_non_support(real_root):
    out = answered(request_for(patterns=[f"{SPLIT_PROBLEM}:approximate"]), real_root)
    assert NOT_SUPPORTED in failed(rejected(out, EXACT_ONLY))
    assert APPROXIMATE_ONLY in ids(out["eligible"])


def test_t14_a_guaranteed_assumption_leaves_dijkstra_a_candidate_with_it_satisfied(real_root):
    out = answered(request_for(problem=SSSP_NONNEG, assumptions_guaranteed=[DENIED_TERM]), real_root)
    dijkstra = candidate(out, "dijkstra")
    satisfied = {c["term"] for c in conditions_of(dijkstra, "satisfied") if c["constraint"] == ASSUMPTION}
    assert DENIED_TERM in satisfied
    assert DENIED_TERM not in unresolved_terms(dijkstra, ASSUMPTION)
    assert "dijkstra" not in {item["id"] for item in out["unresolved"]}


def test_t14_an_unmentioned_assumption_leaves_dijkstra_a_candidate_marked_unresolved(real_root):
    out = answered(request_for(problem=SSSP_NONNEG), real_root)
    dijkstra = candidate(out, "dijkstra")
    assert DENIED_TERM in unresolved_terms(dijkstra, ASSUMPTION)
    assert ("dijkstra", ASSUMPTION, DENIED_TERM) in {(i["id"], i["constraint"], i["term"]) for i in out["unresolved"]}


def test_t14_a_concept_requiring_nothing_has_no_assumption_conditions(real_root):
    out = answered(request_for(problem=SSSP_NONNEG), real_root)
    assert not unresolved_terms(candidate(out, "bellman-ford"), ASSUMPTION)


def test_t21_an_absent_problem_id_is_a_knowledge_gap_with_no_candidates(real_root):
    code, out = select(request_for(problem=UNKNOWN_ID), real_root)
    assert code == 0
    assert out["outcome"] == "knowledge_gap"
    assert_no_candidates(out)


def test_t21_an_absent_pattern_id_is_a_knowledge_gap_with_no_candidates(real_root):
    code, out = select(request_for(patterns=[UNKNOWN_ID]), real_root)
    assert code == 0
    assert out["outcome"] == "knowledge_gap"
    assert_no_candidates(out)


def test_t21_one_absent_id_beside_a_present_one_is_still_a_knowledge_gap(real_root):
    code, out = select(request_for(patterns=[SSSP_NONNEG, UNKNOWN_ID]), real_root)
    assert code == 0
    assert out["outcome"] == "knowledge_gap"
    assert_no_candidates(out)


@pytest.mark.parametrize("field", ["problem", "patterns"])
def test_t25_a_split_id_makes_the_concepts_of_every_split_pattern_candidates(real_root, field):
    named = SPLIT_PROBLEM if field == "problem" else [SPLIT_PROBLEM]
    out = answered(request_for(**{field: named}), real_root)
    for concept_id in (EXACT_ONLY, APPROXIMATE_ONLY):
        assert concept_id in ids(out["eligible"])
        assert concept_id not in ids(out["ineligible_nearest"])
    assert set(out["patterns"]) == {f"{SPLIT_PROBLEM}:exact", f"{SPLIT_PROBLEM}:approximate"}


@pytest.mark.parametrize("field", ["problem", "patterns"])
def test_t25_no_row_is_rejected_for_non_support_when_it_solves_the_split_problem(real_root, real_catalogue, field):
    named = SPLIT_PROBLEM if field == "problem" else [SPLIT_PROBLEM]
    out = answered(request_for(**{field: named}), real_root)
    solvers = {e["id"] for e in real_catalogue["entries"] if SPLIT_PROBLEM in (e.get("solves") or [])}
    assert solvers == {EXACT_ONLY, APPROXIMATE_ONLY}
    for row in out["ineligible_nearest"]:
        if row["id"] in solvers:
            assert NOT_SUPPORTED not in failed(row)


def test_t29_every_reached_concept_rejected_is_a_trace_with_no_candidates_not_a_gap(real_root):
    out = answered(request_for(problem=SSSP_GENERAL, determinism_allowed=["monte_carlo"]), real_root)
    assert out["eligible"] == []
    assert "determinism_allowed" in failed(rejected(out, "bellman-ford"))
    assert NOT_SUPPORTED in failed(rejected(out, "dijkstra"))


def test_t29_a_chosen_pattern_with_no_concepts_is_a_trace_with_no_candidates_not_a_gap(real_catalogue, tmp_path):
    def change(data):
        add_problem(data, "proof-no-concepts")
        data["classes"].append({"id": "proof_empty_class", "label": "Proof-only class"})
        add_problem(data, "proof-alone", "proof_empty_class")
        return []

    built = built_copy(real_catalogue, tmp_path, change)
    published = {r["behavioral_pattern_id"] for r in table(built.root, PC_BP)}
    assert {"proof-no-concepts", "proof-alone"} <= published

    sibling_rows = answered(request_for(problem="proof-no-concepts"), built.root, built.catalogue)
    assert sibling_rows["eligible"] == []
    assert NOT_SUPPORTED in failed(rejected(sibling_rows, "dijkstra"))

    nothing_reached = answered(request_for(problem="proof-alone"), built.root, built.catalogue)
    assert nothing_reached["eligible"] == []
    assert nothing_reached["ineligible_nearest"] == []
