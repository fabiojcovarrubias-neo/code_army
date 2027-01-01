"""What the testing skills' commands leave, as the hooks record it: registration and successes.

INTENT: Discriminate, through the hook's real entry point, when tests are registered in the
    expectation log (a deploy run's first DONE, an accepted repair-one-test round, a merged
    scoped deploy run, and no other command), that a Bash edit is never registered, that the
    coordinator cannot forge the hook's rows, and that a round ending in success or an
    undecided verdict is counted as §4.3 says.
OWNS: Behavioural checks of `skill_records` and of the success and undecided rounds.
INPUTS: `code_commander_hook_harness` (captured event envelopes, scratch repository). The skill
    run folders' `state.json` are built to the shapes `lt_repair._end`, `lt_scope.open_scope`,
    `lt_run.finish` and `ptm_run.py` write; they are not captured from real runs (a recorded
    design risk).
OUTPUTS: Pass/fail per behaviour.
EXCLUDES: The round gates themselves (`test_code_commander_repair_ladder`).
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §3.6.1 "Changing entries", §4.3 "Repair
    rounds", "Fixing a test found wrong", §11.1, §11.7; Appendix A rows "Expectation freeze",
    "Per-claim repair-round cycle".
"""

from __future__ import annotations

import json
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
    execute_init,
    expectations,
    git,
    handoff,
    kinds,
    lean_run,
    lean_state,
    make_repo,
    post_bash,
    proving_run,
    record_pair,
    run_hook,
    spawn,
    stand_in_skills,
    start_run,
    stop_event,
    write_run_file,
)

CONTRACT = ".lean_tests/cc/test_contract.json"
PTM_CC = f"python {PTM_RUN} --run .proving_tests/cc"
QUESTION = {"kind": "spec-gap", "text": "T1 needs a new expected outcome. A) re-deploy it "
            "B) stop", "approve_option": "A", "stop_option": "B", "approval_files": []}


@pytest.fixture
def built(tmp_path: Path) -> Path:
    repo = make_repo(tmp_path)
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    write_run_file(repo, "IMPLEMENTING")
    build_unit(repo, "T1", "T2")
    execute_init(repo)
    return repo


@pytest.fixture
def shared(tmp_path: Path) -> Path:
    """A registered deploy run whose T1 and T2 share one test file, as the schema allows."""
    repo = make_repo(tmp_path)
    start_run(repo, "AUTHORING_PROOF")
    run_hook(post_bash(repo, f"python {LT_RUN} init cc --spec spec.md"), repo)
    contract = lean_run(repo, "DONE") / "test_contract.json"
    contract.write_text(contract.read_text(encoding="utf-8").replace("tests/test_t2.py",
                                                                     "tests/test_t1.py"),
                        encoding="utf-8")
    run_hook(post_bash(repo, f"python {LT_RUN} advance"), repo)
    return repo


def _repair(root: Path, test_id: str = "T1") -> str | None:
    return decision(run_hook(spawn(root, "cc-implementer", handoff(test_id)), root))


def _rewrite_t1(root: Path) -> None:
    (root / "tests" / "test_t1.py").write_text("def test_t1():\n    assert 1\n", encoding="utf-8")


def _author_writes(root: Path, relative: str, text: str) -> str | None:
    """The deploy author's Write of `relative`: gated by the hook, made when allowed."""
    write = event("pre_write", root, file_path=str(root / relative), content=text,
                  agent_type="lt-author")
    refusal = decision(run_hook(write, root))
    if refusal is None:
        (root / relative).write_text(text, encoding="utf-8")
    return refusal


def _author_rewrites_t1(root: Path) -> None:
    assert _author_writes(root, "tests/test_t1.py", "def test_t1():\n    assert 2\n") is None


def _repair_round(root: Path, outcome: str, kind: str = "fix", test_id: str = "T1",
                  during=None) -> None:
    """One repair-one-test round as the skill runs it: `repair-test` opens it (REPAIR), the
    author writes during it, `advance` ends it into `state.repairs` and DONE."""
    command = f"python {LT_RUN} repair-test --design fix.md {test_id}"
    command += " --improve" if kind == "improve" else ""
    assert decision(run_hook(bash(root, command), root)) is None
    folder = lean_state(root)
    repairs = json.loads((folder / "state.json").read_text(encoding="utf-8")).get("repairs", [])
    repair = {"round": len(repairs) + 1, "test": test_id, "kind": kind, "design": "fix.md",
              "fix_digest": None}
    lean_state(root, phase="REPAIR", repair=repair)
    run_hook(post_bash(root, command), root)
    if during is not None:
        during(root)
    lean_state(root, phase="DONE", repair=None,
               repairs=[*repairs, {**repair, "outcome": outcome, "errors": []}])
    exit_code = 0 if outcome == "accepted" else 1
    run_hook(post_bash(root, f"python {LT_RUN} advance", exit_code=exit_code), root)
    run_hook(post_bash(root, f"python {LT_RUN} status"), root)


def _latest(root: Path, claim: str) -> dict[str, str]:
    return [row for row in expectations(root) if row["claim"] == claim][-1]


def _file_blob(row: dict[str, str], path: str) -> str:
    return dict(entry.split("=", 1) for entry in row["blobs"].split(";"))[path]


def _answer_question(root: Path, letter: str = "A", **fields) -> None:
    question = {**QUESTION, "kind": "entry-change", "entries": ["T1"], **fields}
    write_run_file(root, "HUMAN_DECISION", question=question)
    run_hook(answer(root, letter), root)
    write_run_file(root, "IMPLEMENTING")


# --- Registration (§11.1) ---------------------------------------------------------------------


def test_deploy_done_registers_one_expectation_row_per_test(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    start_run(repo, "AUTHORING_PROOF")
    folder = deploy_done(repo)
    rows = expectations(repo)
    contract_blob = git(repo, "hash-object", str(folder / "test_contract.json"))
    assert [row["claim"] for row in rows] == ["T1", "T2"]
    for row in rows:
        test_file = f"tests/test_{row['claim'].lower()}.py"
        blobs = dict(entry.split("=", 1) for entry in row["blobs"].split(";"))
        assert blobs == {test_file: git(repo, "hash-object", test_file), CONTRACT: contract_blob}
        assert row["kind"] == "claim" and row["expected"] == f"{row['claim']} holds"
    run_hook(post_bash(repo, f"python {LT_RUN} status"), repo)
    assert len(expectations(repo)) == 2


def test_a_bash_edit_of_a_test_is_never_registered(built: Path) -> None:
    _rewrite_t1(built)
    for command in ("status", "advance", "repair-test --design fix.md T1"):
        run_hook(post_bash(built, f"python {LT_RUN} {command}"), built)
    _repair_round(built, "refused")
    assert len(expectations(built)) == 2
    assert [row["verdict"] for row in kinds(built, "repair-recorded")] == ["refused"]


def test_an_accepted_fix_registers_its_test_alone(built: Path) -> None:
    _repair_round(built, "accepted", during=_author_rewrites_t1)
    rows = expectations(built)
    assert [row["claim"] for row in rows] == ["T1", "T2", "T1"]
    assert rows[2]["supersedes"] == rows[0]["ts"]
    assert git(built, "hash-object", "tests/test_t1.py") in rows[2]["blobs"]
    assert [row["evidence"] for row in kinds(built, "repair-recorded")] == ["1"]
    assert [row["claim"] for row in kinds(built, "test-fix-ok")] == ["T1"]


def test_a_fix_registers_nothing_once_the_contract_changed_outside_the_skill(
        built: Path) -> None:
    contract = built / CONTRACT
    contract.write_text(contract.read_text(encoding="utf-8").replace("T2 holds", "T2 ok"),
                        encoding="utf-8")
    _repair_round(built, "accepted", during=_author_rewrites_t1)
    assert len(expectations(built)) == 2


def test_a_fix_in_a_shared_test_file_refreshes_its_neighbours_blob(shared: Path) -> None:
    _repair_round(shared, "accepted", during=_author_rewrites_t1)
    current = git(shared, "hash-object", "tests/test_t1.py")
    assert [_file_blob(_latest(shared, claim), "tests/test_t1.py") for claim in ("T1", "T2")] == [
        current, current]


def test_a_shared_file_edited_before_the_step_keeps_the_neighbours_blob(shared: Path) -> None:
    registered = _file_blob(_latest(shared, "T2"), "tests/test_t1.py")
    _rewrite_t1(shared)
    _repair_round(shared, "accepted", during=_author_rewrites_t1)
    assert _file_blob(_latest(shared, "T2"), "tests/test_t1.py") == registered
    assert _file_blob(_latest(shared, "T1"), "tests/test_t1.py") == git(
        shared, "hash-object", "tests/test_t1.py")


def _improve_t3(root: Path) -> None:
    contract = root / CONTRACT
    head, tail = contract.read_text(encoding="utf-8").rsplit("]}", 1)
    text = head + ', {"id": "T3", "test_file": "tests/test_t1.py", "then": ["T3 holds"]}]}' + tail
    contract.write_text(text.replace("T2 holds", "T2 ok"), encoding="utf-8")
    test_file = root / "tests" / "test_t1.py"
    test_file.write_text(test_file.read_text(encoding="utf-8") + "\n\ndef test_t3():\n    pass\n",
                         encoding="utf-8")


def test_an_improvement_registers_its_new_entry_and_keeps_the_others(built: Path) -> None:
    _repair_round(built, "accepted", kind="improve", test_id="T3", during=_improve_t3)
    rows = expectations(built)
    current = git(built, "hash-object", "tests/test_t1.py")
    assert [row["claim"] for row in rows] == ["T1", "T2", "T1", "T3"]
    assert _file_blob(rows[2], "tests/test_t1.py") == current
    assert rows[3]["expected"] == "T3 holds" and _file_blob(rows[3], "tests/test_t1.py") == current
    assert kinds(built, "test-fix") == []


def test_a_merged_scoped_deploy_run_registers_its_authorised_entries_only(built: Path) -> None:
    stand_in_skills(built)
    scoped = f"python {LT_RUN} init sc --spec s.md --scope .lean_tests/cc --entries T1"
    assert decision(run_hook(bash(built, scoped), built)) == "deny"
    assert decision(run_hook(bash(built, f"python {LT_RUN} init x --spec s.md"), built)) == "deny"
    _answer_question(built)
    assert decision(run_hook(bash(built, scoped), built)) is None
    parent = (built / ".lean_tests" / "cc").resolve().as_posix()
    lean_state(built, run_id="sc", phase="WRITE", scope={
        "parent": parent, "entries": ["T1"], "parent_sha256": "p", "tree": {}, "files": {}})
    run_hook(post_bash(built, scoped), built)
    approval = kinds(built, "entry-approval")[-1]["ts"]
    assert [(row["claim"], row["verdict"], row["evidence"]) for row in kinds(
        built, "scope-start")] == [(".lean_tests/sc", "T1", approval)]
    _author_rewrites_t1(built)
    contract = built / CONTRACT
    contract.write_text(contract.read_text(encoding="utf-8").replace("T1 holds", "T1 now")
                        .replace("T2 holds", "T2 ok"), encoding="utf-8")
    lean_state(built, run_id="sc", phase="DONE")
    (built / ".lean_tests" / "sc" / "test_contract.json").write_text("{}", encoding="utf-8")
    for _ in range(2):  # its final advance points the skill back at the parent run
        run_hook(post_bash(built, f"python {LT_RUN} advance"), built)
    rows = expectations(built)
    assert [row["claim"] for row in rows] == ["T1", "T2", "T1"]
    assert rows[2]["expected"] == "T1 now"
    assert _file_blob(rows[2], "tests/test_t1.py") == git(built, "hash-object", "tests/test_t1.py")
    assert _author_writes(built, "tests/test_t1.py", "def test_t1():\n    pass\n") == "deny"


SCOPED_T1 = f"python {LT_RUN} init sc --spec s.md --scope .lean_tests/cc --entries T1"


@pytest.mark.parametrize("kind, letter, entries", [
    ("budget", "A", ["T1"]), ("round-8", "A", ["T1"]), ("skill-blocked", "A", ["T1"]),
    ("spec-gap", "A", ["T1"]), ("entry-change", "later, please", ["T1"]),
    ("entry-change", "A", ["T2"])])
def test_only_an_approved_entry_change_naming_the_entry_authorises_it(
        built: Path, kind: str, letter: str, entries: list[str]) -> None:
    stand_in_skills(built)
    _answer_question(built, letter, kind=kind, entries=entries)
    assert decision(run_hook(bash(built, SCOPED_T1), built)) == "deny"
    _answer_question(built)
    assert decision(run_hook(bash(built, SCOPED_T1), built)) is None


@pytest.mark.parametrize("entries", ['"T3, T1"', "=T1", None])
def test_a_registered_entry_is_read_however_the_skill_reads_it(
        built: Path, entries: str | None) -> None:
    stand_in_skills(built)
    if entries is None:
        command = SCOPED_T1.replace("--entries T1", "--entr T1")
    else:
        command = SCOPED_T1.replace("--entries T1", f"--entries{'' if entries[0] == '=' else ' '}"
                                    f"{entries}")
    assert decision(run_hook(bash(built, command), built)) == "deny"
    _answer_question(built, entries=["T1", "T3"])
    assert decision(run_hook(bash(built, command), built)) == (
        "deny" if entries is None else None)


def test_only_the_skills_own_agents_drive_a_skill_beside_code_commander(built: Path) -> None:
    command = f"python {LT_RUN} repair-test --design fix.md T1"
    for agent_type in ("cc-pair-auditor", "cc-pair-evaluator", "cc-diagnoser"):
        assert decision(run_hook(bash(built, command, agent_type=agent_type), built)) == "deny"
    status = f"python {LT_RUN} --run .lean_tests/cc status"
    assert decision(run_hook(bash(built, status, agent_type="lt-author"), built)) is None
    assert decision(run_hook(bash(built, command, agent_type="lt-author"), built)) == "deny"
    hidden = f'bash -c "python {LT_RUN} --run .lean_tests/cc advance"'
    assert decision(run_hook(bash(built, hidden, agent_type="lt-author"), built)) == "deny"
    assert kinds(built, "test-fix") == []


def test_a_restarted_whole_scope_deploy_registers_at_its_done(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    start_run(repo, "AUTHORING_PROOF")
    run_hook(post_bash(repo, f"python {LT_RUN} init cc --spec spec.md"), repo)
    lean_run(repo, "BLOCKED")
    run_hook(post_bash(repo, f"python {LT_RUN} init cc2 --spec spec.md"), repo)
    lean_run(repo, "DONE", run_id="cc2")
    run_hook(post_bash(repo, f"python {LT_RUN} --run .lean_tests/cc2 advance"), repo)
    assert len(kinds(repo, "deploy-done")) == 1 and len(expectations(repo)) == 2


def test_no_scoped_run_starts_before_the_whole_scope_deploy_is_done(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    start_run(repo, "AUTHORING_PROOF")
    stand_in_skills(repo)
    lean_run(repo, "DONE", run_id="cc")
    for command in (SCOPED_T1, SCOPED_T1.replace("--scope", "--sco")):
        assert decision(run_hook(bash(repo, command), repo)) == "deny"


def test_the_set_entry_change_question_answers_a_skill_blocked(built: Path) -> None:
    proving_run(built, "BLOCKED", blocked_on={"kind": "contradiction", "test": "T1"})
    run_hook(post_bash(built, f"{PTM_CC} advance", exit_code=1), built)
    assert len(kinds(built, "skill-blocked")) == 1
    write_run_file(built, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(built), built))
    _answer_question(built)
    write_run_file(built, "BLOCKED", blocker="The contract entry for T1 contradicts the "
                   "contract; the Architect approved its change.")
    assert not blocks_stop(run_hook(stop_event(built), built))


def test_a_scoped_run_adding_new_entries_only_needs_no_approval(built: Path) -> None:
    stand_in_skills(built)
    new_only = SCOPED_T1.replace("--entries T1", "--entries T3")
    assert decision(run_hook(bash(built, new_only), built)) is None
    lean_state(built, run_id="sc", phase="WRITE", scope={"parent": ".lean_tests/cc",
                                                           "entries": ["T3"]})
    run_hook(post_bash(built, new_only), built)
    assert [row["evidence"] for row in kinds(built, "scope-start")] == ["new entries only"]


def test_a_scoped_run_scopes_only_the_registered_deploy_run(built: Path) -> None:
    stand_in_skills(built)
    lean_run(built, "DONE", run_id="old")
    _answer_question(built)
    other = SCOPED_T1.replace("--scope .lean_tests/cc", "--scope .lean_tests/old")
    assert decision(run_hook(bash(built, other), built)) == "deny"
    assert decision(run_hook(bash(built, SCOPED_T1), built)) is None


def test_a_done_run_the_run_never_started_registers_nothing(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    start_run(repo, "AUTHORING_PROOF")
    lean_run(repo, "DONE", run_id="earlier")
    run_hook(post_bash(repo, f"python {LT_RUN} capabilities"), repo)
    run_hook(post_bash(repo, f"python {LT_RUN} --run .lean_tests/earlier status"), repo)
    assert kinds(repo, "deploy-done") == [] and expectations(repo) == []


def test_a_new_entries_only_scoped_run_registers_its_new_entries(built: Path) -> None:
    stand_in_skills(built)
    new_only = SCOPED_T1.replace("--entries T1", "--entries T3")
    assert decision(run_hook(bash(built, new_only), built)) is None
    parent = (built / ".lean_tests" / "cc").resolve().as_posix()
    lean_state(built, run_id="sc", phase="WRITE", scope={"parent": parent, "entries": ["T3"]})
    run_hook(post_bash(built, new_only), built)
    _improve_t3(built)
    lean_state(built, run_id="sc", phase="DONE")
    run_hook(post_bash(built, f"python {LT_RUN} advance"), built)
    new_rows = expectations(built)[2:]  # T3, and T1's refreshed blob of the file they share
    assert sorted(row["claim"] for row in new_rows) == ["T1", "T3"]
    assert _latest(built, "T1")["expected"] == expectations(built)[0]["expected"]


def test_the_hook_reads_an_abbreviated_run_folder_as_the_skill_does(built: Path) -> None:
    abbreviated = f"python {LT_RUN} --ru .lean_tests/cc repair-test T1 --design f.md"
    for _ in range(4):
        assert decision(run_hook(bash(built, abbreviated), built)) is None
    assert decision(run_hook(bash(built, abbreviated), built)) == "deny"
    assert [row["round"] for row in kinds(built, "test-fix")] == ["1", "2", "3", "4"]


@pytest.mark.parametrize("command", [
    f"python {LT_RUN} repair-test T1",
    SCOPED_T1 + " --entries T3",
    SCOPED_T1.replace("--entries T1", '--entries "$E"'),
    f'bash -c "python {LT_RUN} repair-test T1 --design f.md"',
    f'python {LT_RUN} --run "$F" repair-test T1 --design f.md',
    f"python {LT_RUN} $SUB T1 --design f.md",
    f"python {LT_RUN} repair-test T1 --design f.md --fix-digest {'a' * 64} --fix-digest "
    f"{'b' * 64}",
    f"python {LT_RUN} repair-test T1 --design f.md --fix-d {'a' * 64}",
    f"python {LT_RUN} repair-test T1 --design f.md && python {PTM_RUN} --run "
    ".proving_tests/cc status"])
def test_a_skill_command_the_hook_cannot_read_is_denied(built: Path, command: str) -> None:
    stand_in_skills(built)
    _answer_question(built, entries=["T1", "T3"])
    assert decision(run_hook(bash(built, command), built)) == "deny"
    assert kinds(built, "test-fix") == []


def test_a_scoped_run_over_another_runs_tests_registers_nothing(built: Path) -> None:
    other = lean_run(built, "DONE", run_id="other").resolve().as_posix()
    lean_state(built, run_id="sc", phase="WRITE", scope={"parent": other, "entries": ["T3"]})
    run_hook(post_bash(built, SCOPED_T1.replace("--entries T1", "--entries T3")), built)
    assert kinds(built, "scope-start") == []


def test_a_second_whole_scope_deploy_run_registers_nothing(built: Path) -> None:
    second = lean_run(built, "DONE", run_id="second") / "test_contract.json"
    second.write_text(second.read_text(encoding="utf-8").replace("T1 holds", "T1 weak"),
                      encoding="utf-8")
    run_hook(post_bash(built, f"python {LT_RUN} advance"), built)
    assert len(expectations(built)) == 2 and len(kinds(built, "deploy-done")) == 1


@pytest.mark.parametrize("map_entry, claim", [(CONTRACT, "T1"), ("features/x.md", "T1"),
                                              (".lean_tests\\cc\\x.json", "T9")])
def test_the_coordinator_may_not_append_a_row_for_a_hook_registered_test(
        built: Path, map_entry: str, claim: str) -> None:
    path = built / ".code_commander" / "runs" / "run-1" / "expectations.tsv"
    current = path.read_text(encoding="utf-8")
    forged = "\t".join(["t", "claim", claim, map_entry, "pytest", "x", "", "tests/test_t1.py=a"])
    own = "\t".join(["t", "claim", "CC3-07", "features/a.md", "pytest", "exit 0", "", "b=c"])
    for row, expected in ((forged, "deny"), (own, None)):
        write = event("pre_write", built, file_path=str(path), content=current + row + "\n")
        assert decision(run_hook(write, built)) == expected


def test_each_hold_of_a_skill_blocked_is_recorded_once(built: Path) -> None:
    proving_run(built, "BLOCKED", blocked_on={"kind": "refusal", "test": "T1"})
    run_hook(post_bash(built, f"{PTM_CC} advance", exit_code=1), built)
    assert len(kinds(built, "skill-blocked")) == 1
    _answer_question(built, kind="skill-blocked")
    run_hook(post_bash(built, f"{PTM_CC} status"), built)
    assert len(kinds(built, "skill-blocked")) == 1
    proving_run(built, "BLOCKED", blocked_on={"kind": "refusal", "test": "T2"})
    run_hook(post_bash(built, f"{PTM_CC} status"), built)
    assert len(kinds(built, "skill-blocked")) == 2


def test_a_round_that_ends_green_is_not_counted(built: Path) -> None:  # successes (§4.3)
    """Ruling 1 (ADR-CCTF-CC-TEST-FLOW 17:47, superseded in the ledger): green ends the count."""
    assert [_repair(built) for _ in range(4)] == [None] * 4
    proving_run(built, "IMPLEMENT", green=("T1",))
    run_hook(post_bash(built, f"{PTM_CC} advance", agent_type="cc-implementer"), built)
    assert kinds(built, "green") == []
    run_hook(post_bash(built, f"{PTM_CC} advance"), built)
    assert _repair(built) is None
    proving_run(built, "IMPLEMENT", green=("T1",), rerun=False)  # `resume` reran nothing:
    run_hook(post_bash(built, f"{PTM_CC} resume"), built)
    assert [row["claim"] for row in kinds(built, "green")] == ["T1"]
    assert _repair(built) is None  # round 1 counted (no green since), so this is round 2
    assert [row["round"] for row in kinds(built, "repair")] == ["1", "2", "3", "4", "1", "2"]


def test_a_pair_record_before_a_success_does_not_serve_a_later_round(built: Path) -> None:
    """Ruling 1 (ADR-CCTF-CC-TEST-FLOW 17:47, superseded in the ledger): a new cycle's round 5."""
    for _ in range(4):
        _repair(built)
    assert decision(run_hook(spawn(built, "cc-pair-evaluator", evaluator("T1", "repair", 5)),
                             built)) is None
    digest = record_pair(built, "T1", "repair", 5)
    prompt = handoff("T1", digests=(digest,))
    assert decision(run_hook(spawn(built, "cc-implementer", prompt), built)) is None
    proving_run(built, "IMPLEMENT", green=("T1",))
    run_hook(post_bash(built, f"{PTM_CC} advance"), built)
    assert [_repair(built) for _ in range(4)] == [None] * 4  # rounds 1-4 of a new cycle
    assert decision(run_hook(spawn(built, "cc-implementer", prompt), built)) == "deny"


def test_one_undecided_verdict_counts_one_failed_round(built: Path) -> None:
    """Ruling 1 (ADR-CCTF-CC-TEST-FLOW 17:47, superseded in the ledger): green ends the count."""
    held = {"kind": "undecided", "test": "T1", "phase": "DIAGNOSIS"}
    proving_run(built, "BLOCKED", blocked_on=held)
    run_hook(post_bash(built, f"{PTM_CC} advance"), built)
    assert kinds(built, "skill-blocked") == []
    for _ in range(3):
        assert decision(run_hook(bash(built, f"{PTM_CC} resume"), built)) is None
    assert [row["round"] for row in kinds(built, "undecided")] == ["1"]
    for session in range(3):
        proving_run(built, "BLOCKED", blocked_on={**held, "session": session})
        assert decision(run_hook(bash(built, f"{PTM_CC} resume"), built)) is None
    proving_run(built, "IMPLEMENT", green=("T1",))
    run_hook(post_bash(built, f"{PTM_CC} advance"), built)
    assert [row["claim"] for row in kinds(built, "green")] == ["T1"]  # seen green: count ends
    assert [row["round"] for row in kinds(built, "undecided")] == ["1", "2", "3", "4"]
    assert _repair(built) is None and kinds(built, "repair")[-1]["round"] == "1"


def test_an_accepted_test_fix_ends_its_round_and_a_refused_one_does_not(built: Path) -> None:
    """Ruling 1 (ADR-CCTF-CC-TEST-FLOW 17:47, superseded in the ledger): test-fix count ends."""
    for _ in range(3):
        _repair_round(built, "refused")
    assert kinds(built, "test-fix-ok") == []
    assert [row["round"] for row in kinds(built, "test-fix")] == ["1", "2", "3"]
    _repair_round(built, "accepted", during=_author_rewrites_t1)
    assert [row["claim"] for row in kinds(built, "test-fix-ok")] == ["T1"]
    command = bash(built, f"python {LT_RUN} repair-test --design f.md T1")  # a new cycle:
    assert [decision(run_hook(command, built)) for _ in range(5)] == [None] * 4 + ["deny"]
