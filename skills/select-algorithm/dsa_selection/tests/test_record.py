"""CC-8 row T-35 (B-32): `check-record` reports each decidable violation of a decision record (seam S-5).

The valid record is written from CC-10's form and the contract's Dijkstra scenario. Each seeded fault
names the one violation it must produce, so a violation type that is never reported fails its case.
"""
import copy
import json

import pytest

from conftest import run

NEED_FIELDS = (
    "rank", "need", "importance_reason", "result", "classification", "audit", "fixed_conditions_used", "request",
    "designs", "pragmatist_none_reason", "evaluations", "final_decision", "concept_ranking", "options_assessed",
    "chosen_concept", "chosen_library", "request_term_sources", "conditions_added", "agent_runs",
)


def design(concept, library, assumptions=()):
    """One design version in CC-10's shared form (CQ-48)."""
    return {
        "id": concept,
        "library": library,
        "design": "graph and two nodes -> the route between them, using the library's search",
        "assumptions": list(assumptions),
        "cost": "O(V + E)",
        "sources": ["own knowledge: the textbook traversal"],
    }


def evaluation(side, version, judge_run, severity=None, real_fit=True):
    """A design judge's evaluation on the shared rubric; `severity` adds one failure mode."""
    failure_modes = [] if severity is None else [
        {"failure_mode": "memory grows with the frontier", "affects": "the stated graph size", "severity": severity, "reason": "large graphs"}
    ]
    return {
        "side": side, "version": version, "judge_run": judge_run, "capabilities": ["returns the route the need asks for"],
        "failure_modes": failure_modes, "real_fit": real_fit,
    }


def first_need():
    """Decided on the KG design; the pragmatist proposed none."""
    return {
        "rank": 1,
        "need": "shortest routes over non-negative costs",
        "importance_reason": "every answer depends on it",
        "result": "decided",
        "classification": {"class": "graph_paths", "pattern": "sssp-nonneg-weights", "fit": "real fit", "reason": "same behaviour", "changed_from": None},
        "audit": [{"outcome": "no correction", "corrections": []}],
        "fixed_conditions_used": [],
        "request": {"id": "routes", "patterns": ["sssp-nonneg-weights"], "weights": {"performance": 1}, "assumptions_guaranteed": ["nonneg_weights"]},
        "designs": {"kg": [design("dijkstra", "networkx"), design("dijkstra", "networkx")], "pragmatist": None},
        "pragmatist_none_reason": "the library call is what engineers write",
        "evaluations": [evaluation("kg", 1, "a7", "minor"), evaluation("kg", 2, "a7")],
        "final_decision": {"winner": "kg", "none_acceptable": None, "reason": "meets every stated requirement", "judge_run": "a9"},
        "concept_ranking": ["dijkstra"],
        "options_assessed": [{"concept": "dijkstra", "options": [{"option": "networkx", "verdict": "chosen", "reason": "fits"}]}],
        "chosen_concept": "dijkstra",
        "chosen_library": "networkx",
        "request_term_sources": [{"term": "nonneg_weights", "source": "need statement: costs are non-negative"}],
        "conditions_added": [
            {"id": "c1", "source_need": 1, "kind": "assumption", "value": "nonneg_weights", "truth": True, "data_scope": "route costs"},
            {"id": "c2", "source_need": 1, "kind": "ecosystem", "value": "python", "truth": None, "data_scope": None},
            {"id": "c3", "source_need": 1, "kind": "version", "value": "3.7", "truth": None, "data_scope": None},
        ],
        "agent_runs": {"class_audit": "a1", "pattern_audit": "a2", "kg_concept_judge": "a4", "kg_library_judge": "a5",
                       "kg_helper": "a6", "final_judge": "a9"},
    }


def second_need():
    """Decided on the KG design over the pragmatist's, whose major failure mode earned it a fix round."""
    return {
        "rank": 2,
        "need": "hops between two nodes",
        "importance_reason": "secondary report",
        "result": "decided",
        "classification": {"class": "graph_paths", "pattern": "sssp-unweighted", "fit": "real fit", "reason": "same behaviour", "changed_from": None},
        "audit": [],
        "fixed_conditions_used": ["c1", "c2", "c3"],
        "request": {"id": "hops", "patterns": ["sssp-unweighted"], "weights": {"performance": 1}},
        "designs": {
            "kg": [design("breadth-first-search", "networkx"), design("breadth-first-search", "networkx")],
            "pragmatist": [design("deque-hop-count", "pure-python", ["unweighted"]) for _ in range(3)],
        },
        "pragmatist_none_reason": None,
        "evaluations": [
            evaluation("kg", 1, "b4"), evaluation("kg", 2, "b4"),
            evaluation("pragmatist", 1, "b6", "major"), evaluation("pragmatist", 2, "b6", "major"),
            evaluation("pragmatist", 3, "b6", "minor"),
        ],
        "final_decision": {"winner": "kg", "none_acceptable": None, "reason": "fits as well and needs no fix", "judge_run": "b9"},
        "concept_ranking": ["breadth-first-search"],
        "options_assessed": [{"concept": "breadth-first-search", "options": [{"option": "networkx", "verdict": "chosen", "reason": "already fixed"}]}],
        "chosen_concept": "breadth-first-search",
        "chosen_library": "networkx",
        "request_term_sources": [],
        "conditions_added": [
            {"id": "c6", "source_need": 2, "kind": "assumption", "value": "unweighted", "truth": True, "data_scope": "hop graph"},
            {"id": "c4", "source_need": 2, "kind": "ecosystem", "value": "python", "truth": None, "data_scope": None},
            {"id": "c5", "source_need": 2, "kind": "version", "value": "3.7", "truth": None, "data_scope": None},
        ],
        "agent_runs": {"kg_concept_judge": "b1", "kg_library_judge": "b2", "kg_helper": "b3", "pragmatist": "b0", "final_judge": "b9"},
    }


@pytest.fixture
def valid_record(real_root):
    name = (real_root / "current").read_text(encoding="utf-8").strip()
    return {"snapshot": name, "rulings": [], "needs": [first_need(), second_need()]}


def check(record, real_root, tmp_path):
    path = tmp_path / "decisions.md"
    path.write_text("# Decisions\n\n```selection-record\n" + json.dumps(record) + "\n```\n", encoding="utf-8")
    return run("check-record", "--record", path, "--snapshot-root", real_root)


def codes_of(out):
    return {violation["violation"] for violation in out["violations"]}


def test_t35_a_valid_record_has_no_violation(valid_record, real_root, tmp_path):
    code, out = check(valid_record, real_root, tmp_path)
    assert (code, out["outcome"]) == (0, "record_ok"), out


def test_t35_a_stage_1_record_with_undecided_needs_is_valid(valid_record, real_root, tmp_path):
    for need in valid_record["needs"]:
        need.update(result=None, request=None, designs=None, pragmatist_none_reason=None, evaluations=None,
                    final_decision=None, concept_ranking=None, options_assessed=None, chosen_concept=None,
                    chosen_library=None, request_term_sources=None, conditions_added=None)
    code, out = check(valid_record, real_root, tmp_path)
    assert (code, out["outcome"]) == (0, "record_ok"), out


@pytest.mark.parametrize("field", NEED_FIELDS)
def test_t35_each_missing_need_field_is_a_violation(field, valid_record, real_root, tmp_path):
    del valid_record["needs"][0][field]
    code, out = check(valid_record, real_root, tmp_path)
    assert code == 1
    assert "missing_field" in codes_of(out)


@pytest.mark.parametrize("field", ["snapshot", "needs", "rulings"])
def test_t35_each_missing_top_field_is_a_violation(field, valid_record, real_root, tmp_path):
    if field == "snapshot":
        valid_record.pop(field)
        code, out = run_named(valid_record, real_root, tmp_path)
    else:
        valid_record.pop(field)
        code, out = check(valid_record, real_root, tmp_path)
    assert code == 1
    assert "missing_field" in codes_of(out)


def run_named(record, real_root, tmp_path):
    path = tmp_path / "decisions.md"
    path.write_text("```selection-record\n" + json.dumps(record) + "\n```\n", encoding="utf-8")
    return run("check-record", "--record", path, "--snapshot-root", real_root)


def wrongly_empty_concept(record):
    record["needs"][0]["chosen_concept"] = ""


def no_needs(record):
    record["needs"] = []


def out_of_rank(record):
    record["needs"].reverse()


def wrong_class(record):
    record["needs"][0]["classification"]["class"] = "ds_sequence"


def request_other_pattern(record):
    record["needs"][0]["request"]["patterns"] = ["sssp-general-weights"]


def kg_design_on(need, concept, library):
    """Point need's KG choice, design versions and decision at one concept and library."""
    need["concept_ranking"] = [concept]
    need["options_assessed"] = [{"concept": concept, "options": [{"option": library, "verdict": "chosen", "reason": "fits"}]}]
    need["designs"]["kg"] = [design(concept, library), design(concept, library)]
    need.update(chosen_concept=concept, chosen_library=library)


def ineligible_concept(record):
    kg_design_on(record["needs"][0], "linear-probing", "networkx")


def edited_trace_claims_eligible(record):
    ineligible_concept(record)
    record["needs"][0]["trace"] = {"eligible": [{"id": "linear-probing"}]}


def library_not_offered(record):
    kg_design_on(record["needs"][0], "dijkstra", "not-a-library")


def next_concept_too_early(record):
    record["needs"][0]["concept_ranking"] = ["some-better-concept", "dijkstra"]


def swapped_fixed_condition(record):
    record["needs"][1]["fixed_conditions_used"] = ["c1", "c2", "invented"]


def omitted_recorded_condition(record):
    record["needs"][0]["conditions_added"] = [c for c in record["needs"][0]["conditions_added"] if c["id"] != "c3"]
    record["needs"][1]["fixed_conditions_used"] = ["c1", "c2"]


def unsourced_term(record):
    record["needs"][0]["request_term_sources"] = []


def shared_run(record):
    record["needs"][0]["agent_runs"]["kg_helper"] = "a1"


def gap_adds_condition(record):
    record["needs"][1]["result"] = "knowledge_gap"


@pytest.mark.parametrize(
    ("fault", "violation"),
    [
        (wrongly_empty_concept, "empty_field"),
        (no_needs, "no_needs"),
        (out_of_rank, "rank_order"),
        (wrong_class, "pattern_class"),
        (request_other_pattern, "request_pattern"),
        (ineligible_concept, "concept_not_eligible"),
        (edited_trace_claims_eligible, "concept_not_eligible"),
        (library_not_offered, "library_not_offered"),
        (next_concept_too_early, "concept_order"),
        (swapped_fixed_condition, "fixed_condition_dropped"),
        (omitted_recorded_condition, "condition_omitted"),
        (unsourced_term, "term_unsourced"),
        (shared_run, "shared_agent_run"),
        (gap_adds_condition, "non_decision_added_conditions"),
    ],
    ids=lambda value: value if isinstance(value, str) else value.__name__,
)
def test_t35_each_seeded_fault_gives_its_violation(fault, violation, valid_record, real_root, tmp_path):
    fault(valid_record)
    code, out = check(valid_record, real_root, tmp_path)
    assert (code, out["outcome"]) == (1, "record_violations"), out
    assert violation in codes_of(out)


def pragmatist_wins(record):
    """Need 2 decided on the pragmatist's design in pure Python, carrying its stated assumption forward."""
    need = record["needs"][1]
    need.update(
        final_decision={"winner": "pragmatist", "none_acceptable": None, "reason": "fits better", "judge_run": "b9"},
        chosen_concept="deque-hop-count",
        chosen_library="pure-python",
        conditions_added=[
            {"id": "c6", "source_need": 2, "kind": "assumption", "value": "unweighted", "truth": None, "data_scope": None},
            {"id": "c4", "source_need": 2, "kind": "ecosystem", "value": "python", "truth": None, "data_scope": None},
        ],
    )
    return need


def test_t35_a_decided_pragmatist_winner_in_pure_python_is_valid(valid_record, real_root, tmp_path):
    """B-31, B-40: the pragmatist's design wins on a stated real fit, with `pure-python` as its library."""
    pragmatist_wins(valid_record)
    code, out = check(valid_record, real_root, tmp_path)
    assert (code, out["outcome"]) == (0, "record_ok"), out


def designs_missing(record):
    record["needs"][0]["designs"] = None


def pragmatist_none_unexplained(record):
    record["needs"][0]["pragmatist_none_reason"] = None


def pragmatist_id_is_eligible(record):
    for version in record["needs"][1]["designs"]["pragmatist"]:
        version["id"] = "dijkstra"


def pragmatist_id_was_rejected(record):
    for version in record["needs"][1]["designs"]["pragmatist"]:
        version["id"] = "floyd-warshall"


def kg_design_not_choice(record):
    for version in record["needs"][1]["designs"]["kg"]:
        version["id"] = "dijkstra"


def design_field_missing(record):
    del record["needs"][1]["designs"]["pragmatist"][0]["cost"]


def design_sources_empty(record):
    record["needs"][1]["designs"]["pragmatist"][0]["sources"] = []


def kg_design_concept_not_ranked(record):
    """Only the ranking moves, so the chosen library still matches the KG design's concept."""
    need = record["needs"][1]
    need["concept_ranking"] = ["dijkstra"]
    need["options_assessed"].append({"concept": "dijkstra", "options": [{"option": "networkx", "verdict": "fail", "reason": "x"}]})


def kg_design_library_not_chosen(record):
    record["needs"][1]["options_assessed"][0]["options"][0]["verdict"] = "fail"


def versions_outnumber_evaluations(record):
    record["needs"][0]["designs"]["kg"].append(design("dijkstra", "networkx"))


def fix_round_after_minor_only(record):
    """Need 2's pragmatist got a fix round although its second evaluation had only a minor failure mode."""
    record["needs"][1]["evaluations"][3]["failure_modes"][0]["severity"] = "minor"


def failure_mode_without_reason(record):
    record["needs"][0]["evaluations"][0]["failure_modes"][0]["reason"] = ""


def winner_without_design(record):
    need = record["needs"][0]
    need["final_decision"]["winner"] = "pragmatist"
    need.update(chosen_concept=None, chosen_library=None, result="knowledge_gap", conditions_added=[])


def final_decision_missing(record):
    record["needs"][0]["final_decision"] = None


def revision_changes_concept(record):
    record["needs"][1]["designs"]["pragmatist"][2]["id"] = "deque-bfs-hops"


def chosen_concept_not_winner(record):
    record["needs"][1]["chosen_concept"] = "dijkstra"


def version_not_an_object(record):
    record["needs"][0]["designs"]["kg"][0] = "dijkstra"


def failure_modes_not_a_list(record):
    record["needs"][0]["evaluations"][0]["failure_modes"] = "memory grows"


def revision_changes_library(record):
    record["needs"][1]["designs"]["pragmatist"][1]["library"] = "networkx"


def one_evaluation_only(record):
    need = record["needs"][0]
    need["evaluations"] = need["evaluations"][:1]
    need["designs"]["kg"] = need["designs"]["kg"][:1]


def needless_fix_round(record):
    need = record["needs"][0]
    need["designs"]["kg"].append(design("dijkstra", "networkx"))
    need["evaluations"].append(evaluation("kg", 3, "a7"))


def unknown_severity(record):
    record["needs"][0]["evaluations"][0]["failure_modes"][0]["severity"] = "serious"


def no_real_fit_statement(record):
    del record["needs"][0]["evaluations"][0]["real_fit"]


def judge_run_reused(record):
    """Both designs of need 2 judged by the same run."""
    for item in record["needs"][1]["evaluations"]:
        item["judge_run"] = "b4"


def judge_changed(record):
    """Need 2's pragmatist design changes judge for its fix round."""
    record["needs"][1]["evaluations"][4]["judge_run"] = "b8"


def critical_winner(record):
    record["needs"][1]["evaluations"][1]["failure_modes"] = evaluation("kg", 2, "b4", "critical")["failure_modes"]


def chosen_not_winner(record):
    record["needs"][1]["chosen_library"] = "igraph"


def decided_without_real_fit(record):
    record["needs"][1]["evaluations"][1]["real_fit"] = False


def pragmatist_assumption_omitted(record):
    need = pragmatist_wins(record)
    need["conditions_added"] = [c for c in need["conditions_added"] if c["id"] != "c6"]


@pytest.mark.parametrize(
    ("fault", "violation"),
    [
        (designs_missing, "designs_missing"),
        (pragmatist_none_unexplained, "pragmatist_none_unexplained"),
        (pragmatist_id_is_eligible, "pragmatist_reached"),
        (pragmatist_id_was_rejected, "pragmatist_reached"),
        (kg_design_not_choice, "kg_design_not_choice"),
        (design_field_missing, "design_field_missing"),
        (design_sources_empty, "design_field_missing"),
        (kg_design_concept_not_ranked, "kg_design_not_choice"),
        (kg_design_library_not_chosen, "kg_design_not_choice"),
        (revision_changes_library, "revision_changed_choice"),
        (revision_changes_concept, "revision_changed_choice"),
        (one_evaluation_only, "evaluation_count"),
        (needless_fix_round, "evaluation_count"),
        (versions_outnumber_evaluations, "evaluation_count"),
        (fix_round_after_minor_only, "evaluation_count"),
        (unknown_severity, "evaluation_malformed"),
        (no_real_fit_statement, "evaluation_malformed"),
        (failure_mode_without_reason, "evaluation_malformed"),
        (judge_run_reused, "judge_run_reused"),
        (judge_changed, "judge_run_changed"),
        (critical_winner, "winner_invalid"),
        (winner_without_design, "winner_invalid"),
        (final_decision_missing, "designs_missing"),
        (version_not_an_object, "designs_malformed"),
        (failure_modes_not_a_list, "designs_malformed"),
        (chosen_not_winner, "chosen_not_winner"),
        (chosen_concept_not_winner, "chosen_not_winner"),
        (decided_without_real_fit, "winner_no_real_fit"),
        (pragmatist_assumption_omitted, "condition_omitted"),
    ],
    ids=lambda value: value if isinstance(value, str) else value.__name__,
)
def test_t35_each_seeded_design_fault_gives_its_violation(fault, violation, valid_record, real_root, tmp_path):
    """B-32 (CQ-48): the two designs, their evaluations and the final decision are checked from their fields."""
    fault(valid_record)
    code, out = check(valid_record, real_root, tmp_path)
    assert (code, out["outcome"]) == (1, "record_violations"), out
    assert violation in codes_of(out)


def test_t35_the_eligible_pragmatist_fault_uses_an_eligible_concept(real_root, tmp_path):
    """Guards `pragmatist_id_is_eligible`: `dijkstra` must be eligible, not rejected, for need 2's request."""
    path = tmp_path / "hops.json"
    path.write_text(json.dumps(second_need()["request"]), encoding="utf-8")
    _, out = run("select", "--request", path, "--snapshot-root", real_root)
    assert "dijkstra" in {row["id"] for row in out["eligible"]}


def test_t35_a_pragmatist_assumption_is_checked_when_the_request_cannot_run(valid_record, real_root, tmp_path):
    """The stated-assumption check reads only recorded fields, so it holds even when the re-run fails."""
    pragmatist_assumption_omitted(valid_record)
    valid_record["needs"][1]["request"]["patterns"] = ["no-such-pattern"]
    valid_record["needs"][1]["classification"]["pattern"] = "no-such-pattern"
    code, out = check(valid_record, real_root, tmp_path)
    assert "condition_omitted" in codes_of(out), out


def test_t35_a_judge_run_shared_with_a_proposer_is_reused(valid_record, real_root, tmp_path):
    """B-39: no design judge is also a proposer or the final judge."""
    for item in valid_record["needs"][1]["evaluations"][:2]:
        item["judge_run"] = "b3"
    code, out = check(valid_record, real_root, tmp_path)
    assert code == 1
    assert "judge_run_reused" in codes_of(out)


def test_t35_a_labelled_gap_pick_owes_no_conditions(valid_record, real_root, tmp_path):
    """B-31: a knowledge gap is evaluated and labelled, and adds no fixed condition."""
    need = valid_record["needs"][1]
    need.update(result="knowledge_gap", conditions_added=[])
    code, out = check(valid_record, real_root, tmp_path)
    assert (code, out["outcome"]) == (0, "record_ok"), out


def test_t35_no_winner_records_no_acceptable_option(valid_record, real_root, tmp_path):
    """B-34, B-40: the final judge accepts none, so nothing is chosen and no condition is added."""
    need = valid_record["needs"][1]
    need.update(result="no_acceptable_option", chosen_concept=None, chosen_library=None, conditions_added=[],
                final_decision={"winner": None, "none_acceptable": "both fail the hop limit", "reason": "none fits", "judge_run": "b9"})
    code, out = check(valid_record, real_root, tmp_path)
    assert (code, out["outcome"]) == (0, "record_ok"), out


def test_t35_an_acknowledged_violation_is_not_reported_again(valid_record, real_root, tmp_path):
    shared_run(valid_record)
    valid_record["rulings"] = [{"text": "accepted", "acknowledges": {"need": 1, "violation": "shared_agent_run"}}]
    code, out = check(valid_record, real_root, tmp_path)
    assert (code, out["outcome"]) == (0, "record_ok"), out


def test_t35_a_ruling_for_another_violation_does_not_hide_this_one(valid_record, real_root, tmp_path):
    shared_run(valid_record)
    valid_record["rulings"] = [{"text": "accepted", "acknowledges": {"need": 1, "violation": "rank_order"}}]
    code, out = check(valid_record, real_root, tmp_path)
    assert (code, out["outcome"]) == (1, "record_violations")
    assert "shared_agent_run" in codes_of(out)


@pytest.mark.parametrize("content", ["no block here", "```selection-record\n{not json\n```"])
def test_edge15_an_unreadable_record_is_a_typed_error(content, real_root, tmp_path):
    path = tmp_path / "decisions.md"
    path.write_text(content, encoding="utf-8")
    code, out = run("check-record", "--record", path, "--snapshot-root", real_root)
    assert (code, out["outcome"]) == (2, "request_error")


def test_t35_the_valid_record_is_not_changed_by_checking(valid_record, real_root, tmp_path):
    before = copy.deepcopy(valid_record)
    check(valid_record, real_root, tmp_path)
    assert valid_record == before
