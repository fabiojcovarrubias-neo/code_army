"""Audit-found behaviours outside CC-8's rows, through `dsa.py select` (seam S-3).

B-9 and B-19: a request naming no id, or holding a field of the wrong form, is a request error, never a
trace or a snapshot error. CC-10 and OR-1: a skill that fails while importing gives `rules_unavailable`.
"""
import pytest

from select_support import (SSSP_NONNEG, UNKNOWN_ID, add_concept, add_problem, answered, built_copy, candidate, cost, request_for,
                            select, unresolved)

BAD_BOUND = {"operation": None, "measure": "time", "case": "worst", "expr": "V ^ ^"}
NINES = "9" * 400


@pytest.mark.parametrize("fields", [
    pytest.param({"problem": None}, id="null_problem"),
    pytest.param({"patterns": [None]}, id="null_pattern"),
    pytest.param({"patterns": []}, id="no_patterns"),
    pytest.param({"patterns": "abc"}, id="text_patterns"),
])
def test_a_request_naming_no_real_id_is_a_request_error(real_root, fields):
    code, out = select({"id": "c", "summary": "s", "weights": {"performance": 1}, **fields}, real_root)
    assert (code, out["outcome"]) == (2, "request_error")


@pytest.mark.parametrize("fields", [
    pytest.param({"assumptions_denied": 5}, id="denied"),
    pytest.param({"modes_required": 5}, id="modes"),
    pytest.param({"cost_bounds": [BAD_BOUND]}, id="unparseable_bound"),
    pytest.param({"param_relations": {"E": None}}, id="null_relation"),
    pytest.param({"param_relations": {"E": "(" * 2000 + "V"}}, id="relation_too_deep"),
    pytest.param({"cost_bounds": [{**BAD_BOUND, "expr": "(" * 2000 + "V"}]}, id="bound_too_deep"),
    pytest.param({"cost_bounds": [{**BAD_BOUND, "expr": f"V^{NINES} / V^{NINES}"}]}, id="exponent_too_large"),
    pytest.param({"stable_required": "false"}, id="flag_as_text"),
    pytest.param({"distributed": {"timing": "eventually", "failures": "none"}}, id="unknown_timing"),
    pytest.param({"distributed": {"failures": "crash"}}, id="no_timing"),
    pytest.param({"weights": {"performance": 10 ** 400}}, id="oversized_weight"),
])
def test_a_field_of_the_wrong_form_is_a_request_error_not_a_snapshot_error(real_root, fields):
    code, out = select(request_for(problem=SSSP_NONNEG, **fields), real_root)
    assert (code, out["outcome"]) == (2, "request_error")


def test_a_skill_that_fails_while_importing_gives_rules_unavailable(real_root, tmp_path):
    (tmp_path / "encyclopedia.py").write_text("def broken(:\n", encoding="utf-8")
    code, out = select(request_for(problem=SSSP_NONNEG), real_root, env={"CREATE_CONTRACT_SCRIPTS": str(tmp_path)})
    assert (code, out["outcome"]) == (2, "rules_unavailable")


TARGET = "proof-forms"
ALONE = "proof-forms-alone"
BOUND_V = {"operation": None, "measure": "time", "case": "worst", "expr": "V"}


@pytest.fixture(scope="module")
def forms_copy(real_catalogue, tmp_path_factory):
    def change(data):
        add_problem(data, TARGET)
        data["classes"].append({"id": "proof_forms_class", "label": "Proof-only class"})
        add_problem(data, ALONE, "proof_forms_class")
        huge_rating = add_concept(data, "proof-huge-rating", [TARGET])
        huge_rating["characteristics"]["performance"] = 10 ** 400
        return [
            huge_rating,
            add_concept(data, "proof-no-costs-alone", [ALONE], costs=[]),
            add_concept(data, "proof-empty-terms", [TARGET], costs=[cost("V^2", [])]),
            add_concept(data, "proof-empty-powers", [TARGET], costs=[cost("V^2", [{"V": {}}])]),
            add_concept(data, "proof-unknown-power", [TARGET], costs=[cost("V^2", [{"V": {"power": 2}}])]),
            add_concept(data, "proof-huge-power", [TARGET], costs=[cost("V^2", [{"E": {"poly": 10 ** 400}}])]),
        ]
    return built_copy(real_catalogue, tmp_path_factory.mktemp("forms"), change)


def test_a_bad_bound_is_a_request_error_though_no_reached_concept_has_a_cost(forms_copy):
    code, out = select(request_for(problem=ALONE, cost_bounds=[BAD_BOUND]), forms_copy.root, forms_copy.catalogue)
    assert (code, out["outcome"]) == (2, "request_error")


@pytest.mark.parametrize("concept_id", ["proof-empty-terms", "proof-empty-powers", "proof-unknown-power",
                                        "proof-huge-power"])
def test_a_cost_record_saying_nothing_about_growth_leaves_the_bound_unresolved(forms_copy, concept_id):
    out = answered(request_for(problem=TARGET, cost_bounds=[BOUND_V], param_relations={"E": "V^2"}), forms_copy.root,
                   forms_copy.catalogue)
    assert "cost_bounds" in unresolved(candidate(out, concept_id))


def test_an_oversized_rating_is_unresolved_not_a_crash(forms_copy):
    row = candidate(answered(request_for(problem=TARGET), forms_copy.root, forms_copy.catalogue), "proof-huge-rating")
    assert row["score"] is None


def test_a_malformed_request_naming_an_absent_id_is_a_request_error_not_a_gap(real_root):
    code, out = select(request_for(problem=UNKNOWN_ID, cost_bounds=[BAD_BOUND]), real_root)
    assert (code, out["outcome"]) == (2, "request_error")


def test_a_request_file_nested_too_deep_is_a_request_error(real_root):
    code, out = select("[" * 100000, real_root)
    assert (code, out["outcome"]) == (2, "request_error")


def test_an_id_holding_a_lone_surrogate_still_prints_one_json_object(real_root):
    code, out = select('{"patterns": ["\\ud800"], "weights": {"performance": 1}}', real_root)
    assert (code, out["outcome"]) == (0, "knowledge_gap")
