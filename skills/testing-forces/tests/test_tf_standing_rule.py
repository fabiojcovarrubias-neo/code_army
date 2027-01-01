"""Tests of `standing-rule`: a run blocked at a round or refusal cap goes on when the user's own
standing instructions cover it, with the cap recorded as reached and no finding accepted by it."""

from __future__ import annotations

from pathlib import Path

import pytest
import tf_run
from test_tf_run import (
    CONTRACT,
    EVALUATION,
    MAJOR,
    RED_BODY,
    accept,
    audit,
    check_doc,
    red_t1,
    run_cli,
    state,
    to_t1,
    write,
    write_test,
)

RULE = "When a skill says to stop and ask, follow these instructions if they cover the case."
WHY = "a round limit, not a decision about the spec"
UNDER_RULE = ("standing-rule", "--rule", RULE, "--why", WHY)


def failed_rounds(run_folder: Path, first: int, last: int, doc: dict = EVALUATION,
                  folder: str = "evaluation") -> None:
    """Rounds first..last of the current item, each audited with a major finding."""
    for n in range(first, last + 1):
        work = write(run_folder / folder / f"r{n}.json", dict(doc, round=n))
        audit(run_folder, work, n, [MAJOR])
        run_cli("advance")


def at_the_round_cap(run_folder: Path) -> None:
    failed_rounds(run_folder, 1, tf_run.ROUND_CAP)
    assert state(run_folder)["phase"] == "BLOCKED"


def test_a_run_at_the_round_cap_goes_on_and_records_the_cap_and_the_rule(run_folder):
    at_the_round_cap(run_folder)
    code, out = run_cli(*UNDER_RULE)
    assert code == 0, out
    after = state(run_folder)
    assert after["phase"] == "EVALUATION" and "blocked" not in after
    [entry] = after["standing_rules"]
    assert (entry["cap"], entry["phase"], entry["item"], entry["round"]) == (
        "rounds", "EVALUATION", "evaluation", tf_run.ROUND_CAP)
    assert (entry["rule"], entry["why"]) == (RULE, WHY)
    assert "critical or major" in entry["reason"] and entry["applied_at"]


def test_the_rule_accepts_no_finding_the_next_step_is_another_round(run_folder):
    at_the_round_cap(run_folder)
    run_cli(*UNDER_RULE)
    code, out = run_cli("advance")
    after = state(run_folder)
    assert code == 0, out
    assert (after["phase"], after["round"]) == ("EVALUATION", tf_run.ROUND_CAP + 1)
    assert "evaluation" not in after  # nothing was accepted
    assert "TF_TASK: evaluate-component" in out


def test_one_rule_gives_one_more_cap_of_rounds_then_the_run_blocks_again(run_folder):
    at_the_round_cap(run_folder)
    run_cli(*UNDER_RULE)
    run_cli("advance")
    failed_rounds(run_folder, tf_run.ROUND_CAP + 1, 2 * tf_run.ROUND_CAP - 1)
    assert state(run_folder)["phase"] == "EVALUATION"
    failed_rounds(run_folder, 2 * tf_run.ROUND_CAP, 2 * tf_run.ROUND_CAP)
    assert state(run_folder)["phase"] == "BLOCKED"
    assert run_cli(*UNDER_RULE)[0] == 0
    assert [e["round"] for e in state(run_folder)["standing_rules"]] == [
        tf_run.ROUND_CAP, 2 * tf_run.ROUND_CAP]


def test_the_extra_rounds_belong_to_the_item_that_hit_the_cap(run_folder):
    at_the_round_cap(run_folder)
    run_cli(*UNDER_RULE)
    run_cli("advance")
    accept(run_folder, dict(EVALUATION, round=tf_run.ROUND_CAP + 1),
           f"evaluation/r{tf_run.ROUND_CAP + 1}.json")
    failed_rounds(run_folder, 1, tf_run.ROUND_CAP, CONTRACT, "contract")
    assert state(run_folder)["phase"] == "BLOCKED"


@pytest.mark.parametrize("target", ["check", "test"])
def test_a_test_at_the_check_cap_goes_on_without_being_accepted(project, run_folder, target):
    red_t1(project, run_folder)
    wrong_check = [dict(MAJOR, target="check")]
    verdict, findings = ("MATCH", wrong_check) if target == "check" else ("MISMATCH", [])
    for n in range(1, tf_run.CHECK_CAP + 1):
        if target == "test" and n > 1:
            write_test(project, RED_BODY + f"\n# fix {n}\n")
            run_cli("advance")  # red again
        doc = check_doc(project, n, verdict, [] if target == "check" else [MAJOR])
        work = write(run_folder / f"checks/T1/r{n}.json", doc)
        audit(run_folder, work, n, findings, targets=True)
        run_cli("advance")
    assert state(run_folder)["phase"] == "BLOCKED"
    assert run_cli(*UNDER_RULE)[0] == 0
    code, out = run_cli("advance")
    after = state(run_folder)
    assert code == 0, out
    assert (after["phase"], after["item"], after["round"]) == ("TESTS", "T1", tf_run.CHECK_CAP + 1)
    assert ("phase T1" in out) == (target == "test")  # a wrong test goes back to be fixed


def test_a_run_at_the_refusal_cap_goes_on_and_still_refuses_the_same_work(project, run_folder):
    to_t1(project, run_folder)
    write_test(project, "def test_total():\n    assert True\n")
    for _ in range(tf_run.FAILURE_CAP):
        run_cli("advance")
    assert run_cli(*UNDER_RULE)[0] == 0
    assert state(run_folder)["standing_rules"][0]["cap"] == "refusals"
    code, out = run_cli("advance")
    after = state(run_folder)
    assert code == 1 and f"refused attempt 1 of {tf_run.FAILURE_CAP}" in out
    assert (after["phase"], after["item"]) == ("TESTS", "T1") and "T1" not in after.get("red", {})


def refused(run_folder: Path, reason: str, *argv: str) -> None:
    before = (run_folder / "state.json").read_bytes()
    code, out = run_cli(*argv)
    assert code == 1 and reason in out, out
    assert (run_folder / "state.json").read_bytes() == before


def test_a_block_that_is_not_a_cap_stays_the_humans(run_folder):
    run_cli("block", "the spec contradicts itself")
    refused(run_folder, "only a round or refusal cap", *UNDER_RULE)


def test_a_block_after_a_lifted_cap_stays_the_humans(run_folder):
    at_the_round_cap(run_folder)
    run_cli(*UNDER_RULE)
    run_cli("block", "the spec contradicts itself")
    refused(run_folder, "only a round or refusal cap", *UNDER_RULE)


def test_a_human_block_recorded_at_a_cap_replaces_it(run_folder):
    at_the_round_cap(run_folder)
    run_cli("block", "the spec contradicts itself")
    refused(run_folder, "only a round or refusal cap", *UNDER_RULE)


def test_a_run_that_is_not_blocked_takes_no_rule(run_folder):
    refused(run_folder, "only a round or refusal cap", *UNDER_RULE)


@pytest.mark.parametrize("rule, why", [(" ", WHY), (RULE, " ")])
def test_a_rule_without_its_words_or_its_reason_is_refused(run_folder, rule, why):
    at_the_round_cap(run_folder)
    refused(run_folder, "exact words", "standing-rule", "--rule", rule, "--why", why)


def test_inside_a_code_commander_run_the_cap_stays_the_architects(project, run_folder):
    at_the_round_cap(run_folder)
    write(project / ".code_commander/current", {}).write_text("run-1\n", encoding="utf-8")
    refused(run_folder, "Code Commander", *UNDER_RULE)


def test_an_ended_code_commander_run_does_not_hold_the_cap(project, run_folder):
    at_the_round_cap(run_folder)
    write(project / ".code_commander/current", {}).write_text("\n", encoding="utf-8")
    assert run_cli(*UNDER_RULE)[0] == 0


def test_status_at_a_cap_names_the_command_and_at_another_block_does_not(run_folder):
    at_the_round_cap(run_folder)
    assert "standing-rule" in run_cli("status")[1]
    run_cli("block", "the spec contradicts itself")
    assert "standing-rule" not in run_cli("status")[1]


def test_done_reports_every_cap_a_rule_continued(project, run_folder):
    red_t1(project, run_folder)
    for n in range(1, tf_run.CHECK_CAP + 1):
        work = write(run_folder / f"checks/T1/r{n}.json", check_doc(project, n, "MATCH"))
        audit(run_folder, work, n, [dict(MAJOR, target="check")], targets=True)
        run_cli("advance")
    run_cli(*UNDER_RULE)
    run_cli("advance")
    last = tf_run.CHECK_CAP + 1
    work = write(run_folder / f"checks/T1/r{last}.json", check_doc(project, last, "MATCH"))
    audit(run_folder, work, last, targets=True)
    code, out = run_cli("advance")
    assert code == 0 and state(run_folder)["phase"] == "DONE", out
    assert "standing_rules" in run_cli("status")[1]
