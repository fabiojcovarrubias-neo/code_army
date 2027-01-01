"""An advice report closes a check, and lifts its gate, only on an audited `NONE_MAJOR`."""

from __future__ import annotations

import os

import pytest
from ir_harness import cli, denied, pointer, report_file, started, state, write_call
from ir_rule_harness import PASS, REVISE, closed_state, judged

NONE_MAJOR = "OBJECTIVE: CLEAR\nDRIFT: NONE_MAJOR"
MAJOR = "OBJECTIVE: CLEAR\nDRIFT: CRITICAL_OR_MAJOR"


def advise(project):
    return cli("report", str(report_file(project, 30)), "--branch", "advice")


def assert_still_evaluating(project, run_dir):
    assert state(project)["phase"] == "evaluating"
    assert not (run_dir / "report.md").exists()
    assert denied(write_call(project, str(project / "src.py"))[1])


@pytest.mark.parametrize("verdicts", [(PASS,), (REVISE, PASS), (REVISE, REVISE, REVISE, PASS)])
def test_advice_report_closes_the_run_and_lifts_the_gate(project, verdicts):
    run_dir = started(project)
    judged(run_dir, "drift", NONE_MAJOR, *verdicts)
    assert advise(project)[0] == 0
    assert not pointer(project).exists()
    closed = closed_state(run_dir)
    assert (closed["phase"], closed["outcome"]) == ("closed", "advice")
    assert closed["audits"] == {"drift": {"round": len(verdicts), "verdict": "PASS"}}
    assert not denied(write_call(project, str(project / "src.py"))[1])


def test_advice_records_every_last_audit_not_only_that_of_the_drift(project):
    run_dir = started(project)
    judged(run_dir, "drift", NONE_MAJOR, PASS)
    judged(run_dir, "next_step", "CONFIDENCE: UNCERTAIN", REVISE, REVISE, REVISE)
    judged(run_dir, "research", "x", REVISE, PASS)
    judged(run_dir, "reasoning", "x", "VERDICT: FINE")
    assert advise(project)[0] == 0
    assert closed_state(run_dir)["audits"] == {
        "drift": {"round": 1, "verdict": "PASS"},
        "next_step": {"round": 3, "verdict": "REVISE"},
        "research": {"round": 2, "verdict": "PASS"},
        "reasoning": {"round": 1, "verdict": "UNREADABLE"}}


@pytest.mark.parametrize(("task", "rewritten"), [
    ("next_step", "drift"), ("research", "drift"), ("research", "next_step"),
    ("reasoning", "drift"), ("reasoning", "next_step"), ("reasoning", "research")])
def test_a_recommendation_older_than_what_it_answers_is_recorded_as_outdated(
        project, task, rewritten):
    run_dir = started(project)
    judged(run_dir, "drift", NONE_MAJOR, PASS)
    judged(run_dir, "next_step", "CONFIDENCE: UNCERTAIN", PASS)
    judged(run_dir, "research", "x", PASS)
    judged(run_dir, "reasoning", "x", PASS)
    later = (run_dir / f"{task}.md").stat().st_mtime + 60
    for name in (f"{rewritten}.md", f"{rewritten}_audit_1.md"):  # only this one is newer
        os.utime(run_dir / name, (later, later))
    assert advise(project)[0] == 0
    audits = closed_state(run_dir)["audits"]
    assert audits[task] == {"round": 1, "verdict": "OUTDATED"}
    assert audits["drift"] == {"round": 1, "verdict": "PASS"}


@pytest.mark.parametrize("header", [MAJOR, f"{MAJOR}\n\nDRIFT: NONE_MAJOR"])
def test_advice_on_a_major_drift_is_refused_and_sent_to_the_drift_report(project, header):
    run_dir = started(project)
    judged(run_dir, "drift", header, PASS)
    code, out = advise(project)
    assert code == 1 and "--branch drift" in out and "round" not in out
    assert_still_evaluating(project, run_dir)


@pytest.mark.parametrize("header", ["OBJECTIVE: CLEAR", "", "OBJECTIVE: CLEAR\n\nDRIFT: NONE_MAJOR",
                                    "DRIFT: NONE_MAJOR\nOBJECTIVE: CLEAR",
                                    "OBJECTIVE: CLEAR\nDRIFT: NONE_MAJOR, nearly"])
def test_advice_on_an_unreadable_drift_verdict_is_sent_to_another_round(project, header):
    """Not to the drift report: that would wait for the user with nothing to correct."""
    run_dir = started(project)
    judged(run_dir, "drift", header, REVISE, REVISE, PASS)
    code, out = advise(project)
    assert code == 1 and "round 4" in out and "--branch drift" not in out
    assert_still_evaluating(project, run_dir)


@pytest.mark.parametrize(("verdicts", "found", "next_round"), [
    ((), "MISSING", 1), ((REVISE,), "REVISE", 2), ((PASS, REVISE), "REVISE", 3),
    ((REVISE, REVISE, REVISE), "REVISE", 4), (("VERDICT: FINE",), "UNREADABLE", 2)])
def test_advice_without_a_passing_drift_audit_is_refused(project, verdicts, found, next_round):
    """The refusal names a step that can be taken, also after round 3: one more round."""
    run_dir = started(project)
    judged(run_dir, "drift", NONE_MAJOR, *verdicts)
    code, out = advise(project)
    assert code == 1 and found in out and f"round {next_round}" in out
    assert_still_evaluating(project, run_dir)


def test_advice_on_a_drift_file_changed_since_its_audit_is_refused(project):
    run_dir = started(project)
    judged(run_dir, "drift", NONE_MAJOR, PASS)
    audited = (run_dir / "drift_audit_1.md").stat().st_mtime
    os.utime(run_dir / "drift.md", (audited + 5, audited + 5))
    code, out = advise(project)
    assert code == 1 and "OUTDATED" in out
    assert_still_evaluating(project, run_dir)


def test_advice_without_a_drift_file_is_refused(project):
    run_dir = started(project)
    assert advise(project)[0] == 1
    assert_still_evaluating(project, run_dir)
