"""The plan carried out is the one the user was told of: the report comes after it, once."""

from __future__ import annotations

import os
from datetime import datetime

import pytest
from ir_harness import (
    HUMAN,
    cli,
    prompt_from,
    receive,
    report_file,
    state,
)
from ir_rule_harness import (
    CHANGES,
    FOUND,
    PASS,
    REVISE,
    WITHIN,
    assert_still_waiting,
    close_by_rule,
    evaluated,
    judged,
    ready_to_close,
    record_report,
    written_later,
)


@pytest.mark.parametrize("task", ["drift", "correction", "solution"])
def test_plan_written_after_the_report_is_not_carried_out(project, task):
    """The user was told of another one, so neither their rule nor their yes covers it."""
    run_dir = ready_to_close(project)
    judged(run_dir, task, WITHIN, PASS)
    after_report = datetime.now().timestamp() + 60
    for path in run_dir.glob(f"{task}*.md"):
        os.utime(path, (after_report, after_report))
    code, out = close_by_rule()
    assert code == 1 and f"{task}.md was written after the report" in out
    receive(project, prompt_from(HUMAN))
    assert f"{task}.md was written after the report" in cli("close", "--outcome", "approved")[1]
    assert_still_waiting(project)
    assert cli("close", "--outcome", "other_plan")[0] == 0


@pytest.mark.parametrize("task", ["drift", "correction", "solution"])
def test_report_drafted_before_its_plan_was_written_is_refused(project, task):
    run_dir = evaluated(project)
    judged(run_dir, "correction", WITHIN, PASS)
    judged(run_dir, "solution", FOUND, PASS)
    draft = report_file(project, 20)
    written_later(run_dir, f"{task}.md")
    before_plan = (run_dir / f"{task}.md").stat().st_mtime - 1
    os.utime(draft, (before_plan, before_plan))
    code, out = cli("report", str(draft), "--branch", "drift")
    assert code == 1 and f"{task}.md was written after the draft" in out
    assert state(project)["phase"] == "evaluating"


@pytest.mark.parametrize("task", ["correction", "solution"])
def test_refusal_of_an_unfinished_pair_names_a_step_that_can_be_taken(project, task):
    """After the report, one more round would only write a plan the user was not told of."""
    run_dir = evaluated(project)
    judged(run_dir, "correction", CHANGES, *([PASS] if task == "solution" else [REVISE]))
    judged(run_dir, "solution", FOUND, REVISE)
    record_report(project)
    assert "init --replace" in close_by_rule()[1]
    assert_still_waiting(project)


@pytest.mark.parametrize("branch", ["drift", "advice"])
def test_recorded_drift_report_is_not_replaced(project, branch):
    run_dir = evaluated(project)
    record_report(project)
    assert "written once" in cli("report", str(report_file(project, 30)), "--branch", branch)[1]
    assert len((run_dir / "report.md").read_text(encoding="utf-8").split()) == 20
    assert_still_waiting(project)
