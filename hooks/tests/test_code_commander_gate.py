"""Claude Code realisation of the Code Commander hook controls.

INTENT: Discriminate the hook that enforces the Code Commander controls the contract assigns to
    hooks rather than to model memory: the stop gate, the operational budgets, the auditor
    command allowlist, the expectation freeze, audit-verdict and approval recording, the
    rule that the coordinating session never enters `master-coder`, and the exclusion of
    competing upstream skills from a run.
OWNS: Behavioural checks of `tools.code_commander.claude_hook` and `tools.code_commander.run_state`,
    and drift checks that keep the Claude Code skills, agents and settings bound to the contract.
INPUTS: Hook events captured verbatim from Claude Code 2.1.293
    (`tests/fixtures/code_commander/claude_code_hook_events.json`, under `hooks/`); only paths,
    agent identity, tool input and run files are substituted per case. The drift checks read the
    repository's `skills/` and `agents/` and the hooks block `install.py` generates.
OUTPUTS: Pass/fail per behaviour.
EXCLUDES: Live Claude Code sessions and master-coder's own entry gate.
SOURCE_OF_TRUTH: `CODE_COMMANDER_CONTRACT_V3.2.md` §3.6, §3.7, §11.1, §11.2, §11.3, §11.6, §11.7, §11.8,
    §12.1, §12.12 and Appendix A.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1]
REPO = HOOKS.parent
EVENTS = json.loads(
    (HOOKS / "tests" / "fixtures" / "code_commander" / "claude_code_hook_events.json").read_text(
        encoding="utf-8"
    )
)["events"]
CONTRACT_NAME = "CODE_COMMANDER_CONTRACT_V3.2.md"
RUN_ID = "run-1"
EXPECTATION_HEADER = "ts\tkind\tclaim\tmap_entry\tcommand\texpected\tsupersedes\tblobs\n"
LEDGER_HEADER = "ts\tkind\tclaim\tstate_key\tverdict\tevidence\twriter\n"


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    _git(root, "init", "-q")
    (root / ".gitignore").write_text(".code_commander/\n__pycache__/\n", encoding="utf-8")
    (root / "pkg" / "a.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
    return root


def _run_dir(root: Path) -> Path:
    return root / ".code_commander" / "runs" / RUN_ID


def _start_run(root: Path, phase: str = "CONVERGING", **fields) -> Path:
    run_dir = _run_dir(root)
    run_dir.mkdir(parents=True, exist_ok=True)
    (root / ".code_commander" / "current").write_text(RUN_ID, encoding="utf-8")
    write_run_file(root, phase, **fields)
    if not (run_dir / "expectations.tsv").exists():
        (run_dir / "expectations.tsv").write_text(EXPECTATION_HEADER, encoding="utf-8")
    return run_dir


def write_run_file(root: Path, phase: str, **fields) -> None:
    run = {
        "run_id": RUN_ID,
        "contract": "contract.md",
        "phase": phase,
        "inventory": [{"source_ref": "CC3-07", "status": "PARTIAL"}],
        "audit_partitions": ["all"],
        "question": None,
        "blocker": None,
    }
    run.update(fields)
    (_run_dir(root) / "run.json").write_text(json.dumps(run), encoding="utf-8")


def _add_expectation(root: Path, *, kind: str, claim: str, command: str, blobs: str = "",
                     map_entry: str = "features/a.md", supersedes: str = "") -> None:
    path = _run_dir(root) / "expectations.tsv"
    row = "\t".join(["2026-10-08T00:00:00Z", kind, claim, map_entry, command, "exit 0", supersedes, blobs])
    path.write_text(path.read_text(encoding="utf-8") + row + "\n", encoding="utf-8")


def _ledger_rows(root: Path) -> list[dict[str, str]]:
    path = _run_dir(root) / "ledger.tsv"
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    header = lines[0].split("\t")
    return [dict(zip(header, line.split("\t"))) for line in lines[1:] if line]


def _seed_ledger(root: Path, *rows: dict[str, str]) -> None:
    path = _run_dir(root) / "ledger.tsv"
    columns = LEDGER_HEADER.strip().split("\t")
    text = LEDGER_HEADER + "".join("\t".join(row.get(c, "") for c in columns) + "\n" for row in rows)
    path.write_text(text, encoding="utf-8")


def _event(name: str, root: Path, *, agent_type: str | None = None, **tool_input) -> dict:
    event = copy.deepcopy(EVENTS[name])
    event["cwd"] = str(root)
    event.pop("agent_id", None)
    event.pop("agent_type", None)
    if agent_type is not None:
        event["agent_id"] = f"id-{agent_type}"
        event["agent_type"] = agent_type
    if tool_input:
        event["tool_input"] = {**event.get("tool_input", {}), **tool_input}
    return event


def _run(event: dict | str, root: Path, **env) -> subprocess.CompletedProcess[str]:
    environment = dict(os.environ, CLAUDE_PROJECT_DIR=str(root), **env)
    payload = event if isinstance(event, str) else json.dumps(event)
    return subprocess.run(
        [sys.executable, "-m", "tools.code_commander.claude_hook"],
        cwd=HOOKS,
        input=payload,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )


def _output(result: subprocess.CompletedProcess[str]) -> dict:
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout) if result.stdout.strip() else {}


def _decision(result: subprocess.CompletedProcess[str]) -> str | None:
    return _output(result).get("hookSpecificOutput", {}).get("permissionDecision")


def _blocks_stop(result: subprocess.CompletedProcess[str]) -> bool:
    return _output(result).get("decision") == "block"


def _state_key(root: Path) -> str:
    from tools.code_commander.run_state import state_key

    return state_key(root)


# --- Stop gate (§11.6) -------------------------------------------------------------------


def test_stop_without_an_active_run_is_not_gated(repo: Path) -> None:
    assert _output(_run(_event("stop", repo), repo)) == {}


def _stop_with_tasks(root: Path, *statuses: str) -> dict:
    event = _event("stop", root)
    event["background_tasks"] = [
        {"id": f"task-{index}", "type": "subagent", "status": status, "description": "x",
         "agent_type": "cc-completion-auditor"}
        for index, status in enumerate(statuses)
    ]
    return event


def test_stop_waits_while_background_tasks_run(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT")
    assert not _blocks_stop(_run(_stop_with_tasks(repo, "completed", "running"), repo))
    kinds = [row["kind"] for row in _ledger_rows(repo)]
    assert "block" not in kinds
    waiting = [row for row in _ledger_rows(repo) if row["kind"] == "waiting"]
    assert len(waiting) == 1 and waiting[0]["evidence"] == "task-1"


def test_finished_background_tasks_do_not_let_the_session_stop(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT")
    assert _blocks_stop(_run(_stop_with_tasks(repo, "completed"), repo))


def test_stop_is_blocked_while_work_remains(repo: Path) -> None:
    _start_run(repo, "CONVERGING")
    result = _run(_event("stop", repo), repo)
    assert _blocks_stop(result)
    assert [row["kind"] for row in _ledger_rows(repo)].count("block") == 1


def test_stop_with_unchanged_run_file_since_last_block_is_a_no_progress_stop(repo: Path) -> None:
    _start_run(repo, "CONVERGING")
    assert _blocks_stop(_run(_event("stop", repo), repo))
    assert not _blocks_stop(_run(_event("stop", repo), repo))
    assert "no-progress" in [row["kind"] for row in _ledger_rows(repo)]


def test_stop_after_the_run_file_changed_is_blocked_again(repo: Path) -> None:
    _start_run(repo, "CONVERGING")
    assert _blocks_stop(_run(_event("stop", repo), repo))
    write_run_file(repo, "IMPLEMENTING")
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_stop_continues_even_when_already_continuing_from_a_block(repo: Path) -> None:
    _start_run(repo, "CONVERGING")
    event = _event("stop", repo)
    event["stop_hook_active"] = True
    assert _blocks_stop(_run(event, repo))


BLOCKER = "The proof environment is down, so no claim can be proved; restart the database."


@pytest.mark.parametrize("phase", ["BLOCKED", "HUMAN_DECISION"])
def test_stop_is_allowed_in_a_waiting_terminal_phase(repo: Path, phase: str) -> None:
    # HUMAN_DECISION may stop only on a screened question; see the contract-screen tests.
    # BLOCKED may stop only with a short explanation; see the blocker tests.
    _start_run(repo, phase, question=_question(), blocker=BLOCKER)
    assert not _blocks_stop(_run(_event("stop", repo), repo))


# Every BLOCKED carries a short explanation to the Architect.


@pytest.mark.parametrize("blocker", [None, "", "   ", " ".join(["word"] * 151), ["a list"]])
def test_blocked_without_a_short_explanation_may_not_stop(repo: Path, blocker) -> None:
    _start_run(repo, "BLOCKED", blocker=blocker)
    result = _run(_event("stop", repo), repo)
    assert _blocks_stop(result)
    assert "150 words" in _output(result)["reason"] and "root cause" in _output(result)["reason"]


def test_blocked_explanation_of_exactly_150_words_lets_the_session_stop(repo: Path) -> None:
    _start_run(repo, "BLOCKED", blocker=" ".join(["word"] * 150))
    assert not _blocks_stop(_run(_event("stop", repo), repo))


def test_complete_without_an_audit_verdict_is_blocked(repo: Path) -> None:
    _start_run(repo, "COMPLETE")
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_complete_with_accepted_verdicts_at_the_current_state_key_is_allowed(repo: Path) -> None:
    _start_run(repo, "COMPLETE", audit_partitions=["p1", "p2"])
    key = _state_key(repo)
    _seed_ledger(
        repo,
        {"ts": "t", "kind": "verdict", "claim": "p1", "state_key": key, "verdict": "ACCEPTED"},
        {"ts": "t", "kind": "verdict", "claim": "p2", "state_key": key, "verdict": "ACCEPTED"},
    )
    assert not _blocks_stop(_run(_event("stop", repo), repo))


def test_complete_with_one_partition_missing_is_blocked(repo: Path) -> None:
    _start_run(repo, "COMPLETE", audit_partitions=["p1", "p2"])
    key = _state_key(repo)
    _seed_ledger(repo, {"ts": "t", "kind": "verdict", "claim": "p1", "state_key": key, "verdict": "ACCEPTED"})
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_complete_with_a_verdict_from_an_earlier_state_is_blocked(repo: Path) -> None:
    _start_run(repo, "COMPLETE")
    key = _state_key(repo)
    _seed_ledger(repo, {"ts": "t", "kind": "verdict", "claim": "all", "state_key": key, "verdict": "ACCEPTED"})
    (repo / "pkg" / "a.py").write_text("VALUE = 2\n", encoding="utf-8")
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_complete_with_a_later_rejection_is_blocked(repo: Path) -> None:
    _start_run(repo, "COMPLETE")
    key = _state_key(repo)
    _seed_ledger(
        repo,
        {"ts": "t", "kind": "verdict", "claim": "all", "state_key": key, "verdict": "ACCEPTED"},
        {"ts": "t", "kind": "verdict", "claim": "all", "state_key": key, "verdict": "REJECTED"},
    )
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_complete_with_no_audit_partitions_is_blocked(repo: Path) -> None:
    _start_run(repo, "COMPLETE", audit_partitions=[])
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_unreadable_run_file_lets_the_session_stop_with_an_anomaly(repo: Path) -> None:
    run_dir = _start_run(repo, "CONVERGING")
    (run_dir / "run.json").write_text("{not json", encoding="utf-8")
    result = _run(_event("stop", repo), repo)
    assert result.returncode == 0
    assert not _blocks_stop(result)
    assert "CODE_COMMANDER_HOOK_ANOMALY" in result.stderr


def test_complete_fails_closed_when_the_state_key_cannot_be_computed(repo: Path) -> None:
    _start_run(repo, "COMPLETE")
    result = _run(_event("stop", repo), repo, GIT_DIR=str(repo / "no-such-git-dir"))
    assert _blocks_stop(result)


def test_accepted_complete_closes_the_run_for_later_sessions(repo: Path) -> None:
    _start_run(repo, "COMPLETE")
    key = _state_key(repo)
    _seed_ledger(repo, {"ts": "t", "kind": "verdict", "claim": "all", "state_key": key, "verdict": "ACCEPTED"})
    assert not _blocks_stop(_run(_event("stop", repo), repo))
    (repo / "pkg" / "a.py").write_text("VALUE = 3\n", encoding="utf-8")
    assert not _blocks_stop(_run(_event("stop", repo), repo))
    assert _output(_run(_event("session_start", repo), repo)) == {}


@pytest.mark.parametrize("phase", ["COMPLETE", "BLOCKED", "HUMAN_DECISION"])
def test_spent_budget_stops_gating_once_the_run_stops_working(repo: Path, phase: str) -> None:
    _start_run(repo, phase)
    _seed_ledger(repo, {"ts": "2000-01-01T00:00:00Z", "kind": "start", "writer": "hook"},
                 {"ts": "t", "kind": "budget-stop", "writer": "hook"})
    assert _decision(_run(_event("pre_skill", repo, skill="ok-skill"), repo)) is None
    assert _decision(_run(_event("pre_bash_auditor", repo, agent_type="cc-diagnoser",
                                 command="git status"), repo)) is None


@pytest.mark.parametrize("phase", ["COMPLETE", "BLOCKED", "HUMAN_DECISION"])
def test_run_controls_stay_on_whatever_phase_the_run_file_claims(repo: Path, phase: str) -> None:
    run_dir = _start_run(repo, phase)
    _seed_ledger(repo)
    target = _registered(repo)
    auditor = _event("pre_bash_auditor", repo, agent_type="cc-completion-auditor", command="rm -rf pkg")
    ledger = _event("pre_write", repo, file_path=str(run_dir / "ledger.tsv"), content="x")
    freeze = _event("pre_edit_implementer", repo, agent_type="cc-implementer", file_path=str(target))
    coordinator = _event("pre_skill", repo, skill="master-coder")
    for event in (auditor, ledger, freeze, coordinator):
        assert _decision(_run(event, repo)) == "deny"


# --- Ledger appends (§11.2) ---------------------------------------------------------------

# Several hook processes append at once when the host runs parallel tool calls: a run that
# launched four auditors in one message lost one audit-launch row.
_APPENDER = """
import sys
from pathlib import Path
from tools.code_commander.run_state import ActiveRun, append_ledger
run = ActiveRun(root=Path(sys.argv[1]), directory=Path(sys.argv[1]))
for index in range(int(sys.argv[3])):
    append_ledger(run, "audit-launch", claim=f"{sys.argv[2]}-{index}", evidence="x" * 40)
"""


def test_concurrent_ledger_appends_are_never_lost(tmp_path: Path) -> None:
    processes, rows_each = 4, 50
    appenders = [subprocess.Popen([sys.executable, "-c", _APPENDER, str(tmp_path), f"p{n}",
                                   str(rows_each)], cwd=HOOKS) for n in range(processes)]
    assert [appender.wait() for appender in appenders] == [0] * processes
    lines = (tmp_path / "ledger.tsv").read_text(encoding="utf-8").splitlines()
    assert lines[0] == LEDGER_HEADER.strip()
    claims = sorted(line.split("\t")[2] for line in lines[1:])
    assert claims == sorted(f"p{n}-{i}" for n in range(processes) for i in range(rows_each))


# --- State key (§11.3) -------------------------------------------------------------------


def test_state_key_ignores_git_ignored_writes_and_tracks_source_edits(repo: Path) -> None:
    head_before = _git(repo, "rev-parse", "HEAD")
    first = _state_key(repo)
    (repo / ".code_commander").mkdir(exist_ok=True)
    (repo / ".code_commander" / "note").write_text("x", encoding="utf-8")
    (repo / "pkg" / "__pycache__").mkdir()
    (repo / "pkg" / "__pycache__" / "a.pyc").write_bytes(b"\0")
    assert _state_key(repo) == first
    (repo / "pkg" / "new.py").write_text("NEW = 1\n", encoding="utf-8")
    assert _state_key(repo) != first
    assert _git(repo, "rev-parse", "HEAD") == head_before
    assert _git(repo, "status", "--porcelain", "--", "pkg/new.py") == "?? pkg/new.py"


# --- Audit verdict recording (§11.7, §12.12) -----------------------------------------------


def test_auditor_verdict_is_recorded_with_the_state_key(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT")
    _run(_event("post_agent_auditor", repo), repo)
    verdicts = [row for row in _ledger_rows(repo) if row["kind"] == "verdict"]
    assert [(row["claim"], row["verdict"]) for row in verdicts] == [("all", "ACCEPTED")]
    assert verdicts[0]["state_key"] == _state_key(repo)
    assert verdicts[0]["writer"] == "cc-completion-auditor"


def test_auditor_that_edited_files_never_records_accepted(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT")
    event = _event("post_agent_auditor", repo)
    event["tool_response"]["toolStats"]["editFileCount"] = 1
    _run(event, repo)
    verdicts = [row["verdict"] for row in _ledger_rows(repo) if row["kind"] == "verdict"]
    assert verdicts and "ACCEPTED" not in verdicts


def test_auditor_verdict_counts_only_for_the_partition_it_was_given(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1", "p2"])
    event = _event("post_agent_auditor", repo)
    event["tool_input"]["prompt"] = "RUN: run-1\nPARTITION: p1"
    event["tool_response"]["content"] = [{"type": "text", "text":
        "CC_AUDIT_VERDICT: p1 ACCEPTED\nCC_AUDIT_VERDICT: p2 ACCEPTED"}]
    _run(event, repo)
    verdicts = {row["claim"]: row["verdict"] for row in _ledger_rows(repo) if row["kind"] == "verdict"}
    assert verdicts == {"p1": "ACCEPTED"}


def test_unfinished_auditor_result_records_no_verdict(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT")
    event = _event("post_agent_auditor", repo)
    event["tool_response"]["status"] = "async_launched"
    assert _output(_run(event, repo)) == {}
    assert [row for row in _ledger_rows(repo) if row["kind"] == "verdict"] == []


HANDBACK_STUB = (
    "  This agent's report was delivered to you as a message from \"{agent}\" (its "
    "SubagentHandback call). Read it there; it is not repeated here.\n"
)


def _handback(root: Path, message: str, *, agent_id: str,
              agent_type: str = "cc-completion-auditor") -> dict:
    """The auditor's own SubagentHandback call: a subagent PreToolUse event carrying its report."""
    event = _event("pre_bash_auditor", root, agent_type=agent_type)
    event["agent_id"] = agent_id
    event["tool_name"] = "SubagentHandback"
    event["tool_input"] = {"message": message}
    return event


def _stub_result(root: Path, partition: str, *, agent_id: str, edited: int = 0) -> dict:
    """The Agent result as the current host returns it: a stub pointing at the hand-back."""
    event = _event("post_agent_auditor", root)
    event["tool_input"]["prompt"] = f"RUN: run-1\nPARTITION: {partition}"
    event["tool_response"]["agentId"] = agent_id
    stub = HANDBACK_STUB.format(agent=agent_id)
    event["tool_response"]["content"] = [{"type": "text", "text": stub}]
    event["tool_response"]["toolStats"]["editFileCount"] = edited
    return event


def _verdict_rows(root: Path) -> list[dict[str, str]]:
    return [row for row in _ledger_rows(root) if row["kind"] == "verdict"]


def test_handed_back_verdict_is_recorded_when_the_result_is_a_stub(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1"])
    report = "Audit done.\n\nCC_AUDIT_VERDICT: p1 ACCEPTED"
    handback = _run(_handback(repo, report, agent_id="a1"), repo)
    assert _output(handback) == {}
    _run(_stub_result(repo, "p1", agent_id="a1"), repo)
    verdicts = _verdict_rows(repo)
    assert [(row["claim"], row["verdict"]) for row in verdicts] == [("p1", "ACCEPTED")]
    assert verdicts[0]["state_key"] == _state_key(repo)
    assert verdicts[0]["writer"] == "cc-completion-auditor"


def test_handed_back_verdict_counts_only_for_the_spawned_partition(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1", "p2"])
    _run(_handback(repo, "CC_AUDIT_VERDICT: p2 ACCEPTED", agent_id="a1"), repo)
    _run(_stub_result(repo, "p1", agent_id="a1"), repo)
    verdicts = {row["claim"]: row["verdict"] for row in _verdict_rows(repo)}
    assert verdicts == {"p1": "INCONCLUSIVE"}


def test_handed_back_verdict_counts_only_for_the_auditor_that_sent_it(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1", "p2"])
    _run(_handback(repo, "CC_AUDIT_VERDICT: p2 ACCEPTED", agent_id="a1"), repo)
    _run(_stub_result(repo, "p2", agent_id="a2"), repo)
    assert {row["claim"]: row["verdict"] for row in _verdict_rows(repo)} == {"p2": "INCONCLUSIVE"}


def test_handback_from_a_non_auditor_is_not_a_verdict(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1"])
    _run(_handback(repo, "CC_AUDIT_VERDICT: p1 ACCEPTED", agent_id="a1",
                   agent_type="cc-implementer"), repo)
    _run(_stub_result(repo, "p1", agent_id="a1"), repo)
    assert [row["verdict"] for row in _verdict_rows(repo)] == ["INCONCLUSIVE"]


def test_handback_without_a_verdict_line_records_inconclusive(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1"])
    _run(_handback(repo, "Audit done; everything looks fine.", agent_id="a1"), repo)
    _run(_stub_result(repo, "p1", agent_id="a1"), repo)
    verdicts = [(row["claim"], row["verdict"]) for row in _verdict_rows(repo)]
    assert verdicts == [("p1", "INCONCLUSIVE")]


def test_handed_back_verdict_of_an_auditor_that_edited_files_is_not_accepted(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1"])
    _run(_handback(repo, "CC_AUDIT_VERDICT: p1 ACCEPTED", agent_id="a1"), repo)
    _run(_stub_result(repo, "p1", agent_id="a1", edited=1), repo)
    verdicts = [row["verdict"] for row in _verdict_rows(repo)]
    assert verdicts and "ACCEPTED" not in verdicts


def test_verdict_in_both_handback_and_result_is_recorded_once(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1"])
    _run(_handback(repo, "CC_AUDIT_VERDICT: p1 ACCEPTED", agent_id="a1"), repo)
    result = _stub_result(repo, "p1", agent_id="a1")
    result["tool_response"]["content"] = [{"type": "text", "text": "CC_AUDIT_VERDICT: p1 ACCEPTED"}]
    _run(result, repo)
    assert [(row["claim"], row["verdict"]) for row in _verdict_rows(repo)] == [("p1", "ACCEPTED")]


def test_handback_is_never_denied_even_once_the_budget_is_spent(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1"])
    _old_start(repo)
    handback = _handback(repo, "CC_AUDIT_VERDICT: p1 ACCEPTED", agent_id="a1")
    assert _decision(_run(handback, repo)) is None


def test_auditor_spawn_must_be_foreground_and_name_its_partition(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT")
    named = _handoff(repo, "cc-completion-auditor", "RUN: run-1\nPARTITION: all")
    unnamed = _handoff(repo, "cc-completion-auditor", "audit everything")
    background = _handoff(repo, "cc-completion-auditor", "RUN: run-1\nPARTITION: all")
    background["tool_input"]["run_in_background"] = True
    assert _decision(_run(named, repo)) is None
    assert _decision(_run(unnamed, repo)) == "deny"
    assert _decision(_run(background, repo)) == "deny"


def test_non_auditor_agent_result_records_no_verdict(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT")
    event = _event("post_agent_auditor", repo)
    event["tool_response"]["agentType"] = "cc-implementer"
    event["tool_input"]["subagent_type"] = "cc-implementer"
    assert _output(_run(event, repo)) == {}
    assert [row for row in _ledger_rows(repo) if row["kind"] == "verdict"] == []


# --- Background auditors (desktop app: every subagent runs in the background) ---------------
# The Agent result arrives once, at launch, with status `async_launched`; the auditor's report
# arrives later only in its own SubagentHandback call, and no finished Agent result follows.

ASYNC_EVENTS = json.loads(
    (HOOKS / "tests" / "fixtures" / "code_commander" / "claude_code_async_auditor_events.json")
    .read_text(encoding="utf-8")
)["events"]


def _launched(root: Path, partition: str, *, agent_id: str,
              agent_type: str = "cc-completion-auditor") -> dict:
    """The background Agent result as the desktop app returns it, for one spawned auditor."""
    event = copy.deepcopy(ASYNC_EVENTS["post_agent_auditor_launched"])
    event["cwd"] = str(root)
    prompt = f"RUN: run-1\nPARTITION: {partition}"
    event["tool_input"].update(subagent_type=agent_type, prompt=prompt)
    event["tool_response"].update(agentId=agent_id, prompt=prompt)
    return event


def test_auditor_launch_event_has_the_shape_of_the_live_capture() -> None:
    """The auditor launch event is partly from a transcript; the probe capture is live stdin."""
    auditor = ASYNC_EVENTS["post_agent_auditor_launched"]
    probe = ASYNC_EVENTS["post_agent_launched_probe"]
    assert set(auditor) == set(probe)
    assert set(auditor["tool_response"]) == set(probe["tool_response"])
    assert probe["tool_response"]["status"] == auditor["tool_response"]["status"] == "async_launched"


def test_live_launch_capture_is_recorded_as_an_auditor_launch(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1"])
    event = copy.deepcopy(ASYNC_EVENTS["post_agent_launched_probe"])
    event["cwd"] = str(repo)
    event["tool_input"].update(subagent_type="cc-completion-auditor",
                               prompt="RUN: run-1\nPARTITION: p1")
    _run(event, repo)
    launches = [row for row in _ledger_rows(repo) if row["kind"] == "audit-launch"]
    assert [(row["claim"], row["evidence"]) for row in launches] == [
        ("p1", event["tool_response"]["agentId"])
    ]


def _background_handback(root: Path, message: str, *, agent_id: str,
                         agent_type: str = "cc-completion-auditor") -> dict:
    """The auditor's SubagentHandback as the desktop app sends it."""
    event = copy.deepcopy(ASYNC_EVENTS["pre_handback"])
    event.update(cwd=str(root), agent_id=agent_id, agent_type=agent_type)
    event["tool_input"]["message"] = message
    return event


def test_background_auditor_verdict_is_recorded_at_its_handback(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1"])
    assert _output(_run(_launched(repo, "p1", agent_id="a1"), repo)) == {}
    assert _verdict_rows(repo) == []
    report = "Audit done.\n\nCC_AUDIT_VERDICT: p1 ACCEPTED"
    assert _decision(_run(_background_handback(repo, report, agent_id="a1"), repo)) is None
    verdicts = _verdict_rows(repo)
    assert [(row["claim"], row["verdict"]) for row in verdicts] == [("p1", "ACCEPTED")]
    assert verdicts[0]["state_key"] == _state_key(repo)
    assert verdicts[0]["writer"] == "cc-completion-auditor"


def test_background_audit_lets_complete_stop(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1", "p2"])
    for agent_id, partition in (("a1", "p1"), ("a2", "p2")):
        _run(_launched(repo, partition, agent_id=agent_id), repo)
    for agent_id, partition in (("a2", "p2"), ("a1", "p1")):
        _run(_background_handback(repo, f"CC_AUDIT_VERDICT: {partition} ACCEPTED",
                                  agent_id=agent_id), repo)
    write_run_file(repo, "COMPLETE", audit_partitions=["p1", "p2"])
    assert not _blocks_stop(_run(_event("stop", repo), repo))


def test_background_verdict_counts_only_for_the_launched_partition(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1", "p2"])
    _run(_launched(repo, "p1", agent_id="a1"), repo)
    _run(_background_handback(repo, "CC_AUDIT_VERDICT: p2 ACCEPTED", agent_id="a1"), repo)
    assert {row["claim"]: row["verdict"] for row in _verdict_rows(repo)} == {"p1": "INCONCLUSIVE"}


def test_background_handback_without_a_verdict_line_records_inconclusive(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1"])
    _run(_launched(repo, "p1", agent_id="a1"), repo)
    _run(_background_handback(repo, "Audit done; everything looks fine.", agent_id="a1"), repo)
    assert {row["claim"]: row["verdict"] for row in _verdict_rows(repo)} == {"p1": "INCONCLUSIVE"}


def test_background_handback_from_an_unlaunched_agent_records_no_verdict(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1"])
    _run(_launched(repo, "p1", agent_id="a1"), repo)
    _run(_background_handback(repo, "CC_AUDIT_VERDICT: p1 ACCEPTED", agent_id="a2"), repo)
    assert _verdict_rows(repo) == []


def test_background_handback_from_a_non_auditor_records_no_verdict(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1"])
    _run(_launched(repo, "p1", agent_id="a1", agent_type="cc-implementer"), repo)
    _run(_background_handback(repo, "CC_AUDIT_VERDICT: p1 ACCEPTED", agent_id="a1",
                              agent_type="cc-implementer"), repo)
    assert _verdict_rows(repo) == []


def test_continued_background_auditor_records_its_latest_verdict(repo: Path) -> None:
    _start_run(repo, "COMPLETE", audit_partitions=["p1"])
    _run(_launched(repo, "p1", agent_id="a1"), repo)
    _run(_background_handback(repo, "CC_AUDIT_VERDICT: p1 REJECTED", agent_id="a1"), repo)
    assert _blocks_stop(_run(_event("stop", repo), repo))
    _run(_background_handback(repo, "CC_AUDIT_VERDICT: p1 ACCEPTED", agent_id="a1"), repo)
    assert [row["verdict"] for row in _verdict_rows(repo)] == ["REJECTED", "ACCEPTED"]
    write_run_file(repo, "COMPLETE", audit_partitions=["p1"], blocker="none")
    assert not _blocks_stop(_run(_event("stop", repo), repo))


def test_background_verdict_is_bound_to_the_state_the_auditor_was_launched_on(repo: Path) -> None:
    # The coordinator keeps working while a background auditor runs; an ACCEPTED for the tree
    # it audited must not count for a tree changed before its hand-back (§11.3, §11.6).
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1"])
    launch_key = _state_key(repo)
    _run(_launched(repo, "p1", agent_id="a1"), repo)
    (repo / "pkg" / "a.py").write_text("VALUE = 2\n", encoding="utf-8")
    _run(_background_handback(repo, "CC_AUDIT_VERDICT: p1 ACCEPTED", agent_id="a1"), repo)
    assert [row["state_key"] for row in _verdict_rows(repo)] == [launch_key]
    write_run_file(repo, "COMPLETE", audit_partitions=["p1"])
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_auditor_result_neither_finished_nor_launched_arms_no_hand_back(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT", audit_partitions=["p1"])
    failed = _launched(repo, "p1", agent_id="a1")
    failed["tool_response"]["status"] = "failed"
    _run(failed, repo)
    _run(_background_handback(repo, "CC_AUDIT_VERDICT: p1 ACCEPTED", agent_id="a1"), repo)
    assert _verdict_rows(repo) == []


def test_completion_auditor_may_not_write_the_run_file_once_the_budget_is_spent(
        repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT")
    _old_start(repo)
    event = _event("pre_write", repo, agent_type="cc-completion-auditor",
                   file_path=str(_run_dir(repo) / "run.json"), content="{}")
    assert _decision(_run(event, repo)) == "deny"


@pytest.mark.parametrize("tool", ["Write", "Edit", "MultiEdit", "NotebookEdit"])
def test_completion_auditor_may_not_use_file_tools(repo: Path, tool: str) -> None:
    # A background result carries no edit count, so the auditor's write-nothing rule (§11.7) is
    # held at the tool call instead of being checked on the result.
    _start_run(repo, "FINAL_COMPLETION_AUDIT")
    event = _event("pre_write", repo, agent_type="cc-completion-auditor",
                   file_path=str(repo / "pkg" / "note.txt"), content="x")
    event["tool_name"] = tool
    assert _decision(_run(event, repo)) == "deny"


# --- Auditor command allowlist (§11.7) ------------------------------------------------------


def test_auditor_may_run_the_current_proof_and_harness_commands_only(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT")
    _add_expectation(repo, kind="claim", claim="CC3-07", command="pytest tests/test_a.py -q")
    _add_expectation(repo, kind="harness", claim="", command="echo doctor", map_entry="doctor")
    allowed = _run(_event("pre_bash_auditor", repo, agent_type="cc-completion-auditor",
                          command="pytest tests/test_a.py -q"), repo)
    harness = _run(_event("pre_bash_auditor", repo, agent_type="cc-completion-auditor",
                          command="echo doctor"), repo)
    other = _run(_event("pre_bash_auditor", repo, agent_type="cc-completion-auditor",
                        command="rm -rf pkg"), repo)
    assert _decision(allowed) is None
    assert _decision(harness) is None
    assert _decision(other) == "deny"


def test_auditor_may_not_run_a_superseded_proof_command(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT")
    _add_expectation(repo, kind="claim", claim="CC3-07", command="pytest old.py")
    _add_expectation(repo, kind="claim", claim="CC3-07", command="pytest new.py", supersedes="1")
    old = _run(_event("pre_bash_auditor", repo, agent_type="cc-completion-auditor",
                      command="pytest old.py"), repo)
    new = _run(_event("pre_bash_auditor", repo, agent_type="cc-completion-auditor",
                      command="pytest new.py"), repo)
    assert _decision(old) == "deny"
    assert _decision(new) is None


def test_auditor_may_hash_registered_proof_files_only(repo: Path) -> None:
    _start_run(repo, "FINAL_COMPLETION_AUDIT")
    _add_expectation(repo, kind="claim", claim="CC3-07", command="pytest tests/test_a.py",
                     blobs="tests/test_a.py=abc")
    registered = _run(_event("pre_bash_auditor", repo, agent_type="cc-completion-auditor",
                             command="git hash-object tests/test_a.py"), repo)
    other = _run(_event("pre_bash_auditor", repo, agent_type="cc-completion-auditor",
                        command="git hash-object pkg/a.py"), repo)
    writing = _run(_event("pre_bash_auditor", repo, agent_type="cc-completion-auditor",
                          command="git hash-object -w tests/test_a.py"), repo)
    assert _decision(registered) is None
    assert _decision(other) == "deny"
    assert _decision(writing) == "deny"


def test_bash_outside_the_auditor_is_not_allowlisted(repo: Path) -> None:
    _start_run(repo, "IMPLEMENTING")
    assert _decision(_run(_event("pre_bash_auditor", repo, agent_type="cc-diagnoser",
                                 command="rm -rf pkg"), repo)) is None


# --- Per-claim repair-round cap (§11.8) ------------------------------------------------------


def _handoff(root: Path, subagent: str, prompt: str, agent_type: str | None = None) -> dict:
    return _event("pre_agent", root, agent_type=agent_type, subagent_type=subagent, prompt=prompt)


def test_repair_handoffs_beyond_the_cap_are_denied(repo: Path) -> None:
    _start_run(repo, "REPAIRING_PRODUCTION")
    decisions = [
        _decision(_run(_handoff(repo, "cc-implementer", "CLAIM: CC3-07\nfix it"), repo))
        for _ in range(4)
    ]
    assert decisions == [None, None, None, "deny"]


def test_proof_author_repairs_count_toward_the_same_cap(repo: Path) -> None:
    _start_run(repo, "REPAIRING_VERIFIER")
    for _ in range(3):
        assert _decision(_run(_handoff(repo, "cc-proof-author", "CLAIM: CC3-07\nfix proof"), repo)) is None
    assert _decision(_run(_handoff(repo, "cc-proof-author", "CLAIM: CC3-07\nagain"), repo)) == "deny"


def test_cap_is_configurable(repo: Path) -> None:
    _start_run(repo, "REPAIRING_PRODUCTION")
    env = {"CODE_COMMANDER_REPAIR_CAP": "1"}
    assert _decision(_run(_handoff(repo, "cc-implementer", "CLAIM: CC3-07\nx"), repo, **env)) is None
    assert _decision(_run(_handoff(repo, "cc-implementer", "CLAIM: CC3-07\nx"), repo, **env)) == "deny"


def test_repair_handoff_without_a_known_claim_line_is_denied(repo: Path) -> None:
    _start_run(repo, "REPAIRING_PRODUCTION")
    assert _decision(_run(_handoff(repo, "cc-implementer", "fix it"), repo)) == "deny"
    assert _decision(_run(_handoff(repo, "cc-implementer", "CLAIM: CC9-99\nfix"), repo)) == "deny"


def test_first_implementation_handoff_is_not_a_repair_round(repo: Path) -> None:
    _start_run(repo, "IMPLEMENTING")
    for _ in range(5):
        assert _decision(_run(_handoff(repo, "cc-implementer", "CLAIM: CC3-07\nbuild"), repo)) is None
    write_run_file(repo, "REPAIRING_PRODUCTION")
    for _ in range(3):
        assert _decision(_run(_handoff(repo, "cc-implementer", "CLAIM: CC3-07\nfix"), repo)) is None


# Reaching the cap pauses the run and asks the Architect with the root cause; it never ends the
# run as BLOCKED by itself.


def _cap_question(**fields) -> dict:
    question = {"kind": "repair-cap", "text": "Three repairs of one claim failed for the same "
                "root cause. A) grant more repair rounds B) stop", "approve_option": "A",
                "approval_files": []}
    question.update(fields)
    return question


def _reach_cap(root: Path) -> dict:
    _start_run(root, "REPAIRING_PRODUCTION")
    for _ in range(3):
        assert _decision(_run(_handoff(root, "cc-implementer", "CLAIM: CC3-07\nfix"), root)) is None
    return _output(_run(_handoff(root, "cc-implementer", "CLAIM: CC3-07\nfix"), root))


def test_reached_cap_tells_the_session_to_ask_the_architect(repo: Path) -> None:
    output = _reach_cap(repo)["hookSpecificOutput"]
    reason = output["permissionDecisionReason"]
    assert output["permissionDecision"] == "deny"
    for needed in ("HUMAN_DECISION", '"kind": "repair-cap"', "150 words", "root cause", "CC3-07"):
        assert needed in reason
    assert "record BLOCKED" not in reason


def test_reached_cap_is_recorded_once_however_often_it_is_hit(repo: Path) -> None:
    _reach_cap(repo)
    _run(_handoff(repo, "cc-implementer", "CLAIM: CC3-07\nagain"), repo)
    rows = [row for row in _ledger_rows(repo) if row["kind"] == "repair-cap"]
    assert [row["claim"] for row in rows] == ["CC3-07"]


def test_reached_cap_may_not_stop_blocked_without_asking(repo: Path) -> None:
    _reach_cap(repo)
    write_run_file(repo, "BLOCKED", blocker=BLOCKER)
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_cap_question_needs_no_contract_screen(repo: Path) -> None:
    _reach_cap(repo)
    write_run_file(repo, "HUMAN_DECISION", question=_cap_question())
    assert not _blocks_stop(_run(_event("stop", repo), repo))


def test_cap_question_keeps_the_word_cap(repo: Path) -> None:
    _reach_cap(repo)
    write_run_file(repo, "HUMAN_DECISION", question=_cap_question(text="word " * 151))
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_cap_kind_does_not_exempt_a_question_while_no_cap_is_reached(repo: Path) -> None:
    _start_run(repo, "HUMAN_DECISION", question=_cap_question())
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_answer_to_the_cap_question_grants_fresh_repair_rounds(repo: Path) -> None:
    _reach_cap(repo)
    write_run_file(repo, "HUMAN_DECISION", question=_cap_question())
    answer = _event("user_prompt", repo)
    answer["prompt"] = "A"
    _run(answer, repo)
    extends = [row for row in _ledger_rows(repo) if row["kind"] == "repair-extend"]
    assert [row["claim"] for row in extends] == ["CC3-07"]
    write_run_file(repo, "REPAIRING_PRODUCTION")
    decisions = [_decision(_run(_handoff(repo, "cc-implementer", "CLAIM: CC3-07\nfix"), repo))
                 for _ in range(4)]
    assert decisions == [None, None, None, "deny"]


def test_reached_cap_is_reported_on_resume(repo: Path) -> None:
    _reach_cap(repo)
    context = _output(_run(_event("session_start", repo), repo))["hookSpecificOutput"]
    assert "repair-cap" in context["additionalContext"] and "CC3-07" in context["additionalContext"]


def test_implementer_may_not_spawn_another_implementer(repo: Path) -> None:
    _start_run(repo, "IMPLEMENTING")
    nested = _handoff(repo, "cc-implementer", "CLAIM: CC3-07\nx", agent_type="cc-implementer")
    assert _decision(_run(nested, repo)) == "deny"


# --- Coordinator never codes; the implementer codes only through master-coder-ICAA -----------
# (§11.1; Appendix A as amended: only master-coder-ICAA codes in a run)


@pytest.mark.parametrize("skill", ["master-coder", "master-coder-ICAA"])
def test_coordinator_may_not_enter_a_coding_skill_during_a_run(repo: Path, skill: str) -> None:
    _start_run(repo, "IMPLEMENTING")
    assert _decision(_run(_event("pre_skill", repo, skill=skill), repo)) == "deny"


def test_implementer_may_enter_master_coder_icaa(repo: Path) -> None:
    _start_run(repo, "IMPLEMENTING")
    event = _event("pre_skill", repo, agent_type="cc-implementer", skill="master-coder-ICAA")
    assert _decision(_run(event, repo)) is None


def test_implementer_may_not_enter_plain_master_coder_during_a_run(repo: Path) -> None:
    _start_run(repo, "IMPLEMENTING")
    event = _event("pre_skill", repo, agent_type="cc-implementer", skill="master-coder")
    assert _decision(_run(event, repo)) == "deny"


def test_master_coder_is_not_gated_without_an_active_run(repo: Path) -> None:
    assert _decision(_run(_event("pre_skill", repo, skill="master-coder"), repo)) is None


# --- Competing upstream skills stay out of a run (§3.7, Appendix A) ---------------------------

COMPETING_SKILLS = ("systematic-debugging", "test-driven-development", "executing-plans",
                    "subagent-driven-development", "writing-plans", "using-superpowers")


@pytest.mark.parametrize("skill", COMPETING_SKILLS)
@pytest.mark.parametrize("agent_type", [None, "cc-diagnoser", "cc-implementer", "cc-proof-author"])
def test_competing_skill_is_denied_during_a_run(
    repo: Path, skill: str, agent_type: str | None
) -> None:
    _start_run(repo, "DIAGNOSING")
    event = _event("pre_skill", repo, agent_type=agent_type, skill=skill)
    assert _decision(_run(event, repo)) == "deny"


@pytest.mark.parametrize("skill", COMPETING_SKILLS)
def test_competing_skill_is_not_gated_without_an_active_run(repo: Path, skill: str) -> None:
    assert _decision(_run(_event("pre_skill", repo, skill=skill), repo)) is None


def test_diagnoser_may_enter_the_project_diagnosis_skill_during_a_run(repo: Path) -> None:
    _start_run(repo, "DIAGNOSING")
    event = _event("pre_skill", repo, agent_type="cc-diagnoser", skill="diagnose-failed-proof")
    assert _decision(_run(event, repo)) is None


# --- Expectation freeze and run files (§3.6, §11.1, §11.2) -------------------------------------


def _registered(root: Path) -> Path:
    _add_expectation(root, kind="claim", claim="CC3-07", command="pytest tests/test_a.py",
                     blobs="tests/test_a.py=abc")
    return root / "tests" / "test_a.py"


def test_implementer_may_not_edit_a_registered_proof_file(repo: Path) -> None:
    _start_run(repo, "REPAIRING_PRODUCTION")
    target = _registered(repo)
    event = _event("pre_edit_implementer", repo, agent_type="cc-implementer", file_path=str(target))
    assert _decision(_run(event, repo)) == "deny"


def test_proof_author_needs_a_recorded_approval_to_edit_a_registered_proof_file(repo: Path) -> None:
    _start_run(repo, "REPAIRING_VERIFIER")
    target = _registered(repo)
    event = _event("pre_edit_implementer", repo, agent_type="cc-proof-author", file_path=str(target))
    assert _decision(_run(event, repo)) == "deny"
    _seed_ledger(repo, {"ts": "t", "kind": "approval", "evidence": "tests/test_a.py", "writer": "human"})
    assert _decision(_run(event, repo)) is None


def test_coordinator_may_not_write_a_registered_proof_file(repo: Path) -> None:
    _start_run(repo, "REPAIRING_VERIFIER")
    target = _registered(repo)
    assert _decision(_run(_event("pre_write", repo, file_path=str(target)), repo)) == "deny"


def test_unregistered_files_are_not_frozen(repo: Path) -> None:
    _start_run(repo, "IMPLEMENTING")
    _registered(repo)
    event = _event("pre_edit_implementer", repo, agent_type="cc-implementer",
                   file_path=str(repo / "pkg" / "a.py"))
    assert _decision(_run(event, repo)) is None


def test_nobody_may_edit_the_verification_ledger(repo: Path) -> None:
    run_dir = _start_run(repo, "CONVERGING")
    _seed_ledger(repo)
    event = _event("pre_write", repo, file_path=str(run_dir / "ledger.tsv"), content="x")
    assert _decision(_run(event, repo)) == "deny"


# --- Project root of the session (Appendix A) -------------------------------------------------


def _linked_worktree(main: Path) -> Path:
    """A git worktree of `main` placed where the desktop app puts them, with main's run idle."""
    worktree = main / ".claude" / "worktrees" / "wt"
    _git(main, "worktree", "add", "-q", "-b", "wt", str(worktree))
    (main / ".code_commander").mkdir(exist_ok=True)
    (main / ".code_commander" / "current").write_text("", encoding="utf-8")
    return worktree


@pytest.mark.parametrize("subdir", ["", "pkg"])
def test_run_of_the_worktree_the_session_works_in_is_gated(repo: Path, subdir: str) -> None:
    worktree = _linked_worktree(repo)
    run_dir = _start_run(worktree, "CONVERGING")
    _seed_ledger(worktree)
    event = _event("pre_write", worktree / subdir,
                   file_path=str(run_dir / "ledger.tsv"), content="x")
    assert _decision(_run(event, repo)) == "deny"
    assert (run_dir / "last_event").is_file()


def test_session_outside_any_checkout_falls_back_to_the_project_dir(
        repo: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    assert not any((p / ".git").exists() for p in (outside, *outside.parents))
    run_dir = _start_run(repo, "CONVERGING")
    _seed_ledger(repo)
    event = _event("pre_write", outside, file_path=str(run_dir / "ledger.tsv"), content="x")
    assert _decision(_run(event, repo)) == "deny"


def test_expectation_log_accepts_appends_only(repo: Path) -> None:
    run_dir = _start_run(repo, "AUTHORING_PROOF")
    path = run_dir / "expectations.tsv"
    current = path.read_text(encoding="utf-8")
    append = _event("pre_write", repo, file_path=str(path), content=current + "row\n")
    rewrite = _event("pre_write", repo, file_path=str(path), content="ts\tother\n")
    edit = _event("pre_edit_implementer", repo, file_path=str(path))
    assert _decision(_run(append, repo)) is None
    assert _decision(_run(rewrite, repo)) == "deny"
    assert _decision(_run(edit, repo)) == "deny"


def test_expectation_log_append_is_judged_on_the_utf8_text_claude_code_sent(repo: Path) -> None:
    """Claude Code sends UTF-8; a non-UTF-8 locale code page must not mangle non-ASCII rows."""
    run_dir = _start_run(repo, "AUTHORING_PROOF")
    _add_expectation(repo, kind="proof", claim="CONTRACT §3.6", command="pytest tests/test_a.py")
    current = (run_dir / "expectations.tsv").read_text(encoding="utf-8")
    path = str(run_dir / "expectations.tsv")
    append = _event("pre_write", repo, file_path=path, content=current + "row §\n")
    altered = current.replace("§3.6", "§3.7") + "row\n"
    alter = _event("pre_write", repo, file_path=path, content=altered)
    environment = {key: value for key, value in os.environ.items()
                   if key not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    environment.update(CLAUDE_PROJECT_DIR=str(repo), PYTHONUTF8="0")

    def decision(event: dict) -> str | None:
        result = subprocess.run(
            [sys.executable, "-m", "tools.code_commander.claude_hook"],
            cwd=HOOKS, input=json.dumps(event, ensure_ascii=False).encode("utf-8"),
            env=environment, check=False, capture_output=True,
        )
        assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
        output = json.loads(result.stdout) if result.stdout.strip() else {}
        return output.get("hookSpecificOutput", {}).get("permissionDecision")

    assert decision(append) is None
    assert decision(alter) == "deny"


# --- Human approval recording (§11.1)---------------------------------------------------------


def _question(**fields) -> dict:
    question = {"text": "Edit tests/test_a.py? A) yes B) no", "approve_option": "A",
                "approval_files": ["tests/test_a.py"],
                "screen": "UNRESOLVED: no clause covers editing tests/test_a.py"}
    question.update(fields)
    return question


# --- Contract screen before a human question (CC3-18, CC3-26) --------------------------------


def test_screened_concise_question_lets_the_session_stop(repo: Path) -> None:
    _start_run(repo, "HUMAN_DECISION", question=_question())
    assert not _blocks_stop(_run(_event("stop", repo), repo))


def test_grouped_question_with_every_issue_screened_open_lets_the_session_stop(repo: Path) -> None:
    screen = ["UNRESOLVED: issue one", "CONFLICT §2.1 §4.3: issue two"]
    _start_run(repo, "HUMAN_DECISION", question=_question(screen=screen))
    assert not _blocks_stop(_run(_event("stop", repo), repo))


@pytest.mark.parametrize("question", [
    None,
    _question(screen=None),
    _question(screen=""),
    _question(screen="RESOLVED §3.2: the contract already says to edit it"),
    _question(screen=["UNRESOLVED: issue one", "RESOLVED §4: issue two"]),
    _question(screen=[]),
])
def test_question_without_an_open_contract_screen_is_blocked(repo: Path, question) -> None:
    _start_run(repo, "HUMAN_DECISION", question=question)
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_question_over_150_words_is_blocked(repo: Path) -> None:
    _start_run(repo, "HUMAN_DECISION", question=_question(text=" ".join(["word"] * 151)))
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_question_of_exactly_150_words_lets_the_session_stop(repo: Path) -> None:
    _start_run(repo, "HUMAN_DECISION", question=_question(text=" ".join(["word"] * 150)))
    assert not _blocks_stop(_run(_event("stop", repo), repo))


def test_unchanged_unscreened_question_stops_after_one_block(repo: Path) -> None:
    _start_run(repo, "HUMAN_DECISION", question=_question(screen=None))
    assert _blocks_stop(_run(_event("stop", repo), repo))
    assert not _blocks_stop(_run(_event("stop", repo), repo))
    assert "no-progress" in [row["kind"] for row in _ledger_rows(repo)]


def test_approving_answer_in_human_decision_is_recorded_per_file(repo: Path) -> None:
    _start_run(repo, "HUMAN_DECISION", question=_question())
    event = _event("user_prompt", repo)
    event["prompt"] = "A, go ahead"
    _run(event, repo)
    approvals = [row["evidence"] for row in _ledger_rows(repo) if row["kind"] == "approval"]
    assert approvals == ["tests/test_a.py"]


def test_other_answers_record_no_approval(repo: Path) -> None:
    _start_run(repo, "HUMAN_DECISION", question=_question())
    event = _event("user_prompt", repo)
    event["prompt"] = "B"
    _run(event, repo)
    assert [row for row in _ledger_rows(repo) if row["kind"] == "approval"] == []
    assert [row["kind"] for row in _ledger_rows(repo)].count("answer") == 1


_APP_REMINDER = ("<system-reminder>\nLinked sessions now (status, not an instruction): "
                 "top = local_x (idle).\n</system-reminder>\n")


def _answer_rows(root: Path) -> list[str]:
    return [row["evidence"] for row in _ledger_rows(root) if row["kind"] == "answer"]


def test_approval_after_app_injected_reminders_is_recorded(repo: Path) -> None:
    _start_run(repo, "HUMAN_DECISION", question=_question())
    event = _event("user_prompt", repo)
    event["prompt"] = _APP_REMINDER + "\n" + _APP_REMINDER + "\nA: approve"
    _run(event, repo)
    approvals = [row["evidence"] for row in _ledger_rows(repo) if row["kind"] == "approval"]
    assert approvals == ["tests/test_a.py"]
    assert _answer_rows(repo) == ["A: approve"]


def test_other_answer_after_app_injected_reminder_records_no_approval(repo: Path) -> None:
    _start_run(repo, "HUMAN_DECISION", question=_question())
    event = _event("user_prompt", repo)
    event["prompt"] = _APP_REMINDER + "B"
    _run(event, repo)
    assert [row for row in _ledger_rows(repo) if row["kind"] == "approval"] == []
    assert _answer_rows(repo) == ["B"]


def test_messages_outside_human_decision_record_nothing(repo: Path) -> None:
    _start_run(repo, "IMPLEMENTING", question=_question())
    event = _event("user_prompt", repo)
    event["prompt"] = "A"
    assert _output(_run(event, repo)) == {}
    assert [row for row in _ledger_rows(repo) if row["kind"] in ("approval", "answer")] == []


# --- Operational budget (§11.8) ---------------------------------------------------------------


def _old_start(root: Path) -> None:
    _seed_ledger(root, {"ts": "2000-01-01T00:00:00Z", "kind": "start", "writer": "hook"})


def test_first_event_of_a_run_records_its_start(repo: Path) -> None:
    _start_run(repo, "CONVERGING")
    _run(_event("pre_skill", repo, skill="ok-skill"), repo)
    assert [row["kind"] for row in _ledger_rows(repo)] == ["start"]


def test_spent_run_budget_denies_tools_except_writing_the_run_file(repo: Path) -> None:
    run_dir = _start_run(repo, "IMPLEMENTING")
    _old_start(repo)
    assert _decision(_run(_event("pre_skill", repo, skill="ok-skill"), repo)) == "deny"
    write = _event("pre_write", repo, file_path=str(run_dir / "run.json"), content="{}")
    read = _event("pre_write", repo, file_path=str(run_dir / "run.json"))
    read["tool_name"] = "Read"
    read["tool_input"] = {"file_path": str(run_dir / "run.json")}
    other_read = copy.deepcopy(read)
    other_read["tool_input"] = {"file_path": str(repo / "pkg" / "a.py")}
    assert _decision(_run(write, repo)) is None
    assert _decision(_run(read, repo)) is None
    assert _decision(_run(other_read, repo)) == "deny"
    assert [row["kind"] for row in _ledger_rows(repo)].count("budget-stop") == 1


# A spent budget pauses the run and asks the Architect; it never ends the run for good
# (a design decision taken after the contract).


def _budget_question(**fields) -> dict:
    question = {"kind": "budget", "text": "The run used its time on repeated repairs of one "
                "claim. A) continue with a new budget B) stop", "approve_option": "A",
                "approval_files": []}
    question.update(fields)
    return question


def _spend_budget(root: Path) -> None:
    _old_start(root)
    _run(_event("pre_skill", root, skill="ok-skill"), root)


def test_spent_budget_tells_the_session_to_ask_the_architect(repo: Path) -> None:
    _start_run(repo, "IMPLEMENTING")
    _old_start(repo)
    result = _output(_run(_event("pre_skill", repo, skill="ok-skill"), repo))
    reason = result["hookSpecificOutput"]["permissionDecisionReason"]
    assert result["hookSpecificOutput"]["permissionDecision"] == "deny"
    for needed in ("HUMAN_DECISION", '"kind": "budget"', "150 words", "root cause"):
        assert needed in reason


@pytest.mark.parametrize("phase", ["IMPLEMENTING", "BLOCKED"])
def test_spent_budget_may_not_stop_without_asking(repo: Path, phase: str) -> None:
    _start_run(repo, "IMPLEMENTING")
    _spend_budget(repo)
    write_run_file(repo, phase)
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_budget_question_needs_no_contract_screen(repo: Path) -> None:
    _start_run(repo, "IMPLEMENTING")
    _spend_budget(repo)
    write_run_file(repo, "HUMAN_DECISION", question=_budget_question())
    assert not _blocks_stop(_run(_event("stop", repo), repo))


def test_budget_question_keeps_the_word_cap(repo: Path) -> None:
    _start_run(repo, "IMPLEMENTING")
    _spend_budget(repo)
    write_run_file(repo, "HUMAN_DECISION", question=_budget_question(text="word " * 151))
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_budget_kind_does_not_exempt_a_question_while_the_budget_remains(repo: Path) -> None:
    _start_run(repo, "HUMAN_DECISION", question=_budget_question())
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_answer_to_the_budget_question_resumes_the_run(repo: Path) -> None:
    _start_run(repo, "IMPLEMENTING")
    _spend_budget(repo)
    write_run_file(repo, "HUMAN_DECISION", question=_budget_question())
    answer = _event("user_prompt", repo)
    answer["prompt"] = "A"
    _run(answer, repo)
    assert [row["kind"] for row in _ledger_rows(repo)].count("budget-extend") == 1
    write_run_file(repo, "IMPLEMENTING")
    assert _decision(_run(_event("pre_skill", repo, skill="ok-skill"), repo)) is None
    assert _blocks_stop(_run(_event("stop", repo), repo))


def test_paused_budget_is_reported_on_resume(repo: Path) -> None:
    _start_run(repo, "IMPLEMENTING")
    _spend_budget(repo)
    output = _output(_run(_event("session_start", repo), repo))
    context = output["hookSpecificOutput"]["additionalContext"]
    assert "HUMAN_DECISION" in context and "budget" in context


def test_budget_minutes_are_configurable(repo: Path) -> None:
    _start_run(repo, "IMPLEMENTING")
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 120))
    _seed_ledger(repo, {"ts": stamp, "kind": "start", "writer": "hook"})
    event = _event("pre_skill", repo, skill="ok-skill")
    assert _decision(_run(event, repo, CODE_COMMANDER_RUN_MINUTES="60")) is None
    assert _decision(_run(event, repo, CODE_COMMANDER_RUN_MINUTES="1")) == "deny"


# The budget counts active time only: a gap of more than 15 minutes between hook events is
# idle (waiting for the human, a night, a long command) and is not counted
# (a design decision taken after the contract).


def _started_minutes_ago(root: Path, minutes: float) -> None:
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - minutes * 60))
    _seed_ledger(root, {"ts": stamp, "kind": "start", "writer": "hook"})


def _last_event_minutes_ago(root: Path, minutes: float) -> None:
    marker = _run_dir(root) / "last_event"
    marker.write_text("", encoding="utf-8")
    moment = time.time() - minutes * 60
    os.utime(marker, (moment, moment))


@pytest.mark.parametrize("gap_minutes, decision", [(16, None), (14, "deny")])
def test_only_gaps_over_fifteen_minutes_are_idle(repo: Path, gap_minutes: int, decision) -> None:
    _start_run(repo, "IMPLEMENTING")
    _started_minutes_ago(repo, 70)
    _last_event_minutes_ago(repo, gap_minutes)
    event = _event("pre_skill", repo, skill="ok-skill")
    assert _decision(_run(event, repo, CODE_COMMANDER_RUN_MINUTES="60")) == decision


def test_idle_gap_is_recorded_once_in_the_ledger(repo: Path) -> None:
    _start_run(repo, "IMPLEMENTING")
    _started_minutes_ago(repo, 120)
    _last_event_minutes_ago(repo, 100)
    event = _event("pre_skill", repo, skill="ok-skill")
    assert _decision(_run(event, repo, CODE_COMMANDER_RUN_MINUTES="60")) is None
    assert _decision(_run(event, repo, CODE_COMMANDER_RUN_MINUTES="60")) is None
    idle = [row for row in _ledger_rows(repo) if row["kind"] == "idle"]
    assert len(idle) == 1 and 5900 <= int(idle[0]["evidence"]) <= 6100


def test_idle_gaps_add_up_across_waits(repo: Path) -> None:
    _start_run(repo, "IMPLEMENTING")
    stamp =time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 120 * 60))
    _seed_ledger(repo, {"ts": stamp, "kind": "start", "writer": "hook"},
                 {"ts": stamp, "kind": "idle", "evidence": "3000", "writer": "hook"})
    _last_event_minutes_ago(repo, 30)
    event = _event("pre_skill", repo, skill="ok-skill")
    # 120 minutes elapsed - 50 earlier idle - 30 now idle = 40 active.
    assert _decision(_run(event, repo, CODE_COMMANDER_RUN_MINUTES="45")) is None
    assert _decision(_run(event, repo, CODE_COMMANDER_RUN_MINUTES="35")) == "deny"


# --- Compaction re-injection (§11.2) ----------------------------------------------------------


def test_session_start_reinjects_the_run_phase_and_blocker(repo: Path) -> None:
    _start_run(repo, "DIAGNOSING", blocker="proof env down")
    event = _event("session_start", repo)
    event["source"] = "compact"
    context = _output(_run(event, repo))["hookSpecificOutput"]["additionalContext"]
    assert "DIAGNOSING" in context and "proof env down" in context
    assert CONTRACT_NAME in context


def test_session_start_without_a_run_is_silent(repo: Path) -> None:
    assert _output(_run(_event("session_start", repo), repo)) == {}


def test_malformed_event_fails_open_with_an_explicit_anomaly(repo: Path) -> None:
    result = _run("not json", repo)
    assert result.returncode == 1
    assert "CODE_COMMANDER_HOOK_ANOMALY" in result.stderr


# --- Installation drift (Appendix A) -----------------------------------------------------------


def _frontmatter(path: Path) -> str:
    return path.read_text(encoding="utf-8").split("---", 2)[1]


def _tools(path: Path) -> set[str]:
    line = next(item for item in _frontmatter(path).splitlines() if item.startswith("tools:"))
    return {tool.strip() for tool in line.split(":", 1)[1].split(",")}


def test_code_commander_skill_cites_the_contract_directly_and_is_not_forked() -> None:
    skill = REPO / "skills" / "code-commander" / "SKILL.md"
    text = skill.read_text(encoding="utf-8")
    assert CONTRACT_NAME in text
    assert ".cursor/skills" not in text
    assert "context: fork" not in _frontmatter(skill)


def test_completion_auditor_cannot_write_or_spawn_agents() -> None:
    tools = _tools(REPO / "agents" / "cc-completion-auditor.md")
    assert tools == {"Read", "Grep", "Glob", "Bash"}


def test_diagnoser_cannot_edit_files() -> None:
    tools = _tools(REPO / "agents" / "cc-diagnoser.md")
    assert not tools & {"Edit", "Write", "MultiEdit", "NotebookEdit", "Agent"}


def test_implementer_enters_master_coder_icaa_through_the_skill_tool() -> None:
    agent = REPO / "agents" / "cc-implementer.md"
    assert "Skill" in _tools(agent)
    assert "skills:" not in _frontmatter(agent)
    assert "skill `master-coder-ICAA`" in agent.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "skill, notice",
    [
        ("diagnose-failed-proof", "Jesse Vincent"),
        ("maintain-verification", "Lauren Tan"),
        ("create-verification", "Lauren Tan"),
    ],
)
def test_copied_upstream_skills_keep_their_mit_notice(skill: str, notice: str) -> None:
    folder = REPO / "skills" / skill
    text = "".join(path.read_text(encoding="utf-8") for path in folder.glob("*.md"))
    assert "MIT" in text and notice in text


def test_diagnosis_skill_omits_the_repair_phase() -> None:
    text = (REPO / "skills" / "diagnose-failed-proof" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    assert "### Phase 1" in text and "### Phase 3" in text
    assert "### Phase 4" not in text


def _install_module():
    spec = importlib.util.spec_from_file_location("code_army_install", REPO / "install.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its dataclasses look their module up while being defined
    spec.loader.exec_module(module)
    return module


def test_installed_settings_wire_the_code_commander_hook(tmp_path: Path) -> None:
    install = _install_module()
    values = install.placeholders(tmp_path / ".claude", sys.executable, False)
    block = install.hooks_block(values, False)

    def wired(event: str) -> bool:
        return any('global_hooks.py\\" code-commander' in json.dumps(entry)
                   for entry in block.get(event, []))

    for event in ("Stop", "SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse"):
        assert wired(event), event


def test_state_key_never_covers_the_run_directory_even_when_not_git_ignored(repo: Path) -> None:
    (repo / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    first = _state_key(repo)
    (repo / ".code_commander" / "runs" / "x").mkdir(parents=True)
    (repo / ".code_commander" / "runs" / "x" / "ledger.tsv").write_text("x", encoding="utf-8")
    assert _state_key(repo) == first
    (repo / "pkg" / "a.py").write_text("VALUE = 2\n", encoding="utf-8")
    assert _state_key(repo) != first


def test_complete_in_an_unignored_run_directory_is_accepted(repo: Path) -> None:
    (repo / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    _start_run(repo, "COMPLETE")
    key = _state_key(repo)
    _seed_ledger(repo, {"ts": "t", "kind": "verdict", "claim": "all", "state_key": key,
                        "verdict": "ACCEPTED"})
    assert not _blocks_stop(_run(_event("stop", repo), repo))
    assert [row["kind"] for row in _ledger_rows(repo)][-1] == "closed"


def test_unaccepted_complete_with_an_unchanged_run_file_stops_after_one_block(repo: Path) -> None:
    _start_run(repo, "COMPLETE")
    assert _blocks_stop(_run(_event("stop", repo), repo))
    assert not _blocks_stop(_run(_event("stop", repo), repo))
    kinds = [row["kind"] for row in _ledger_rows(repo)]
    assert "no-progress" in kinds and "closed" not in kinds


def test_session_start_names_the_contract_the_run_recorded(repo: Path, tmp_path: Path) -> None:
    contract = tmp_path / "elsewhere" / "CODE_COMMANDER_CONTRACT_V3.2.md"
    contract.parent.mkdir()
    contract.write_text("# contract\n", encoding="utf-8")
    _start_run(repo, "CONVERGING", cc_contract=str(contract))
    context = _output(_run(_event("session_start", repo), repo))["hookSpecificOutput"]["additionalContext"]
    assert contract.as_posix() in context


def test_session_start_falls_back_to_the_installed_contract(repo: Path) -> None:
    _start_run(repo, "CONVERGING", cc_contract=str(repo / "missing.md"))
    context = _output(_run(_event("session_start", repo), repo))["hookSpecificOutput"]["additionalContext"]
    expected = (REPO / "skills" / "code-commander" / "references" / CONTRACT_NAME).as_posix()
    assert expected in context and ".specs" not in context


def test_first_tool_call_of_a_run_creates_the_ledger_with_its_start_row(repo: Path) -> None:
    run_dir = _start_run(repo, "CONVERGING")
    assert not (run_dir / "ledger.tsv").exists()
    _run(_event("pre_skill", repo, skill="ok-skill"), repo)
    lines = (run_dir / "ledger.tsv").read_text(encoding="utf-8").splitlines()
    assert lines[0] == LEDGER_HEADER.strip()
    assert lines[1].split("\t")[1] == "start"
