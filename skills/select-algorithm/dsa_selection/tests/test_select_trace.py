"""CC-8 rows T-20 and T-22: trace content and shortlist output through `dsa.py select` (seam S-3).

Expected from B-8, B-11, TRD-1 and CC-6. Hand-worked scores, by `encyclopedia.score`, on the raw
ratings (dijkstra: performance 5, memory_efficiency 4, reliability 5, simplicity 4, testability 5;
bellman-ford: 2, 5, 5, 5, 5):
  component weights 0.3, 0.25, 0.2, 0.15, 0.1: dijkstra 4.6 / 5 = 0.92, bellman-ford 4.1 / 5 = 0.82.
  Tolerance 0.9 * 0.92 = 0.828, so dijkstra is within tolerance and bellman-ford is not.
  Weights performance 1, reliability 9: dijkstra 50 / 50 = 1.0, bellman-ford 47 / 50 = 0.94, both within.
Every cost bound in the block is one both records meet: V^3 with E -> V^2 for time, V + E for space.
"""
import json
import subprocess
import sys
from pathlib import Path

from build_support import entry
from conftest import REAL
from select_support import (ASSUMPTION, DENIED, DENIED_TERM, NOT_SUPPORTED, SSSP_GENERAL, SSSP_NONNEG, answered,
                            candidate, ids, printed_bytes, rejected, request_for, unresolved_terms, violation_of)

SCRIPTS = Path(__file__).resolve().parents[1] / "create_contract_scripts"
COMPONENT_WEIGHTS = {"performance": 0.3, "memory_efficiency": 0.25, "reliability": 0.2, "simplicity": 0.15,
                     "testability": 0.1}
COMPONENT = {
    "id": "shortest-routes",
    "summary": "shortest distances from one depot over a road graph with non-negative lengths",
    "problem": SSSP_NONNEG,
    "problem_classes": ["graph_paths"],
    "params": {"V": "vertices", "E": "edges"},
    "scale": {"V": 100000},
    "param_relations": {"E": "V^2"},
    "cost_bounds": [{"operation": None, "measure": "time", "case": "worst", "expr": "V^3", "models": []},
                    {"operation": None, "measure": "space", "case": "worst", "expr": "V + E"}],
    "determinism_allowed": ["deterministic"],
    "exactness_allowed": ["exact"],
    "modes_required": ["offline"],
    "assumptions_guaranteed": [DENIED_TERM],
    "stable_required": False,
    "in_place_required": False,
    "distributed": None,
    "weights": COMPONENT_WEIGHTS,
    "loc_budget": 500,
    "edge_cases": ["EDGE-1"],
    "tradeoffs": ["TRD-1"],
}


def encyclopedia_score(catalogue_entry, weights):
    """The installed `encyclopedia.score`, in a child process that writes no bytecode into the skill."""
    code = ("import json, sys; sys.path.insert(0, sys.argv[1]); import encyclopedia; "
            "print(encyclopedia.score(json.loads(sys.argv[2]), json.loads(sys.argv[3])))")
    done = subprocess.run([sys.executable, "-B", "-c", code, str(SCRIPTS),
                           json.dumps({"characteristics": catalogue_entry["characteristics"]}), json.dumps(weights)],
                          capture_output=True, text=True, check=True)
    return float(done.stdout)


def trace_of_nonneg(root):
    return answered(request_for(problem=SSSP_NONNEG, assumptions_guaranteed=[DENIED_TERM]), root)


def test_t20_the_trace_names_the_snapshot_class_and_pattern(real_root):
    out = trace_of_nonneg(real_root)
    current = (real_root / "current").read_text(encoding="utf-8").strip()
    assert Path(out["snapshot"]).name == current
    assert out["problem_classes"] == ["graph_paths"]
    assert out["patterns"] == [SSSP_NONNEG]
    assert out["warnings"] == []


def test_t20_a_candidate_has_fit_conditions_complexity_and_source_fields(real_root):
    dijkstra = candidate(trace_of_nonneg(real_root), "dijkstra")
    assert SSSP_NONNEG in json.dumps(dijkstra["fit"])
    assert DENIED_TERM in {c["term"] for c in dijkstra["conditions"]}
    assert "E + V log V" in json.dumps(dijkstra["complexity"])
    assert {"solves", "assumptions", "costs", "implementations"} <= set(dijkstra["source_fields"])
    assert all(c["source_field"] == "assumptions" for c in dijkstra["conditions"] if c["constraint"] == ASSUMPTION)


def test_t20_a_candidates_implementations_carry_language_and_version(real_root):
    dijkstra = candidate(trace_of_nonneg(real_root), "dijkstra")
    scipy = next(item for item in dijkstra["implementations"] if item["library_id"] == "pypi:scipy")
    assert scipy["version"] == "1.18.1"
    assert scipy["language"] in {"python", "UNKNOWN"}


def test_t20_a_candidates_evidence_carries_a_source_and_its_date(real_root, real_catalogue):
    raw = entry(real_catalogue, "dijkstra")
    urls = [*raw["references"], *(source["url"] for source in raw["sources"])]
    evidence = json.dumps(candidate(trace_of_nonneg(real_root), "dijkstra")["evidence"])
    assert any(url in evidence for url in urls)
    assert raw["verified_at"] == "2026-10-21"
    assert "2026-10-21" in evidence


def test_t20_a_rejected_row_lists_every_reason_each_naming_its_source_field(real_root):
    out = answered(request_for(problem=SSSP_GENERAL, assumptions_denied=[DENIED_TERM]), real_root)
    dijkstra = rejected(out, "dijkstra")
    assert violation_of(dijkstra, DENIED)["source_field"] == "assumptions"
    assert violation_of(dijkstra, NOT_SUPPORTED)["source_field"] == "solves"
    for row in out["ineligible_nearest"]:
        assert row["violations"]
        for violation in row["violations"]:
            assert violation["source_field"]
            assert violation["reason"]


def test_t20_a_constraint_rejection_names_the_recorded_field(real_root):
    out = answered(request_for(problem=SSSP_NONNEG, assumptions_guaranteed=[DENIED_TERM],
                               exactness_allowed=["heuristic"], determinism_allowed=["monte_carlo"],
                               modes_required=["streaming"], problem_classes=["ds_sequence"],
                               cost_bounds=[{"operation": None, "measure": "time", "case": "worst", "expr": "V"}]),
                   real_root)
    dijkstra = rejected(out, "dijkstra")
    expected = {"exactness_allowed": "exactness", "determinism_allowed": "determinism", "modes_required": "modes",
                "problem_classes": "problem_class", "cost_bounds": "costs"}
    assert {name: violation_of(dijkstra, name)["source_field"] for name in expected} == expected


def test_t20_unresolved_conditions_are_listed_for_the_whole_trace(real_root):
    out = answered(request_for(problem=SSSP_NONNEG), real_root)
    assert DENIED_TERM in unresolved_terms(candidate(out, "dijkstra"), ASSUMPTION)
    assert ("dijkstra", ASSUMPTION, DENIED_TERM) in {(i["id"], i["constraint"], i["term"]) for i in out["unresolved"]}


def test_t20_two_runs_print_identical_bytes(real_root):
    request = request_for(problem=SSSP_GENERAL, assumptions_denied=[DENIED_TERM])
    first_code, first = printed_bytes(request, real_root)
    second_code, second = printed_bytes(request, real_root)
    assert (first_code, second_code) == (0, 0)
    assert first and first == second


def test_t22_a_component_block_with_every_field_runs_and_keeps_both_candidates(real_root):
    out = answered(COMPONENT, real_root)
    assert ids(out["eligible"]) == ["dijkstra", "bellman-ford"]


def test_t22_hand_worked_score_and_flag_on_both_sides_of_the_tolerance_equal_the_encyclopedia(real_root, real_catalogue):
    assert encyclopedia_score(entry(real_catalogue, "dijkstra"), COMPONENT_WEIGHTS) == 0.92
    assert encyclopedia_score(entry(real_catalogue, "bellman-ford"), COMPONENT_WEIGHTS) == 0.82
    out = answered(COMPONENT, real_root)
    assert candidate(out, "dijkstra")["score"] == 0.92
    assert candidate(out, "dijkstra")["within_tolerance"] is True
    assert candidate(out, "bellman-ford")["score"] == 0.82
    assert candidate(out, "bellman-ford")["within_tolerance"] is False


def test_t22_a_second_candidate_within_tolerance_is_flagged(real_root):
    weights = {"performance": 1, "reliability": 9}
    out = answered({**COMPONENT, "weights": weights}, real_root)
    assert candidate(out, "dijkstra")["score"] == 1.0
    assert candidate(out, "bellman-ford")["score"] == 0.94
    assert candidate(out, "bellman-ford")["within_tolerance"] is True


def test_t22_nearest_ineligible_rows_are_ordered_by_score_then_id_with_each_broken_constraint(real_root, real_catalogue):
    rows = answered(COMPONENT, real_root)["ineligible_nearest"]
    assert rows and all(row["violations"] for row in rows)
    expected = sorted(rows, key=lambda row: (-row["score"], row["id"]))
    assert ids(rows) == ids(expected)
    johnson = next(row for row in rows if row["id"] == "johnson-apsp")
    ratings = entry(real_catalogue, "johnson-apsp")["characteristics"]
    worked = round(sum(w * ratings[name] for name, w in COMPONENT_WEIGHTS.items()) / (5 * sum(COMPONENT_WEIGHTS.values())), 4)
    assert johnson["score"] == worked


def test_t22_each_implementation_has_its_library_verdict(real_root):
    implementations = candidate(answered(COMPONENT, real_root), "dijkstra")["implementations"]
    assert {item["library"]: item["verdict"] for item in implementations} == {
        "scipy": "recommended", "networkx": "recommended", "igraph": "recommended", "rustworkx": "recommended"}


def test_t22_warnings_run_fails_when_then_pitfalls_then_incompatibilities_capped_at_four(real_root, real_catalogue):
    warnings = candidate(answered(COMPONENT, real_root), "dijkstra")["warnings"]
    raw = {item["library"]: item for item in entry(real_catalogue, "dijkstra")["implementations"]}

    scipy = raw["scipy"]["assessment"]
    assert len(scipy["fails_when"]) == 3
    assert warnings["scipy"] == [*scipy["fails_when"], scipy["pitfalls"][0]]

    rustworkx = raw["rustworkx"]["assessment"]
    assert (len(rustworkx["fails_when"]), len(rustworkx["pitfalls"])) == (2, 1)
    first_problem = real_catalogue["libraries"]["pypi:rustworkx"]["incompatibilities"][0]
    assert warnings["rustworkx"] == [*rustworkx["fails_when"], *rustworkx["pitfalls"],
                                     f"{first_problem['with']}: {first_problem['problem']}"]


def test_t22_a_native_implementation_is_listed_in_the_shortlists_line_form(real_root):
    dag = candidate(answered(request_for(problem="sssp-dag"), real_root), "dag-relaxation")
    assert dag["native"] == ["cpp Boost.Graph==1.92.0 [exact, BSL-1.0]: wrapper data/wrappers/dag-relaxation/cpp "
                             "(pybind11, build unverified)"]


def test_t22_an_entrys_rejected_library_is_listed_with_its_reason(real_root, real_catalogue):
    row = candidate(answered(request_for(problem="dictionary-ordered"), real_root), "binary-search-tree")
    raw = entry(real_catalogue, "binary-search-tree")["rejected"][0]
    assert raw["library"] == "pypi:bintrees"
    assert {item["library"]: item["reason"] for item in row["rejected_libraries"]}[raw["library"]] == raw["reason"]
