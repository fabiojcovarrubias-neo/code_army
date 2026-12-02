"""CC-8 rows T-23 and T-24: malformed requests and framework components (seam S-3).

Expected from B-19, EDGE-10, CC-2 "What a request contains" and create-contract's requirements block
(`weights` are finite, non-negative and have a positive sum). The `condition` key and its values are
this proof's reading, since EDGE-10 says the error names the condition and CC-12 leaves key names open.
Not asserted, because the contract leaves them open: absent `weights`, an unknown characteristic name
and the top-three share check (CC-12 CP1 and CP2).
"""
import pytest

from select_support import (DENIED_TERM, SSSP_NONNEG, UNKNOWN_ID, answered, assert_no_candidates, request_for, select)

UNKNOWN_TERM = "zzz_not_a_term"
FRAMEWORK = {"framework": True, "framework_reason": "LangGraph owns this orchestration",
             "sources": ["https://docs.langchain.com/langgraph"], "pinned_version": "1.0.0"}


def assert_request_error(result, condition):
    code, out = result
    assert code == 2
    assert out["outcome"] == "request_error"
    assert out["condition"] == condition
    assert out["outcome"] != "knowledge_gap"
    assert_no_candidates(out)


def test_t23_unparseable_json_is_a_request_error(real_root):
    assert_request_error(select("{not json", real_root), "unparseable_json")


def test_t23_an_unknown_field_is_a_request_error_naming_it(real_root):
    code, out = select(request_for(problem=SSSP_NONNEG, bogus_field=1), real_root)
    assert_request_error((code, out), "unknown_field")
    assert "bogus_field" in out["reason"]


def test_t23_an_assumption_both_guaranteed_and_denied_is_a_request_error_naming_it(real_root):
    request = request_for(problem=SSSP_NONNEG, assumptions_guaranteed=[DENIED_TERM], assumptions_denied=[DENIED_TERM])
    code, out = select(request, real_root)
    assert_request_error((code, out), "guaranteed_and_denied")
    assert DENIED_TERM in out["reason"]


def test_t23_patterns_with_problem_is_a_request_error(real_root):
    request = request_for(problem=SSSP_NONNEG, patterns=[SSSP_NONNEG])
    assert_request_error(select(request, real_root), "patterns_and_problem")


def test_t23_neither_patterns_nor_problem_is_a_request_error(real_root):
    assert_request_error(select(request_for(), real_root), "no_patterns_or_problem")


def test_t23_a_denied_term_unknown_to_the_snapshot_is_a_request_error_naming_it(real_root):
    code, out = select(request_for(problem=SSSP_NONNEG, assumptions_denied=[UNKNOWN_TERM]), real_root)
    assert_request_error((code, out), "unknown_denied_term")
    assert UNKNOWN_TERM in out["reason"]


@pytest.mark.parametrize("weights", [
    pytest.param("fast", id="not_a_mapping"),
    pytest.param({"performance": "high"}, id="not_a_number"),
    pytest.param({"performance": -1}, id="negative"),
    pytest.param({"performance": 0}, id="zero_sum"),
    pytest.param({}, id="empty"),
])
def test_t23_invalid_weights_are_a_request_error(real_root, weights):
    assert_request_error(select(request_for(problem=SSSP_NONNEG, weights=weights), real_root), "invalid_weights")


def test_t23_a_known_denied_term_with_valid_weights_is_not_an_error(real_root):
    answered(request_for(problem=SSSP_NONNEG, assumptions_denied=[DENIED_TERM]), real_root)


def assert_not_selected(result):
    code, out = result
    assert code == 0
    assert out["outcome"] == "not_selected"
    assert "framework" in out["reason"].lower()
    assert_no_candidates(out)


def framework_component(**fields):
    return {"id": "orchestrator", "summary": "route a conversation between agents", **FRAMEWORK, **fields}


def test_t24_a_framework_component_with_no_problem_is_not_selected_even_with_no_snapshot(tmp_path):
    root = tmp_path / "no_snapshot"
    assert_not_selected(select(framework_component(), root))
    assert not root.exists()


def test_t24_a_framework_component_naming_an_absent_problem_is_not_selected(real_root):
    assert_not_selected(select(framework_component(problem=UNKNOWN_ID), real_root))


def test_t24_the_framework_check_runs_before_the_malformed_request_rules(real_root):
    assert_not_selected(select(framework_component(problem=SSSP_NONNEG, patterns=[SSSP_NONNEG]), real_root))


def test_t24_framework_false_runs_normally_with_the_framework_fields_accepted(real_root):
    out = answered(request_for(problem=SSSP_NONNEG, **{**FRAMEWORK, "framework": False}), real_root)
    assert "dijkstra" in [row["id"] for row in out["eligible"]]
