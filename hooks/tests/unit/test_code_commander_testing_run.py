"""The Architect's stop, the testing skills' records and the test-writing and test-running gates.

INTENT: Discriminate, through the hook's real entry point, the rules that end a run only on the
    Architect's stop, pause it on a testing skill's BLOCKED, bind `report.json` to the ledger,
    keep the coordinator and the implementer out of the skills' run folders and away from the
    tests, make the implementer test only through its own checkpoint run, keep a fallback run
    off `execute-testing-forces`, let only the pair use `systematic-debugging`, and probe the
    skills' required changes before a testing-skills run starts.
OWNS: Behavioural checks of those rules.
INPUTS: `code_commander_hook_harness` (captured event envelopes, scratch repository); stand-in
    skill CLIs at the skills' paths, which print a capabilities answer (the external boundary).
OUTPUTS: Pass/fail per behaviour.
EXCLUDES: The repair cycle and the handoff gates (`test_code_commander_repair_ladder`); the
    skills themselves.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §10 rows "Terminal stop", "Mutation report
    record", "Test-change route", "Checkpoint isolation", "Fallback scope", "Required skill
    changes probe"; §1.3; §3.6.1; §3.6.2; §3.6.3; §11.7; CC3-31, CC3-37, CC3-38, CC3-40;
    Appendix A rows "Test writing and running", "Competing user-level skills".
"""

from __future__ import annotations

import copy
import functools
import hashlib
import json
from pathlib import Path

import pytest
from code_commander_hook_harness import (
    CAPABILITIES,
    LT_RUN,
    PTM_RUN,
    answer,
    bash,
    blocks_stop,
    decision,
    deploy_done,
    evaluator,
    event,
    kinds,
    lean_run,
    make_repo,
    output,
    post_bash,
    run_hook,
    spawn,
    stand_in_cli,
    stand_in_skills,
    start_run,
    stop_event,
    write_run_file,
)

PTM_CC = f"python {PTM_RUN} --run .proving_tests/cc"
BLOCKER = "The proof environment is down, so no claim can be proved; restart the database."
@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return make_repo(tmp_path)


def _question(**fields) -> dict:
    question = {"kind": "spec-gap", "text": "Which limit applies? A) 5 B) 10 C) stop",
                "approve_option": "A", "stop_option": "C", "approval_files": []}
    question.update(fields)
    return question


def _deployed(root: Path) -> None:
    start_run(root, "AUTHORING_PROOF")
    deploy_done(root)
    write_run_file(root, "IMPLEMENTING")


def _approve_fallback(root: Path) -> None:
    write_run_file(root, "HUMAN_DECISION", question=_question(kind="fallback"))
    run_hook(answer(root, "A"), root)
    write_run_file(root, "CONVERGING")


def _proving_run(root: Path, phase: str, run_id: str = "cc") -> Path:
    folder = root / ".proving_tests" / run_id
    folder.mkdir(parents=True, exist_ok=True)
    (root / ".proving_tests" / "current").write_text(run_id, encoding="utf-8")
    (folder / "state.json").write_text(json.dumps({"run_id": run_id, "phase": phase}),
                                       encoding="utf-8")
    if phase == "DONE":
        (folder / "report.json").write_text('{"verdict": "PASS"}', encoding="utf-8")
    return folder


# --- Terminal stop (§1.3, CC3-38) ------------------------------------------------------------


@pytest.mark.parametrize("phase", ["IMPLEMENTING", "REPAIRING_PRODUCTION", "BLOCKED"])
@pytest.mark.parametrize("text", ["STOP", "stop", "  Stop \n"])
def test_the_architects_stop_is_recorded_in_any_phase(repo: Path, phase: str, text: str) -> None:
    start_run(repo, phase)
    run_hook(answer(repo, text), repo)
    assert [row["writer"] for row in kinds(repo, "stop")] == ["human"]


def test_the_open_questions_stop_letter_stops_and_other_replies_do_not(repo: Path) -> None:
    start_run(repo, "HUMAN_DECISION", question=_question())
    for text in ("stop the parser change", "A", "B"):
        run_hook(answer(repo, text), repo)
    assert kinds(repo, "stop") == []
    run_hook(answer(repo, "c"), repo)
    assert len(kinds(repo, "stop")) == 1


def test_a_stop_letter_outside_an_open_question_is_no_stop(repo: Path) -> None:
    start_run(repo, "IMPLEMENTING", question=_question())
    run_hook(answer(repo, "C"), repo)
    assert kinds(repo, "stop") == []
    run_hook(answer(repo, "STOP"), repo)
    assert len(kinds(repo, "stop")) == 1


def test_a_stopped_run_is_never_gated_or_resumed(repo: Path) -> None:
    start_run(repo, "IMPLEMENTING")
    run_hook(answer(repo, "STOP"), repo)
    write_run_file(repo, "STOPPED")
    assert not blocks_stop(run_hook(stop_event(repo), repo))
    implementer = spawn(repo, "cc-implementer", "TEST: T1\nbuild")
    assert decision(run_hook(implementer, repo)) is None
    context = output(run_hook(event("session_start", repo), repo))["hookSpecificOutput"]
    assert "STOPPED" in context["additionalContext"]
    assert "Re-read the run file" not in context["additionalContext"]


def test_a_stopped_run_keeps_its_hook_owned_files_gated(repo: Path) -> None:
    start_run(repo, "IMPLEMENTING")
    run_hook(answer(repo, "STOP"), repo)
    ledger = repo / ".code_commander" / "runs" / "run-1" / "ledger.tsv"
    forged = ledger.read_text(encoding="utf-8").replace("\tstop\t", "\tnote\t")
    write = event("pre_write", repo, file_path=str(ledger), content=forged)
    assert decision(run_hook(write, repo)) == "deny"
    other = event("pre_write", repo, file_path=str(repo / "notes.md"), content="x")
    assert decision(run_hook(other, repo)) is None
    read = event("pre_write", repo, file_path=str(ledger))
    read["tool_name"], read["tool_input"] = "Read", {"file_path": str(ledger)}
    assert decision(run_hook(read, repo)) is None


def test_stopped_without_the_architects_stop_may_not_end_the_session(repo: Path) -> None:
    start_run(repo, "STOPPED")
    assert blocks_stop(run_hook(stop_event(repo), repo))
    write_run_file(repo, "STOPPED", blocker="The Architect stopped the run.")
    run_hook(answer(repo, "STOP"), repo)
    assert not blocks_stop(run_hook(stop_event(repo), repo))


# --- A testing skill's BLOCKED pauses the run (§3.6.1) ---------------------------------------


def test_a_skill_blocked_pauses_in_human_decision_until_answered(repo: Path) -> None:
    start_run(repo, "AUTHORING_PROOF")
    lean_run(repo, "BLOCKED")
    run_hook(post_bash(repo, f"python {LT_RUN} advance"), repo)
    assert [row["claim"] for row in kinds(repo, "skill-blocked")] == [".lean_tests/cc"]
    write_run_file(repo, "BLOCKED", blocker=BLOCKER)
    assert blocks_stop(run_hook(stop_event(repo), repo))
    text = "The deploy skill refused: the spec names no limit. Recommend 5. A) 5 B) 10 C) stop"
    for kind, blocker, blocks in (("spec-gap", "Still blocked on the limit.", True),
                                  ("skill-blocked", "Blocked on the database.", False)):
        write_run_file(repo, "HUMAN_DECISION", question=_question(kind=kind, text=text))
        run_hook(answer(repo, "A"), repo)
        write_run_file(repo, "BLOCKED", blocker=blocker)
        assert blocks_stop(run_hook(stop_event(repo), repo)) is blocks


def test_an_implementers_skill_command_records_no_block(repo: Path) -> None:
    start_run(repo, "AUTHORING_PROOF")
    lean_run(repo, "BLOCKED")
    run_hook(post_bash(repo, f"python {LT_RUN} advance", agent_type="cc-implementer"), repo)
    assert kinds(repo, "skill-blocked") == []
    run_hook(post_bash(repo, f"python {LT_RUN} advance"), repo)
    assert len(kinds(repo, "skill-blocked")) == 1


# --- Mutation report record (§11.7, CC3-35) ---------------------------------------------------


def test_report_digest_is_recorded_on_the_coordinators_advance_at_done(repo: Path) -> None:
    start_run(repo, "VERIFYING")
    folder = _proving_run(repo, "DONE")
    run_hook(post_bash(repo, f"python {PTM_RUN} advance", exit_code=1), repo)
    run_hook(post_bash(repo, f"python {PTM_RUN} advance", agent_type="cc-implementer"), repo)
    assert kinds(repo, "report-digest") == []
    run_hook(post_bash(repo, f"python {PTM_RUN} advance"), repo)
    digest = hashlib.sha256((folder / "report.json").read_bytes()).hexdigest()
    assert [row["evidence"] for row in kinds(repo, "report-digest")] == [digest]


def test_no_report_digest_before_done(repo: Path) -> None:
    start_run(repo, "VERIFYING")
    _proving_run(repo, "MUTATE")
    (repo / ".proving_tests" / "cc" / "report.json").write_text("{}", encoding="utf-8")
    run_hook(post_bash(repo, f"python {PTM_RUN} advance"), repo)
    assert kinds(repo, "report-digest") == []
    _proving_run(repo, "DONE")
    run_hook(post_bash(repo, f"python {PTM_RUN} advance"), repo)
    assert len(kinds(repo, "report-digest")) == 1


# --- Skill folders and tests are the skills' own (§11.1, §11.7) -------------------------------


@pytest.mark.parametrize("agent_type", [None, "cc-implementer"])
@pytest.mark.parametrize("folder", [".lean_tests/cc/state.json", ".proving_tests/cc/report.json"])
def test_the_coordinator_and_the_implementer_never_write_into_a_skill_folder(
        repo: Path, agent_type: str | None, folder: str) -> None:
    start_run(repo, "IMPLEMENTING")
    write = event("pre_write", repo, agent_type=agent_type, file_path=str(repo / folder),
                  content="{}")
    assert decision(run_hook(write, repo)) == "deny"
    production = event("pre_write", repo, agent_type="cc-implementer",
                       file_path=str(repo / "pkg" / "b.py"), content="X = 1\n")
    assert decision(run_hook(production, repo)) is None


@pytest.mark.parametrize("path", ["tests/test_new.py", "tests/unit/test_more.py",
                                  "pkg/conftest.py"])
def test_the_implementer_never_adds_or_edits_a_test(repo: Path, path: str) -> None:
    start_run(repo, "IMPLEMENTING")
    write = event("pre_write", repo, agent_type="cc-implementer", file_path=str(repo / path),
                  content="def test_x():\n    pass\n")
    assert decision(run_hook(write, repo)) == "deny"


def test_only_the_deploy_author_edits_a_deploy_registered_test(repo: Path) -> None:
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    target = str(repo / "tests" / "test_t1.py")
    for agent_type in (None, "cc-proof-author"):
        edit = event("pre_edit_implementer", repo, agent_type=agent_type, file_path=target)
        assert decision(run_hook(edit, repo)) == "deny"
    author = event("pre_edit_implementer", repo, agent_type="lt-author", file_path=target)
    assert decision(run_hook(author, repo)) == "deny"  # outside a step that writes tests
    lean_run(repo, "REPAIR")
    assert decision(run_hook(author, repo)) is None


# --- The implementer tests only through its own checkpoint run (CC3-31, CC3-40) --------------


@pytest.mark.parametrize("command", ["python -m pytest tests", "pytest -q",
                                     "cd x && python -m pytest", f"python {LT_RUN} init"])
def test_the_implementer_runs_no_test_outside_execute_testing_forces(
        repo: Path, command: str) -> None:
    start_run(repo, "IMPLEMENTING")
    assert decision(run_hook(bash(repo, command, agent_type="cc-implementer"), repo)) == "deny"


def test_a_checkpoint_run_names_its_own_run_folder(repo: Path) -> None:
    start_run(repo, "IMPLEMENTING")
    coordinator = f"python {PTM_RUN} init cc --contract c.json --built-pieces"
    assert decision(run_hook(bash(repo, coordinator), repo)) is None
    for command in (f"python {PTM_RUN} green-check T1",
                    f"python {PTM_RUN} --run .proving_tests/cc green-check T1",
                    f"python {PTM_RUN} init cc --contract c.json --checkpoint-run"):
        assert decision(run_hook(bash(repo, command, agent_type="cc-implementer"), repo)) == "deny"
    for command in (f"python {PTM_RUN} init impl-1 --contract c.json --checkpoint-run",
                    f"python {PTM_RUN} --run .proving_tests/impl-1 green-check T1"):
        assert decision(run_hook(bash(repo, command, agent_type="cc-implementer"), repo)) is None
    other = bash(repo, "git diff --stat", agent_type="cc-implementer")
    assert decision(run_hook(other, repo)) is None


def test_a_fallback_run_never_runs_execute_testing_forces(repo: Path) -> None:
    start_run(repo, "CONVERGING")
    _approve_fallback(repo)
    assert decision(run_hook(bash(repo, f"python {PTM_RUN} status"), repo)) == "deny"
    assert decision(run_hook(bash(repo, "python -m pytest tests"), repo)) is None


# --- Only the pair may use systematic-debugging (§4.3, Appendix A) ---------------------------


@pytest.mark.parametrize("agent_type, allowed", [
    ("cc-pair-evaluator", True), ("cc-pair-auditor", True), (None, False),
    ("cc-implementer", False), ("cc-diagnoser", False)])
def test_only_the_pair_may_enter_systematic_debugging(
        repo: Path, agent_type: str | None, allowed: bool) -> None:
    start_run(repo, "REPAIRING_PRODUCTION")
    skill = event("pre_skill", repo, agent_type=agent_type, skill="systematic-debugging")
    assert decision(run_hook(skill, repo)) == (None if allowed else "deny")
    other = event("pre_skill", repo, agent_type=agent_type, skill="test-driven-development")
    assert decision(run_hook(other, repo)) == "deny"


# --- Required skill changes probe (§3.6.3, CC3-37) ---------------------------------------------


def _init(root: Path) -> str | None:
    return decision(run_hook(bash(root, f"python {LT_RUN} init cc --spec spec.md"), root))


def test_the_probe_passes_on_the_skills_captured_answers(repo: Path) -> None:
    start_run(repo, "AUTHORING_PROOF")
    stand_in_skills(repo)
    assert _init(repo) is None
    assert _init(repo) is None
    assert [row["verdict"] for row in kinds(repo, "probe")] == ["PASS"]


@pytest.mark.parametrize("cli, path, value, missing", [
    ("lt_run", ("kept_stubs",), False, "kept-stubs"),
    ("lt_run", ("scoped_deploy", "options"), ["--scope"], "scoped-deploy-run"),
    ("lt_run", ("repair_one_test", "contract_entry_write"), False, "repair-one-test-entry-write"),
    ("lt_run", ("repair_one_test", "checks"), ["kept_stub_red"], "repair-one-test"),
    ("ptm_run", ("built_pieces", "resume_on_changed_contract"), None, "resume-on-changed-contract"),
    ("ptm_run", ("resume", "round_8_reply_option"), None, "resume-round-8-reply"),
    ("ptm_run", ("checkpoint_run", "counts_builder_returns"), True, "checkpoint-run"),
    ("ptm_run", ("per_test_limits", "test_fix_rounds"), "capped",
     "per-test-caps-never-end-cycle"),
    ("ptm_run", ("per_test_limits",), {}, "per-test-caps-never-end-cycle"),
    ("ptm_run", ("fix_route",), "ptm_run.py fix", "fix-routes-to-repair-one-test"),
    ("ptm_run", ("subprocess_lines", "startup_hook"), None, "subprocess-line-counting")])
def test_the_probe_blocks_a_run_whose_skills_lack_a_change(
        repo: Path, cli: str, path: tuple[str, ...], value: object, missing: str) -> None:
    start_run(repo, "AUTHORING_PROOF")
    stand_in_skills(repo)
    answer = copy.deepcopy(CAPABILITIES[cli])
    functools.reduce(lambda node, key: node[key], path[:-1], answer)[path[-1]] = value
    stand_in_cli(repo, LT_RUN if cli == "lt_run" else PTM_RUN, answer)
    result = run_hook(bash(repo, f"python {LT_RUN} init cc --spec spec.md"), repo)
    assert decision(result) == "deny"
    assert missing in output(result)["hookSpecificOutput"]["permissionDecisionReason"]
    assert [(row["verdict"], row["evidence"]) for row in kinds(repo, "probe")] == [
        ("FAIL", missing)]


@pytest.mark.parametrize("trouble", ["absent", "non-zero", "not json"])
def test_the_probe_fails_closed(repo: Path, trouble: str) -> None:
    start_run(repo, "AUTHORING_PROOF")
    stand_in_skills(repo)
    if trouble == "absent":
        (repo / PTM_RUN).unlink()
    else:
        stand_in_cli(repo, PTM_RUN, CAPABILITIES["ptm_run"] if trouble == "non-zero" else None,
                     exit_code=2 if trouble == "non-zero" else 0)
    assert _init(repo) == "deny"
    assert [row["verdict"] for row in kinds(repo, "probe")] == ["FAIL"]


def test_a_skill_command_outside_the_probed_skills_is_denied(repo: Path) -> None:
    start_run(repo, "AUTHORING_PROOF")
    stand_in_skills(repo)
    assert _init(repo) is None
    other = "other/.claude/skills/deploy-testing-forces/scripts/lt_run.py"
    stand_in_cli(repo, other, CAPABILITIES["lt_run"])
    assert decision(run_hook(bash(repo, f"python {other} status"), repo)) == "deny"
    assert decision(run_hook(bash(repo, f"python {LT_RUN} status"), repo)) is None
    probe = f"python {PTM_RUN} --run .proving_tests/cc status"
    assert decision(run_hook(bash(repo, probe), repo)) is None


def test_a_fallback_runs_the_pair_of_a_tests_fifth_test_fix_round(repo: Path) -> None:
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    _approve_fallback(repo)
    for _ in range(4):
        assert decision(run_hook(bash(repo, f"python {LT_RUN} repair-test --design f.md T1"),
                                 repo)) is None
    pair = spawn(repo, "cc-pair-evaluator", evaluator("T1", "test-fix", 5))
    assert decision(run_hook(pair, repo)) is None


def test_after_a_fallback_the_implementer_drives_no_testing_skill(repo: Path) -> None:
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    _approve_fallback(repo)
    for command in (f"python {LT_RUN} --run .lean_tests/cc repair-test T1 --design f.md",
                    f"python {PTM_RUN} init imp --contract c.json --checkpoint-run",
                    f'bash -c "python {LT_RUN} --run .lean_tests/cc status"'):
        call = bash(repo, command, agent_type="cc-implementer")
        assert decision(run_hook(call, repo)) == "deny"
    assert decision(run_hook(bash(repo, "python -m pytest tests", agent_type="cc-implementer"),
                             repo)) is None


def test_an_implementer_chains_no_call_on_another_run_after_its_checkpoint_init(
        repo: Path) -> None:
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    chained = (f"python {PTM_RUN} init mine --contract c.json --checkpoint-run && "
               f"{PTM_CC} advance")
    assert decision(run_hook(bash(repo, chained, agent_type="cc-implementer"), repo)) == "deny"


def test_the_coordinator_drives_the_skills_through_bash_only(repo: Path) -> None:
    _deployed(repo)
    powershell = bash(repo, f"{PTM_CC} advance")
    powershell["tool_name"] = "PowerShell"
    assert decision(run_hook(powershell, repo)) == "deny"
    assert decision(run_hook(bash(repo, f"{PTM_CC} advance"), repo)) is None


def test_the_coordinator_names_its_execute_run_folder(repo: Path) -> None:
    _deployed(repo)
    lean_run(repo, "DONE")
    assert decision(run_hook(bash(repo, f"python {PTM_RUN} advance"), repo)) == "deny"
    assert decision(run_hook(bash(repo, f"python {PTM_RUN} init cc --contract c.json"),
                             repo)) is None
    assert decision(run_hook(bash(repo, f"{PTM_CC} advance"), repo)) is None


def test_the_coordinator_never_adopts_an_implementers_checkpoint_run(repo: Path) -> None:
    _deployed(repo)
    init = f"python {PTM_RUN} init imp --contract c.json"
    implementer = "cc-implementer"
    assert decision(run_hook(bash(repo, init, agent_type=implementer), repo)) == "deny"
    assert decision(run_hook(bash(repo, f"{init} --checkpoint-run", agent_type=implementer),
                             repo)) is None
    adopted = f"python {PTM_RUN} --run .proving_tests/imp advance"
    assert decision(run_hook(bash(repo, adopted), repo)) == "deny"
    assert decision(run_hook(bash(repo, f"{PTM_CC} advance"), repo)) is None


@pytest.mark.parametrize("reply", ["", "— go ahead", "¿A?"])
def test_a_reply_choosing_no_letter_approves_no_fallback(repo: Path, reply: str) -> None:
    _deployed(repo)
    write_run_file(repo, "HUMAN_DECISION", question=_question(kind="fallback",
                                                              approve_option=""))
    run_hook(answer(repo, reply), repo)
    assert kinds(repo, "fallback-approval") == []


@pytest.mark.parametrize("stop_option", ["", "A", "a", " A", None])
def test_a_question_names_its_own_stop_letter(repo: Path, stop_option: str | None) -> None:
    start_run(repo, "HUMAN_DECISION", question=_question(kind="fallback"))
    assert not blocks_stop(run_hook(stop_event(repo), repo))
    write_run_file(repo, "HUMAN_DECISION", question=_question(kind="fallback",
                                                              stop_option=stop_option))
    assert blocks_stop(run_hook(stop_event(repo), repo))


@pytest.mark.parametrize("stop_option", ["A", "a"])
def test_an_approving_letter_is_never_the_stop(repo: Path, stop_option: str) -> None:
    start_run(repo, "HUMAN_DECISION", question=_question(kind="fallback", stop_option=stop_option))
    run_hook(answer(repo, "A"), repo)
    assert kinds(repo, "stop") == [] and kinds(repo, "fallback-approval") == []


def test_a_fallback_keeps_the_hooks_expectation_rows_its_own(repo: Path) -> None:
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    _approve_fallback(repo)
    path = repo / ".code_commander" / "runs" / "run-1" / "expectations.tsv"
    forged = "\t".join(["t", "claim", "T1", ".lean_tests/cc/test_contract.json", "", "x", "",
                        "tests/test_t1.py=a"])
    own = "\t".join(["t", "claim", "CC3-07", "features/a.md", "pytest", "exit 0", "", "b=c"])
    current = path.read_text(encoding="utf-8")
    for row, expected in ((forged, "deny"), (own, None)):
        write = event("pre_write", repo, file_path=str(path), content=current + row + "\n")
        assert decision(run_hook(write, repo)) == expected


# --- The fallback question is operational (§1.3, §11.8) --------------------------------------


@pytest.mark.parametrize("kind, blocks", [("fallback", False), ("spec-gap", True)])
def test_only_the_fallback_question_skips_the_contract_screen(
        repo: Path, kind: str, blocks: bool) -> None:
    start_run(repo, "HUMAN_DECISION", question=_question(kind=kind))
    assert blocks_stop(run_hook(stop_event(repo), repo)) is blocks


def test_the_fallback_question_keeps_the_word_cap_and_is_screened_once_approved(
        repo: Path) -> None:
    start_run(repo, "HUMAN_DECISION", question=_question(kind="fallback", text="word " * 151))
    assert blocks_stop(run_hook(stop_event(repo), repo))
    write_run_file(repo, "HUMAN_DECISION", question=_question(kind="fallback"))
    assert not blocks_stop(run_hook(stop_event(repo), repo))
    _approve_fallback(repo)
    write_run_file(repo, "HUMAN_DECISION", question=_question(kind="fallback"))
    assert blocks_stop(run_hook(stop_event(repo), repo))


# --- The pair's agent definitions (§4.3, Appendix A) -------------------------------------------


def _agent_tools(name: str) -> set[str]:
    from code_commander_hook_harness import REPO_ROOT

    text = (REPO_ROOT.parent / "agents" / f"{name}.md").read_text(encoding="utf-8")
    front = text.split("---")[1]
    line = next(row for row in front.splitlines() if row.startswith("tools:"))
    return {tool.strip() for tool in line.removeprefix("tools:").split(",")}


def test_the_pair_evaluator_writes_nothing_and_the_auditor_only_writes_its_file() -> None:
    evaluator_tools, auditor_tools = _agent_tools("cc-pair-evaluator"), _agent_tools(
        "cc-pair-auditor")
    assert "Skill" in evaluator_tools and "Skill" in auditor_tools
    assert not evaluator_tools & {"Write", "Edit", "MultiEdit", "NotebookEdit", "Agent"}
    assert "Write" in auditor_tools
    assert not auditor_tools & {"Edit", "MultiEdit", "NotebookEdit", "Agent"}
