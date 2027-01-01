"""DIAGNOSIS through the run's own commands: diagnosis, builder hand-off, resume, audited test fixes.

The agents' round files are written here as the agents would write them, each audited by digest;
every gate runs real pytest processes on a real project.
"""

from __future__ import annotations

import json

from conftest import ptm_cli, ptm_state
from test_ptm_run import ADULT, CORE, TOTAL, baseline, init, project_with, run_folder
from tf_loop import sha256_file

WRONG = {"tests/test_adult.py": "from calc.core import is_adult\n\n\ndef test_adult():\n"
                                "    assert is_adult(30) is True\n    assert is_adult(3) is True\n"}
FIXED = ("from calc.core import is_adult\n\n\ndef test_adult():\n"
         "    assert is_adult(30) is True\n    assert is_adult(3) is False\n")
MAJOR = {"id": "F1", "severity": "major", "issue": "asserts a child is an adult", "evidence": "line 6"}


def write(path, doc: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def audit(target, round_no: int, findings=(), targets: bool = False):
    findings = [dict(f, target=f.get("target", "test")) if targets else dict(f) for f in findings]
    serious = any(f["severity"] in ("critical", "major") for f in findings)
    doc = {"round": round_no, "target_sha256": sha256_file(target), "verdict": "ISSUES" if serious else "CLEAN",
           "findings": findings}
    return write(target.with_name(f"r{round_no}.audit.json"), doc)


def diagnosis(verdict: str = "TEST_DEFECT", round_no: int = 1, **fields) -> dict:
    doc = {"round": round_no, "test": "T1", "verdict": verdict, "fix_within_contract": True,
           "spec_source": "an adult is 18 or older", "evidence": "line 6 asserts is_adult(3) is True"}
    if verdict == "TEST_DEFECT":
        doc["fix"] = "assert that 3 is not an adult"
    return doc | fields


def diagnose(project, doc: dict, findings=()):
    work = write(run_folder(project) / "diagnosis" / "T1" / f"r{doc['round']}.json", doc)
    audit(work, doc["round"], findings)
    return ptm_cli("advance")


def red_run(tmp_path, monkeypatch, files=WRONG):
    project, contract = project_with(tmp_path, files, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    baseline(project)
    return project


def check(project, round_no: int, verdict: str = "MATCH", findings=(), audit_findings=()):
    test_file = project / "tests" / "test_adult.py"
    doc = {"round": round_no, "test": "T1", "test_file_sha256": sha256_file(test_file), "verdict": verdict,
           "findings": list(findings)}
    work = write(run_folder(project) / "checks" / "T1" / f"r{round_no}.json", doc)
    audit(work, round_no, audit_findings, targets=True)
    return ptm_cli("advance")


def test_status_hands_a_red_test_to_the_evaluator_with_five_lines(tmp_path, monkeypatch):
    red_run(tmp_path, monkeypatch)
    code, out = ptm_cli("status")
    assert code == 0 and "Start agent `ptm-evaluator`" in out
    lines = [line for line in out.splitlines() if line.startswith("PTM_")]
    assert [line.split(":")[0] for line in lines] == ["PTM_TASK", "PTM_ITEM", "PTM_ROUND", "PTM_RUN", "PTM_OUT"]
    assert "PTM_TASK: diagnose-red" in out and "PTM_ITEM: T1" in out


def test_a_code_defect_goes_to_the_builder_and_resume_proves_the_fix(tmp_path, monkeypatch):
    project = red_run(tmp_path, monkeypatch, {"src/calc/core.py": CORE.replace(">= 18", "> 18"),
                                              "tests/test_adult.py": FIXED.replace("is_adult(30)", "is_adult(18)")})
    code, out = diagnose(project, diagnosis("CODE_DEFECT"))
    assert code == 0 and ptm_state(project)["phase"] == "WAITING_BUILDER"
    defects = json.loads((run_folder(project) / "defects.json").read_text(encoding="utf-8"))["defects"]
    assert [(d["test"], d["diagnosis"]) for d in defects] == [("T1", "diagnosis/T1/r1.json")]
    (project / "src" / "calc" / "core.py").write_text(CORE, encoding="utf-8")  # the builder's fix
    code, out = ptm_cli("resume")
    assert code == 0 and ptm_state(project)["phase"] == "BASELINE"
    assert ptm_state(project)["builder_returns"] == {"T1": 1}
    assert baseline(project)["tests"]["T1"]["verdict"] == "green"
    assert ptm_state(project)["phase"] == "MUTATION"


def test_the_same_test_returned_to_the_builder_past_its_eighth_round_goes_back_to_the_builder(tmp_path, monkeypatch):
    """CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 3: no builder-return limit ends a test's 8-round cycle."""
    project = red_run(tmp_path, monkeypatch, {"src/calc/core.py": CORE.replace(">= 18", "> 18"),
                                              "tests/test_adult.py": FIXED.replace("is_adult(30)", "is_adult(18)")})
    for attempt in range(9):
        assert ptm_state(project)["round"] == attempt + 1  # a new pass never reuses earlier round files
        diagnose(project, diagnosis("CODE_DEFECT", round_no=ptm_state(project)["round"]))
        assert ptm_state(project)["phase"] == "WAITING_BUILDER"
        assert ptm_cli("resume")[0] == 0
        baseline(project)
    code, out = diagnose(project, diagnosis("CODE_DEFECT", round_no=ptm_state(project)["round"]))
    state = ptm_state(project)
    assert code == 0 and state["phase"] == "WAITING_BUILDER", out  # the builder is asked a tenth time
    assert state["builder_returns"] == {"T1": 9}


def test_a_test_defect_is_fixed_by_code_commander_through_an_audited_phase(tmp_path, monkeypatch):
    project = red_run(tmp_path, monkeypatch)
    code, out = diagnose(project, diagnosis())
    assert code == 0 and "FIX-T1" in out
    contract = (run_folder(project) / "cc_contract.md").read_text(encoding="utf-8")
    assert "## Phase FIX-T1" in contract and "green-check T1" in contract
    assert "assert that 3 is not an adult" in contract
    assert "Keep the assertions that kill these mutants" in contract and "return value to None" in contract
    assert "Seam: calc" in contract and "`src/calc/core.py` :: `is_adult`" in contract
    code, out = ptm_cli("advance")  # code-commander has not fixed it yet: a refused attempt
    assert code == 1 and "green-check T1 fails" in out
    (project / "tests" / "test_adult.py").write_text(FIXED, encoding="utf-8")
    assert ptm_cli("green-check", "T1")[0] == 0
    code, out = ptm_cli("advance")
    assert code == 0 and "PTM_TASK: check-test" in ptm_cli("status")[1]
    code, out = check(project, 1)
    assert code == 0 and ptm_state(project)["phase"] == "BASELINE"


def test_a_fix_that_drops_an_assertion_is_refused(tmp_path, monkeypatch):
    project = red_run(tmp_path, monkeypatch)
    diagnose(project, diagnosis())
    weaker = "from calc.core import is_adult\n\n\ndef test_adult():\n    assert is_adult(30) is True\n"
    (project / "tests" / "test_adult.py").write_text(weaker, encoding="utf-8")
    code, out = ptm_cli("green-check", "T1")
    assert code == 1 and "fewer than the 2" in out


def test_a_fix_that_changes_production_code_is_refused(tmp_path, monkeypatch):
    project = red_run(tmp_path, monkeypatch)
    diagnose(project, diagnosis())
    (project / "src" / "calc" / "core.py").write_text(CORE.replace("return age >= 18", "return True"),
                                                     encoding="utf-8")
    (project / "tests" / "test_adult.py").write_text(FIXED.replace("is False", "is True"), encoding="utf-8")
    code, out = ptm_cli("green-check", "T1")
    assert code == 1 and "production-code digest changed" in out


def test_a_contract_entry_that_contradicts_the_spec_blocks(tmp_path, monkeypatch):
    project = red_run(tmp_path, monkeypatch)
    doc = diagnosis(fix_within_contract=False)
    doc.pop("fix")
    code, out = diagnose(project, doc)
    assert code == 1 and ptm_state(project)["phase"] == "BLOCKED"


def test_an_audit_with_issues_starts_round_two_and_an_invalid_diagnosis_is_refused(tmp_path, monkeypatch):
    project = red_run(tmp_path, monkeypatch)
    code, _ = diagnose(project, diagnosis(), findings=[MAJOR])
    assert code == 0 and ptm_state(project)["round"] == 2
    code, out = diagnose(project, diagnosis("CODE_DEFECT", round_no=2, fix="edit the test"))
    assert code == 1 and "a CODE_DEFECT is fixed by the builder" in out
    assert ptm_state(project)["failures"] == {"T1": 1}


def test_a_mismatching_check_sends_the_test_back_past_its_eighth_fix_round(tmp_path, monkeypatch):
    """CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 3: no test-fix limit ends a test's 8-round cycle, so a check
    that keeps mismatching sends the test back to a new fix round each time, past two cycles' worth."""
    project = red_run(tmp_path, monkeypatch)
    diagnose(project, diagnosis())
    (project / "tests" / "test_adult.py").write_text(FIXED, encoding="utf-8")
    for round_no in range(1, 11):
        assert ptm_cli("advance")[0] == 0  # green-check passes: on to the check
        code, out = check(project, round_no, "MISMATCH", findings=[MAJOR])
        assert code == 0 and ptm_state(project)["step"] == "fix" and ptm_state(project)["round"] == round_no + 1, out
        assert "asserts a child is an adult" in (run_folder(project) / "cc_contract.md").read_text(encoding="utf-8")
    state = ptm_state(project)
    assert state["phase"] == "DIAGNOSIS" and state["fixes"]["T1"]["rounds"] == 11


def test_every_non_green_test_is_diagnosed_before_the_builder_gets_the_defects(tmp_path, monkeypatch):
    files = {"src/calc/core.py": CORE.replace(">= 18", "> 18"),
             "tests/test_adult.py": FIXED.replace("is_adult(30)", "is_adult(18)"),
             "tests/test_total.py": "from calc.core import total\n\n\ndef test_total():\n    assert total(2, 3) == 6\n"}
    project = red_run(tmp_path, monkeypatch, files)
    assert ptm_state(project)["diagnose"] == ["T1", "T2"]
    code, _ = diagnose(project, diagnosis("CODE_DEFECT"))
    state = ptm_state(project)
    assert code == 0 and state["phase"] == "DIAGNOSIS" and state["item"] == "T2" and state["round"] == 1
    doc = diagnosis(test="T2", evidence="asserts 2 + 3 is 6", fix="assert the total is 5")
    work = write(run_folder(project) / "diagnosis" / "T2" / "r1.json", doc)
    audit(work, 1)
    assert ptm_cli("advance")[0] == 0 and ptm_state(project)["step"] == "fix"
    (project / "tests" / "test_total.py").write_text(files["tests/test_total.py"].replace("== 6", "== 5"),
                                                      encoding="utf-8")
    assert ptm_cli("advance")[0] == 0
    total = project / "tests" / "test_total.py"
    check_doc = {"round": 1, "test": "T2", "test_file_sha256": sha256_file(total), "verdict": "MATCH", "findings": []}
    audit(write(run_folder(project) / "checks" / "T2" / "r1.json", check_doc), 1, targets=True)
    code, out = ptm_cli("advance")
    assert code == 0 and ptm_state(project)["phase"] == "WAITING_BUILDER"
    defects = json.loads((run_folder(project) / "defects.json").read_text(encoding="utf-8"))["defects"]
    assert [d["test"] for d in defects] == ["T1"]


def test_a_test_defect_without_a_string_fix_is_a_format_error_not_a_crash():
    from ptm_formats import check_diagnosis

    for bad in (None, 3, "  "):
        errors = check_diagnosis(diagnosis() | {"fix": bad}, "T1")
        assert any(e.startswith("fix") or e.startswith("diagnosis.fix") for e in errors)


def test_a_test_that_keeps_coming_back_as_a_test_defect_gets_a_fix_round_each_pass(tmp_path, monkeypatch):
    """Green alone but red in the suite: each pass's fix passes green-check, and each pass's diagnosis opens one
    more fix round, counted over every pass (`fixes[T].rounds`), with no limit that ends the test's 8-round
    cycle (CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 3): the cycle's round 8 is the Architect's, not a block."""
    # Red only under the suite's coverage: the suite's order is pinned to a seed from the contract digest
    # (ISSUES R3), so a fixture that needs test_adult to run first in the suite is red for some contracts
    # and never for others (this one runs test_total first).
    order = {"tests/test_total.py": (
        "import os\nfrom calc.core import total\n\n\ndef test_total():\n"
        "    assert total(2, 3) == (6 if os.environ.get('PTM_SUITE_NODES') else 5)\n")}
    project = red_run(tmp_path, monkeypatch, order)
    for _ in range(9):
        state = ptm_state(project)
        assert state["phase"] == "DIAGNOSIS" and state["item"] == "T2"
        doc = diagnosis(test="T2", round_no=state["round"], evidence="depends on test order", fix="isolate it")
        audit(write(run_folder(project) / "diagnosis" / "T2" / f"r{state['round']}.json", doc), state["round"])
        assert ptm_cli("advance")[0] == 0
        assert ptm_cli("advance")[0] == 0  # green-check: green alone, unchanged, so accepted
        round_no = ptm_state(project)["round"]
        total = project / "tests" / "test_total.py"
        check_doc = {"round": round_no, "test": "T2", "test_file_sha256": sha256_file(total), "verdict": "MATCH",
                     "findings": []}
        audit(write(run_folder(project) / "checks" / "T2" / f"r{round_no}.json", check_doc), round_no, targets=True)
        assert ptm_cli("advance")[0] == 0 and ptm_state(project)["phase"] == "BASELINE"
        baseline(project)
    state = ptm_state(project)
    doc = diagnosis(test="T2", round_no=state["round"], evidence="depends on test order", fix="isolate it")
    audit(write(run_folder(project) / "diagnosis" / "T2" / f"r{state['round']}.json", doc), state["round"])
    code, out = ptm_cli("advance")
    state = ptm_state(project)
    assert code == 0 and state["phase"] == "DIAGNOSIS" and state["step"] == "fix", out
    assert state["fixes"]["T2"]["rounds"] == 10
