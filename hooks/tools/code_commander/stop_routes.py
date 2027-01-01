"""The hook rules that route the testing skills' stops, read through the stop-to-route view.

INTENT: Hold, at the tool call, the routes of §3.6.1 that need the run's record: deploy's open
    questions put to the Architect before any code, a spec gap's ruling given to the skill only
    from the Architect's recorded answer, the final `--full` run kept new, whole and
    started with its list of mutants, and FAILED for good once it reaches WAITING_BUILDER, an
    implementer's checkpoint run ended at any stop that is no code defect, and an undecided
    verdict's resume counted as a failed round.
OWNS: The question kinds `open-questions` and `spec-gap` and the digest an open-questions answer
    records; the ledger rows `adjudication` (one spec-gap answer spent per adjudicated resume),
    `full-run` and `final-failed`; the final verification (`final_verification`); the resume
    gate of an undecided verdict (its round spent through `repair_cycle`); the denial reasons of
    these rules.
INPUTS: A skill command (`skill_runs.SkillCommand`) and its run folder, read as a stop by
    `skill_runs.deploy_stop` / `execute_stop`; the run's ledger; the registered contract
    (`skill_records.registered_contract`); the questions the earlier slices answered
    (`slice_start.earlier_questions`).
OUTPUTS: A denial reason or None (`testing_run` turns it into the hook's denial); ledger rows.
INVARIANTS: A stop the view refuses (an unknown phase, a missing file) never counts as FAILED or
    VERIFIED; in a checkpoint run that has a state it ends the unit, as a compatibility error the
    implementer returns. One answer rules one adjudicated resume, through a ruling file whose
    `ANSWER:` line is that answer. Only the latest full run can be the final verification, and never
    once it reached WAITING_BUILDER; its `full-run` row records the state key its `init` started
    from. No `--full` command runs in the background, where its exit and its report digest would go
    unrecorded (the Architect's ruling on §3.6.1).
ASSUMES: The skills' CLIs as `skill_runs` ASSUMES them; `ptm_run.py --full` is a top-level option
    that argparse lets a command abbreviate.
EXCLUDES: Mapping a folder to its route (`skill_runs`); the mode, handoff and test-write gates
    (`testing_run`); recording answers (`claude_hook`); the report digest (`skill_records`) and
    the completion audit, whose readers of `final_verification` are `completion_audit` (the
    digest check, the re-run's interpreter) and `evidence_binding` (the evidence folders).
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §3.6.1 "Writing the tests", "Inside a unit", "At
    the end", "What the skills' stops mean"; §4.5 step 2; §8 AUTHORING_PROOF, FINAL_VERIFY;
    §4.3 "Repair rounds"; CC3-15, CC3-30, CC3-40; §10 rows "Runner stops routed", "Final
    integration", "Checkpoint isolation"; cc-slicing/slice_run_start.md SS-23.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tools.code_commander import repair_cycle, skill_records, skill_runs, slice_start
from tools.code_commander.run_state import (
    ActiveRun,
    append_ledger,
    ledger_rows,
    rows_of_kind,
    state_key,
)

OPEN_QUESTIONS_KIND = "open-questions"  # deploy's open questions, put before any code (CC3-30)
SPEC_GAP_KIND = "spec-gap"  # a WAITING_SPEC gap: a semantic question (CC3-18)
ADJUDICATION_KIND = "adjudication"
ANSWER_LINE = "ANSWER:"  # the ruling file's line that quotes the Architect's recorded answer
FULL = "--full"
MUTANTS = "--mutants"
FULL_RUN_KIND = "full-run"  # an execute run the coordinator started with `--full init`
FINAL_FAILED_KIND = "final-failed"
# A checkpoint stop the implementer may go on from: still working, a code defect, DONE.
UNIT_GOES_ON = frozenset({skill_runs.ADVANCE, skill_runs.IMPLEMENTER_REPAIR, skill_runs.CONVERGE})


def questions_digest(questions: object) -> str:
    """Return the digest of a list of questions, in order; empty for no list."""
    if not isinstance(questions, list) or not questions:
        return ""
    return hashlib.sha256(json.dumps(list(map(str, questions))).encode("utf-8")).hexdigest()


def _human_answers(rows: list[dict[str, str]], kind: str) -> list[dict[str, str]]:
    return [row for row in rows if row.get("kind") == "answer" and row.get("question") == kind
            and row.get("writer") == "human"]


def open_questions_denial(run: ActiveRun) -> str | None:
    """Deny code while the registered contract lists open questions that no recorded answer
    put, every one as the contract lists it now (CC3-30, §8 AUTHORING_PROOF); in a slice's run
    those the earlier slices answered may be left out (SS-23)."""
    contract = skill_records.registered_contract(run)
    questions = list(skill_runs.open_questions(contract)) if contract else []
    if not questions:
        return None
    earlier = slice_start.earlier_questions(run)
    waiting = [question for question in questions if question not in earlier]
    enough = {questions_digest(questions), questions_digest(waiting)}
    if not waiting or any(row.get("claim") in enough for row in _human_answers(
            rows_of_kind(run, "answer"), OPEN_QUESTIONS_KIND)):
        return None
    return ("deploy-testing-forces' evaluation lists open questions: after the contract screen, "
            f"ask them as `question.kind` `{OPEN_QUESTIONS_KIND}` whose `questions` lists each "
            "one as test_contract.json does, before any code; a slice's run may leave out those "
            "the finished contract listed when it started (CC3-30, §8 AUTHORING_PROOF).")


def checkpoint_stop_denial(run: ActiveRun, skill_call: skill_runs.SkillCommand) -> str | None:
    """Deny the implementer going on past a checkpoint stop that is no code defect (CC3-40)."""
    if skill_call.subcommand == "status":
        return None
    folder = skill_runs.run_folder(run.root, skill_call)
    if folder is None or not (folder / "state.json").is_file():
        return None  # no run yet: the skill refuses the command itself
    route = _route(folder) or "a stop the view refuses: a compatibility error"
    if route in UNIT_GOES_ON:
        return None
    return ("your checkpoint run stopped on something other than a code defect in your unit "
            f"({route}): end the unit and return that stop to Code Commander (CC3-40).")


def _route(folder: Path, final: bool = False) -> str | None:
    """Return a folder's route, or None when the view refuses it."""
    try:
        return skill_runs.execute_stop(folder, final=final).route
    except skill_runs.StopError:
        return None


def _claimed(run: ActiveRun, kind: str) -> list[str]:
    return [row.get("claim", "") for row in rows_of_kind(run, kind)]


# --- The final `--full` run (§3.6.1 At the end, §4.5 step 2, CC3-15) ----------------------------


def background_full_denial(command: str, background: bool) -> str | None:
    """Keep every `--full` command in the foreground: a backgrounded call reports no exit, so the
    final run's DONE and its report digest would go unrecorded (the Architect's ruling, §3.6.1)."""
    if not background:
        return None
    full = [call for call in skill_runs.skill_commands(command) if call.script ==
            skill_runs.EXECUTE_SCRIPT and (call.has(FULL) or call.abbreviates(FULL))]
    return ("run every `--full` command in the foreground, without `run_in_background`, so its "
            "exit and its report digest are recorded (§3.6.1 At the end).") if full else None


def final_run_denial(skill_call: skill_runs.SkillCommand, run: ActiveRun,
                     folder_rel: str | None) -> str | None:
    """Keep the final run a new run driven with `--full` on every command, and FAILED as final
    evidence once it reached WAITING_BUILDER; record each new full run."""
    if skill_call.abbreviates(FULL):
        return "write `--full` in full, so the hook reads what the skill reads (§11.8)."
    if skill_call.subcommand == "init":
        return _full_init_denial(skill_call, run, folder_rel)
    if folder_rel not in _claimed(run, FULL_RUN_KIND):
        return None if not skill_call.has(FULL) else (
            "the final run is a new run: start it with `ptm_run.py --full init <new id> ...` "
            "(§3.6.1 At the end).")
    if not skill_call.has(FULL):
        return "the final run leaves no test out: write `--full` on each of its commands (CC3-15)."
    record_final_failures(run)
    if folder_rel in _claimed(run, FINAL_FAILED_KIND) and skill_call.subcommand != "status":
        return (f"{folder_rel} reached WAITING_BUILDER in the final `--full` run, so it is FAILED "
                "as final evidence (DIAGNOSING): repair through the implementer, verify with a "
                "focused run, then start a new `--full` run (§4.5 step 2).")
    return None


def _names_one_list(skill_call: skill_runs.SkillCommand) -> bool:
    """Return whether the command names one list of mutants, read as the skill reads it. A command
    that goes on in the next line (its `\\` is read as `/`) may name another one there."""
    listed = skill_call.flag(MUTANTS) or "none"
    return not (skill_call.abbreviates(MUTANTS) or skill_call.repeats(MUTANTS)
                or listed in ("none", "all") or listed.startswith("--")
                or skill_call.arguments[-1].endswith("/"))


def _full_init_denial(skill_call: skill_runs.SkillCommand, run: ActiveRun,
                      folder_rel: str | None) -> str | None:
    """Record a `--full init` of a new folder as a full run; refuse one of a folder that exists,
    which the skill refuses too, so no old run is ever taken for the final one, and one that names
    no audited list of mutants, which would prove nothing about the critical behavior."""
    if not skill_call.has(FULL):
        return None
    if not _names_one_list(skill_call):
        return ("start the final run with its audited list, `--mutants <list>`, once, in full and "
                "with the whole command on one line (§3.6.1 Which mutants, §4.5 step 2).")
    if not folder_rel:
        return None
    if (run.root / folder_rel).exists():
        return f"the final run is a new run: {folder_rel} exists; give `init` a new id (§3.6.1)."
    append_ledger(run, FULL_RUN_KIND, claim=folder_rel, state_key=state_key(run.root))  # CC3-16
    return None


def record_final_failures(run: ActiveRun) -> None:
    """Record once each full run that stands at WAITING_BUILDER: FAILED as final evidence."""
    failed = _claimed(run, FINAL_FAILED_KIND)
    for folder_rel in dict.fromkeys(_claimed(run, FULL_RUN_KIND)):
        if folder_rel not in failed and _route(run.root / folder_rel,
                                               final=True) == skill_runs.FINAL_FAILED:
            append_ledger(run, FINAL_FAILED_KIND, claim=folder_rel)


def final_verification(run: ActiveRun) -> Path | None:
    """Return the final verification: the latest full run, when it is DONE and never reached
    WAITING_BUILDER; else None (§4.5 step 2, §12.11)."""
    full_runs = _claimed(run, FULL_RUN_KIND)
    if not full_runs or full_runs[-1] in _claimed(run, FINAL_FAILED_KIND):
        return None
    folder = run.root / full_runs[-1]
    return folder if _route(folder, final=True) == skill_runs.VERIFIED else None


# --- WAITING_SPEC: the ruling file of an adjudicated resume (§3.6.1) ----------------------------


def adjudication_denial(skill_call: skill_runs.SkillCommand, run: ActiveRun,
                        folder: Path | None) -> str | None:
    """Allow `resume --adjudication` only at WAITING_SPEC, with a ruling file in the run
    directory that holds the Architect's spec-gap answer recorded since the last one."""
    if skill_call.abbreviates("--adjudication", "--reply") or skill_call.repeats("--adjudication"):
        return "write `--adjudication` once and in full (§11.8)."
    ruling = skill_call.flag("--adjudication")
    if skill_call.subcommand != "resume" or ruling is None:
        return None
    if folder is None or _route(folder) != skill_runs.SPEC_QUESTION:
        return "`--adjudication` resumes only a run waiting for the spec (WAITING_SPEC)."
    answer = _unspent_spec_answer(run)
    path = Path(ruling) if Path(ruling).is_absolute() else run.root / ruling
    if answer is None or not _holds_answer(run, path, answer):
        return ("an adjudicated resume needs a ruling file you write in the run directory from "
                f"the Architect's answer to a `{SPEC_GAP_KIND}` question recorded since the last "
                f"adjudication, with a line `{ANSWER_LINE} <that answer, verbatim>` (§3.6.1).")
    append_ledger(run, ADJUDICATION_KIND, claim=skill_records.relative(run, folder) or str(folder),
                  evidence=hashlib.sha256(path.read_bytes()).hexdigest())
    return None


def _unspent_spec_answer(run: ActiveRun) -> str | None:
    """Return the Architect's latest spec-gap answer since the last adjudicated resume."""
    rows = ledger_rows(run)
    spent = max((i for i, row in enumerate(rows) if row.get("kind") == ADJUDICATION_KIND),
                default=-1)
    answers = _human_answers(rows[spent + 1:], SPEC_GAP_KIND)
    return answers[-1].get("evidence", "") if answers else None


def _holds_answer(run: ActiveRun, path: Path, answer: str) -> bool:
    """Return whether a ruling file lies in the run directory and one of its `ANSWER:` lines is
    the recorded answer (whitespace aside; the ledger keeps the answer's first 300 characters)."""
    try:
        path.resolve().relative_to(run.directory.resolve())
        lines = path.read_text(encoding="utf-8").splitlines()
    except (ValueError, OSError):
        return False
    stated = {" ".join(line.removeprefix(ANSWER_LINE).split())[:300] for line in lines
              if line.startswith(ANSWER_LINE)}
    return bool(answer) and " ".join(answer.split()) in stated


def undecided_resume_denial(skill_call: skill_runs.SkillCommand, run: ActiveRun,
                            folder: Path | None) -> str | None:
    """Count the round of an undecided verdict when Code Commander resumes it (§4.3)."""
    held = skill_runs.undecided_test(folder) if folder is not None else None
    if skill_call.subcommand != "resume" or held not in skill_records.registered_tests(run):
        return None
    return repair_cycle.undecided_denial(run, held, skill_records.hold_identity(folder))
