"""The repair ladders, the pair record and the implementer handoff gates of a testing-skills run.

INTENT: Discriminate the hook rules that count a claim's repair rounds and a test's test-fix
    rounds, require the evaluator-auditor pair's hook-recorded fix in rounds 5-7 of each
    8-round cycle, pause the run at round 8 until the Architect's reply and then start a new
    cycle with no cap, number the pair evaluator's starts, record only the pair auditor's own
    files, and keep the implementer away from code no registered test
    reaches and from any work before deploy-testing-forces is DONE.
OWNS: Behavioural checks of those rules through the hook's real entry point.
INPUTS: `code_commander_hook_harness` (captured event envelopes, scratch repository).
OUTPUTS: Pass/fail per behaviour.
EXCLUDES: The fallback run's claim-line ladder (`test_code_commander_claude_hook`); the
    testing skills themselves.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §10 rows "Operational budgets", "Pair record",
    "Code only where tests exist", "Proof before implementation", "Fallback gate" and
    "Expectation freeze"; §4.3; §11.1; §11.8 item 1; CC3-19, CC3-28, CC3-30, CC3-33, CC3-36,
    CC3-39.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from code_commander_hook_harness import (
    LT_RUN,
    PTM_RUN,
    answer,
    bash,
    blocks_stop,
    build_unit,
    decision,
    deploy_done,
    evaluator,
    event,
    failed_bash,
    finished,
    handoff,
    kinds,
    lean_run,
    make_repo,
    output,
    pair_file,
    post_bash,
    post_write,
    proving_run,
    reason,
    record_pair,
    run_hook,
    sha256,
    spawn,
    start_run,
    stop_event,
    subagent_stop,
    write_run_file,
)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return make_repo(tmp_path)


@pytest.fixture
def built(repo: Path) -> Path:
    """A testing-skills run whose deploy run is DONE and whose unit of T1 and T2 is built."""
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    write_run_file(repo, "IMPLEMENTING")
    build_unit(repo, "T1", "T2")
    return repo


def _repair(root: Path, *test_ids: str, digests: tuple[str, ...] = ()) -> str | None:
    return decision(run_hook(spawn(root, "cc-implementer", handoff(*test_ids, digests=digests)),
                             root))


def _repair_test(root: Path, test_id: str, *flags: str) -> str | None:
    command = " ".join([f"python {LT_RUN} repair-test --design fix.md {test_id}", *flags])
    return decision(run_hook(bash(root, command), root))


def _start_evaluator(root: Path, claim: str, ladder: str, round_no: int) -> str | None:
    prompt = evaluator(claim, ladder, round_no)
    return decision(run_hook(spawn(root, "cc-pair-evaluator", prompt), root))


def _ordinary_rounds(root: Path, count: int = 4, test_id: str = "T1") -> None:
    for _ in range(count):
        assert _repair(root, test_id) is None


def _pair_round(root: Path, test_id: str, round_no: int, ladder: str = "repair") -> str:
    assert _start_evaluator(root, test_id, ladder, round_no) is None
    return record_pair(root, test_id, ladder, round_no)


def _reach_round_eight(root: Path, test_id: str = "T1") -> None:
    """Spend rounds 1-7 of the first cycle: four ordinary, three with recorded pair fixes."""
    _ordinary_rounds(root, test_id=test_id)
    for round_no in (5, 6, 7):
        digest = _pair_round(root, test_id, round_no)
        assert _repair(root, test_id, digests=(digest,)) is None


def _round_eight_question(**fields) -> dict:
    question = {"kind": "round-8", "text": "Seven repairs failed on one root cause. "
                "Recommendation: split the parser. A) apply it B) stop", "approve_option": "A",
                "stop_option": "B", "approval_files": [], "claims": ["T1"]}
    question.update(fields)
    return question


def _reply_to_round_eight(root: Path, text: str = "A", claims: tuple[str, ...] = ("T1",)) -> None:
    write_run_file(root, "HUMAN_DECISION", question=_round_eight_question(claims=list(claims)))
    run_hook(answer(root, text), root)
    write_run_file(root, "REPAIRING_PRODUCTION")


# --- Fallback gate (§11.8, CC3-33) -------------------------------------------------------------


def _fallback_question(**fields) -> dict:
    question = {"kind": "fallback", "text": "execute-testing-forces crashed on the layout. "
                "A) use the verification map B) stop", "approve_option": "A", "stop_option": "C",
                "approval_files": []}
    question.update(fields)
    return question


def test_proof_author_is_denied_until_the_fallback_is_approved(repo: Path) -> None:
    start_run(repo, "CONVERGING")
    proof_author = spawn(repo, "cc-proof-author", "CLAIM: CC3-07\nwrite the map")
    assert decision(run_hook(proof_author, repo)) == "deny"
    write_run_file(repo, "HUMAN_DECISION", question=_fallback_question())
    run_hook(answer(repo, "A"), repo)
    assert len(kinds(repo, "fallback-approval")) == 1
    write_run_file(repo, "AUTHORING_PROOF")
    assert decision(run_hook(proof_author, repo)) is None


@pytest.mark.parametrize("text", ["B", "not yet", "later, please"])
def test_an_answer_without_the_approving_letter_approves_no_fallback(repo: Path, text: str) -> None:
    start_run(repo, "HUMAN_DECISION", question=_fallback_question())
    run_hook(answer(repo, text), repo)
    assert kinds(repo, "fallback-approval") == []
    assert len(kinds(repo, "answer")) == 1
    write_run_file(repo, "AUTHORING_PROOF")
    assert decision(run_hook(spawn(repo, "cc-proof-author", "CLAIM: CC3-07\nx"), repo)) == "deny"


@pytest.mark.parametrize("kind, approvals", [("fallback", 1), ("spec-gap", 0)])
def test_only_the_fallback_question_records_a_fallback_approval(
        repo: Path, kind: str, approvals: int) -> None:
    start_run(repo, "HUMAN_DECISION", question=_fallback_question(kind=kind))
    run_hook(answer(repo, "A"), repo)
    assert len(kinds(repo, "fallback-approval")) == approvals


# --- Proof before implementation and code only where tests exist (CC3-30, CC3-36) ---------------


def test_no_implementer_starts_before_deploy_testing_forces_is_done(repo: Path) -> None:
    start_run(repo, "AUTHORING_PROOF")
    lean_run(repo, "WRITE")
    run_hook(post_bash(repo, f"python {LT_RUN} advance"), repo)
    result = run_hook(spawn(repo, "cc-implementer", handoff("T1")), repo)
    assert decision(result) == "deny" and "deploy-testing-forces" in reason(result)
    deploy_done(repo)
    assert _repair(repo, "T1") is None


@pytest.mark.parametrize("host_failure", [True, False])  # PostToolUseFailure, or an exit code
def test_a_failed_deploy_command_records_no_done(repo: Path, host_failure: bool) -> None:
    start_run(repo, "AUTHORING_PROOF")
    run_hook(post_bash(repo, f"python {LT_RUN} init cc --spec spec.md"), repo)
    lean_run(repo, "DONE")
    advance = f"python {LT_RUN} advance"
    run_hook(failed_bash(repo, advance) if host_failure else post_bash(repo, advance,
                                                                        exit_code=1), repo)
    assert kinds(repo, "deploy-done") == []
    assert _repair(repo, "T1") == "deny"
    run_hook(post_bash(repo, f"python {LT_RUN} advance", exit_code=0), repo)
    assert len(kinds(repo, "deploy-done")) == 1


@pytest.mark.parametrize("prompt", ["Build the unit.", "TEST: T9\nBuild it.",
                                    "TEST: T1\nTEST: T9\nBuild it.", "CLAIM: CC3-07\nBuild it."])
def test_a_handoff_naming_no_registered_test_is_denied(repo: Path, prompt: str) -> None:
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    write_run_file(repo, "IMPLEMENTING")
    assert decision(run_hook(spawn(repo, "cc-implementer", prompt), repo)) == "deny"


def test_the_implementer_may_not_edit_a_test_deploy_registered(built: Path) -> None:
    edit = event("pre_edit_implementer", built, agent_type="cc-implementer",
                 file_path=str(built / "tests" / "test_t1.py"))
    assert decision(run_hook(edit, built)) == "deny"


# --- Built units and repair rounds (§4.3, §11.8 item 1) ------------------------------------------


def test_a_handoff_before_the_units_return_counts_no_round(repo: Path) -> None:
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    write_run_file(repo, "IMPLEMENTING")
    for _ in range(7):
        assert _repair(repo, "T1") is None
    assert kinds(repo, "repair") == []
    run_hook(finished(repo, "cc-implementer", handoff("T1")), repo)
    assert _repair(repo, "T1") is None
    assert [row["claim"] for row in kinds(repo, "repair")] == ["T1"]


def test_a_handoff_naming_a_built_test_counts_a_round_whatever_the_phase(built: Path) -> None:
    write_run_file(built, "IMPLEMENTING")
    assert _repair(built, "T1", "T2") is None
    assert sorted(row["claim"] for row in kinds(built, "repair")) == ["T1", "T2"]


def test_a_background_implementer_is_built_at_its_subagent_stop(repo: Path) -> None:
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    launched = finished(repo, "cc-implementer", handoff("T1"), agent_id="bg-1")
    launched["tool_response"]["status"] = "async_launched"
    assert _repair(repo, "T1") is None
    run_hook(launched, repo)
    assert _repair(repo, "T1") is None and kinds(repo, "repair") == []
    run_hook(subagent_stop(repo, "cc-implementer", "bg-1"), repo)
    assert _repair(repo, "T1") is None and len(kinds(repo, "repair")) == 1


def test_rounds_one_to_four_need_no_pair_and_round_five_does(built: Path) -> None:
    _ordinary_rounds(built)
    result = run_hook(spawn(built, "cc-implementer", handoff("T1")), built)
    assert decision(result) == "deny" and "pair" in reason(result)
    assert len(kinds(built, "repair")) == 4


def test_round_five_with_the_recorded_pair_fix_is_allowed(built: Path) -> None:
    _ordinary_rounds(built)
    digest = _pair_round(built, "T1", 5)
    assert _repair(built, "T1", digests=("0" * 64,)) == "deny"
    assert _repair(built, "T1", digests=(digest,)) is None
    assert [row["round"] for row in kinds(built, "repair")] == ["1", "2", "3", "4", "5"]


def test_a_pair_fix_written_by_any_other_context_is_never_recorded(built: Path) -> None:
    _ordinary_rounds(built)
    assert _start_evaluator(built, "T1", "repair", 5) is None
    for writer in (None, "cc-pair-evaluator", "cc-implementer"):
        digest = record_pair(built, "T1", "repair", 5, writer=writer)
        assert _repair(built, "T1", digests=(digest,)) == "deny"
    assert kinds(built, "pair-fix") == []


def test_a_pair_fix_without_the_rounds_evaluator_is_never_recorded(built: Path) -> None:
    _ordinary_rounds(built)
    digest = record_pair(built, "T1", "repair", 5)
    assert _repair(built, "T1", digests=(digest,)) == "deny"
    assert _start_evaluator(built, "T1", "repair", 5) is None
    digest = record_pair(built, "T1", "repair", 5)
    assert _repair(built, "T1", digests=(digest,)) is None


def test_a_pair_fix_is_recorded_only_inside_the_run_directory(built: Path) -> None:
    _ordinary_rounds(built)
    assert _start_evaluator(built, "T1", "repair", 5) is None
    path, text = pair_file(built, "T1", "repair", 5, "ACCEPTED-FIX")
    run_hook(post_write(built, built / "pkg" / path.name, text, "cc-pair-auditor"), built)
    assert kinds(built, "pair-fix") == []
    run_hook(post_write(built, path, text, "cc-pair-auditor"), built)
    assert [row["evidence"] for row in kinds(built, "pair-fix")] == [sha256(text)]


def test_a_no_fix_file_fails_the_round_without_a_question(built: Path) -> None:
    _ordinary_rounds(built)
    assert _start_evaluator(built, "T1", "repair", 5) is None
    record_pair(built, "T1", "repair", 5, outcome="NO-FIX")
    assert _start_evaluator(built, "T1", "repair", 5) == "deny"
    assert _start_evaluator(built, "T1", "repair", 6) is None
    assert kinds(built, "round-8") == []


def test_a_no_fix_file_counts_only_on_the_ladder_it_names(built: Path) -> None:
    _ordinary_rounds(built)
    _start_evaluator(built, "T1", "repair", 5)
    record_pair(built, "T1", "repair", 5, outcome="NO-FIX")
    for _ in range(4):
        assert _repair_test(built, "T1") is None
    assert _repair_test(built, "T1") == "deny"


def test_the_fifth_evaluator_start_of_a_round_is_denied(built: Path) -> None:
    _ordinary_rounds(built)
    assert [_start_evaluator(built, "T1", "repair", 5) for _ in range(5)] == [
        None, None, None, None, "deny"]
    assert _repair(built, "T1") == "deny"
    record_pair(built, "T1", "repair", 5, outcome="NO-FIX")
    assert _start_evaluator(built, "T1", "repair", 6) is None


@pytest.mark.parametrize("prompt", [
    "CLAIM: T1\nLADDER: repair\nRecommend.", "CLAIM: T1\nROUND: 5\nRecommend.",
    "LADDER: repair\nROUND: 5\nRecommend.", "CLAIM: T1\nLADDER: sideways\nROUND: 5\nx",
    "CLAIM: T9\nLADDER: repair\nROUND: 5\nx"])
def test_an_evaluator_start_without_a_registered_claim_ladder_and_round_is_denied(
        built: Path, prompt: str) -> None:
    _ordinary_rounds(built)
    assert decision(run_hook(spawn(built, "cc-pair-evaluator", prompt), built)) == "deny"
    assert _start_evaluator(built, "T1", "repair", 5) is None


@pytest.mark.parametrize("round_no", [1, 4])
def test_an_evaluator_start_outside_places_five_to_seven_is_denied(
        built: Path, round_no: int) -> None:
    _ordinary_rounds(built, round_no - 1)
    assert _start_evaluator(built, "T1", "repair", round_no) == "deny"


def test_round_eight_pauses_the_run_until_the_architects_reply(built: Path) -> None:
    _reach_round_eight(built)
    assert _start_evaluator(built, "T1", "repair", 8) == "deny"
    result = run_hook(spawn(built, "cc-implementer", handoff("T1")), built)
    assert decision(result) == "deny"
    for needed in ("HUMAN_DECISION", '"kind": "round-8"', "informed-recommendation",
                   "150 words", "T1"):
        assert needed in reason(result)
    assert [(r["claim"], r["ladder"], r["round"]) for r in kinds(built, "round-8")] == [
        ("T1", "repair", "8")]
    assert _repair(built, "T2") is None
    _reply_to_round_eight(built)
    assert _repair(built, "T1") is None
    assert [row["round"] for row in kinds(built, "repair") if row["claim"] == "T1"][-1] == "8"


def test_a_round_eight_reply_given_before_the_pause_is_recorded_counts(built: Path) -> None:
    _reach_round_eight(built)
    _reply_to_round_eight(built)
    assert _repair(built, "T1") is None
    assert len(kinds(built, "round-8")) == 1


def test_a_reply_after_another_claims_pause_is_no_early_reply_for_this_one(built: Path) -> None:
    _reach_round_eight(built, "T1")
    _reach_round_eight(built, "T2")
    assert _repair(built, "T2") == "deny"
    _reply_to_round_eight(built, claims=("T2",))
    assert _repair(built, "T1") == "deny"
    assert _repair(built, "T2") is None


def test_a_pause_before_this_claims_round_seven_is_answered_only_by_its_own_claims(
        built: Path) -> None:
    _reach_round_eight(built, "T2")
    assert _repair(built, "T2") == "deny"
    _reach_round_eight(built, "T1")
    _reply_to_round_eight(built, claims=("T2",))
    assert _repair(built, "T1") == "deny"
    _reply_to_round_eight(built, claims=("T1",))
    assert _repair(built, "T1") is None


def test_greens_in_a_folder_first_seen_void_no_round(built: Path) -> None:
    assert _repair(built, "T1") is None
    proving_run(built, "IMPLEMENT", run_id="old", green=("T1",))  # not rerun since the fix
    run_hook(post_bash(built, f"python {PTM_RUN} --run .proving_tests/old status"), built)
    assert kinds(built, "green") == [] and len(kinds(built, "checkpoint-seen")) == 1


def test_a_skill_block_that_exits_nonzero_is_recorded_and_routed(built: Path) -> None:
    proving_run(built, "BLOCKED", blocked_on={"kind": "refusal", "test": "T1"})
    run_hook(failed_bash(built, f"python {PTM_RUN} --run .proving_tests/cc advance"), built)
    assert len(kinds(built, "skill-blocked")) == 1
    write_run_file(built, "BLOCKED", blocker="The skill refused T1's checkpoint.")
    assert blocks_stop(run_hook(stop_event(built), built))  # it asks the set question first


def test_a_handoff_naming_a_claim_twice_spends_no_round(built: Path) -> None:
    assert _repair(built, "T1", "T1") == "deny"
    assert kinds(built, "repair") == []
    assert _repair(built, "T1") is None


def test_a_reply_before_round_seven_ended_is_no_round_eight_reply(built: Path) -> None:
    _ordinary_rounds(built)
    for round_no in (5, 6):
        digest = _pair_round(built, "T1", round_no)
        assert _repair(built, "T1", digests=(digest,)) is None
    _reply_to_round_eight(built)
    digest = _pair_round(built, "T1", 7)
    assert _repair(built, "T1", digests=(digest,)) is None
    assert _repair(built, "T1") == "deny"


def test_a_no_fix_in_round_seven_records_round_eight_at_once(built: Path) -> None:
    _ordinary_rounds(built)
    for round_no in (5, 6):
        digest = _pair_round(built, "T1", round_no)
        assert _repair(built, "T1", digests=(digest,)) is None
    _start_evaluator(built, "T1", "repair", 7)
    record_pair(built, "T1", "repair", 7, outcome="NO-FIX")
    assert [r["round"] for r in kinds(built, "round-8")] == ["8"]


def test_after_round_eight_a_new_cycle_starts_with_no_cap(built: Path) -> None:
    _reach_round_eight(built)
    _repair(built, "T1")
    _reply_to_round_eight(built)
    assert _repair(built, "T1") is None
    _ordinary_rounds(built, 4)
    assert _repair(built, "T1") == "deny"
    assert _start_evaluator(built, "T1", "repair", 13) is None
    assert [row["round"] for row in kinds(built, "repair")][-5:] == ["8", "9", "10", "11", "12"]


def test_the_round_eight_question_needs_no_contract_screen_while_paused(built: Path) -> None:
    _reach_round_eight(built)
    _repair(built, "T1")
    write_run_file(built, "BLOCKED", blocker="Seven repairs failed.")
    assert blocks_stop(run_hook(stop_event(built), built))
    write_run_file(built, "HUMAN_DECISION", question=_round_eight_question())
    assert not blocks_stop(run_hook(stop_event(built), built))


def test_a_round_eight_question_is_screened_like_any_other_while_no_claim_is_paused(
        built: Path) -> None:
    write_run_file(built, "HUMAN_DECISION", question=_round_eight_question())
    assert blocks_stop(run_hook(stop_event(built), built))


def test_only_the_reply_to_the_round_eight_question_releases_it(built: Path) -> None:
    _reach_round_eight(built)
    _repair(built, "T1")
    write_run_file(built, "HUMAN_DECISION", question=_round_eight_question(kind="budget"))
    run_hook(answer(built, "A"), built)
    write_run_file(built, "REPAIRING_PRODUCTION")
    assert _repair(built, "T1") == "deny"
    _reply_to_round_eight(built)
    assert _repair(built, "T1") is None


# --- Test-fix ladder (§4.3) -------------------------------------------------------------------


def test_test_fix_rounds_are_counted_per_test_from_repair_one_test_calls(built: Path) -> None:
    for _ in range(4):
        assert _repair_test(built, "T1") is None
    assert _repair_test(built, "T1") == "deny"
    assert _repair_test(built, "T2") is None
    assert _repair(built, "T1") is None
    rows = kinds(built, "test-fix")
    assert [row["claim"] for row in rows] == ["T1"] * 4 + ["T2"]


def test_a_test_fix_in_round_five_needs_the_recorded_test_fix_pair_fix(built: Path) -> None:
    for _ in range(4):
        _repair_test(built, "T1")
    assert _start_evaluator(built, "T1", "test-fix", 5) is None
    wrong_ladder = record_pair(built, "T1", "repair", 5)
    assert _repair_test(built, "T1", "--fix-digest", wrong_ladder) == "deny"
    digest = record_pair(built, "T1", "test-fix", 5)
    assert _repair_test(built, "T1", "--fix-digest", digest) is None


def test_suite_improvements_and_unregistered_tests_on_the_test_fix_ladder(built: Path) -> None:
    for _ in range(7):
        assert _repair_test(built, "T3", "--improve") is None
    assert kinds(built, "test-fix") == []
    assert _repair_test(built, "T1", "--improve") == "deny"
    assert _repair_test(built, "T9") == "deny"
    assert _repair_test(built, "T1") is None


def test_the_round_eight_test_fix_waits_for_the_reply(built: Path) -> None:
    for _ in range(4):
        _repair_test(built, "T1")
    for round_no in (5, 6, 7):
        digest = _pair_round(built, "T1", round_no, ladder="test-fix")
        assert _repair_test(built, "T1", "--fix-digest", digest) is None
    assert _repair_test(built, "T1") == "deny"
    assert [(r["claim"], r["ladder"]) for r in kinds(built, "round-8")] == [("T1", "test-fix")]
    assert output(run_hook(spawn(built, "cc-implementer", handoff("T1")), built)) == {}
    _reply_to_round_eight(built)
    assert _repair_test(built, "T1") is None
