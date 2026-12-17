"""IMPROVEMENT through the run's own commands: triage, design, code-commander's test, prove, check.

The agents' round files are written here as the agents would write them, each audited by digest;
`prove` runs real pytest processes and a real pytest-gremlins session.
"""

from __future__ import annotations

import json

from conftest import ptm_cli, ptm_state
from ptm_run import Run
from test_ptm_diagnosis import audit, write
from test_ptm_mutation import mutation_run
from test_ptm_run import ADULT, TOTAL, run_folder
from tf_loop import sha256_file

WEAK_ADULT = {"tests/test_adult.py": "from calc.core import is_adult\n\n\ndef test_adult():\n    assert is_adult(30) is True\n"}
CRASHES_ONCE = ("import os\nfrom pathlib import Path\n\nfrom calc.core import is_adult\n\n\ndef test_adult():\n"
                "    mark = Path(__file__).with_name('crashed_once')\n    if not mark.exists():\n"
                "        mark.touch()\n        os._exit(3)\n    assert is_adult(30) is True\n")
EDGE = ("from calc.core import is_adult\n\n\ndef test_eighteen():\n"
        "    assert is_adult(18) is True\n    assert is_adult(17) is False\n")


def improving(tmp_path, monkeypatch):
    project = mutation_run(tmp_path, monkeypatch, WEAK_ADULT, tests=(ADULT, TOTAL))
    while ptm_state(project)["phase"] in ("MUTATION", "COMPARISON"):
        assert ptm_cli("advance")[0] == 0
    assert ptm_state(project)["phase"] == "IMPROVEMENT"
    return project


def round_file(project, folder: str, doc: dict):
    state = ptm_state(project)
    doc = dict(doc, round=state["round"])
    work = write(run_folder(project) / folder / state["item"] / f"r{state['round']}.json", doc)
    audit(work, state["round"], targets=folder == "checks")
    return ptm_cli("advance")


def triage(project, verdict: str, **fields):
    item = ptm_state(project)["item"]
    return round_file(project, "triage", {"mutant": item, "verdict": verdict, "behaviour": "B1",
                                          "reason": "the spec states the age-18 boundary"} | fields)


DESIGN = {"action": "new_test", "behaviour": "B1", "title": "eighteen is the boundary", "seam": "calc.is_adult",
          "given": "ages 18 and 17", "when": "is_adult is asked", "then": ["18 is an adult", "17 is not"],
          "anti_gaming": ["`>` instead of `>=` fails on 18"], "test_file": "tests/test_edge.py",
          "test_name": "test_eighteen", "in_process": True, "tier": "every_change",
          "parallel": {"resources": [], "isolation": "none", "serial_with": []},
          "killed_by": "assert is_adult(18) is True"}


def test_a_survivor_is_triaged_designed_written_proven_checked_and_accepted(tmp_path, monkeypatch):
    project = improving(tmp_path, monkeypatch)
    items = ptm_state(project)["improvement_items"]
    assert len(items) >= 2 and all("@" not in i for i in items)
    code, out = ptm_cli("advance")
    assert code == 0 and "PTM_TASK: triage-survivor" in out
    code, out = triage(project, "unspecified", for_test=None)  # design §3 writes an unused field as null
    assert code == 0 and ptm_state(project)["improvement"][items[0]]["verdict"] == "unspecified"
    assert ptm_state(project)["item"] == items[1]
    code, out = triage(project, "weak_assertion", mutant="someone_else")
    assert code == 1 and "mutant: must be" in out
    code, out = triage(project, "weak_assertion", test="T1")
    assert code == 0 and "PTM_TASK: write-design" in ptm_cli("status")[1]
    code, out = round_file(project, "design", DESIGN | {"mutant": items[1]})
    assert code == 0 and f"IMPROVE-{items[1]}" in out
    contract = (run_folder(project) / "cc_contract.md").read_text(encoding="utf-8")
    assert f"## Phase IMPROVE-{items[1]}" in contract and f"prove {items[1]}" in contract
    code, out = ptm_cli("advance")  # code-commander has not written the test: prove refuses
    assert code == 1 and "prove" in out and "not green" in out
    (project / "tests" / "test_edge.py").write_text(EDGE, encoding="utf-8")
    assert ptm_cli("prove", items[1])[0] == 0  # code-commander's exit gate, then the coordinator's advance
    code, out = ptm_cli("advance")
    assert code == 0, out
    new_id = ptm_state(project)["improvement"][items[1]]["test"]
    assert new_id == "T3"
    edge = project / "tests" / "test_edge.py"
    (project / "tests" / "test_adult.py").write_text(CRASHES_ONCE, encoding="utf-8")  # stale for the selection
    code, out = round_file(project, "checks", {"test": new_id, "test_file_sha256": sha256_file(edge),
                                                "verdict": "MATCH", "findings": []})
    assert code == 1 and "the selection after" in out and ptm_state(project)["step"] == "select"
    code, out = ptm_cli("advance")  # the retry reruns only the selection; the test is accepted once
    assert code == 0, out
    accepted = json.loads((run_folder(project) / "contract.json").read_text(encoding="utf-8"))["added_tests"]
    assert [t["id"] for t in accepted] == ["T3"] and accepted[0]["test_name"] == "test_eighteen"
    mutants = {m["id"]: m for m in json.loads((run_folder(project) / "mutants.json").read_text(encoding="utf-8"))["mutants"]}
    assert mutants[items[1]]["class"] == "killed" and "T3" in mutants[items[1]]["killed_by"]
    state = ptm_state(project)
    closed = [i for i in items[2:] if state["improvement"][i]["verdict"] == "killed_before_its_turn"]
    assert closed == items[2:] and state["phase"] == "FINAL"
    # T1 now kills the item's gremlin too, and the accepted T3 no longer does: the mutant stays
    # killed, but the accepted improvement no longer holds, so FINAL lists it as regressed.
    (project / "tests" / "test_adult.py").write_text(
        WEAK_ADULT["tests/test_adult.py"] + "    assert is_adult(17) is False\n    assert is_adult(18) is True\n",
        encoding="utf-8")
    edge.write_text("from calc.core import is_adult\n\n\ndef test_eighteen():\n    assert is_adult(30) is True\n",
                    encoding="utf-8")
    while ptm_state(project)["phase"] == "FINAL":
        code, out = ptm_cli("advance")
        assert code == 0, out
    report = json.loads((run_folder(project) / "report.json").read_text(encoding="utf-8"))
    final = {m["id"]: m for m in json.loads((run_folder(project) / "mutants-final.json").read_text(encoding="utf-8"))["mutants"]}
    assert final[items[1]]["class"] == "killed" and "T3" not in final[items[1]]["killed_by"]
    assert {"item": items[1], "why": "regressed"} in report["unresolved"]


def test_a_new_test_that_does_not_kill_its_mutant_is_refused(tmp_path, monkeypatch):
    project = improving(tmp_path, monkeypatch)
    ptm_cli("advance")
    item = ptm_state(project)["item"]
    triage(project, "weak_assertion", test="T1")
    round_file(project, "design", DESIGN | {"mutant": item, "test_name": "test_thirty"})
    (project / "tests" / "test_edge.py").write_text(
        "from calc.core import is_adult\n\n\ndef test_thirty():\n    assert is_adult(30) is True\n", encoding="utf-8")
    code, out = ptm_cli("advance")
    assert code == 1 and f"{item} is not killed by T3" in out
    assert ptm_state(project)["step"] == "write"



def close_every_item(project) -> None:
    while ptm_state(project)["phase"] == "IMPROVEMENT":
        if ptm_state(project)["item"] is None:
            assert ptm_cli("advance")[0] == 0
            continue
        assert triage(project, "equivalent")[0] == 0  # every survivor closes: no new test
    assert ptm_state(project)["phase"] == "FINAL"


def test_final_reruns_every_group_and_reports_the_run(tmp_path, monkeypatch):
    project = improving(tmp_path, monkeypatch)
    close_every_item(project)
    sessions_before = ptm_state(project)["session"]
    weaker = "from calc.core import total\n\n\ndef test_total():\n    assert total(2, 0) == 2\n"
    (project / "tests" / "test_total.py").write_text(weaker, encoding="utf-8")  # still green, kills less
    assert ptm_cli("advance")[0] == 0 and ptm_state(project)["step"] == "sessions"
    while ptm_state(project)["phase"] == "FINAL":
        code, out = ptm_cli("advance")
        assert code == 0, out
    assert ptm_state(project)["phase"] == "DONE" and "score" in out and "Closed " in out
    state = ptm_state(project)
    assert state["session"] == sessions_before + 1 and len(state["final_sessions"]) == 1
    assert (run_folder(project) / "gremlins" / "classes-final-safe-in.json").is_file()
    report = json.loads((run_folder(project) / "report.json").read_text(encoding="utf-8"))
    final = json.loads((run_folder(project) / "mutants-final.json").read_text(encoding="utf-8"))["mutants"]
    accepted = {m["id"]: m for m in json.loads((run_folder(project) / "mutants.json").read_text(encoding="utf-8"))["mutants"]}
    killed = sum(1 for m in final if m["class"] == "killed")
    survived = sum(1 for m in final if m["class"] == "survived")
    assert report["mutation"]["killed"] == killed and report["mutation"]["survived"] == survived
    assert report["mutation"]["score"] == round(killed / (killed + survived), 4)
    plus = next(m["id"] for m in final if m["description"] == "+ to -")
    assert accepted[plus]["class"] == "killed" and {"item": plus, "why": "regressed"} in report["unresolved"]
    assert {c["item"] for c in report["closed"]} == set(state["improvement_items"])
    assert report["baseline"]["kind"] == "baseline" and report["final_checkpoint"]["kind"] == "final"


def test_a_red_final_checkpoint_is_a_refused_attempt_that_goes_to_diagnosis(tmp_path, monkeypatch):
    project = improving(tmp_path, monkeypatch)
    close_every_item(project)
    core = project / "src" / "calc" / "core.py"
    original = core.read_text(encoding="utf-8")
    core.write_text(original + "\n# edited\n", encoding="utf-8")
    code, out = ptm_cli("advance")
    assert code == 1 and "digest changed since INIT" in out  # FINAL classifies only the INIT code
    core.write_text(original, encoding="utf-8")
    red = "from calc.core import total\n\n\ndef test_total():\n    assert total(2, 3) == 6\n"
    (project / "tests" / "test_total.py").write_text(red, encoding="utf-8")
    code, out = ptm_cli("advance")
    state = ptm_state(project)
    assert code == 0 and state["phase"] == "DIAGNOSIS" and state["item"] == "T2"
    assert state["failures"] == {"FINAL": 2}  # the digest refusal, then the red checkpoint


def test_a_strengthened_test_that_loses_an_assertion_is_refused(tmp_path, monkeypatch):
    project = improving(tmp_path, monkeypatch)
    ptm_cli("advance")
    item = ptm_state(project)["item"]
    triage(project, "weak_assertion", test="T1")
    design = {"mutant": item, "action": "strengthen", "strengthen": "T1", "added_then": ["18 is an adult"],
              "killed_by": "assert is_adult(18) is True"}
    assert round_file(project, "design", design)[0] == 0
    hollow = "from calc.core import is_adult\n\n\ndef test_adult():\n    is_adult(18)\n"
    (project / "tests" / "test_adult.py").write_text(hollow, encoding="utf-8")
    code, out = ptm_cli("prove", item)
    assert code == 1 and "T1 lost assertions" in out


def test_an_item_closed_as_killed_before_its_turn_reopens_when_a_test_fix_stops_the_kill(tmp_path, monkeypatch):
    """The real route: an accepted test closes later items; FINAL finds it red; DIAGNOSIS fixes it
    through FIX-T3 into a test that no longer kills them; MUTATION reruns on the same code."""
    project = improving(tmp_path, monkeypatch)
    ptm_cli("advance")
    items = ptm_state(project)["improvement_items"]
    triage(project, "unspecified")
    triage(project, "weak_assertion", test="T1")
    round_file(project, "design", DESIGN | {"mutant": items[1]})
    edge = project / "tests" / "test_edge.py"
    edge.write_text(EDGE, encoding="utf-8")
    assert ptm_cli("advance")[0] == 0
    round_file(project, "checks", {"test": "T3", "test_file_sha256": sha256_file(edge), "verdict": "MATCH",
                                   "findings": []})
    state = ptm_state(project)
    before = [i for i in items[2:] if state["improvement"][i]["verdict"] == "killed_before_its_turn"]
    assert state["phase"] == "FINAL" and before
    edge.write_text(EDGE.replace("is_adult(17) is False", "is_adult(17) is True"), encoding="utf-8")  # red
    assert ptm_cli("advance")[0] == 0 and ptm_state(project)["phase"] == "DIAGNOSIS"
    state = ptm_state(project)
    doc = {"round": state["round"], "test": "T3", "verdict": "TEST_DEFECT", "fix_within_contract": True,
           "spec_source": "an adult is 18 or older", "evidence": "asserts 17 is an adult", "fix": "assert adults only"}
    audit(write(run_folder(project) / "diagnosis" / "T3" / f"r{state['round']}.json", doc), state["round"])
    assert ptm_cli("advance")[0] == 0 and ptm_state(project)["step"] == "fix"
    weak = "from calc.core import is_adult\n\n\ndef test_eighteen():\n    assert is_adult(30) is True\n    assert is_adult(40) is True\n"
    edge.write_text(weak, encoding="utf-8")  # green, no fewer assertions, kills neither boundary shift
    assert ptm_cli("advance")[0] == 0  # green-check
    state = ptm_state(project)
    check_doc = {"round": state["round"], "test": "T3", "test_file_sha256": sha256_file(edge), "verdict": "MATCH",
                 "findings": []}
    audit(write(run_folder(project) / "checks" / "T3" / f"r{state['round']}.json", check_doc), state["round"],
          targets=True)
    assert ptm_cli("advance")[0] == 0 and ptm_state(project)["phase"] == "BASELINE"
    while ptm_state(project)["phase"] != "IMPROVEMENT":
        code, out = ptm_cli("advance")
        assert code == 0, out
    code, out = ptm_cli("advance")
    assert code == 0, out
    state = ptm_state(project)
    mutants = {m["id"]: m for m in json.loads((run_folder(project) / "mutants.json").read_text(encoding="utf-8"))["mutants"]}
    reopened = [i for i in before if mutants[i]["class"] != "killed"]
    assert reopened and state["item"] == reopened[0] and state["step"] == "triage"
    assert all(state["improvement"].get(i, {}).get("verdict") != "killed_before_its_turn" for i in reopened)


def test_the_report_lists_the_lines_the_tests_run_that_no_gremlin_mutates(tmp_path, monkeypatch):
    """Gremlins 1.15.1 has no operator for `type(value) is not int` (live run split-bill-1,
    2026-12-08): the report must say which executed lines carry no mutation evidence at all."""
    from test_ptm_compare import HELPER_CORE, HELPER_FILES, HELPER_KILLS

    adult = dict(ADULT, kills=HELPER_KILLS["T1"][:1])  # one matching candidate: the script binds every kill
    project = mutation_run(tmp_path, monkeypatch, HELPER_FILES, tests=(adult, TOTAL))
    while ptm_state(project)["phase"] in ("MUTATION", "COMPARISON"):
        assert ptm_cli("advance")[0] == 0 and ptm_state(project)["item"] is None  # no pair to wait for
    close_every_item(project)
    while ptm_state(project)["phase"] == "FINAL":
        code, out = ptm_cli("advance")
        assert code == 0, out
    report = json.loads((run_folder(project) / "report.json").read_text(encoding="utf-8"))
    lines = HELPER_CORE.splitlines()

    def entry(text: str) -> dict:
        return {"file": "src/calc/core.py", "line": lines.index(text) + 1, "source": text.strip()}

    assert report["unmutated_lines"] == [entry("    _require_int(age)"), entry("    if type(value) is not int:"),
                                         entry("        raise TypeError(\"age must be an int\")")]
    final = json.loads((run_folder(project) / "mutants-final.json").read_text(encoding="utf-8"))["mutants"]
    assert not {m["line"] for m in final} & {u["line"] for u in report["unmutated_lines"]}
    assert "Unmutated src/calc/core.py:" in out  # the printed summary names them too
    killers = {t for m in final for t in m["killed_by"]}  # D18 keys, on any contract
    assert report["out_of_scope_survivors"] == []  # a testing-forces/1 contract: all in scope
    every_test = {t["id"] for t in Run(run_folder(project)).tests()}  # pass 1's and pass 2's
    assert killers and set(report["tests_without_kills"]) == every_test - killers


def test_final_refuses_to_report_unmutated_lines_from_coverage_it_cannot_tie_to_the_code(tmp_path, monkeypatch):
    project = improving(tmp_path, monkeypatch)
    close_every_item(project)
    assert ptm_cli("advance")[0] == 0 and ptm_state(project)["step"] == "sessions"
    report = run_folder(project) / "coverage.json"
    report.write_text(report.read_text(encoding="utf-8") + "\n", encoding="utf-8")  # not the stamped report
    code, out = 0, ""
    while code == 0 and ptm_state(project)["phase"] == "FINAL":
        code, out = ptm_cli("advance")
    assert code == 1 and "coverage" in out, out
    assert ptm_state(project)["phase"] == "FINAL" and not (run_folder(project) / "report.json").exists()



def test_an_in_process_test_with_unknown_lines_covers_every_mutant_now(tmp_path):
    """Slice 3b: FINAL's covering set holds each in-process test whose lines are unknown (depmap None):
    it may run any line. A measured test covers only its own lines; an out-of-process test never does."""
    from types import SimpleNamespace

    from conftest import make_project
    from ptm_depmap import mark_unmeasured, save_measured
    from ptm_final import _covering_now

    files = {"src/calc/core.py": "def a():\n    return 1\n\n\ndef b():\n    return 2\n"}
    files |= {f"tests/test_{n}.py": f"def test_{n}():\n    assert True\n" for n in ("a", "b", "c", "d")}
    project, folder = make_project(tmp_path / "p", files), tmp_path / "run"
    folder.mkdir()
    tests = [{"id": f"T{k}", "test_file": f"tests/test_{n}.py", "test_name": f"test_{n}", "in_process": k != 4}
             for k, n in enumerate("abcd", 1)]
    save_measured(folder, project, tests[:2], {t["id"]: [t["test_file"], "src/calc/core.py"] for t in tests[:2]},
                  {"T1": {"src/calc/core.py": {2}}, "T2": {"src/calc/core.py": {6}}}, ["src/calc/core.py"])
    for test in tests[2:]:
        mark_unmeasured(folder, project, test, [test["test_file"]])
    rows = [{"id": "g1", "file": "src/calc/core.py", "line": 2}]
    assert _covering_now(SimpleNamespace(folder=folder), rows, tests) == {"g1": {"T1", "T3"}}


def test_final_names_the_tests_it_has_no_measurement_of():
    """Slice 3: the report's unmeasured tests, a report only."""
    from ptm_final import unmeasured_tests

    assert unmeasured_tests({"T1": {"src/calc/core.py": {2}}, "T2": None, "T3": {}, "T10": None}) == ["T2", "T10"]
