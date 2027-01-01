"""The gates that act on the testing skills' stops, through the hook's real entry point.

INTENT: Discriminate the rules that route the skills' stops: deploy's open questions reach the
    Architect before any code (CC3-30); a spec gap's answer resumes the skill with a ruling file
    Code Commander writes in its run directory from the recorded answer, and an amending answer
    changes a registered entry only through an entry-change approval; a WAITING_BUILDER in the
    final `--full` run makes that run FAILED and only a new `--full` run counts as final
    (§4.5 step 2); a checkpoint stop other than a code defect ends the implementer's unit (CC3-40).
OWNS: Behavioural checks of those rules.
INPUTS: `code_commander_hook_harness` (captured event envelopes, scratch repository); run folders
    captured from real `lt_run.py` and `ptm_run.py` runs (`tests/fixtures/code_commander/
    skill_stops/`); stand-in skill CLIs answering `capabilities` (the external boundary).
OUTPUTS: Pass/fail per rule.
EXCLUDES: The stop-to-route view itself (`test_code_commander_stop_routes`); the repair cycle.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §3.6.1 "Writing the tests", "Inside a unit",
    "At the end", "What the skills' stops mean"; §4.5 step 2; §8 AUTHORING_PROOF and FINAL_VERIFY;
    CC3-15, CC3-30, CC3-40; §10 rows "Final integration", "Checkpoint isolation".
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from code_commander_hook_harness import (
    LT_RUN,
    PTM_RUN,
    answer,
    bash,
    decision,
    deploy_done,
    execute_init,
    handoff,
    kinds,
    make_repo,
    post_bash,
    reason,
    run_dir,
    run_hook,
    spawn,
    stand_in_skills,
    start_run,
    write_run_file,
)

from tools.code_commander import stop_routes
from tools.code_commander.run_state import active_run

CAPTURED = Path(__file__).resolve().parents[1] / "fixtures" / "code_commander" / "skill_stops"
QUESTIONS = ["Does a split of zero shares raise or return an empty list?",
             "Is the rounding remainder given to the first share or the last?"]
SPEC_ANSWER = "B: a negative age is outside the interface; keep the tests as written."
IMPLEMENTER = "cc-implementer"
FALLBACK_QUESTION = {"kind": "fallback", "text": "execute-testing-forces crashed on the layout. "
                     "A) use the verification map B) stop", "approve_option": "A",
                     "stop_option": "B", "approval_files": []}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return make_repo(tmp_path)


def place(root: Path, skill_folder: str, run_id: str, case: str) -> Path:
    """Put the captured run folder `case` at `<skill_folder>/<run_id>`, as the skill left it."""
    folder = root / skill_folder / run_id
    shutil.copytree(CAPTURED / case, folder, dirs_exist_ok=True)
    (root / skill_folder / "current").write_text(run_id, encoding="utf-8")
    return folder


def deploy_captured(root: Path, case: str) -> None:
    """The run's whole-scope deploy, driven to the captured DONE folder `case`."""
    start_run(root, "AUTHORING_PROOF")
    stand_in_skills(root)
    init = f"python {LT_RUN} init cc --spec spec.md"
    assert decision(run_hook(bash(root, init), root)) is None
    place(root, ".lean_tests", "cc", "deploy_write")
    run_hook(post_bash(root, init), root)
    folder = place(root, ".lean_tests", "cc", case)
    contract = json.loads((folder / "test_contract.json").read_text(encoding="utf-8"))
    for entry in contract["tests"]:
        (root / entry["test_file"]).write_text("def test_split():\n    assert False\n",
                                               encoding="utf-8")
    run_hook(post_bash(root, f"python {LT_RUN} advance"), root)
    assert len(kinds(root, "deploy-done")) == 1
    write_run_file(root, "IMPLEMENTING")


def ask_and_answer(root: Path, text: str, **question) -> None:
    fields = {"kind": "open-questions", "text": "How should a split of zero shares behave? A) "
              "raise B) return nothing C) stop", "approve_option": "A", "stop_option": "C",
              "approval_files": [], "screen": ["UNRESOLVED: the contract names no zero split"]}
    write_run_file(root, "HUMAN_DECISION", question={**fields, **question})
    run_hook(answer(root, text), root)
    write_run_file(root, "IMPLEMENTING")


def implementer(root: Path) -> str | None:
    return decision(run_hook(spawn(root, IMPLEMENTER, handoff("T1")), root))


# --- Deploy's open questions reach the Architect before any code (CC3-30, §8 AUTHORING_PROOF) ---


def test_no_implementer_starts_while_deploys_open_questions_are_unasked(repo: Path) -> None:
    deploy_captured(repo, "deploy_done_open_questions")
    result = run_hook(spawn(repo, IMPLEMENTER, handoff("T1")), repo)
    assert decision(result) == "deny" and "CC3-30" in reason(result)
    ask_and_answer(repo, "B", questions=QUESTIONS)
    assert implementer(repo) is None


@pytest.mark.parametrize("question", [
    {"questions": QUESTIONS[:1]},  # not every question the evaluation lists
    {"questions": QUESTIONS, "kind": "spec-gap"},  # another question
    {},  # names no question
])
def test_only_an_answer_to_every_listed_question_releases_the_implementer(
        repo: Path, question: dict) -> None:
    deploy_captured(repo, "deploy_done_open_questions")
    ask_and_answer(repo, "B", **question)
    assert implementer(repo) == "deny"


def test_a_question_the_registered_contract_gains_later_is_asked_again(repo: Path) -> None:
    deploy_captured(repo, "deploy_done_open_questions")
    ask_and_answer(repo, "B", questions=QUESTIONS)
    contract_path = repo / ".lean_tests" / "cc" / "test_contract.json"
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    contract["open_questions"].append("May a share be negative?")  # a scoped run's merge
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    assert implementer(repo) == "deny"


def test_a_deploy_without_open_questions_needs_no_question(repo: Path) -> None:
    deploy_captured(repo, "deploy_done")
    assert implementer(repo) is None


# --- An answer that changes registered entries still needs the entry-change approval (§10) ------

SCOPED = f"python {LT_RUN} init cc-t1 --spec spec.md --scope .lean_tests/cc --entries T1"


@pytest.mark.parametrize("kind, extra", [
    ("open-questions", {"questions": QUESTIONS}),
    ("spec-gap", {}),
])
def test_an_amending_answer_changes_a_registered_entry_only_through_an_entry_change(
        repo: Path, kind: str, extra: dict) -> None:
    deploy_captured(repo, "deploy_done_open_questions")
    ask_and_answer(repo, "A", kind=kind, entries=["T1"], **extra)
    assert decision(run_hook(bash(repo, SCOPED), repo)) == "deny"
    ask_and_answer(repo, "A", kind="entry-change", entries=["T1"])
    assert decision(run_hook(bash(repo, SCOPED), repo)) is None


# --- WAITING_SPEC: the Architect's ruling, resumed with `--adjudication` (§3.6.1) ----------------


def spec_stop(root: Path, case: str = "execute_waiting_spec") -> None:
    deploy_captured(root, "deploy_done")
    execute_init(root)
    place(root, ".proving_tests", "cc", case)


def adjudicate(root: Path, ruling: Path) -> subprocess.CompletedProcess[str]:
    command = f"python {PTM_RUN} --run .proving_tests/cc resume --adjudication {ruling.as_posix()}"
    return run_hook(bash(root, command), root)


def ruling(root: Path, text: str, inside: bool = True) -> Path:
    folder = run_dir(root) / "rulings" if inside else root / "rulings"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "spec-gap-1.md"
    path.write_text(f"The Architect's ruling on the spec gaps:\n\nANSWER: {text}\n",
                    encoding="utf-8")
    return path.relative_to(root)



def test_an_adjudicated_resume_needs_the_architects_recorded_answer(repo: Path) -> None:
    spec_stop(repo)
    path = ruling(repo, SPEC_ANSWER)
    assert decision(adjudicate(repo, path)) == "deny"
    ask_and_answer(repo, SPEC_ANSWER, kind="spec-gap")
    assert decision(adjudicate(repo, path)) is None
    assert len(kinds(repo, stop_routes.ADJUDICATION_KIND)) == 1


def test_one_answer_rules_one_adjudicated_resume(repo: Path) -> None:
    spec_stop(repo)
    path = ruling(repo, SPEC_ANSWER)
    ask_and_answer(repo, SPEC_ANSWER, kind="spec-gap")
    assert decision(adjudicate(repo, path)) is None
    assert decision(adjudicate(repo, path)) == "deny"


@pytest.mark.parametrize("text, inside", [
    (SPEC_ANSWER, False),  # outside Code Commander's run directory
    ("A: the spec is amended.", True),  # not the recorded answer
])
def test_the_ruling_file_holds_the_recorded_answer_in_the_run_directory(
        repo: Path, text: str, inside: bool) -> None:
    spec_stop(repo)
    ask_and_answer(repo, SPEC_ANSWER, kind="spec-gap")
    assert decision(adjudicate(repo, ruling(repo, text, inside))) == "deny"


def test_a_one_letter_answer_binds_only_a_ruling_that_quotes_it(repo: Path) -> None:
    spec_stop(repo)
    ask_and_answer(repo, "B", kind="spec-gap")
    loose = ruling(repo, "A, B and C were weighed; the Architect chose B.")
    assert decision(adjudicate(repo, loose)) == "deny"
    assert decision(adjudicate(repo, ruling(repo, "B"))) is None


def test_an_adjudication_is_only_for_a_run_waiting_for_the_spec(repo: Path) -> None:
    spec_stop(repo, "execute_waiting_builder")
    ask_and_answer(repo, SPEC_ANSWER, kind="spec-gap")
    assert decision(adjudicate(repo, ruling(repo, SPEC_ANSWER))) == "deny"


# --- The final `--full` run (§3.6.1 At the end, §4.5 step 2, CC3-15) ----------------------------

FINAL = f"python {PTM_RUN} --run .proving_tests/final --full"


def final_run(root: Path, deployed: bool = False) -> None:
    if not deployed:
        deploy_captured(root, "deploy_done")
    init = f"python {PTM_RUN} --full init final --contract c.json --mutants critical.json"
    assert decision(run_hook(bash(root, init), root)) is None


def test_the_final_run_is_a_new_run_driven_with_full_on_every_command(repo: Path) -> None:
    deploy_captured(repo, "deploy_done")
    execute_init(repo)  # Code Commander's focused run
    assert decision(run_hook(bash(repo, f"python {PTM_RUN} --run .proving_tests/cc --full "
                                        "advance"), repo)) == "deny"
    final_run(repo, deployed=True)
    assert decision(run_hook(bash(repo, f"{FINAL} advance"), repo)) is None
    plain = f"python {PTM_RUN} --run .proving_tests/final advance"
    assert decision(run_hook(bash(repo, plain), repo)) == "deny"
    # the focused run's id
    reused = f"python {PTM_RUN} --full init cc --contract c.json --mutants critical.json"
    assert decision(run_hook(bash(repo, reused), repo)) == "deny"
    assert decision(run_hook(bash(repo, f"python {PTM_RUN} --run .proving_tests/cc --full "
                                        "advance"), repo)) == "deny"
    abbreviated = f"python {PTM_RUN} --run .proving_tests/final --ful advance"
    assert decision(run_hook(bash(repo, abbreviated), repo)) == "deny"


def test_the_final_run_starts_only_with_its_audited_list(repo: Path) -> None:
    """A final run without a list would plant no mutant and prove nothing about the critical
    behaviour (§3.6.1 Which mutants); a refused `init` is never recorded as a full run."""
    deploy_captured(repo, "deploy_done")
    start = f"python {PTM_RUN} --full init final --contract c.json"
    for refused in ("", " --mutants", " --mutants all", " --mutants none", " --mutants=none",
                    " --mutants=", " --mutants l.json --mutants all", " --mutants l.json --mut all",
                    " \\\n --mutants l.json", " --mutants l.json \\\n --mutants none",
                    " --mutants --improvement-scope all"):
        assert decision(run_hook(bash(repo, start + refused), repo)) == "deny", refused
    split = f"python {PTM_RUN} --full init \\\n final --contract c.json"
    assert decision(run_hook(bash(repo, split), repo)) == "deny"
    assert kinds(repo, stop_routes.FULL_RUN_KIND) == []
    listed = f"python {PTM_RUN} --full init --mutants l.json final --contract c.json"
    assert decision(run_hook(bash(repo, listed), repo)) is None
    assert [row["claim"] for row in kinds(repo, stop_routes.FULL_RUN_KIND)] == [
        ".proving_tests/final"]


def _backgrounded(payload: dict) -> dict:
    payload["tool_input"]["run_in_background"] = True
    return payload


def test_no_command_of_a_full_run_runs_in_the_background(repo: Path) -> None:
    """A backgrounded call reports no exit, so the final run's digest would go unrecorded: every
    `--full` command runs in the foreground (the Architect's ruling on §3.6.1, §11.7)."""
    deploy_captured(repo, "deploy_done")
    execute_init(repo)  # Code Commander's focused run may run in the background
    focused = f"python {PTM_RUN} --run .proving_tests/cc advance"
    assert decision(run_hook(_backgrounded(bash(repo, focused)), repo)) is None
    init = f"python {PTM_RUN} --full init final --contract c.json --mutants critical.json"
    assert decision(run_hook(_backgrounded(bash(repo, init)), repo)) == "deny"
    final_run(repo, deployed=True)
    assert decision(run_hook(_backgrounded(bash(repo, f"{FINAL} advance")), repo)) == "deny"
    assert decision(run_hook(bash(repo, f"{FINAL} advance"), repo)) is None


def test_a_waiting_builder_in_the_final_run_fails_it_for_good(repo: Path) -> None:
    final_run(repo)
    place(repo, ".proving_tests", "final", "execute_waiting_builder")
    assert decision(run_hook(bash(repo, f"{FINAL} resume"), repo)) == "deny"
    assert decision(run_hook(bash(repo, f"{FINAL} status"), repo)) is None
    assert [row["claim"] for row in kinds(repo, stop_routes.FINAL_FAILED_KIND)] == [
        ".proving_tests/final"]
    place(repo, ".proving_tests", "final", "execute_done")  # whatever the folder shows later
    assert decision(run_hook(bash(repo, f"{FINAL} advance"), repo)) == "deny"
    assert stop_routes.final_verification(active_run(repo)) is None


def test_the_repair_handoff_records_the_final_runs_failure(repo: Path) -> None:
    final_run(repo)
    place(repo, ".proving_tests", "final", "execute_waiting_builder")
    assert implementer(repo) is None
    assert len(kinds(repo, stop_routes.FINAL_FAILED_KIND)) == 1


def test_only_a_new_full_run_at_done_counts_as_final(repo: Path) -> None:
    final_run(repo)
    place(repo, ".proving_tests", "final", "execute_waiting_builder")
    implementer(repo)
    init = f"python {PTM_RUN} --full init final-2 --contract c.json --mutants critical.json"
    assert decision(run_hook(bash(repo, init), repo)) is None
    assert stop_routes.final_verification(active_run(repo)) is None  # not DONE yet
    place(repo, ".proving_tests", "final-2", "execute_done")
    assert stop_routes.final_verification(active_run(repo)) == repo / ".proving_tests/final-2"


def test_a_clean_final_run_at_done_is_the_final_verification(repo: Path) -> None:
    final_run(repo)
    place(repo, ".proving_tests", "final", "execute_done")
    assert stop_routes.final_verification(active_run(repo)) == repo / ".proving_tests/final"


# --- A checkpoint stop other than a code defect ends the unit (CC3-40) --------------------------

CHECKPOINT = f"python {PTM_RUN} --run .proving_tests/imp"


def checkpoint_stop(root: Path, case: str) -> None:
    deploy_captured(root, "deploy_done")
    init = f"python {PTM_RUN} init imp --checkpoint-run --contract c.json"
    assert decision(run_hook(bash(root, init, IMPLEMENTER), root)) is None
    place(root, ".proving_tests", "imp", case)


@pytest.mark.parametrize("case", ["execute_waiting_spec", "execute_fix_phase",
                                  "execute_improve_phase", "execute_blocked",
                                  "execute_blocked_undecided"])
@pytest.mark.parametrize("subcommand", ["resume", "advance"])
def test_a_checkpoint_stop_that_is_no_code_defect_ends_the_unit(
        repo: Path, case: str, subcommand: str) -> None:
    checkpoint_stop(repo, case)
    result = run_hook(bash(repo, f"{CHECKPOINT} {subcommand}", IMPLEMENTER), repo)
    assert decision(result) == "deny" and "CC3-40" in reason(result)
    assert decision(run_hook(bash(repo, f"{CHECKPOINT} status", IMPLEMENTER), repo)) is None


def test_a_checkpoint_stop_the_view_refuses_ends_the_unit(repo: Path) -> None:
    checkpoint_stop(repo, "execute_waiting_builder")
    (repo / ".proving_tests" / "imp" / "defects.json").unlink()  # the file its phase requires
    result = run_hook(bash(repo, f"{CHECKPOINT} resume", IMPLEMENTER), repo)
    assert decision(result) == "deny" and "CC3-40" in reason(result)


@pytest.mark.parametrize("case", ["execute_waiting_builder", "execute_done",
                                  "execute_baseline"])
def test_a_code_defect_or_done_lets_the_implementer_go_on(repo: Path, case: str) -> None:
    checkpoint_stop(repo, case)
    assert decision(run_hook(bash(repo, f"{CHECKPOINT} resume", IMPLEMENTER), repo)) is None


def test_the_implementer_brief_returns_every_other_checkpoint_stop() -> None:
    brief = (Path(__file__).resolve().parents[3] / "agents"
             / "cc-implementer.md").read_text(encoding="utf-8")
    for stop in ("WAITING_SPEC", "BLOCKED", "FIX-", "IMPROVE-", "refus", "CC3-40"):
        assert stop in brief


# --- The fallback gate after deploy is DONE (§10 Fallback gate, CC3-33) ------------------------


def test_after_deploy_is_done_the_proof_author_still_waits_for_the_fallback(repo: Path) -> None:
    """A handoff the implementer gate would allow (deploy DONE, a registered test) is denied to
    the proof author for the fallback alone (§10 Fallback gate)."""
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    write_run_file(repo, "IMPLEMENTING")
    proof_author = spawn(repo, "cc-proof-author", handoff("T1"))
    assert decision(run_hook(spawn(repo, "cc-implementer", handoff("T1")), repo)) is None
    assert decision(run_hook(proof_author, repo)) == "deny"
    write_run_file(repo, "HUMAN_DECISION", question=FALLBACK_QUESTION)
    run_hook(answer(repo, "A"), repo)
    write_run_file(repo, "AUTHORING_PROOF")
    assert decision(run_hook(proof_author, repo)) is None
