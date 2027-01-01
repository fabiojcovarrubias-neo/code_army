"""The three rulings of 2026-12-20 17:47 on round counting and the fallback's diagnosis skill.

INTENT: Discriminate, through the hook's real entry point, that a claim's round count ends when
    its tests go green and restarts at round 1 if it goes red again (on both ladders); that a
    pair auditor that ends without writing an accepted-fix or no-fix file fails the round with
    no pause, released by its SubagentStop or its finished result; and that
    `diagnose-failed-proof` is looked for only once the fallback is approved.
OWNS: Behavioural checks of `repair_cycle`'s cycle restart and pair-auditor end, and of
    `testing_run`'s diagnosis-skill gate.
INPUTS: `code_commander_hook_harness` (captured event envelopes, scratch repository); the
    repair-one-test round helper of `test_code_commander_skill_records`.
OUTPUTS: Pass/fail per behaviour.
EXCLUDES: The ordinary round gates (`test_code_commander_repair_ladder`); what the skills'
    commands record (`test_code_commander_skill_records`).
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §4.3 "Repair rounds", "The pair", "Fixing a
    test found wrong"; §3.7; §12.8; §10 row "Operational budgets"; Appendix A row "Pair
    record"; ADR-CCTF-CC-TEST-FLOW ruling of 2026-12-20 17:47 items 1, 2 and 6.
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
    execute_init,
    finished,
    handoff,
    kinds,
    make_repo,
    post_bash,
    proving_run,
    reason,
    record_pair,
    run_hook,
    spawn,
    start_run,
    stop_event,
    subagent_stop,
    write_run_file,
)
from test_code_commander_skill_records import _author_rewrites_t1, _repair_round

PTM_CC = f"python {PTM_RUN} --run .proving_tests/cc"
DIAGNOSIS_SKILL = Path(".claude") / "skills" / "diagnose-failed-proof" / "SKILL.md"
FALLBACK_QUESTION = {"kind": "fallback", "text": "The skill crashed. A) use the fallback B) stop",
                     "approve_option": "A", "stop_option": "B", "approval_files": []}


@pytest.fixture
def built(tmp_path: Path) -> Path:
    repo = make_repo(tmp_path)
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    write_run_file(repo, "IMPLEMENTING")
    build_unit(repo, "T1", "T2")
    execute_init(repo)
    return repo


def _repair(root: Path, *digests: str) -> str | None:
    return decision(run_hook(spawn(root, "cc-implementer", handoff("T1", digests=digests)),
                             root))


def _rounds(root: Path, kind: str = "repair") -> list[str]:
    return [row["round"] for row in kinds(root, kind) if row["claim"] == "T1"]


def _seen_green(root: Path) -> None:
    """A checkpoint the coordinator reruns that finds T1 green (§4.3: the round succeeded)."""
    proving_run(root, "IMPLEMENT", green=("T1",))
    run_hook(post_bash(root, f"{PTM_CC} advance"), root)


def _auditor(round_no: int, ladder: str = "repair") -> str:
    return f"CLAIM: T1\nLADDER: {ladder}\nROUND: {round_no}\nAudit the evaluator's fix."


def _start_pair(root: Path, round_no: int, starts: int = 4) -> None:
    for _ in range(starts):
        assert decision(run_hook(spawn(root, "cc-pair-evaluator", evaluator("T1", "repair",
                                                                            round_no)),
                                 root)) is None


# --- Ruling 1: a green ends the count; a later red starts round 1 of a new cycle -------------


def test_a_green_ends_the_repair_count_and_the_next_red_round_is_round_one(built: Path) -> None:
    assert [_repair(built) for _ in range(4)] == [None] * 4
    _seen_green(built)
    assert [row["claim"] for row in kinds(built, "green")] == ["T1"]
    assert [_repair(built) for _ in range(4)] == [None] * 4  # rounds 1-4 of a new cycle
    assert _rounds(built) == ["1", "2", "3", "4", "1", "2", "3", "4"]
    result = run_hook(spawn(built, "cc-implementer", handoff("T1")), built)
    assert decision(result) == "deny" and "round 5" in reason(result)


def test_a_new_cycle_needs_its_own_pair_fix_in_round_five(built: Path) -> None:
    for _ in range(4):
        _repair(built)
    _start_pair(built, 5, starts=1)
    old_fix = record_pair(built, "T1", "repair", 5)
    assert _repair(built, old_fix) is None
    _seen_green(built)
    assert [_repair(built) for _ in range(4)] == [None] * 4
    assert _repair(built, old_fix) == "deny"  # the earlier cycle's fix serves no later round


def test_an_accepted_test_fix_ends_the_test_fix_count(built: Path) -> None:
    for _ in range(3):
        _repair_round(built, "refused")
    _repair_round(built, "accepted", during=_author_rewrites_t1)
    assert [row["claim"] for row in kinds(built, "test-fix-ok")] == ["T1"]
    command = bash(built, f"python {LT_RUN} repair-test --design f.md T1")
    assert [decision(run_hook(command, built)) for _ in range(4)] == [None] * 4
    assert _rounds(built, "test-fix")[-4:] == ["1", "2", "3", "4"]
    assert decision(run_hook(command, built)) == "deny"


# --- Ruling 2: an auditor that ends without a pair file fails the round, with no pause -------


def _four_starts_in_round_five(root: Path) -> None:
    for _ in range(4):
        _repair(root)
    _start_pair(root, 5)
    assert decision(run_hook(spawn(root, "cc-pair-evaluator", evaluator("T1", "repair", 5)),
                             root)) == "deny"


def test_a_background_auditor_that_stops_without_a_file_fails_the_round(built: Path) -> None:
    _four_starts_in_round_five(built)
    launched = finished(built, "cc-pair-auditor", _auditor(5), agent_id="aud-1")
    launched["tool_response"]["status"] = "async_launched"
    run_hook(launched, built)
    assert kinds(built, "pair-no-file") == []  # still running
    run_hook(subagent_stop(built, "cc-pair-auditor", "aud-1"), built)
    assert [row["round"] for row in kinds(built, "pair-no-file")] == ["5"]
    assert kinds(built, "round-8") == []  # no pause, no question
    _start_pair(built, 6, starts=1)  # the round-5 bound is released: round 6 starts


def test_a_foreground_auditor_that_ends_without_a_file_fails_the_round(built: Path) -> None:
    _four_starts_in_round_five(built)
    run_hook(subagent_stop(built, "cc-pair-auditor", "aud-2"), built)
    run_hook(finished(built, "cc-pair-auditor", _auditor(5), agent_id="aud-2"), built)
    assert [row["round"] for row in kinds(built, "pair-no-file")] == ["5"]
    _start_pair(built, 6, starts=1)


def test_an_auditor_that_rejects_with_revisions_left_fails_no_round(built: Path) -> None:
    for _ in range(4):
        _repair(built)
    _start_pair(built, 5, starts=1)
    run_hook(finished(built, "cc-pair-auditor", _auditor(5), agent_id="aud-7"), built)
    assert kinds(built, "pair-no-file") == []
    _start_pair(built, 5, starts=3)  # the evaluator's three revisions still start


def test_a_green_ends_an_unanswered_round_eight_pause(built: Path) -> None:
    for _ in range(4):
        _repair(built)
    for round_no in (5, 6, 7):
        _start_pair(built, round_no, starts=1)
        assert _repair(built, record_pair(built, "T1", "repair", round_no)) is None
    assert _repair(built) == "deny"  # round 7 still pending: the round-8 pause is recorded
    assert [row["round"] for row in kinds(built, "round-8")] == ["8"]
    write_run_file(built, "BLOCKED", blocker="Seven repairs failed.")
    assert blocks_stop(run_hook(stop_event(built), built))  # paused: the round-8 question
    _seen_green(built)
    # a changed run file, so the stop gate judges anew rather than letting an unchanged one go
    write_run_file(built, "BLOCKED", blocker="Seven repairs failed; the eighth went green.")
    assert not blocks_stop(run_hook(stop_event(built), built))


def test_an_auditor_that_wrote_its_file_counts_no_second_round(built: Path) -> None:
    _four_starts_in_round_five(built)
    record_pair(built, "T1", "repair", 5, outcome="NO-FIX")
    run_hook(finished(built, "cc-pair-auditor", _auditor(5), agent_id="aud-3"), built)
    assert kinds(built, "pair-no-file") == [] and len(kinds(built, "pair-no-fix")) == 1
    _start_pair(built, 6, starts=1)


def test_an_auditor_that_accepted_a_fix_fails_no_round(built: Path) -> None:
    _four_starts_in_round_five(built)
    fix = record_pair(built, "T1", "repair", 5)
    run_hook(finished(built, "cc-pair-auditor", _auditor(5), agent_id="aud-6"), built)
    assert kinds(built, "pair-no-file") == []
    assert _repair(built, fix) is None and _rounds(built)[-1] == "5"


@pytest.mark.parametrize("prompt", ["Audit the evaluator's fix.",
                                    "CLAIM: T1\nLADDER: repair\nAudit it.",
                                    "CLAIM: T1\nLADDER: other\nROUND: 5\nAudit it."])
def test_a_pair_auditor_start_must_name_the_round_it_audits(built: Path, prompt: str) -> None:
    assert decision(run_hook(spawn(built, "cc-pair-auditor", prompt), built)) == "deny"
    assert decision(run_hook(spawn(built, "cc-pair-auditor", _auditor(5)), built)) is None


def test_an_auditor_naming_another_round_counts_none(built: Path) -> None:
    _four_starts_in_round_five(built)
    run_hook(finished(built, "cc-pair-auditor", _auditor(6), agent_id="aud-4"), built)
    run_hook(finished(built, "cc-pair-auditor", _auditor(5, "test-fix"), agent_id="aud-5"),
             built)
    assert kinds(built, "pair-no-file") == []


def test_an_auditor_without_a_file_in_round_seven_brings_the_round_eight_pause(
        built: Path) -> None:
    for _ in range(4):
        _repair(built)
    for round_no in (5, 6, 7):
        _start_pair(built, round_no)
        run_hook(finished(built, "cc-pair-auditor", _auditor(round_no),
                          agent_id=f"aud-{round_no}"), built)
    assert [row["round"] for row in kinds(built, "pair-no-file")] == ["5", "6", "7"]
    assert [row["round"] for row in kinds(built, "round-8")] == ["8"]


# --- Ruling 6: diagnose-failed-proof is looked for once the fallback is approved -------------


def _approve_fallback(root: Path) -> None:
    write_run_file(root, "HUMAN_DECISION", question=FALLBACK_QUESTION)
    run_hook(answer(root, "A"), root)
    write_run_file(root, "REPAIRING_PRODUCTION")


def _diagnoser(root: Path):
    return run_hook(spawn(root, "cc-diagnoser", "CLAIM: CC3-07\nDiagnose the failed proof."),
                    root)


def test_a_testing_skills_run_does_not_look_for_the_diagnosis_skill(built: Path) -> None:
    assert not (built / DIAGNOSIS_SKILL).exists()
    assert decision(_diagnoser(built)) is None


def test_after_the_fallback_a_missing_diagnosis_skill_denies_the_diagnoser_naming_it(
        built: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing means in neither place: this repository ships the skill beside the hooks."""
    from tools.code_commander import testing_run
    from tools.code_commander.run_state import active_run

    _approve_fallback(built)
    assert decision(_diagnoser(built)) is None  # the copy shipped with the hooks counts
    monkeypatch.setattr(testing_run, "shipped_file", lambda *parts: built.joinpath("no", *parts))
    denied = testing_run.diagnosis_skill_denial(active_run(built))["hookSpecificOutput"]
    assert denied["permissionDecision"] == "deny"
    denial = denied["permissionDecisionReason"]
    assert "diagnose-failed-proof" in denial and "BLOCKED" in denial


def test_after_the_fallback_a_present_diagnosis_skill_lets_the_diagnoser_start(
        built: Path) -> None:
    (built / DIAGNOSIS_SKILL).parent.mkdir(parents=True)
    (built / DIAGNOSIS_SKILL).write_text("---\nname: diagnose-failed-proof\n---\n",
                                         encoding="utf-8")
    _approve_fallback(built)
    assert decision(_diagnoser(built)) is None
