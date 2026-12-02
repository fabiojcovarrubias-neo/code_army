"""CC-8 row T-19: ranking through `dsa.py select` (seam S-3), with scores worked by hand.

Expected from B-7, TRD-2, CC-10 "Ranking" and create-contract's `encyclopedia.score`:
round(sum(weight * rating) / (5 * sum(weights)), 4). With weights performance 9 and robustness 1 the
denominator is 50, so ratings (5, 5) give 1.0, (4, 5) give 0.82, (4, 4) give 0.8, (3, 3) give 0.6,
(2, 2) give 0.4 and (1, 1) give 0.2. CC-12: a `None` score sorts after every numeric score; a missing
simplicity rating sorts last in its tie and adds an unresolved condition.
"""
import pytest

from select_support import (NOT_SUPPORTED, RATING, add_concept, add_problem, answered, built_copy, candidate,
                            failed, ids, rejected, request_for, unresolved_terms)

TARGET = "proof-ranking"
WEIGHTS = {"performance": 9, "robustness": 1}
TEXT = ["a free-text precondition"]

# id: (performance, robustness, simplicity, preconditions, expected score)
RANKED = {
    "top-unresolved": (5, 5, 1, TEXT, 1.0),
    "tolerance-unresolved": (4, 5, 1, TEXT, 0.82),
    "tolerance-clean": (4, 4, 5, [], 0.8),
    "tie-z-fewer-unresolved": (3, 3, 1, [], 0.6),
    "tie-a-more-unresolved": (3, 3, 5, TEXT, 0.6),
    "simple-z-high": (2, 2, 5, [], 0.4),
    "simple-a-low": (2, 2, 1, [], 0.4),
    "id-a": (1, 1, 3, [], 0.2),
    "id-b": (1, 1, 3, [], 0.2),
}
EXPECTED_ORDER = list(RANKED) + ["no-simplicity", "no-performance"]


def ranking_concepts(data):
    added = [add_concept(data, concept_id, [TARGET], preconditions=preconditions,
                         ratings={"performance": performance, "robustness": robustness, "simplicity": simplicity})
             for concept_id, (performance, robustness, simplicity, preconditions, _) in RANKED.items()]
    no_simplicity = add_concept(data, "no-simplicity", [TARGET], ratings={"performance": 1, "robustness": 1})
    del no_simplicity["characteristics"]["simplicity"]
    no_performance = add_concept(data, "no-performance", [TARGET], ratings={"robustness": 5})
    del no_performance["characteristics"]["performance"]
    failing = add_concept(data, "failed-top", [TARGET], determinism="monte_carlo",
                          ratings={"performance": 5, "robustness": 5, "simplicity": 5})
    return [*added, no_simplicity, no_performance, failing]


@pytest.fixture(scope="module")
def ranked_answer(real_catalogue, tmp_path_factory):
    def change(data):
        add_problem(data, TARGET)
        return ranking_concepts(data)
    built = built_copy(real_catalogue, tmp_path_factory.mktemp("ranking"), change)
    request = request_for(problem=TARGET, weights=WEIGHTS, determinism_allowed=["deterministic"])
    return answered(request, built.root, built.catalogue)


def test_t19_the_whole_order_is_score_then_fewer_unresolved_then_simplicity_then_id(ranked_answer):
    assert ids(ranked_answer["eligible"]) == EXPECTED_ORDER


@pytest.mark.parametrize("concept_id", list(RANKED))
def test_t19_each_score_equals_the_hand_computed_value(ranked_answer, concept_id):
    assert candidate(ranked_answer, concept_id)["score"] == RANKED[concept_id][4]


def test_t19_a_candidate_with_unresolved_conditions_and_a_higher_score_ranks_first(ranked_answer):
    assert ids(ranked_answer["eligible"])[0] == "top-unresolved"
    assert ids(ranked_answer["eligible"]).index("tolerance-unresolved") < ids(ranked_answer["eligible"]).index("tolerance-clean")


def test_t19_a_score_within_tolerance_is_not_a_tie(ranked_answer):
    order = ids(ranked_answer["eligible"])
    assert 0.8 >= 0.9 * 0.82
    assert order.index("tolerance-unresolved") == order.index("tolerance-clean") - 1


def test_t19_the_tolerance_flag_comes_from_the_top_numeric_score(ranked_answer):
    assert candidate(ranked_answer, "top-unresolved")["within_tolerance"] is True
    assert candidate(ranked_answer, "tolerance-unresolved")["within_tolerance"] is False
    assert candidate(ranked_answer, "no-performance")["within_tolerance"] is False


def test_t19_a_failed_constraint_outranks_any_score(ranked_answer):
    row = rejected(ranked_answer, "failed-top")
    assert row["score"] == 1.0
    assert failed(row) == {"determinism_allowed"}
    assert "failed-top" not in ids(ranked_answer["eligible"])


def test_t19_a_none_score_sorts_after_every_numeric_score(ranked_answer):
    row = candidate(ranked_answer, "no-performance")
    assert row["score"] is None
    assert ids(ranked_answer["eligible"])[-1] == "no-performance"


def test_t19_a_missing_simplicity_rating_sorts_last_in_its_tie_and_adds_an_unresolved_condition(ranked_answer):
    row = candidate(ranked_answer, "no-simplicity")
    assert row["score"] == 0.2
    assert unresolved_terms(row, RATING) == {"simplicity"}


def test_t19_rejected_rows_are_ordered_by_score_then_id(ranked_answer):
    rows = ranked_answer["ineligible_nearest"]
    assert NOT_SUPPORTED in failed(rejected(ranked_answer, "dijkstra"))
    numeric = [row for row in rows if row["score"] is not None]
    assert numeric == sorted(numeric, key=lambda row: (-row["score"], row["id"]))
    assert rows[:len(numeric)] == numeric
