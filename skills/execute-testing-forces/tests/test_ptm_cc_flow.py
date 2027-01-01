"""The changes Code Commander's test flow needs (CODE_COMMANDER_CONTRACT_V3.2 §3.6.3), through the run's commands.

Each test drives `ptm_run.py` on a real project with real pytest runs, as the other suites do; the agents'
round files are written as the agents would write them, each audited by digest.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from conftest import ptm_cli, ptm_state
from test_ptm_diagnosis import FIXED, MAJOR, check, diagnose, diagnosis, red_run
from test_ptm_improve import close_every_item
from test_ptm_run import ADULT, CORE, STUBS, TOTAL, baseline, init, project_with, run_folder
from tf_loop import sha256_file

SKILL_MD = Path(__file__).resolve().parents[1] / "SKILL.md"
UNBUILT_ADULT = CORE.replace("    return age >= 18", "    raise NotImplementedError")


def unbuilt_run(tmp_path, monkeypatch, *flags: str):
    """A run whose T1 stub (`is_adult`) is still unbuilt, started with the given init flags."""
    project, contract = project_with(tmp_path, {"src/calc/core.py": UNBUILT_ADULT}, [ADULT, TOTAL], monkeypatch)
    code, out = ptm_cli("init", "r1", "--contract", str(contract), "--python", sys.executable,
                        "--mutants", "all", *flags)
    return project, code, out


# ---------------------------------------------------------------- item 2: checkpoint runs count no return


def test_a_checkpoint_run_counts_no_builder_return_and_never_blocks_on_the_limit(tmp_path, monkeypatch):
    """§3.6.3 item 2, CC3-40: an implementer's checkpoint run moves no count, so eleven returns never block."""
    project, code, out = unbuilt_run(tmp_path, monkeypatch, "--checkpoint-run")
    assert code == 0 and ptm_state(project)["phase"] == "WAITING_BUILDER", out
    assert ptm_state(project)["checkpoint_run"] is True
    for _ in range(11):
        code, out = ptm_cli("resume")
        assert code == 0 and ptm_state(project)["phase"] == "WAITING_BUILDER", out
    assert ptm_state(project)["builder_returns"] == {}


def test_a_run_started_without_the_checkpoint_flag_counts_its_builder_returns(tmp_path, monkeypatch):
    """§3.6.3 item 2: Code Commander's own runs (no flag) count each return."""
    project, _, _ = unbuilt_run(tmp_path, monkeypatch)
    assert ptm_state(project)["checkpoint_run"] is False
    ptm_cli("resume")
    ptm_cli("resume")
    assert ptm_state(project)["builder_returns"] == {"T1": 2}


# ---------------------------------------------------------------- item 6: FIX- and IMPROVE- go to repair-one-test


def test_a_fix_phase_is_routed_to_the_repair_one_test_step_of_deploy_testing_forces(tmp_path, monkeypatch):
    """§3.6.3 item 6: the next action of a FIX- phase names deploy-testing-forces' repair-one-test step."""
    project = red_run(tmp_path, monkeypatch)
    code, out = diagnose(project, diagnosis())
    status = ptm_cli("status")[1]
    for text in (out, status):
        assert "deploy-testing-forces" in text and "repair-one-test" in text and "FIX-T1" in text
        assert "code-commander" not in text
    contract = (project / ".proving_tests" / "r1" / "cc_contract.md").read_text(encoding="utf-8")
    assert "repair-one-test" in contract and "cc-implementer" not in contract


def test_the_skill_text_routes_fix_and_improve_phases_to_repair_one_test_not_code_commander():
    """§3.6.3 item 6: SKILL.md never sends a FIX- or IMPROVE- phase to code-commander."""
    text = SKILL_MD.read_text(encoding="utf-8")
    assert "code-commander" not in text
    assert text.count("repair-one-test") >= 2 and "deploy-testing-forces" in text


# ---------------------------------------------------------------- item 1: built-pieces mode


def test_built_pieces_mode_leaves_out_only_the_tests_of_unbuilt_stubs(tmp_path, monkeypatch):
    """§3.6.3 item 1: an unbuilt stub's test is left out instead of the run waiting for the builder."""
    project, code, out = unbuilt_run(tmp_path, monkeypatch, "--built-pieces")
    state = ptm_state(project)
    assert code == 0 and state["phase"] == "BASELINE", out
    assert state["built_pieces"] is True and state["left_out"] == ["T1"]
    record = baseline(project)
    assert set(record["tests"]) == {"T2"} and record["tests"]["T2"]["verdict"] == "green"
    assert ptm_state(project)["phase"] == "MUTATION"


def test_built_pieces_mode_still_hands_a_defect_of_a_built_piece_to_the_builder(tmp_path, monkeypatch):
    """§3.6.3 item 1: only unbuilt stubs are left out; a built piece with a changed signature is a defect."""
    core = UNBUILT_ADULT.replace("def total(a, b):", "def total(a, b, c=0):")
    project, contract = project_with(tmp_path, {"src/calc/core.py": core}, [ADULT, TOTAL], monkeypatch)
    code, out = ptm_cli("init", "r1", "--contract", str(contract), "--python", sys.executable, "--built-pieces")
    assert code == 0 and ptm_state(project)["phase"] == "WAITING_BUILDER", out
    defects = json.loads((run_folder(project) / "defects.json").read_text(encoding="utf-8"))["defects"]
    assert [d["test"] for d in defects] == ["T2"] and ptm_state(project)["left_out"] == ["T1"]


def test_a_run_without_built_pieces_mode_still_waits_for_the_builder_on_an_unbuilt_stub(tmp_path, monkeypatch):
    """§3.6.3 item 1 keeps the default: the audit re-run (§11.7) relies on an unbuilt stub stopping init."""
    project, code, _ = unbuilt_run(tmp_path, monkeypatch)
    assert code == 0 and ptm_state(project)["phase"] == "WAITING_BUILDER"
    assert ptm_state(project)["left_out"] == []


def run_to_done(project) -> None:
    while ptm_state(project)["phase"] in ("MUTATION", "COMPARISON"):
        code, out = ptm_cli("advance")
        assert code == 0, out
    close_every_item(project)
    while ptm_state(project)["phase"] == "FINAL":
        code, out = ptm_cli("advance")
        assert code == 0, out
    assert ptm_state(project)["phase"] == "DONE"


def test_a_built_pieces_run_at_done_resumes_when_another_unit_is_built(tmp_path, monkeypatch):
    """§3.6.3 item 1: DONE on the pieces built so far; building T1's stub lets `resume` take T1 in."""
    project, code, out = unbuilt_run(tmp_path, monkeypatch, "--built-pieces")
    baseline(project)
    run_to_done(project)
    comparison = json.loads((run_folder(project) / "comparison.json").read_text(encoding="utf-8"))
    assert {r["test"] for r in comparison["results"]} == {"T2"}  # T1 is left out: compared to nothing
    assert not [i for i in ptm_state(project).get("improvement", {}) if i.endswith("@T1")]
    report = json.loads((run_folder(project) / "report.json").read_text(encoding="utf-8"))
    assert report["left_out"] == ["T1"]
    code, out = ptm_cli("resume")  # nothing newly built: refused, the run stays DONE
    assert code == 1 and ptm_state(project)["phase"] == "DONE", out
    (project / "src" / "calc" / "core.py").write_text(CORE, encoding="utf-8")  # the next unit is built
    code, out = ptm_cli("resume")
    state = ptm_state(project)
    assert code == 0 and state["phase"] == "BASELINE" and state["left_out"] == [], out
    assert state["builder_returns"] == {}
    record = baseline(project)
    assert record["tests"]["T1"]["verdict"] == "green" and ptm_state(project)["phase"] == "MUTATION"


def test_a_run_without_built_pieces_mode_refuses_resume_at_done(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    baseline(project)
    run_to_done(project)
    code, out = ptm_cli("resume")
    assert code == 1 and ptm_state(project)["phase"] == "DONE", out


# ---------------------------------------------------------------- item 4: resume after round 8 or an undecided verdict


def write_reply(tmp_path, test: str = "T1", reply: str = "assert the age boundary with 17 and 18") -> Path:
    path = tmp_path / "round8_reply.json"
    path.write_text(json.dumps({"test": test, "reply": reply}), encoding="utf-8")
    return path


def undecided(project):
    """ROUND_CAP diagnosis rounds whose audit keeps finding major issues: the pair reaches no verdict."""
    from ptm_loop import ROUND_CAP

    for _ in range(ROUND_CAP):
        code, out = diagnose(project, diagnosis(round_no=ptm_state(project)["round"]), findings=[MAJOR])
    return code, out


def test_an_undecided_wrong_test_verdict_resumes_as_the_tests_next_round(tmp_path, monkeypatch):
    """§3.6.1, §3.6.3 item 4: the pair could not decide; `resume` opens the test's next diagnosis round."""
    project = red_run(tmp_path, monkeypatch)
    code, _ = undecided(project)
    state = ptm_state(project)
    assert code == 1 and state["phase"] == "BLOCKED" and state["blocked_on"] == {"kind": "undecided", "test": "T1", "phase": "DIAGNOSIS"}
    code, out = ptm_cli("resume")
    state = ptm_state(project)
    assert code == 0 and state["phase"] == "DIAGNOSIS", out
    assert (state["item"], state["step"], state["round"]) == ("T1", "diagnose", 6)
    assert "PTM_TASK: diagnose-red" in ptm_cli("status")[1]
    code, _ = diagnose(project, diagnosis(round_no=6), findings=[MAJOR])  # the round count started again
    assert code == 0 and ptm_state(project)["round"] == 7
    code, out = diagnose(project, diagnosis(round_no=7))
    assert code == 0 and ptm_state(project)["step"] == "fix", out


def test_an_undecided_check_of_a_fixed_test_resumes_as_the_tests_next_round(tmp_path, monkeypatch):
    """§3.6.3 item 4: evaluator and auditor never agree on a fixed test's check; `resume` opens its next round."""
    from ptm_loop import ROUND_CAP

    project = red_run(tmp_path, monkeypatch)
    diagnose(project, diagnosis())
    (project / "tests" / "test_adult.py").write_text(FIXED, encoding="utf-8")
    assert ptm_cli("advance")[0] == 0
    rejected = dict(MAJOR, target="check")
    for round_no in range(1, ROUND_CAP + 1):
        code, out = check(project, round_no, "MATCH", audit_findings=[rejected])
    state = ptm_state(project)
    assert code == 1 and state["blocked_on"] == {"kind": "undecided", "test": "T1", "phase": "DIAGNOSIS"}, out
    code, out = ptm_cli("resume")
    state = ptm_state(project)
    assert code == 0 and (state["phase"], state["step"], state["round"]) == ("DIAGNOSIS", "check", ROUND_CAP + 1), out
    code, out = check(project, ROUND_CAP + 1)
    assert code == 0 and ptm_state(project)["phase"] == "BASELINE", out


def test_resume_refuses_a_block_that_is_not_an_undecided_verdict(tmp_path, monkeypatch):
    """§3.6.1: a contract entry that contradicts the contract still pauses for the Architect's approval."""
    project = red_run(tmp_path, monkeypatch)
    doc = diagnosis(fix_within_contract=False)
    doc.pop("fix")
    diagnose(project, doc)
    blocked = ptm_state(project)
    code, out = ptm_cli("resume")
    assert code == 1 and ptm_state(project) == blocked, out


def test_a_round_8_reply_resumes_a_test_waiting_for_the_builder(tmp_path, monkeypatch):
    """§3.6.3 item 4: the builder carried out the Architect's round-8 reply; `resume --reply` records it as the
    test's round-8 fix and measures it like any return."""
    project = red_run(tmp_path, monkeypatch, {"src/calc/core.py": CORE.replace(">= 18", "> 18"),
                                              "tests/test_adult.py": FIXED.replace("is_adult(30)", "is_adult(18)")})
    diagnose(project, diagnosis("CODE_DEFECT"))
    other = write_reply(tmp_path, test="T2")
    waiting = ptm_state(project)
    code, out = ptm_cli("resume", "--reply", str(other))  # a reply about a test not waiting: refused
    assert code == 1 and ptm_state(project) == waiting, out
    (project / "src" / "calc" / "core.py").write_text(CORE, encoding="utf-8")
    reply = write_reply(tmp_path)
    code, out = ptm_cli("resume", "--reply", str(reply))
    state = ptm_state(project)
    assert code == 0 and state["phase"] == "BASELINE" and state["builder_returns"] == {"T1": 1}, out
    assert [(r["test"], r["sha256"], r["phase"]) for r in state["replies"]] == [
        ("T1", sha256_file(reply), "WAITING_BUILDER")]


def test_a_round_8_reply_directs_a_tests_pending_fix(tmp_path, monkeypatch):
    """§3.6.3 item 4: at a pending FIX- phase the reply becomes that fix's direction for repair-one-test."""
    project = red_run(tmp_path, monkeypatch)
    diagnose(project, diagnosis())
    code, out = ptm_cli("resume", "--reply", str(write_reply(tmp_path)))
    state = ptm_state(project)
    assert code == 0 and (state["phase"], state["step"]) == ("DIAGNOSIS", "fix"), out
    contract = (run_folder(project) / "cc_contract.md").read_text(encoding="utf-8")
    phase = contract.split("## Phase FIX-T1", 1)[1]
    assert "assert the age boundary with 17 and 18" in phase and "round 8" in phase
    assert "repair-one-test" in ptm_cli("status")[1]


def test_a_round_8_reply_resumes_an_undecided_verdict_as_the_next_round(tmp_path, monkeypatch):
    project = red_run(tmp_path, monkeypatch)
    undecided(project)
    code, out = ptm_cli("resume", "--reply", str(write_reply(tmp_path)))
    state = ptm_state(project)
    assert code == 0 and (state["phase"], state["step"]) == ("DIAGNOSIS", "diagnose"), out
    assert [r["test"] for r in state["replies"]] == ["T1"]


def test_a_round_8_reply_directs_only_round_8_not_the_next_cycles_fix_rounds(tmp_path, monkeypatch):
    """§3.6.1, §3.6.3 item 4: after round 8 a new cycle's round 1 follows, on the skill's audited design."""
    project = red_run(tmp_path, monkeypatch)
    diagnose(project, diagnosis())
    assert ptm_cli("resume", "--reply", str(write_reply(tmp_path)))[0] == 0
    (project / "tests" / "test_adult.py").write_text(FIXED, encoding="utf-8")
    assert ptm_cli("advance")[0] == 0
    code, out = check(project, 1, "MISMATCH", findings=[MAJOR])
    assert code == 0 and ptm_state(project)["step"] == "fix", out
    phase = (run_folder(project) / "cc_contract.md").read_text(encoding="utf-8").split("## Phase FIX-T1", 1)[1]
    assert "asserts a child is an adult" in phase
    assert "assert the age boundary with 17 and 18" not in phase and "round 8" not in phase


def test_a_fix_phase_whose_gate_keeps_failing_never_blocks_the_test(tmp_path, monkeypatch):
    """§3.6.3 item 3, §4.3: a failed test-fix round is a round of the cycle, never a refusal toward a cap."""
    from ptm_loop import FAILURE_CAP

    project = red_run(tmp_path, monkeypatch)
    diagnose(project, diagnosis())
    for _ in range(FAILURE_CAP + 2):
        code, out = ptm_cli("advance")  # the test is not fixed yet: green-check fails
        assert code == 1 and "green-check T1 fails" in out
        assert (ptm_state(project)["phase"], ptm_state(project)["step"]) == ("DIAGNOSIS", "fix"), out
    (project / "tests" / "test_adult.py").write_text(FIXED, encoding="utf-8")
    assert ptm_cli("advance")[0] == 0 and ptm_state(project)["step"] == "check"


def test_one_check_dispute_after_many_fix_rounds_is_a_round_not_an_undecided_block(tmp_path, monkeypatch):
    """A check dispute counts ROUND_CAP rounds of its own: the fix rounds before it never use them up."""
    from ptm_loop import ROUND_CAP

    project = red_run(tmp_path, monkeypatch)
    diagnose(project, diagnosis())
    (project / "tests" / "test_adult.py").write_text(FIXED, encoding="utf-8")
    for round_no in range(1, ROUND_CAP + 1):
        assert ptm_cli("advance")[0] == 0
        assert check(project, round_no, "MISMATCH", findings=[MAJOR])[0] == 0
    assert ptm_cli("advance")[0] == 0
    code, out = check(project, ROUND_CAP + 1, "MATCH", audit_findings=[dict(MAJOR, target="check")])
    state = ptm_state(project)
    assert code == 0 and (state["phase"], state["step"], state["round"]) == ("DIAGNOSIS", "check", ROUND_CAP + 2), out


def test_resume_refuses_a_reply_file_without_a_reply(tmp_path, monkeypatch):
    project = red_run(tmp_path, monkeypatch)
    diagnose(project, diagnosis())
    before = ptm_state(project)
    code, out = ptm_cli("resume", "--reply", str(write_reply(tmp_path, reply="  ")))
    assert code == 1 and ptm_state(project) == before, out


# ---------------------------------------------------------------- item 8: lines a test reaches in its subprocesses

SUBPROCESS_TEST = (
    "import subprocess\nimport sys\n\n\ndef test_total_in_a_child():\n"
    "    code = 'import sys; sys.path.insert(0, \"src\"); from calc.core import total; print(total(2, 3))'\n"
    "    done = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=120)\n"
    "    assert done.stdout.strip() == '5', done.stderr\n")


def test_a_line_a_test_reaches_only_in_a_subprocess_it_starts_is_in_its_dependency_map(tmp_path, monkeypatch):
    """§3.6.3 item 8, §12.12 check 3: `total`'s body runs only in the child process the test starts."""
    child = {"file": "tests/test_child.py", "name": "test_total_in_a_child", "stubs": [STUBS["total"]],
             "in_process": False}
    project, contract = project_with(tmp_path, {"tests/test_child.py": SUBPROCESS_TEST}, [ADULT, child],
                                     monkeypatch)
    init(project, contract)
    record = baseline(project)
    assert record["tests"]["T2"]["verdict"] == "green"
    depmap = json.loads((run_folder(project) / "depmap.json").read_text(encoding="utf-8"))
    lines = depmap["tests"]["T2"]["lines"]
    assert 6 in lines["src/calc/core.py"]  # `return a + b`, run in the child only
    assert 2 not in lines["src/calc/core.py"]  # `return age >= 18`: no process of T2 ran it
    assert "src/calc/core.py" in ptm_state(project)["deps"]["T2"]


# ---------------------------------------------------------------- the run-start probe (CC3-37)


def test_capabilities_lists_each_required_change_from_the_live_code():
    """CC3-37: one command a probe reads, each entry derived from the code that carries the change."""
    code, out = ptm_cli("capabilities")
    caps = json.loads(out)
    assert code == 0
    assert caps["built_pieces"] == {"init_option": "--built-pieces", "resume_at_done": True,
                                    "resume_on_changed_contract": True}
    assert caps["checkpoint_run"] == {"init_option": "--checkpoint-run", "counts_builder_returns": False}
    assert caps["per_test_limits"] == {"builder_returns": None, "test_fix_rounds": None}
    assert caps["resume"] == {"round_8_reply_option": "--reply", "undecided": True}
    assert caps["fix_route"] == "deploy-testing-forces repair-one-test"
    assert caps["subprocess_lines"] == {"coverage_patch": "subprocess", "startup_hook": True}


def test_init_refuses_an_interpreter_whose_coverage_cannot_measure_subprocesses(tmp_path, monkeypatch):
    """§3.6.3 item 8: below the coverage that knows `patch = subprocess` a child's lines would be lost
    silently, so INIT fails closed. The real probe runs; only the floor is raised above the installed one."""
    import ptm_init

    monkeypatch.setattr(ptm_init, "COVERAGE_MIN", (99, 0))
    project, code, out = unbuilt_run(tmp_path, monkeypatch)
    assert code == 1 and "coverage" in out and "99.0" in out
    assert not (project / ".proving_tests" / "r1" / "state.json").is_file()
