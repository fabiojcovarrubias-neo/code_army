"""CC-8 rows T-15 and T-16: hard constraints through `dsa.py select` (seam S-3).

Expected values come from B-5, EDGE-6, CC-6's decidability paragraph and these raw records:
dijkstra is exact, deterministic and offline with time records V^2, E + V log V and V log V + E log V;
heap-sort has stable false; merge-sort has in_place false; synchronous-bfs-spanning-tree has
synchronous timing; sorted-array's only search record is O(log n) worst, and `lookup` is an alias of
search in ds_dictionary. `_distributed_violations`: a synchronous model covers only synchronous.
`_cost_ok` on a record V^2 against bound V is false, against V^2 is true.
T-16 is a guard row; its wrong variant is applied in the mutant unit.
"""
import pytest

from build_support import concept_row, entry
from select_support import (DENIED, DENIED_TERM, NOT_A_CONCRETE_CHOICE, NO_COMPLETE_COST, NOT_SUPPORTED,
                            SSSP_NONNEG, add_concept, add_problem, answered, built_copy, candidate, cost, failed,
                            ids, implementation_of, rejected, request_for, violation_of)

GUARANTEED = {"assumptions_guaranteed": [DENIED_TERM]}
SYNC_CONCEPT = "synchronous-bfs-spanning-tree"
SYNC_PROBLEM = "distributed-bfs-tree-sync"
V_SQUARED_TERMS = [{"V": {"poly": 2.0}}]
TARGET = "proof-constraints"


def dijkstra_request(**fields):
    return request_for(problem=SSSP_NONNEG, **GUARANTEED, **fields)


@pytest.mark.parametrize("constraint, wrong_value", [
    pytest.param("exactness_allowed", ["heuristic"], id="exactness"),
    pytest.param("determinism_allowed", ["monte_carlo"], id="determinism"),
    pytest.param("modes_required", ["streaming"], id="modes"),
    pytest.param("problem_classes", ["ds_sequence"], id="problem_classes"),
])
def test_t15_a_contradicted_field_rejects_dijkstra_and_names_itself(real_root, constraint, wrong_value):
    out = answered(dijkstra_request(**{constraint: wrong_value}), real_root)
    assert failed(rejected(out, "dijkstra")) == {constraint}


@pytest.mark.parametrize("constraint, right_value", [
    pytest.param("exactness_allowed", ["exact"], id="exactness"),
    pytest.param("determinism_allowed", ["deterministic"], id="determinism"),
    pytest.param("modes_required", ["offline"], id="modes"),
    pytest.param("problem_classes", ["graph_paths"], id="problem_classes"),
])
def test_t15_a_field_the_record_meets_keeps_dijkstra(real_root, constraint, right_value):
    out = answered(dijkstra_request(**{constraint: right_value}), real_root)
    candidate(out, "dijkstra")


def test_t15_a_candidate_failing_two_constraints_lists_both(real_root):
    out = answered(dijkstra_request(exactness_allowed=["heuristic"], determinism_allowed=["monte_carlo"]), real_root)
    assert failed(rejected(out, "dijkstra")) == {"exactness_allowed", "determinism_allowed"}


def test_t15_stable_required_rejects_a_recorded_unstable_sort_and_keeps_a_stable_one(real_root):
    out = answered(request_for(problem="sort-comparison", stable_required=True), real_root)
    assert failed(rejected(out, "heap-sort")) == {"stable_required"}
    candidate(out, "merge-sort")


def test_t15_in_place_required_rejects_a_recorded_out_of_place_sort_and_keeps_an_in_place_one(real_root):
    out = answered(request_for(problem="sort-comparison", in_place_required=True), real_root)
    assert failed(rejected(out, "merge-sort")) == {"in_place_required"}
    candidate(out, "heap-sort")


def test_t15_distributed_rejects_a_recorded_contradiction_and_keeps_a_match(real_root):
    wanted = {"timing": "asynchronous", "failures": "none", "communication": "message_passing"}
    out = answered(request_for(problem=SYNC_PROBLEM, distributed=wanted), real_root)
    assert failed(rejected(out, SYNC_CONCEPT)) == {"distributed"}

    wanted = {"timing": "synchronous", "failures": "none", "communication": "message_passing"}
    out = answered(request_for(problem=SYNC_PROBLEM, distributed=wanted), real_root)
    candidate(out, SYNC_CONCEPT)


def test_t15_a_cost_bound_below_the_record_rejects_and_one_above_keeps(real_root):
    below = {"operation": None, "measure": "time", "case": "worst", "expr": "V"}
    out = answered(dijkstra_request(cost_bounds=[below]), real_root)
    assert failed(rejected(out, "dijkstra")) == {"cost_bounds"}

    above = {"operation": None, "measure": "time", "case": "worst", "expr": "V^2"}
    candidate(answered(dijkstra_request(cost_bounds=[above]), real_root), "dijkstra")


@pytest.mark.parametrize("classes", [pytest.param(None, id="without_problem_classes"),
                                     pytest.param(["ds_dictionary"], id="with_problem_classes")])
def test_t15_a_cost_bound_written_with_a_class_alias_resolves_before_the_check(real_root, classes):
    below = {"operation": "lookup", "measure": "time", "case": "worst", "expr": "loglog n"}
    out = answered(request_for(problem="dictionary-ordered", problem_classes=classes, cost_bounds=[below]), real_root)
    assert "cost_bounds" in failed(rejected(out, "sorted-array"))

    above = {"operation": "lookup", "measure": "time", "case": "worst", "expr": "log n"}
    out = answered(request_for(problem="dictionary-ordered", problem_classes=classes, cost_bounds=[above]), real_root)
    assert "cost_bounds" not in {c["constraint"] for c in candidate(out, "sorted-array")["conditions"]
                                 if c["outcome"] == "unresolved"}


def test_t15_a_denied_assumption_on_a_supported_pattern_names_the_denial_and_not_non_support(real_root):
    out = answered(request_for(problem=SSSP_NONNEG, assumptions_denied=[DENIED_TERM]), real_root)
    dijkstra = rejected(out, "dijkstra")
    assert failed(dijkstra) == {DENIED}
    assert DENIED_TERM in violation_of(dijkstra, DENIED)["reason"]


@pytest.fixture(scope="module")
def loc_copy(real_catalogue, tmp_path_factory):
    def change(data):
        add_problem(data, TARGET)
        library = implementation_of(data, "pypi:networkx", "networkx")
        return [
            add_concept(data, "proof-no-library-550", [TARGET], implementations=[],
                        from_scratch={"loc_estimate": 550, "fits_500_loc": False, "notes": ""}),
            add_concept(data, "proof-no-library-500", [TARGET], implementations=[],
                        from_scratch={"loc_estimate": 500, "fits_500_loc": True, "notes": ""}),
            add_concept(data, "proof-library-550", [TARGET], implementations=[library],
                        from_scratch={"loc_estimate": 550, "fits_500_loc": False, "notes": ""}),
        ]
    return built_copy(real_catalogue, tmp_path_factory.mktemp("loc"), change)


@pytest.mark.parametrize("budget", [pytest.param(600, id="request_600_capped_at_500"),
                                    pytest.param(None, id="absent_means_500")])
def test_t15_no_usable_library_and_an_estimate_of_550_is_rejected(loc_copy, budget):
    out = answered(request_for(problem=TARGET, loc_budget=budget), loc_copy.root, loc_copy.catalogue)
    assert failed(rejected(out, "proof-no-library-550")) == {"loc_budget"}


def test_t15_an_estimate_of_exactly_500_is_within_the_budget(loc_copy):
    out = answered(request_for(problem=TARGET), loc_copy.root, loc_copy.catalogue)
    candidate(out, "proof-no-library-500")


def test_t15_a_request_budget_below_500_applies(loc_copy):
    out = answered(request_for(problem=TARGET, loc_budget=400), loc_copy.root, loc_copy.catalogue)
    assert failed(rejected(out, "proof-no-library-500")) == {"loc_budget"}


def test_t15_a_usable_library_keeps_an_estimate_over_the_budget(loc_copy):
    out = answered(request_for(problem=TARGET, loc_budget=600), loc_copy.root, loc_copy.catalogue)
    candidate(out, "proof-library-550")


@pytest.fixture(scope="module")
def concrete_copy(real_catalogue, tmp_path_factory):
    def change(data):
        add_problem(data, TARGET)
        complete = cost("V^2", V_SQUARED_TERMS)
        lower = cost("V^2", V_SQUARED_TERMS, bound="Omega")
        incomplete = cost("V^2", V_SQUARED_TERMS, incomplete=True)
        return [
            add_concept(data, "proof-technique", [TARGET], kind="technique"),
            add_concept(data, "proof-paradigm", [TARGET], kind="paradigm"),
            add_concept(data, "proof-analysis", [TARGET], problem_class="analysis_technique"),
            add_concept(data, "proof-design", [TARGET], problem_class="design_paradigm"),
            add_concept(data, "proof-only-lower", [TARGET], costs=[lower]),
            add_concept(data, "proof-only-incomplete", [TARGET], costs=[incomplete]),
            add_concept(data, "proof-lower-and-incomplete", [TARGET], costs=[lower, incomplete]),
            add_concept(data, "proof-no-costs", [TARGET], costs=[]),
            add_concept(data, "proof-complete-and-lower", [TARGET], costs=[complete, lower]),
        ]
    return built_copy(real_catalogue, tmp_path_factory.mktemp("concrete"), change)


@pytest.mark.parametrize("concept_id", ["proof-technique", "proof-paradigm", "proof-analysis", "proof-design"])
def test_t16_a_recorded_kind_or_class_is_rejected_as_not_a_concrete_choice(concrete_copy, concept_id):
    out = answered(request_for(problem=TARGET), concrete_copy.root, concrete_copy.catalogue)
    row = rejected(out, concept_id)
    assert NOT_A_CONCRETE_CHOICE in failed(row)
    assert NOT_SUPPORTED not in failed(row)


@pytest.mark.parametrize("concept_id", ["proof-only-lower", "proof-only-incomplete", "proof-lower-and-incomplete"])
def test_t16_only_lower_bound_or_incomplete_costs_are_rejected(concrete_copy, concept_id):
    out = answered(request_for(problem=TARGET), concrete_copy.root, concrete_copy.catalogue)
    assert failed(rejected(out, concept_id)) == {NO_COMPLETE_COST}


@pytest.mark.parametrize("concept_id", ["proof-no-costs", "proof-complete-and-lower"])
def test_t16_no_costs_or_one_complete_cost_is_not_rejected_by_this_rule(concrete_copy, concept_id):
    out = answered(request_for(problem=TARGET), concrete_copy.root, concrete_copy.catalogue)
    assert concept_id in ids(out["eligible"])


def test_t16_a_real_paradigm_solving_the_chosen_problem_is_rejected_as_not_a_concrete_choice(real_root):
    out = answered(request_for(patterns=["llm-pipeline-specification"]), real_root)
    assert NOT_A_CONCRETE_CHOICE in failed(rejected(out, "declarative-llm-programs"))


@pytest.mark.parametrize(
    ("concept_id", "pattern"),
    [("storm-perspective-guided-research", "grounded-long-form-report-generation"), ("agent-evaluation-harness", "agent-system-evaluation")],
)
def test_t16_a_technique_in_an_agentic_class_is_a_candidate(real_root, real_catalogue, concept_id, pattern):
    """CQ-45: these classes record their agentic methods as techniques, and they are what a caller builds."""
    assert entry(real_catalogue, concept_id)["kind"] == "technique"
    out = answered(request_for(patterns=[pattern]), real_root)
    candidate(out, concept_id)


def test_t16_an_algorithm_in_agent_control_is_a_candidate_though_its_concept_type_is_agentic(real_root, real_catalogue):
    react = entry(real_catalogue, "react")
    assert (react["kind"], react["problem_class"]) == ("algorithm", "agent_control")
    assert concept_row(real_root, "react")["concept_type"] == "AGENTIC_METHOD"
    out = answered(request_for(problem="tool-using-task-completion"), real_root)
    candidate(out, "react")
