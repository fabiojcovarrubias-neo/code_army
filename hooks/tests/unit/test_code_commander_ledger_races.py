"""Counting gates under parallel tool calls, and parallel partition audits that still bind.

INTENT: Discriminate, through concurrent processes of the hook's real entry point, that every
    counting gate decides and records under one hold of the ledger lock, so N tool calls made
    at once allow exactly the bounded number (a pair evaluator's four starts, one repair round,
    one round-8 pause); and that two partition auditors whose audit re-runs would start at once
    each end with a verdict that binds an audit key.
OWNS: Behavioural checks of `run_state.ledger_locked` as the counting gates use it, and of
    `evidence_binding.record_audit_start`'s busy rule.
INPUTS: `code_commander_hook_harness` (captured envelopes, scratch repository) and the
    testing-skills audit fixture of `test_code_commander_completion_audit`.
OUTPUTS: Pass/fail per behaviour.
EXCLUDES: The single-call rules of the round gates (`test_code_commander_repair_ladder`,
    `test_code_commander_round_rulings`) and of the audit binding
    (`test_code_commander_completion_audit`).
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §11.8 item 1 (the hook counts the starts and
    rounds), §4.3 "The pair" (at most 4 starts a round), §11.2 (one ledger, append-only), CC3-35
    and §11.3 (a verdict binds its audit re-run's result).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from code_commander_hook_harness import (
    REPO_ROOT,
    blocks_stop,
    build_unit,
    decision,
    deploy_done,
    evaluator,
    event,
    execute_init,
    handoff,
    kinds,
    make_repo,
    output,
    record_pair,
    run_hook,
    spawn,
    start_run,
    stop_event,
    write_run_file,
)
from test_code_commander_completion_audit import (
    _audit_process_ends,
    _auditor_bash,
    _testing_skills_run_at_audit,
)

from tools.code_commander import evidence_binding
from tools.code_commander.run_state import active_run, ledger_locked

CALLS_AT_ONCE = 6
# How long the test holds the ledger lock while the hook processes start, so each reaches its
# gate before any may take the lock; under the 10 s a process waits for the lock on Windows.
START_HOLD_SECONDS = 3


@pytest.fixture
def built(tmp_path: Path) -> Path:
    repo = make_repo(tmp_path)
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    write_run_file(repo, "IMPLEMENTING")
    build_unit(repo, "T1", "T2")
    execute_init(repo)
    return repo


def _at_once(root: Path, payloads: list[dict]) -> list[str | None]:
    """Run one hook process per payload, all started before any is waited for, as the host
    does for the tool calls of one message; return each one's decision. The test holds the
    ledger lock while they start, so a gate that reads its count before taking the lock reads
    the same count in every process, every time."""
    environment = dict(os.environ, CLAUDE_PROJECT_DIR=str(root))
    with ledger_locked(active_run(root)):
        processes = [subprocess.Popen([sys.executable, "-m", "tools.code_commander.claude_hook"],
                                      cwd=REPO_ROOT, env=environment, text=True,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE) for _ in payloads]
        for process, payload in zip(processes, payloads):
            process.stdin.write(json.dumps(payload))
            process.stdin.close()
        time.sleep(START_HOLD_SECONDS)
    results = []
    for process in processes:
        stdout = process.stdout.read()
        stderr = process.stderr.read()
        returncode = process.wait(timeout=120)
        results.append(subprocess.CompletedProcess(process.args, returncode, stdout, stderr))
    return [decision(result) for result in results]


def _repair(root: Path, *digests: str) -> str | None:
    return decision(run_hook(spawn(root, "cc-implementer", handoff("T1", digests=digests)),
                             root))


# --- M5: read, decide and append under one hold of the ledger lock ---------------------------


def test_pair_evaluators_started_at_once_get_exactly_four_starts(built: Path) -> None:
    for _ in range(4):
        _repair(built)
    starts = [spawn(built, "cc-pair-evaluator", evaluator("T1", "repair", 5))] * CALLS_AT_ONCE
    assert sorted(map(str, _at_once(built, starts))) == ["None"] * 4 + ["deny"] * 2
    assert len(kinds(built, "pair-start")) == 4


def test_repair_handoffs_made_at_once_spend_exactly_one_round(built: Path) -> None:
    for _ in range(3):
        _repair(built)
    handoffs = [spawn(built, "cc-implementer", handoff("T1"))] * CALLS_AT_ONCE
    assert sorted(map(str, _at_once(built, handoffs))) == ["None"] + ["deny"] * 5
    assert [row["round"] for row in kinds(built, "repair")] == ["1", "2", "3", "4"]


def test_round_eight_handoffs_made_at_once_record_exactly_one_pause(built: Path) -> None:
    for _ in range(4):
        _repair(built)
    for round_no in (5, 6, 7):
        assert decision(run_hook(spawn(built, "cc-pair-evaluator",
                                       evaluator("T1", "repair", round_no)), built)) is None
        assert _repair(built, record_pair(built, "T1", "repair", round_no)) is None
    handoffs = [spawn(built, "cc-implementer", handoff("T1"))] * CALLS_AT_ONCE
    assert _at_once(built, handoffs) == ["deny"] * CALLS_AT_ONCE
    assert [row["round"] for row in kinds(built, "round-8")] == ["8"]


# --- M6: parallel partition audits each bind their own re-run's result ----------------------


def _auditor_start(root: Path, agent_id: str) -> dict:
    payload = _auditor_bash(root, "PreToolUse")
    payload["agent_id"] = agent_id
    return payload


def _auditor_hands_back(root: Path, agent_id: str, partition: str) -> None:
    payload = event("post_agent_auditor", root)
    payload["tool_input"]["prompt"] = f"RUN: run-1\nPARTITION: {partition}"
    payload["tool_response"]["agentId"] = agent_id
    payload["tool_response"]["content"] = [
        {"type": "text", "text": f"CC_AUDIT_VERDICT: {partition} ACCEPTED"}]
    run_hook(payload, root)


@pytest.fixture
def two_partitions(tmp_path: Path) -> Path:
    repo = _testing_skills_run_at_audit(tmp_path)
    write_run_file(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1", "p2"])
    return repo


def test_a_second_auditor_waits_while_the_first_re_run_has_no_result(
        two_partitions: Path) -> None:
    repo = two_partitions
    assert decision(run_hook(_auditor_start(repo, "aud-p1"), repo)) is None
    busy = run_hook(_auditor_start(repo, "aud-p2"), repo)
    assert decision(busy) == "deny"
    assert "again" in output(busy)["hookSpecificOutput"]["permissionDecisionReason"]
    _audit_process_ends(repo)  # p1's re-run records its result
    assert decision(run_hook(_auditor_start(repo, "aud-p2"), repo)) is None
    _audit_process_ends(repo)
    _auditor_hands_back(repo, "aud-p1", "p1")
    _auditor_hands_back(repo, "aud-p2", "p2")
    assert all("audit key none" not in row["evidence"] for row in kinds(repo, "verdict"))
    write_run_file(repo, "COMPLETE", audit_partitions=["p1", "p2"])
    assert not blocks_stop(run_hook(stop_event(repo), repo))


def test_auditors_starting_at_once_get_exactly_one_re_run(two_partitions: Path) -> None:
    repo = two_partitions
    starts = [_auditor_start(repo, f"aud-{n}") for n in range(CALLS_AT_ONCE)]
    assert sorted(map(str, _at_once(repo, starts))) == ["None"] + ["deny"] * 5
    assert len(kinds(repo, "audit-start")) == 1


def test_the_same_auditor_may_start_its_re_run_again(two_partitions: Path) -> None:
    repo = two_partitions
    assert decision(run_hook(_auditor_start(repo, "aud-p1"), repo)) is None
    assert decision(run_hook(_auditor_start(repo, "aud-p1"), repo)) is None
    assert len(kinds(repo, "audit-start")) == 2


def test_a_start_its_process_has_read_no_longer_holds_others(two_partitions: Path) -> None:
    repo = two_partitions
    assert decision(run_hook(_auditor_start(repo, "aud-p1"), repo)) is None
    assert evidence_binding.claim_start(active_run(repo)) == 1  # p1's process begins
    assert decision(run_hook(_auditor_start(repo, "aud-p2"), repo)) is None
    assert evidence_binding.claim_start(active_run(repo)) == 2


def test_a_start_superseded_by_its_auditor_no_longer_holds_others(two_partitions: Path) -> None:
    repo = two_partitions
    assert decision(run_hook(_auditor_start(repo, "aud-p1"), repo)) is None  # never begins
    assert decision(run_hook(_auditor_start(repo, "aud-p1"), repo)) is None  # its retry
    assert decision(run_hook(_auditor_start(repo, "aud-p2"), repo)) == "deny"
    assert evidence_binding.claim_start(active_run(repo)) == 2  # the retry's process begins
    assert decision(run_hook(_auditor_start(repo, "aud-p2"), repo)) is None


def test_an_unread_start_older_than_the_start_up_window_no_longer_holds_others(
        two_partitions: Path) -> None:
    repo = two_partitions
    assert decision(run_hook(_auditor_start(repo, "aud-p1"), repo)) is None
    run = active_run(repo)
    later = time.time() + evidence_binding.AUDIT_START_WINDOW_SECONDS + 1
    assert evidence_binding.busy_audit_start(run, "aud-p2", now=later) is None
    assert evidence_binding.busy_audit_start(run, "aud-p2") is not None


def test_a_read_marker_is_closed_to_file_tool_writes(two_partitions: Path) -> None:
    run = active_run(two_partitions)
    marker = run.directory / evidence_binding.READS_DIR / "1-1-1"
    assert evidence_binding.is_audit_result(run, marker)
