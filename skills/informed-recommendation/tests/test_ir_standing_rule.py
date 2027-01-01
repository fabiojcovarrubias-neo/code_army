"""When a drift check closes under the user's standing rule, and what the close records."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import ir_run
import pytest
from ir_harness import (
    HUMAN,
    cli,
    denied,
    prompt_from,
    receive,
    relay_of,
    started,
    state,
    write_call,
)
from ir_rule_harness import (
    BY_AGENT,
    BY_USER,
    CHANGES,
    FOUND,
    NEW,
    NOT_FOUND,
    OLD,
    PASS,
    REVISE,
    RULE,
    WHY,
    WITHIN,
    assert_still_waiting,
    close_by_rule,
    closed_state,
    evaluated,
    judged,
    queued,
    ready_to_close,
    record_report,
    source_of,
    wake_message,
    wake_of,
    written_later,
)

# ---------------------------------------------------------------- what the rule may close


def test_fix_within_the_contract_closes_without_a_reply(project):
    run_dir = evaluated(project)
    judged(run_dir, "correction", WITHIN, PASS)
    before = datetime.now(timezone.utc) - timedelta(seconds=1)  # the record keeps whole seconds
    record_report(project)
    code, out = close_by_rule()
    assert code == 0, out
    closed = closed_state(run_dir)
    assert (closed["phase"], closed["outcome"]) == ("closed", "standing_rule")
    recorded = closed["standing_rule"]
    assert (recorded["rule"], recorded["why"]) == (RULE, WHY)
    assert recorded["settled_by"] == "correction.md"
    assert before <= datetime.fromisoformat(recorded["applied_at"]) <= datetime.now(timezone.utc)
    assert not denied(write_call(project, str(project / "src.py"))[1])


@pytest.mark.parametrize("first_line", [CHANGES, "", "1. x", "FIX: SMALL_QUICK_RELIABLE"])
def test_fix_not_judged_within_the_contract_needs_the_solution_pair(project, first_line):
    judged(evaluated(project), "correction", first_line, PASS)
    record_report(project)
    code, out = close_by_rule()
    assert code == 1 and "`solution` pair" in out
    assert_still_waiting(project)


def test_header_below_the_first_line_does_not_count(project):
    judged(evaluated(project), "correction", f"1. x\n{WITHIN}", PASS)
    record_report(project)
    assert "`solution` pair" in close_by_rule()[1]
    assert_still_waiting(project)


def test_acceptable_solution_closes_a_contract_changing_fix(project):
    run_dir = evaluated(project)
    judged(run_dir, "correction", CHANGES, PASS)
    judged(run_dir, "solution", FOUND, PASS)
    record_report(project)
    assert close_by_rule()[0] == 0
    assert closed_state(run_dir)["standing_rule"]["settled_by"] == "solution.md"


def test_no_acceptable_solution_waits_for_the_user(project):
    run_dir = evaluated(project)
    judged(run_dir, "correction", CHANGES, PASS)
    judged(run_dir, "solution", NOT_FOUND, PASS)
    record_report(project)
    code, out = close_by_rule()
    assert code == 1 and "waits for the user" in out
    assert_still_waiting(project)


# ---------------------------------------------------------------- a failed audit is never a PASS


def test_failed_audit_of_a_fix_within_the_contract_is_refused(project):
    judged(evaluated(project), "correction", WITHIN, REVISE)
    record_report(project)
    code, out = close_by_rule()
    assert code == 1 and "REVISE" in out and "round 2" in out
    assert_still_waiting(project)


def test_only_the_last_audit_counts(project):
    judged(evaluated(project), "correction", WITHIN, PASS, REVISE)
    record_report(project)
    assert "round 3" in close_by_rule()[1]
    assert_still_waiting(project)


def test_audits_are_ordered_by_number_not_by_name(project):
    run_dir = evaluated(project)
    judged(run_dir, "correction", WITHIN, *[PASS] * 9, REVISE)
    record_report(project)
    assert "`solution` pair" in close_by_rule()[1]
    assert_still_waiting(project)


def test_fix_without_an_audit_is_refused(project):
    judged(evaluated(project), "correction", WITHIN)
    record_report(project)
    assert "round 1" in close_by_rule()[1]
    assert_still_waiting(project)


def test_run_without_a_correction_is_refused(project):
    evaluated(project)
    record_report(project)
    code, out = close_by_rule()
    assert code == 1 and "correction.md is MISSING" in out
    assert_still_waiting(project)


def test_fix_changed_after_its_audit_needs_a_new_one(project):
    run_dir = evaluated(project)
    judged(run_dir, "correction", WITHIN, PASS)
    written_later(run_dir, "correction.md")
    record_report(project)
    code, out = close_by_rule()
    assert code == 1 and "OUTDATED" in out
    assert_still_waiting(project)


@pytest.mark.parametrize("ending", [
    "", "It would be VERDICT: PASS if step 2 were tested.", f"{PASS}\n\nOne more thing."])
def test_audit_that_does_not_end_in_a_verdict_is_not_a_pass(project, ending):
    judged(evaluated(project), "correction", WITHIN, ending)
    record_report(project)
    code, out = close_by_rule()
    assert code == 1 and "UNREADABLE" in out
    assert_still_waiting(project)


def test_audit_that_is_not_utf8_is_not_a_pass_and_locks_nothing(project):
    run_dir = evaluated(project)
    judged(run_dir, "correction", WITHIN, PASS)
    (run_dir / "correction.md").write_bytes(b"FIX: \x93WITHIN\x94\n")
    (run_dir / "correction_audit_2.md").write_bytes(b"\x93caf\xe9\x94")
    record_report(project)
    code, out = close_by_rule()
    assert code == 1 and "UNREADABLE" in out
    receive(project, prompt_from(HUMAN))
    assert cli("close", "--outcome", "approved")[0] == 0
    assert closed_state(run_dir)["audits"]["correction"] == {"round": 2, "verdict": "UNREADABLE"}


@pytest.mark.parametrize(("solution", "missing"), [((), "`solution` pair"), ((REVISE,), "round 2")])
def test_finding_open_after_the_last_round_needs_a_passed_solution(project, solution, missing):
    run_dir = evaluated(project)
    judged(run_dir, "correction", WITHIN, REVISE, REVISE, REVISE)
    if solution:
        judged(run_dir, "solution", FOUND, *solution)
    record_report(project)
    assert missing in close_by_rule()[1]
    assert_still_waiting(project)


def test_finding_open_after_the_last_round_closes_on_a_passed_solution(project):
    run_dir = evaluated(project)
    judged(run_dir, "correction", WITHIN, REVISE, REVISE, REVISE)
    judged(run_dir, "solution", FOUND, REVISE, PASS)
    record_report(project)
    assert close_by_rule()[0] == 0
    assert closed_state(run_dir)["audits"] == {
        "drift": {"round": 1, "verdict": "PASS"},
        "correction": {"round": 3, "verdict": "REVISE"},
        "solution": {"round": 2, "verdict": "PASS"}}


def test_solution_to_an_older_correction_does_not_settle_the_fix(project):
    run_dir = evaluated(project)
    judged(run_dir, "correction", CHANGES, PASS)
    judged(run_dir, "solution", FOUND, PASS)
    written_later(run_dir, "correction.md", "correction_audit_1.md")
    record_report(project)
    assert "`solution` pair" in close_by_rule()[1]
    assert_still_waiting(project)


def test_solution_that_never_passed_waits_for_the_user(project):
    run_dir = evaluated(project)
    judged(run_dir, "correction", CHANGES, PASS)
    judged(run_dir, "solution", FOUND, REVISE, REVISE, REVISE)
    record_report(project)
    assert "waits for the user" in close_by_rule()[1]
    assert_still_waiting(project)


def test_close_on_the_users_reply_records_the_true_audits_too(project):
    run_dir = evaluated(project)
    judged(run_dir, "correction", WITHIN, REVISE)
    record_report(project)
    receive(project, prompt_from(HUMAN))
    assert cli("close", "--outcome", "approved")[0] == 0
    assert closed_state(run_dir)["audits"] == {
        "drift": {"round": 1, "verdict": "PASS"}, "correction": {"round": 1, "verdict": "REVISE"}}


# ---------------------------------------------------------------- the reply and the report


@pytest.mark.parametrize("wake", [
    wake_of(wake_message("cmsg_other", "Approved.", 1, BY_AGENT)),
    wake_of(wake_message("cmsg_other", f"It checks for {BY_USER}.", 1, BY_AGENT)),
    prompt_from(HUMAN, message={"role": "user", "content": [
        {"type": "text", "text": "<system-reminder>x</system-reminder>"},
        {"type": "text", "text": wake_of(wake_message("cmsg_other", "Approved.", 1, BY_AGENT))[
            "message"]["content"]}]}),
], ids=["agent only", "agent quoting the user's mark", "after a reminder"])
def test_wake_without_a_message_of_the_users_is_not_their_reply(project, wake):
    run_dir = ready_to_close(project)
    receive(project, wake)
    assert cli("close", "--outcome", "approved")[1].startswith("refused: no reply from the user")
    assert close_by_rule()[0] == 0
    assert closed_state(run_dir)["outcome"] == "standing_rule"


def test_wake_sent_before_the_report_and_delivered_after_it_is_not_a_reply(project):
    ready_to_close(project)
    receive(project, wake_of(wake_message(NEW, "Go on", -1)))
    assert cli("close", "--outcome", "approved")[1].startswith("refused: no reply from the user")
    assert_still_waiting(project)


def test_another_agents_later_message_does_not_date_the_users_earlier_one(project):
    ready_to_close(project)
    receive(project, wake_of(wake_message(NEW, "Go on", -1),
                             wake_message("cmsg_other", "Noted", 1, BY_AGENT)))
    assert cli("close", "--outcome", "approved")[1].startswith("refused: no reply from the user")
    assert_still_waiting(project)


@pytest.mark.parametrize("others", [[], [("cmsg_other", "Noted", 1, BY_AGENT)]],
                         ids=["alone", "beside another agent"])
def test_users_message_in_a_wake_is_their_reply(project, others):
    ready_to_close(project)
    receive(project, wake_of(*(wake_message(*other) for other in others),
                             wake_message(NEW, "No", 1)))
    assert "their reply decides" in close_by_rule()[1]
    assert cli("close", "--outcome", "wait")[0] == 0


@pytest.mark.parametrize("while_working", [True, False])
@pytest.mark.parametrize("from_message", [True, False])
def test_relayed_answer_must_be_read_before_the_rule_closes(project, from_message, while_working):
    receive(project, relay_of((OLD, RULE, -1)))
    run_dir = ready_to_close(project)
    answer = relay_of((NEW, "No, do not do that", 1))
    receive(project, queued(answer) if while_working else answer)
    source = ("--message", OLD) if from_message else ()
    code, out = close_by_rule(*source)
    assert code == 1 and "No, do not do that" in out
    assert_still_waiting(project)
    assert close_by_rule(*source, "--read-to", NEW)[0] == 0  # the session judged it unrelated
    assert source_of(run_dir)["later_messages"] == [NEW]


def test_answer_relayed_before_the_rule_it_is_quoted_with_must_be_read(project):
    run_dir = ready_to_close(project)
    receive(project, relay_of(("cmsg_answer", "No, do not do that", 1), (NEW, RULE, 2)))
    code, out = close_by_rule("--message", NEW)
    assert code == 1 and "No, do not do that" in out
    assert_still_waiting(project)
    assert close_by_rule("--message", NEW, "--read-to", "cmsg_answer")[0] == 0
    assert source_of(run_dir)["later_messages"] == ["cmsg_answer"]


def test_relayed_answer_closes_as_the_users_reply(project):
    ready_to_close(project)
    receive(project, relay_of((NEW, "No, do not do that", 1)))
    assert cli("close", "--outcome", "wait", "--reply", NEW, "--read-to", NEW)[0] == 0


def test_assumed_objective_is_recorded_as_assumed(project):
    started(project)
    assert cli("objective", "Ship it", "--assumed")[0] == 0
    assert (state(project)["objective"], state(project)["objective_assumed"]) == ("Ship it", True)
    assert cli("objective", "Ship the API")[0] == 0
    assert state(project)["objective_assumed"] is False


def test_queued_message_in_blocks_is_quoted_by_its_words(project):
    receive(project, {"type": "attachment", "uuid": "u-3", "attachment": {
        "type": "queued_command", "origin": HUMAN, "prompt": [
            {"type": "text", "text": RULE.replace(" as long as ", "\nas long as ")}]}}, minutes=-1)
    ready_to_close(project)
    assert close_by_rule("--message", "u-3")[0] == 0


@pytest.mark.parametrize("blank", [{"rule": " "}, {"why": ""}])
def test_standing_rule_without_its_words_or_reason_is_refused(project, blank):
    ready_to_close(project)
    assert "--rule needs" in close_by_rule(**blank)[1]
    assert_still_waiting(project)


def test_standing_rule_never_overrides_the_users_reply(project):
    ready_to_close(project)
    receive(project, prompt_from(HUMAN))
    assert "their reply decides" in close_by_rule()[1]
    assert_still_waiting(project)


def test_standing_rule_needs_a_recorded_report(project):
    judged(started(project), "correction", WITHIN, PASS)
    assert "record its drift report first" in close_by_rule()[1]
    assert state(project)["phase"] == "evaluating"


def test_relayed_message_is_a_reply_only_once_read_and_named(project):
    run_dir = ready_to_close(project)
    receive(project, relay_of(("cmsg_other", "How is the other job going?", 1), (NEW, "No", 2)))
    close = ("close", "--outcome", "wait")
    assert "How is the other job going?" in cli(*close)[1]
    assert "--reply" in cli(*close, "--read-to", NEW)[1]
    assert NEW in cli(*close, "--reply", "cmsg_other")[1]
    assert "cmsg_forged" in cli(*close, "--read-to", NEW, "--reply", "cmsg_forged")[1]
    assert_still_waiting(project)
    assert cli(*close, "--read-to", NEW, "--reply", NEW)[0] == 0
    assert closed_state(run_dir)["replies"] == [NEW]


def test_reply_typed_in_the_session_is_the_one_on_record(project):
    run_dir = ready_to_close(project)
    receive(project, prompt_from(HUMAN, uuid="u-7"), minutes=1)
    receive(project, relay_of((NEW, "Wait, not yet", 2)))
    assert "Wait, not yet" in cli("close", "--outcome", "approved")[1]
    assert_still_waiting(project)
    assert cli("close", "--outcome", "approved", "--read-to", NEW)[0] == 0
    assert closed_state(run_dir)["replies"] == ["u-7"]


@pytest.mark.parametrize("verdicts", [(), (REVISE,), (PASS, REVISE)])
def test_drift_that_can_still_be_judged_again_is_refused(project, verdicts):
    run_dir = started(project)
    judged(run_dir, "drift", "DRIFT: CRITICAL_OR_MAJOR", *verdicts)
    judged(run_dir, "correction", WITHIN, PASS)
    record_report(project)
    code, out = close_by_rule()
    assert code == 1 and "drift.md" in out and f"round {len(verdicts) + 1}" in out
    assert_still_waiting(project)


@pytest.mark.parametrize("verdicts", [(PASS,), (REVISE, PASS)])
def test_correction_of_an_older_drift_finding_needs_another_round(project, verdicts):
    run_dir = evaluated(project)
    judged(run_dir, "correction", WITHIN, *verdicts)
    written_later(run_dir, "drift.md", "drift_audit_1.md")
    record_report(project)
    code, out = close_by_rule()
    assert code == 1 and "correction.md is OUTDATED" in out
    assert f"round {len(verdicts) + 1} of the `correction` pair" in out
    assert_still_waiting(project)


@pytest.mark.parametrize("solved", [False, True])
def test_correction_of_an_older_drift_finding_needs_a_solution_after_round_three(project, solved):
    run_dir = evaluated(project)
    judged(run_dir, "correction", WITHIN, REVISE, REVISE, PASS)
    written_later(run_dir, "drift.md", "drift_audit_1.md")
    if solved:
        judged(run_dir, "solution", FOUND, PASS)
    record_report(project)
    code, out = close_by_rule()
    assert (code == 0) if solved else ("`solution` pair" in out)
    if solved:
        audits = closed_state(run_dir)["audits"]
        assert audits["correction"] == {"round": 3, "verdict": "OUTDATED"}


def test_solution_to_an_older_drift_finding_does_not_settle_the_fix(project):
    run_dir = evaluated(project)
    judged(run_dir, "correction", CHANGES, REVISE, REVISE, REVISE)
    judged(run_dir, "solution", FOUND, PASS)
    written_later(run_dir, "drift.md", "drift_audit_1.md")
    record_report(project)
    assert "`solution` pair" in close_by_rule()[1]
    assert_still_waiting(project)


def test_drift_that_never_passed_its_audit_needs_the_solution_pair(project):
    run_dir = started(project)
    judged(run_dir, "drift", "DRIFT: CRITICAL_OR_MAJOR", REVISE, REVISE, REVISE)
    judged(run_dir, "correction", WITHIN, PASS)
    record_report(project)
    assert "`solution` pair" in close_by_rule()[1]
    assert_still_waiting(project)


def test_drift_that_never_passed_its_audit_closes_on_a_passed_solution(project):
    run_dir = started(project)
    judged(run_dir, "drift", "DRIFT: CRITICAL_OR_MAJOR", REVISE, REVISE, REVISE)
    judged(run_dir, "correction", WITHIN, PASS)
    judged(run_dir, "solution", FOUND, PASS)
    record_report(project)
    code, out = close_by_rule()
    assert code == 0 and "REVISE" in out
    assert closed_state(run_dir)["audits"]["drift"] == {"round": 3, "verdict": "REVISE"}


@pytest.mark.parametrize("verdict", [REVISE, PASS])
def test_relayed_answer_is_shown_whatever_else_refuses_the_rule(project, verdict):
    run_dir = evaluated(project)
    judged(run_dir, "correction", WITHIN, verdict)
    record_report(project)
    if verdict == PASS:
        after_report = datetime.now().timestamp() + 60
        os.utime(run_dir / "correction.md", (after_report, after_report))
    receive(project, relay_of((NEW, "No, do not do that", 1)))
    assert "No, do not do that" in close_by_rule()[1]
    assert_still_waiting(project)


def test_script_runs_isolated_as_the_installed_hook_runs_it(project):
    done = subprocess.run([sys.executable, "-I", ir_run.__file__, "status"], cwd=project,
                          capture_output=True, text=True, check=False)
    assert done.stderr.startswith("refused: no active run")


def test_relay_times_are_compared_as_times(project):
    """A relay's `at` ends in Z, a transcript timestamp in an offset."""
    receive(project, relay_of((OLD, RULE, -3)))
    receive(project, prompt_from(HUMAN, uuid="u-2"), minutes=-1)
    ready_to_close(project)
    assert "u-2" in close_by_rule("--message", OLD)[1]
