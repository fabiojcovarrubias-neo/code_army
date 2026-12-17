"""COMPARISON: description matching (owner decision C3) and the phase on real Gremlins sessions."""

from __future__ import annotations

import json

from conftest import ptm_cli, ptm_state
from ptm_compare import description_matches
from test_ptm_diagnosis import audit, write
from test_ptm_mutation import mutation_run
from test_ptm_run import ADULT, TOTAL, run_folder


def test_tokens_match_whole_and_in_order():
    assert description_matches("+ to -", "the + of the running sum becomes -")
    assert not description_matches("+ to -", "the + of the running-sum becomes a minus")  # no bare "-"
    assert not description_matches("< to <=", "the <= comparison becomes <")  # "<" only inside "<="
    assert not description_matches("+ to -", "a - becomes +")  # "to" token before "from" token
    assert description_matches("return value to None", "the `return` value becomes `None`.")
    assert description_matches("not x to x", "drop the not so x stays x")
    assert not description_matches("boundary shift +/-1", "the boundary 18 shifts by one")  # no "to": the pair


KILLS = {"T1": [{"symbol": "is_adult", "operator": "return", "mutation": "return value to None",
                 "killed_by": "the adult assertion"},
                {"symbol": "is_adult", "operator": "comparison", "mutation": "the >= comparison becomes strict",
                 "killed_by": "the adult assertion"},
                {"symbol": "is_adult", "operator": "boolean", "mutation": "and becomes or",
                 "killed_by": "the adult assertion"}],
         "T2": [{"symbol": "total", "operator": "arithmetic", "mutation": "the + becomes -",
                 "killed_by": "the total assertion"}]}


WEAK_TOTAL = {"tests/test_total.py": "from calc.core import total\n\n\ndef test_total():\n    assert total(2, 0) == 2\n",
              "tests/test_adult.py": "from calc.core import is_adult\n\n\ndef test_adult():\n    assert is_adult(30) is True\n",
              "tests/test_wiring.py": "from calc.core import total\n\n\ndef test_wiring():\n    assert total(1, 1) == 2\n"}
WIRING = {"file": "tests/test_wiring.py", "name": "test_wiring", "stubs": [("src/calc/core.py", "total", "def total(a, b)")],
          "no_kill_reason": "it only wires the call"}


def compared(tmp_path, monkeypatch):
    weak = dict(TOTAL, kills=KILLS["T2"], forces={"IMPROVEMENT": {"improvement": "watch", "reason": "a zero operand"}})
    tests = (dict(ADULT, kills=KILLS["T1"]), weak, WIRING)
    project = mutation_run(tmp_path, monkeypatch, WEAK_TOTAL, tests=tests)
    while ptm_state(project)["phase"] == "MUTATION":
        assert ptm_cli("advance")[0] == 0
    return project


def test_the_script_binds_single_matching_candidates_and_the_pair_binds_the_rest(tmp_path, monkeypatch):
    project = compared(tmp_path, monkeypatch)
    code, out = ptm_cli("advance")
    assert code == 0 and "PTM_TASK: bind-kills" in out and "PTM_ITEM: T1" in out
    bound = ptm_state(project)["comparison"]["bound"]
    assert bound["T1#0"]["bound_by"] == "script" and len(bound["T1#0"]["gremlins"]) == 1
    assert bound["T2#0"]["bound_by"] == "script"
    assert "T1#1" not in bound  # no candidate's description matches the stated words: a judgement
    mutants = json.loads((run_folder(project) / "mutants.json").read_text(encoding="utf-8"))["mutants"]
    to_greater = next(m["id"] for m in mutants if m["description"] == ">= to >")
    not_a_candidate = next(m["id"] for m in mutants if m["operator"] == "arithmetic")
    bad = {"round": 1, "test": "T1", "kills": [{"index": 1, "gremlins": [not_a_candidate]}]}
    audit(write(run_folder(project) / "bindings" / "T1" / "r1.json", bad), 1)
    code, out = ptm_cli("advance")
    assert code == 1 and "is not a candidate" in out
    both = {"round": 1, "test": "T1", "kills": [{"index": 1, "gremlins": [to_greater], "not_generated": "x"}]}
    audit(write(run_folder(project) / "bindings" / "T1" / "r1.json", both), 1)
    code, out = ptm_cli("advance")
    assert code == 1 and "not both" in out
    good = {"round": 1, "test": "T1", "kills": [{"index": 1, "gremlins": [to_greater]}]}
    audit(write(run_folder(project) / "bindings" / "T1" / "r1.json", good), 1,
          findings=[{"id": "F1", "severity": "major", "issue": "wrong gremlin", "evidence": "line 2"}])
    assert ptm_cli("advance")[0] == 0 and ptm_state(project)["round"] == 2  # ISSUES: next round
    good["round"] = 2
    audit(write(run_folder(project) / "bindings" / "T1" / "r2.json", good), 2)
    code, out = ptm_cli("advance")
    assert code == 0 and ptm_state(project)["phase"] == "IMPROVEMENT"
    results = json.loads((run_folder(project) / "comparison.json").read_text(encoding="utf-8"))["results"]
    by_kill = {(r["test"], r["index"]): r for r in results}
    assert by_kill[("T1", 0)]["result"] == "MET"
    assert by_kill[("T2", 0)]["result"] == "MISSED"  # total(2, 0) is 2 under `-` too
    assert by_kill[("T1", 1)]["bound_by"] == "pair"
    assert by_kill[("T1", 1)]["result"] == "MISSED"  # is_adult(30) is True under `>` too
    assert by_kill[("T1", 2)]["result"] == "NOT_GENERATED"  # no boolean operator in is_adult
    contradicted = json.loads((run_folder(project) / "comparison.json").read_text(encoding="utf-8"))[
        "no_kill_reason_contradicted"]
    assert [c["test"] for c in contradicted] == ["T3"] and contradicted[0]["killed"]
    items = ptm_state(project)["improvement_items"]
    plus = next(m["id"] for m in mutants if m["description"] == "+ to -")
    assert items[-2:] == [f"{plus}@T2", f"{to_greater}@T1"]  # missed kills last, watch-covered first
    by_id = {m["id"]: m for m in mutants}
    assert by_id[plus]["line"] > by_id[to_greater]["line"]  # watch-covered first beats line order
    assert all("@" not in i for i in items[:-2])  # suite survivors come before missed kills


def test_a_pardoned_timed_out_or_invalid_bound_gremlin_is_inconclusive_never_met():
    from ptm_compare import result_of

    by_id = {"g1": {"class": "pardoned", "killed_by": []}, "g2": {"class": "killed", "killed_by": ["T1"]},
             "g3": {"class": "timeout", "killed_by": []}, "g4": {"class": "invalid", "killed_by": []}}
    for unresolved in ("g1", "g3", "g4"):
        assert result_of("T1", {"gremlins": ["g2", unresolved]}, by_id) == "INCONCLUSIVE"
    assert result_of("T1", {"gremlins": ["g2"]}, by_id) == "MET"
    assert result_of("T2", {"gremlins": ["g2"]}, by_id) == "MISSED"
    assert result_of("T1", {"gremlins": []}, by_id) == "NOT_GENERATED"


def test_comparison_refuses_code_that_changed_since_mutation(tmp_path, monkeypatch):
    project = compared(tmp_path, monkeypatch)
    early = write(run_folder(project) / "early.json", {"round": 0, "test": "T1", "kills": []})
    code, out = ptm_cli("check", "bindings", str(early))
    assert code == 1 and "only while COMPARISON's pair binds" in out  # no pair is binding yet
    core = project / "src" / "calc" / "core.py"
    core.write_text("\n" + core.read_text(encoding="utf-8"), encoding="utf-8")  # every gremlin line shifts
    code, out = ptm_cli("advance")
    assert code == 1 and "changed since MUTATION" in out
    assert not (run_folder(project) / "comparison.json").exists()
    assert ptm_state(project)["failures"] == {"COMPARISON": 1}


# ---------------------------------------------------------------- a helper-split implementation
# Live run split-bill-1 (2026-12-08): the builder implemented the stub as a thin function calling
# private helpers in the same file, so 14 of 15 gremlins sat outside the stub's own span and kills
# the right test made came out NOT_GENERATED.

HELPER_CORE = ("def is_adult(age):\n    _require_int(age)\n    return _is_at_least_eighteen(age)\n\n\n"
               "def _require_int(value):\n    if type(value) is not int:\n        raise TypeError(\"age must be an int\")\n\n\n"
               "def _is_at_least_eighteen(age):\n    return age >= 18\n\n\n"
               "def total(a, b):\n    return (\n        a + b\n    )\n")  # one statement on three lines
HELPER_FILES = {"src/calc/core.py": HELPER_CORE,
                "tests/test_adult.py": ("import pytest\nfrom calc.core import is_adult\n\n\ndef test_adult():\n"
                                        "    assert is_adult(18) is True\n    assert is_adult(17) is False\n"
                                        "    with pytest.raises(TypeError):\n        is_adult(\"18\")\n")}
HELPER_KILLS = {"T1": [{"symbol": "is_adult", "operator": "comparison", "mutation": "`age >= 18` to `age > 18`",
                        "killed_by": "assert is_adult(18) is True"},
                       {"symbol": "is_adult", "operator": "boundary", "mutation": "the 18 boundary shifts by one",
                        "killed_by": "assert is_adult(17) is False"},
                       {"symbol": "is_adult", "operator": "comparison",
                        "mutation": "`age >= 18` to `age > 18` or to `age < 18`", "killed_by": "assert is_adult(18) is True"}],
                "T2": [{"symbol": "total", "operator": "return", "mutation": "return value to None",
                        "killed_by": "the total assertion"},
                       {"symbol": "total", "operator": "comparison", "mutation": "`age >= 18` to `age > 18`",
                        "killed_by": "the total assertion"},
                       {"symbol": "total", "operator": "return", "mutation": "the sum comes back as nothing",
                        "killed_by": "the total assertion"}]}


def helper_split(tmp_path, monkeypatch):
    tests = (dict(ADULT, kills=HELPER_KILLS["T1"]), dict(TOTAL, kills=HELPER_KILLS["T2"]))
    project = mutation_run(tmp_path, monkeypatch, HELPER_FILES, tests=tests)
    while ptm_state(project)["phase"] == "MUTATION":
        assert ptm_cli("advance")[0] == 0
    return project


def test_a_kill_made_in_a_helper_the_test_reaches_is_bound_and_met(tmp_path, monkeypatch):
    project = helper_split(tmp_path, monkeypatch)
    mutants = {m["id"]: m for m in json.loads((run_folder(project) / "mutants.json").read_text(encoding="utf-8"))["mutants"]}
    helper_line = HELPER_CORE.splitlines().index("    return age >= 18") + 1
    to_greater = next(i for i, m in mutants.items() if m["line"] == helper_line and m["description"] == ">= to >")
    to_less = next(i for i, m in mutants.items() if m["line"] == helper_line and m["description"] == ">= to <")
    shifts = sorted(i for i, m in mutants.items() if m["line"] == helper_line and m["operator"] == "boundary")
    assert shifts and to_greater in mutants
    code, out = ptm_cli("advance")
    assert code == 0 and "PTM_TASK: bind-kills" in out and "PTM_ITEM: T1" in out, out
    comparison = ptm_state(project)["comparison"]
    assert comparison["bound"]["T1#0"] == {"gremlins": [to_greater], "bound_by": "script"}  # one match of several
    assert set(shifts) <= set(comparison["candidates"]["T1#1"])
    assert "T1#2" not in comparison["bound"] and comparison["pending"] == ["T1", "T2"]  # two matches: a judgement
    assert {to_greater, to_less} <= set(comparison["candidates"]["T1#2"])
    assert comparison["bound"]["T2#1"]["gremlins"] == []  # T2 never runs is_adult's helper
    good = {"round": 1, "test": "T1", "kills": [{"index": 1, "gremlins": shifts},
                                                 {"index": 2, "gremlins": [to_greater, to_less]}]}
    work = write(run_folder(project) / "bindings" / "T1" / "r1.json", good)
    state_file = run_folder(project) / "state.json"
    saved = state_file.read_text(encoding="utf-8")
    older = json.loads(saved)
    del older["comparison"]["candidates"]  # a pass begun before candidates were recorded
    state_file.write_text(json.dumps(older), encoding="utf-8")
    code, out = ptm_cli("check", "bindings", str(work))
    assert code == 1 and "records no candidates" in out, out
    state_file.write_text(saved, encoding="utf-8")
    audit(work, 1)
    code, out = ptm_cli("advance")
    assert code == 0 and "PTM_ITEM: T2" in out, out
    total_returns = [i for i, m in mutants.items() if m["operator"] == "return" and m["line"] > helper_line]
    adult_return = next(i for i, m in mutants.items() if m["operator"] == "return" and m["line"] < helper_line)
    assert ptm_state(project)["comparison"]["candidates"]["T2#2"] == total_returns
    unreached = {"round": 1, "test": "T2", "kills": [{"index": 2, "gremlins": [adult_return]}]}
    audit(write(run_folder(project) / "bindings" / "T2" / "r1.json", unreached), 1)
    code, out = ptm_cli("advance")
    assert code == 1 and f"{adult_return} is not a candidate" in out, out  # right operator, never run by T2
    audit(write(run_folder(project) / "bindings" / "T2" / "r1.json",
                {"round": 1, "test": "T2", "kills": [{"index": 2, "gremlins": total_returns}]}), 1)
    code, out = ptm_cli("advance")
    assert code == 0 and ptm_state(project)["phase"] == "IMPROVEMENT", out
    results = json.loads((run_folder(project) / "comparison.json").read_text(encoding="utf-8"))["results"]
    by_kill = {(r["test"], r["index"]): r["result"] for r in results}
    assert by_kill == {("T1", 0): "MET", ("T1", 1): "MET", ("T1", 2): "MET", ("T2", 0): "MET",
                       ("T2", 1): "NOT_GENERATED", ("T2", 2): "MET"}


def test_comparison_refuses_coverage_of_other_code_than_mutation_ran_on(tmp_path, monkeypatch):
    from ptm_checkpoint import run_checkpoint
    from ptm_run import Run

    project = helper_split(tmp_path, monkeypatch)
    core = project / "src" / "calc" / "core.py"
    core.write_text("\n\n" + HELPER_CORE, encoding="utf-8")  # every covered line shifts by two
    run_checkpoint(Run(run_folder(project)))  # the run's own coverage now describes the shifted code
    core.write_text(HELPER_CORE, encoding="utf-8")  # the code is MUTATION's again; its coverage is not
    code, out = ptm_cli("advance")
    assert code == 1 and "coverage" in out, out
    assert "comparison" not in ptm_state(project)
    assert not (run_folder(project) / "comparison.json").exists()


def test_coverage_of_code_that_changed_while_the_suite_ran_is_never_stamped(tmp_path, monkeypatch):
    from ptm_checkpoint import run_checkpoint
    from ptm_run import Run

    project = helper_split(tmp_path, monkeypatch)
    total_test = project / "tests" / "test_total.py"
    original = total_test.read_text(encoding="utf-8")
    edits_code = ("import os\nfrom pathlib import Path\n\n" + original + "    if os.environ.get('PTM_SUITE_NODES'):\n"
                  "        core = Path(__file__).parents[1] / 'src' / 'calc' / 'core.py'\n"
                  "        core.write_text(core.read_text(encoding='utf-8') + chr(10), encoding='utf-8')\n")
    total_test.write_text(edits_code, encoding="utf-8")  # only the suite run (not the per-test runs) edits the code
    run_checkpoint(Run(run_folder(project)))
    assert ptm_state(project)["coverage"]["code_sha256"] is None
    total_test.write_text(original, encoding="utf-8")
    (project / "src" / "calc" / "core.py").write_text(HELPER_CORE, encoding="utf-8")  # MUTATION's code again
    code, out = ptm_cli("advance")
    assert code == 1 and "coverage" in out, out
    assert "comparison" not in ptm_state(project)


def test_comparison_refuses_a_coverage_report_changed_after_its_checkpoint(tmp_path, monkeypatch):
    project = helper_split(tmp_path, monkeypatch)
    report = run_folder(project) / "coverage.json"
    report.write_text(report.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    code, out = ptm_cli("advance")
    assert code == 1 and "coverage" in out, out
    assert "comparison" not in ptm_state(project)



def test_a_test_with_no_measurement_takes_every_gremlin_with_the_kills_operator(tmp_path, monkeypatch):
    """Slice 3a (the human's "Widen candidates", 2026-12-15): T2's test changed and was made green by
    record_green without a run, so the next checkpoint holds no measurement of it (lines None). COMPARISON
    gives each of its kills every gremlin with the kill's operator, in table order, and binds none of them
    not_generated."""
    import ptm_baseline
    import ptm_diagnosis
    from conftest import edit_state
    from ptm_run import Run

    tests = (dict(ADULT, kills=HELPER_KILLS["T1"]), dict(TOTAL, kills=HELPER_KILLS["T2"]))
    project = mutation_run(tmp_path, monkeypatch, HELPER_FILES, tests=tests)
    total = project / "tests" / "test_total.py"
    total.write_text(total.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8")
    ptm_diagnosis.record_green(Run(run_folder(project)), "T2")
    edit_state(project, phase="BASELINE", item=None, round=0)
    while ptm_state(project)["phase"] in ("BASELINE", "MUTATION"):
        code, out = ptm_cli("advance")
        assert code == 0, out
    run = Run(run_folder(project))
    assert ptm_baseline.reached_lines(run, run.state["code_sha256"])["T2"] is None
    code, out = ptm_cli("advance")
    assert code == 0, out
    comparison = ptm_state(project)["comparison"]
    rows = json.loads((run_folder(project) / "mutants.json").read_text(encoding="utf-8"))["mutants"]
    for index, kill in enumerate(HELPER_KILLS["T2"]):
        assert comparison["candidates"][f"T2#{index}"] == [m["id"] for m in rows if m["operator"] == kill["operator"]]
        assert "not_generated" not in comparison["bound"].get(f"T2#{index}", {})
