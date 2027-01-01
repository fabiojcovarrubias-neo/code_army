"""`standing-rule` in an execute-testing-forces run: a cap may be continued under the user's
own standing instructions; it stays recorded as reached, and no failed or undecided result
passes by it."""

from __future__ import annotations

import pytest
from conftest import ptm_cli, ptm_state
from ptm_loop import FAILURE_CAP, ROUND_CAP, fail
from ptm_run import find_run
from test_ptm_cc_flow import undecided
from test_ptm_diagnosis import MAJOR, audit, diagnose, diagnosis, red_run, write
from test_ptm_improve import close_every_item, improving
from test_ptm_run import ADULT, TOTAL, init, project_with, run_folder
from tf_loop import GateError

RULE = "When a skill says to stop and ask, follow these instructions if they cover the case."
WHY = "a round limit, not a decision about the spec"
UNDER_RULE = ("standing-rule", "--rule", RULE, "--why", WHY)
CRASH = {"tests/test_adult.py": "import os\n\n\ndef test_adult():\n    os._exit(3)\n"}


def refused(project, reason: str) -> None:
    before = (run_folder(project) / "state.json").read_bytes()
    code, out = ptm_cli(*UNDER_RULE)
    assert code == 1 and reason in out, out
    assert (run_folder(project) / "state.json").read_bytes() == before


def disputed_triage(project) -> tuple[int, str]:
    """One round of the current mutant's triage, which its auditor rejects."""
    state = ptm_state(project)
    doc = {"round": state["round"], "mutant": state["item"], "verdict": "equivalent",
           "behaviour": "B1", "reason": "no input tells them apart"}
    work = write(run_folder(project) / "triage" / state["item"] / f"r{state['round']}.json", doc)
    audit(work, state["round"], [MAJOR])
    return ptm_cli("advance")


def test_a_triage_at_the_round_cap_goes_on_and_is_never_accepted_by_the_rule(tmp_path, monkeypatch):
    project = improving(tmp_path, monkeypatch)
    ptm_cli("advance")
    item = ptm_state(project)["item"]
    for _ in range(ROUND_CAP):
        disputed_triage(project)
    assert ptm_state(project)["phase"] == "BLOCKED"
    assert "standing-rule" in ptm_cli("status")[1]

    code, out = ptm_cli(*UNDER_RULE)
    assert code == 0, out
    [entry] = ptm_state(project)["standing_rules"]
    assert {k: entry[k] for k in ("cap", "phase", "item", "round", "rule", "why")} == {
        "cap": "rounds", "phase": "IMPROVEMENT", "item": item, "round": ROUND_CAP,
        "rule": RULE, "why": WHY}

    code, out = ptm_cli("advance")
    state = ptm_state(project)
    assert code == 0 and "PTM_TASK: triage-survivor" in out, out
    assert (state["phase"], state["item"], state["round"]) == (
        "IMPROVEMENT", item, ROUND_CAP + 1)
    assert "verdict" not in state["improvement"].get(item, {})  # the disputed triage settled nothing

    for _ in range(ROUND_CAP - 1):
        assert disputed_triage(project)[0] == 0
    assert disputed_triage(project)[0] == 1  # one rule gives one more cap of rounds, no more
    assert ptm_state(project)["phase"] == "BLOCKED"

    assert ptm_cli(*UNDER_RULE)[0] == 0
    ptm_cli("advance")
    close_every_item(project)
    while ptm_state(project)["phase"] == "FINAL":
        assert ptm_cli("advance")[0] == 0
    assert [e["round"] for e in ptm_state(project)["standing_rules"]] == [ROUND_CAP, 2 * ROUND_CAP]
    assert "standing_rules" in ptm_cli("status")[1]  # DONE says to report them


def refused_to_the_cap(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, CRASH, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    for _ in range(FAILURE_CAP - 1):
        ptm_cli("advance")
    assert ptm_state(project)["phase"] == "BLOCKED"
    return project


def test_a_run_at_the_refusal_cap_goes_on_and_still_refuses_the_same_fault(tmp_path, monkeypatch):
    project = refused_to_the_cap(tmp_path, monkeypatch)
    code, out = ptm_cli(*UNDER_RULE)
    assert code == 0 and ptm_state(project)["phase"] == "INIT", out
    assert ptm_state(project)["standing_rules"][0]["cap"] == "refusals"
    code, out = ptm_cli("advance")
    assert code == 1 and f"refused attempt 1 of {FAILURE_CAP}" in out
    assert ptm_state(project)["phase"] == "INIT"  # the crash is still a crash


@pytest.mark.parametrize("stopped_by", ["cap", "human"])
def test_a_gate_refused_on_a_stopped_run_leaves_the_stop_as_it_was(
        tmp_path, monkeypatch, stopped_by):
    if stopped_by == "cap":
        project = refused_to_the_cap(tmp_path, monkeypatch)
    else:
        project, contract = project_with(tmp_path, CRASH, [ADULT, TOTAL], monkeypatch)
        init(project, contract)
        ptm_cli("block", "the spec contradicts itself")
    before = (run_folder(project) / "state.json").read_bytes()
    for _ in range(FAILURE_CAP):
        with pytest.raises(GateError, match="cut off"):
            fail(find_run(None), "the session was cut off")
    assert (run_folder(project) / "state.json").read_bytes() == before
    code, _ = ptm_cli(*UNDER_RULE)
    assert (code, ptm_state(project)["phase"]) == (
        (0, "INIT") if stopped_by == "cap" else (1, "BLOCKED"))


def test_inside_a_code_commander_run_the_cap_stays_the_architects(tmp_path, monkeypatch):
    project = refused_to_the_cap(tmp_path, monkeypatch)
    pointer = project / ".code_commander" / "current"
    pointer.parent.mkdir()
    pointer.write_text("run-1\n", encoding="utf-8")
    refused(project, "Code Commander")


def test_a_contract_entry_that_contradicts_the_spec_stays_the_humans(tmp_path, monkeypatch):
    project = red_run(tmp_path, monkeypatch)
    doc = diagnosis(fix_within_contract=False)
    doc.pop("fix")
    diagnose(project, doc)
    refused(project, "only a round or refusal cap")


def test_an_undecided_verdict_keeps_its_own_resume(tmp_path, monkeypatch):
    project = red_run(tmp_path, monkeypatch)
    undecided(project)
    refused(project, "only a round or refusal cap")
