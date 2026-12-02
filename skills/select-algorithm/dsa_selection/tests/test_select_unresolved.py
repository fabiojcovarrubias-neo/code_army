"""CC-8 rows T-17 and T-18: conditions the catalogue cannot settle stay unresolved (seam S-3).

Expected values come from EDGE-6, B-6, CC-6's decidability paragraph, CC-10's adapter guard, CC-12
("absent `from_scratch`" applies to an entry with no usable library) and the run's recorded decision
that a wrong-typed nested value read by an imported create-contract function counts as missing data.
A `characteristics` value that is not a mapping is not here: the builder reports it (malformed_field),
so it never reaches the selector.
Every bound below is one the record would fail if `_cost_ok` ran on it, so an unresolved result
cannot come from the bound being met.

Hand-worked comparisons, in create-contract's `complexity.term_leq`: V^2 against V fails; E against
V^2 fails directly and holds after E -> V^2; E^2 against V^2 fails after E -> V^2, since it gives V^4.
"""
import pytest

from build_support import entry
from select_support import (ASSUMPTION, PRECONDITION, RATING, add_concept, add_problem, answered, built_copy,
                            candidate, cost, failed, implementation_of, native_of, rejected, request_for,
                            unresolved, unresolved_terms)

TARGET = "proof-unresolved"
V2 = [{"V": {"poly": 2.0}}]
E1 = [{"E": {"poly": 1.0}}]
E2 = [{"E": {"poly": 2.0}}]
V1 = [{"V": {"poly": 1.0}}]
BOUND_V = {"operation": None, "measure": "time", "case": "worst", "expr": "V"}
BOUND_V2 = {"operation": None, "measure": "time", "case": "worst", "expr": "V^2"}
BIG = {"loc_estimate": 900, "fits_500_loc": False, "notes": ""}
WANTED_DISTRIBUTED = {"timing": "asynchronous", "failures": "none", "communication": "message_passing"}

COST_CASES = {
    "proof-only-other-operation": ([cost("V^2", V2, operation="relax")], BOUND_V),
    "proof-wrong-case": ([cost("V^2", V2, case="best")], BOUND_V),
    "proof-wrong-measure": ([cost("V^2", V2, measure="space")], BOUND_V),
    "proof-wrong-model": ([cost("V^2", V2, model="pram")], BOUND_V),
    "proof-wrong-model-named": ([cost("V^2", V2)], {**BOUND_V, "models": ["pram"]}),
    "proof-incomparable-variable": ([cost("E", E1)], BOUND_V),
    "proof-match-only-lower": ([cost("V^2", V2, bound="Omega"), cost("V", V1, measure="space")], BOUND_V),
    "proof-match-only-incomplete": ([cost("V^2", V2, incomplete=True), cost("V", V1, measure="space")], BOUND_V),
}


def missing_data_concepts(data):
    added = [add_concept(data, concept_id, [TARGET], costs=costs) for concept_id, (costs, _) in COST_CASES.items()]
    return added + [
        add_concept(data, "proof-direct-variable-above", [TARGET], costs=[cost("V^2", V2)]),
        add_concept(data, "proof-after-relation-above", [TARGET], costs=[cost("E", E1)]),
        add_concept(data, "proof-after-relation-below", [TARGET], costs=[cost("E^2", E2)]),
        add_concept(data, "proof-compatible-case", [TARGET], costs=[cost("V^2", V2)]),
        add_concept(data, "proof-null-flags", [TARGET], stable=None, in_place=None, distributed_model=None),
        add_concept(data, "proof-no-determinism", [TARGET], drop=["determinism"]),
        add_concept(data, "proof-no-modes", [TARGET], drop=["modes"]),
        add_concept(data, "proof-no-from-scratch", [TARGET], implementations=[], drop=["from_scratch"]),
        add_concept(data, "proof-no-from-scratch-with-library", [TARGET], drop=["from_scratch"]),
        add_concept(data, "proof-no-implementations", [TARGET], from_scratch=BIG, drop=["implementations"]),
    ]


@pytest.fixture(scope="module")
def missing_copy(real_catalogue, tmp_path_factory):
    def change(data):
        add_problem(data, TARGET)
        added = missing_data_concepts(data)
        no_rating = add_concept(data, "proof-no-rating", [TARGET])
        del no_rating["characteristics"]["performance"]
        return [*added, no_rating]
    return built_copy(real_catalogue, tmp_path_factory.mktemp("missing"), change)


def target_answer(built, **fields):
    return answered(request_for(problem=TARGET, **fields), built.root, built.catalogue)


@pytest.mark.parametrize("concept_id", list(COST_CASES))
def test_t17_a_bound_with_no_decidable_record_stays_a_candidate_with_it_unresolved(missing_copy, concept_id):
    bound = COST_CASES[concept_id][1]
    out = target_answer(missing_copy, cost_bounds=[bound])
    assert "cost_bounds" in unresolved(candidate(out, concept_id))


def test_t17_a_record_variable_matching_directly_is_decided(missing_copy):
    assert "cost_bounds" in failed(rejected(target_answer(missing_copy, cost_bounds=[BOUND_V]), "proof-direct-variable-above"))
    kept = candidate(target_answer(missing_copy, cost_bounds=[BOUND_V2]), "proof-direct-variable-above")
    assert "cost_bounds" not in unresolved(kept)


def test_t17_a_record_variable_matching_after_param_relations_is_decided(missing_copy):
    relations = {"E": "V^2"}
    out = target_answer(missing_copy, cost_bounds=[BOUND_V2], param_relations=relations)
    assert "cost_bounds" not in unresolved(candidate(out, "proof-after-relation-above"))
    assert "cost_bounds" in failed(rejected(out, "proof-after-relation-below"))


def test_t17_the_same_record_without_the_relation_is_unresolved(missing_copy):
    out = target_answer(missing_copy, cost_bounds=[BOUND_V2])
    assert "cost_bounds" in unresolved(candidate(out, "proof-after-relation-above"))
    assert "cost_bounds" in unresolved(candidate(out, "proof-after-relation-below"))


def test_t17_a_compatible_different_case_is_decided(missing_copy):
    out = target_answer(missing_copy, cost_bounds=[{**BOUND_V, "case": "average"}])
    assert "cost_bounds" in failed(rejected(out, "proof-compatible-case"))


@pytest.mark.parametrize("constraint, value", [("stable_required", True), ("in_place_required", True),
                                               ("distributed", WANTED_DISTRIBUTED)])
def test_t17_a_null_recorded_flag_stays_a_candidate_with_it_unresolved(missing_copy, constraint, value):
    out = target_answer(missing_copy, **{constraint: value})
    assert constraint in unresolved(candidate(out, "proof-null-flags"))


def test_t17_an_absent_determinism_stays_a_candidate_with_it_unresolved(missing_copy):
    out = target_answer(missing_copy, determinism_allowed=["deterministic"])
    assert "determinism_allowed" in unresolved(candidate(out, "proof-no-determinism"))


def test_t17_absent_modes_stay_a_candidate_with_them_unresolved(missing_copy):
    out = target_answer(missing_copy, modes_required=["offline"])
    assert "modes_required" in unresolved(candidate(out, "proof-no-modes"))


def test_t17_an_absent_from_scratch_with_no_usable_library_leaves_the_budget_unresolved(missing_copy):
    out = target_answer(missing_copy)
    assert "loc_budget" in unresolved(candidate(out, "proof-no-from-scratch"))


def test_t17_an_absent_from_scratch_with_a_usable_library_satisfies_the_budget(missing_copy):
    out = target_answer(missing_copy)
    assert "loc_budget" not in unresolved(candidate(out, "proof-no-from-scratch-with-library"))


def test_t17_absent_implementations_with_a_large_estimate_leave_the_budget_unresolved(missing_copy):
    out = target_answer(missing_copy)
    assert "loc_budget" in unresolved(candidate(out, "proof-no-implementations"))


def test_t17_a_missing_weighted_rating_adds_an_unresolved_condition(missing_copy):
    row = candidate(target_answer(missing_copy), "proof-no-rating")
    assert unresolved_terms(row, RATING) == {"performance"}
    assert row["score"] is None
    assert row["within_tolerance"] is False


def test_t17_top_level_unresolved_lists_a_candidates_undecided_constraint(missing_copy):
    out = target_answer(missing_copy, stable_required=True)
    assert ("proof-null-flags", "stable_required") in {(item["id"], item["constraint"]) for item in out["unresolved"]}


def wrong_typed_concepts(data):
    """Each value an imported create-contract function would crash on, with the constraint it reaches."""
    usable = implementation_of(data, "pypi:networkx", "networkx")
    binding_text = native_of(data)
    binding_text["python_binding"] = "pip install something"
    binding_null = native_of(data)
    binding_null["python_binding"] = None
    assessment_text = implementation_of(data, "pypi:networkx", "networkx")
    assessment_text["assessment"] = "recommended"
    no_maturity = implementation_of(data, "pypi:networkx", "networkx")
    del no_maturity["maturity"]
    case_list = cost("V^2", V2, case=["worst"])
    model_list = cost("V^2", V2, model=["real_ram"])
    no_measure = cost("V^2", V2)
    del no_measure["measure"]
    terms_text = cost("V^2", "V^2")
    no_library = {"implementations": [], "from_scratch": BIG}
    return [
        add_concept(data, "proof-rating-text", [TARGET], ratings={"performance": "high"}),
        add_concept(data, "proof-rating-null", [TARGET], ratings={"performance": None}),
        add_concept(data, "proof-case-list", [TARGET], costs=[case_list]),
        add_concept(data, "proof-model-list", [TARGET], costs=[model_list]),
        add_concept(data, "proof-no-measure", [TARGET], costs=[no_measure]),
        add_concept(data, "proof-terms-text", [TARGET], costs=[terms_text]),
        add_concept(data, "proof-distributed-text", [TARGET], distributed_model="synchronous"),
        add_concept(data, "proof-distributed-no-timing", [TARGET], distributed_model={"communication": "shared_memory"}),
        add_concept(data, "proof-binding-text", [TARGET], **no_library, native_implementations=[binding_text]),
        add_concept(data, "proof-binding-null", [TARGET], **no_library, native_implementations=[binding_null]),
        add_concept(data, "proof-assessment-text", [TARGET], from_scratch=BIG, implementations=[assessment_text]),
        add_concept(data, "proof-no-maturity", [TARGET], from_scratch=BIG, implementations=[no_maturity]),
        add_concept(data, "proof-usable-beside", [TARGET], implementations=[usable]),
    ]


@pytest.fixture(scope="module")
def wrong_type_copy(real_catalogue, tmp_path_factory):
    def change(data):
        add_problem(data, TARGET)
        return wrong_typed_concepts(data)
    return built_copy(real_catalogue, tmp_path_factory.mktemp("wrong_type"), change)


@pytest.mark.parametrize("concept_id", ["proof-rating-text", "proof-rating-null"])
def test_t17_a_wrong_typed_rating_stays_a_candidate_with_it_unresolved(wrong_type_copy, concept_id):
    row = candidate(target_answer(wrong_type_copy), concept_id)
    assert unresolved_terms(row, RATING) >= {"performance"}
    assert row["score"] is None


@pytest.mark.parametrize("concept_id", ["proof-case-list", "proof-model-list", "proof-no-measure", "proof-terms-text"])
def test_t17_a_wrong_typed_cost_record_leaves_the_bound_unresolved(wrong_type_copy, concept_id):
    out = target_answer(wrong_type_copy, cost_bounds=[BOUND_V])
    assert "cost_bounds" in unresolved(candidate(out, concept_id))


@pytest.mark.parametrize("concept_id", ["proof-distributed-text", "proof-distributed-no-timing"])
def test_t17_a_wrong_typed_distributed_model_leaves_it_unresolved(wrong_type_copy, concept_id):
    out = target_answer(wrong_type_copy, distributed=WANTED_DISTRIBUTED)
    assert "distributed" in unresolved(candidate(out, concept_id))


@pytest.mark.parametrize("concept_id", ["proof-binding-text", "proof-binding-null", "proof-assessment-text",
                                        "proof-no-maturity"])
def test_t17_a_wrong_typed_library_record_leaves_the_budget_unresolved(wrong_type_copy, concept_id):
    out = target_answer(wrong_type_copy)
    assert "loc_budget" in unresolved(candidate(out, concept_id))


def test_t17_a_wrong_typed_sibling_leaves_the_others_ordinary(wrong_type_copy):
    out = target_answer(wrong_type_copy, cost_bounds=[BOUND_V2], distributed=WANTED_DISTRIBUTED)
    row = candidate(out, "proof-usable-beside")
    assert "loc_budget" not in unresolved(row)
    assert row["score"] == 1.0


def test_t18_a_precondition_is_unresolved_even_when_every_assumption_is_guaranteed(real_root, real_catalogue):
    avl_sort = entry(real_catalogue, "avl-sort")
    assert avl_sort["preconditions"]
    out = answered(request_for(problem="sort-comparison", assumptions_guaranteed=avl_sort["assumptions"]), real_root)
    row = candidate(out, "avl-sort")
    assert unresolved_terms(row, ASSUMPTION) == set()
    assert unresolved_terms(row, PRECONDITION) == set(avl_sort["preconditions"])
    listed = {(item["id"], item["constraint"], item["term"]) for item in out["unresolved"]}
    assert ("avl-sort", PRECONDITION, avl_sort["preconditions"][0]) in listed


def test_t18_a_concept_with_no_precondition_has_none_unresolved(real_root, real_catalogue):
    merge_sort = entry(real_catalogue, "merge-sort")
    assert not merge_sort["preconditions"]
    out = answered(request_for(problem="sort-comparison", assumptions_guaranteed=merge_sort["assumptions"]), real_root)
    assert unresolved_terms(candidate(out, "merge-sort"), PRECONDITION) == set()
