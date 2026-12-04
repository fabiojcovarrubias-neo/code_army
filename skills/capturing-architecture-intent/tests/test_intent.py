"""Behaviour of the capturing-architecture-intent gates (intent_run.py) and hooks (intent_hook.py).

Every test drives the real CLI entry point or the hook's `main` over a run folder on disk, with
hook events shaped as Claude Code sends them.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import intent_hook  # noqa: E402
import intent_run  # noqa: E402

IDEA = "A booking app for a small climbing gym.\n\nMembers reserve a wall slot from their phone."
BEHAVIOR_KEYS = ("goals", "constraints", "hard_choices", "soft_choices")
ARCH_KEYS = ("scale", "deployment", "integrations", "trade_offs", "data_storage", "compute",
             "capacity")
REVIEW_TASKS = {"description": "audit-description", "gchs-evaluator": "evaluate-gchs",
                "gchs-auditor": "audit-gchs"}


# ---------------------------------------------------------------- harness


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def cli(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = intent_run.main(list(args))
    return code, out.getvalue()


def hook(event: dict, monkeypatch) -> dict | None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = intent_hook.main()
    assert code == 0
    text = out.getvalue().strip()
    return json.loads(text) if text else None


def say(text: str, monkeypatch) -> dict | None:
    return hook({"hook_event_name": "UserPromptSubmit", "prompt": text}, monkeypatch)


def denied(response: dict | None) -> bool:
    return bool(response) and (
        response.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"
    )


def blocked(response: dict | None) -> bool:
    return bool(response) and response.get("decision") == "block"


def run_dir(project: Path) -> Path:
    return project / ".specs" / "architecture" / "gym"


def state(project: Path) -> dict:
    return json.loads((run_dir(project) / "state.json").read_text(encoding="utf-8"))


def responses(project: Path) -> str:
    return (run_dir(project) / intent_run.RESPONSES).read_text(encoding="utf-8")


def transcript(tmp: Path, name: str, records: list[dict]) -> str:
    path = tmp / f"{name}.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    return str(path)


def user_record(text: str, meta: bool = False) -> dict:
    record = {"type": "user", "message": {"role": "user", "content": text}}
    if meta:
        record["isMeta"] = True
    return record


def assistant_record(text: str) -> dict:
    return {
        "type": "assistant",
        "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
    }


def task_prompt(task: str, rnd: int, run: Path) -> str:
    return f"INTENT_TASK: {task}\nINTENT_ROUND: {rnd}\nINTENT_RUN: {run.as_posix()}\n"


def spawn(agent: str, task: str, rnd: int, run: Path, caller: str | None = None) -> dict:
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Agent",
        "tool_input": {"subagent_type": agent, "prompt": task_prompt(task, rnd, run)},
    }
    if caller:
        event["agent_type"] = caller
    return event


def write_event(path: Path, agent: str | None = None, content: str = "x", tool="Write") -> dict:
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": {"file_path": str(path), "content": content},
    }
    if agent:
        event["agent_type"] = agent
    return event


def shell(command: str, agent: str | None = None) -> dict:
    event = {"hook_event_name": "PreToolUse", "tool_name": "Bash",
             "tool_input": {"command": command}}
    if agent:
        event["agent_type"] = agent
    return event


def subagent_stop(tmp: Path, agent: str, task: str, rnd: int, run: Path) -> dict:
    path = transcript(tmp, f"agent-{agent}-{rnd}", [user_record(task_prompt(task, rnd, run))])
    return {"hook_event_name": "SubagentStop", "agent_type": agent, "agent_transcript_path": path}


def evaluation(kind: str, rnd: int, answers_seen: int, open_ids: list[str]) -> dict:
    keys = BEHAVIOR_KEYS if kind == "behavior" else ARCH_KEYS
    return {
        "round": rnd,
        "evaluator": kind,
        "answers_seen": answers_seen,
        "assessments": {k: f"assessment of {k}" for k in keys},
        "uncertainties": [
            {"id": uid, "area": keys[0], "uncertainty": f"what about {uid}?",
             "why_it_matters": "it changes the design"}
            for uid in open_ids
        ],
        "verdict": "OPEN" if open_ids else "NOTHING_OPEN",
    }


def put_eval(project: Path, kind: str, rnd: int, answers_seen: int, open_ids: list[str]) -> None:
    path = run_dir(project) / "evaluations" / f"{kind}.r{rnd}.json"
    path.write_text(json.dumps(evaluation(kind, rnd, answers_seen, open_ids)), encoding="utf-8")


def review(rnd: int, sha: str, severities: list[str], answers_seen: int = 1,
           target: str | None = None) -> dict:
    findings = []
    for i, sev in enumerate(severities, 1):
        finding = {"id": f"F{i}", "severity": sev, "location": "Goals", "problem": "p",
                   "evidence": "e", "fix": "f"}
        if target:
            finding["target"] = target
        if target == "human":
            finding["question"] = f"Which reading of the human's words is meant ({i})?"
        findings.append(finding)
    clean = target == "human" or not any(s in ("critical", "major") for s in severities)
    return {"round": rnd, "reviewed_sha256": sha, "answers_seen": answers_seen,
            "findings": findings, "verdict": "CLEAN" if clean else "ISSUES"}


def put_review(project: Path, name: str, rnd: int, sha: str, severities: list[str],
               target: str | None = None, answers_seen: int = 1) -> None:
    """A review written by a reviewer that was spawned for that round."""
    run = run_dir(project)
    intent_run.record_spawn(run, REVIEW_TASKS[name], rnd)
    if target is None and name != "description":
        target = "gchs"
    path = intent_run.review_path(run, name, rnd)
    path.write_text(json.dumps(review(rnd, sha, severities, answers_seen, target)), "utf-8")


DESCRIPTION = "\n".join(
    [
        "# Architecture general description: gym",
        "",
        *[
            line
            for heading in intent_run.DESCRIPTION_SECTIONS
            for line in (
                f"## {heading}",
                "",
                "None." if heading == "Open points" else f"Text for {heading} [idea] [H1].",
                "",
            )
        ],
    ]
)


def init_with_idea(project: Path, every: int = 3) -> Path:
    src = project / "idea_src.md"
    src.write_text(IDEA, encoding="utf-8")
    assert cli("init", "gym", "--every", str(every), "--idea-file", str(src))[0] == 0
    return run_dir(project)


def to_evaluation(project: Path, monkeypatch, every: int = 3) -> Path:
    run = init_with_idea(project, every)
    say("approve idea", monkeypatch)
    code, out = cli("advance")
    assert code == 0, out
    return run


def start(project: Path, monkeypatch, every: int = 3) -> Path:
    """A run in GRILLING after a round 0 that left B1 and R1 open."""
    run = to_evaluation(project, monkeypatch, every)
    assert cli("eval-round")[0] == 0
    put_eval(project, "behavior", 0, 0, ["B1"])
    put_eval(project, "architecture", 0, 0, ["R1"])
    code, out = cli("advance")
    assert code == 0, out
    return run


def answer(project: Path, monkeypatch, text: str, about: str = "B1") -> None:
    assert cli("ask", "--typed", "--about", about, f"Question about {about}?")[0] == 0
    say(text, monkeypatch)


def to_description(project: Path, monkeypatch) -> Path:
    run = start(project, monkeypatch)
    answer(project, monkeypatch, "Two hundred members.")
    assert cli("eval-round")[0] == 0
    put_eval(project, "behavior", 1, 1, [])
    put_eval(project, "architecture", 1, 1, [])
    code, out = cli("advance")
    assert code == 0, out
    return run


GOAL_MODEL = {
    "system": {"name": "Gym", "description": "Wall-slot booking."},
    "wishes": [
        {"id": "W1", "text": "Members reserve slots by phone.", "quote": "Text for Goals",
         "serves": ["F1"], "unjustified": False}
    ],
    "architecture_choices": [
        {"id": "A1", "kind": "soft", "text": "A booking queue.",
         "evidence": ["Text for Soft architecture choices"], "left_open": ["queue technology"],
         "serves": ["F1"], "unjustified": False},
        {"id": "A2", "kind": "hard", "text": "Use Stripe.", "artifact": "Stripe Checkout",
         "evidence": ["Text for Hard architecture choices"], "serves": [], "unjustified": True,
         "reason": "imitation"},
    ],
    "items": [
        {"id": "F1", "kind": "fundamental_goal", "text": "Walls are used fairly.",
         "provenance": "stated", "evidence": ["Text for Goals"], "refines": [],
         "stop_reason": "valued_in_itself"},
        {"id": "C1", "kind": "hard_constraint", "text": "Runs in the EU.", "provenance": "stated",
         "evidence": ["Text for Constraints"], "refines": []},
    ],
    "authority_claims": [],
    "open_questions": [
        {"id": "Q1", "question": "Peak hours?", "alternatives": ["evenings", "weekends"],
         "affects": ["F1"]}
    ],
}


def describe(project: Path) -> str:
    run = run_dir(project)
    (run / intent_run.DESCRIPTION).write_text(DESCRIPTION, encoding="utf-8")
    return cli("digest", "description")[1].strip()


def to_gchs(project: Path, monkeypatch) -> Path:
    run = to_description(project, monkeypatch)
    put_review(project, "description", 1, describe(project), ["minor"])
    code, out = cli("advance")
    assert code == 0, out
    return run


def write_gchs(project: Path, run: Path, model: dict = GOAL_MODEL) -> str:
    assert cli("prepare-gchs")[0] == 0
    (run / "gchs" / "goal_model.json").write_text(json.dumps(model), encoding="utf-8")
    code, out = cli("render-gchs")
    assert code == 0, out
    return cli("digest", "gchs")[1].strip()


# ---------------------------------------------------------------- no run


def test_hooks_do_nothing_without_an_active_run(project, monkeypatch):
    assert hook(write_event(project / "x.md"), monkeypatch) is None
    assert hook({"hook_event_name": "Stop"}, monkeypatch) is None
    assert say("hi", monkeypatch) is None


def test_unreadable_event_is_an_anomaly(project, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO("{not json"))
    assert intent_hook.main() == 1


def test_unreadable_state_fails_open(project, monkeypatch):
    run = init_with_idea(project)
    (run / "state.json").write_text("{broken", encoding="utf-8")
    assert hook(write_event(run / intent_run.RESPONSES), monkeypatch) is None


# ---------------------------------------------------------------- intake


def test_init_copies_the_idea_file_verbatim_and_points_at_the_run(project):
    init_with_idea(project)
    assert (run_dir(project) / "idea.md").read_text(encoding="utf-8") == IDEA
    assert state(project)["phase"] == "INTAKE"
    pointer = project / ".specs" / "architecture" / intent_run.POINTER
    assert pointer.read_text(encoding="utf-8").strip() == "gym"


def test_init_refuses_an_existing_folder_or_a_second_active_run(project):
    (project / ".specs" / "architecture" / "gym").mkdir(parents=True)
    assert cli("init", "gym")[0] == 2
    assert cli("init", "other")[0] == 0
    assert cli("init", "third")[0] == 2


def test_the_human_must_approve_the_current_idea(project, monkeypatch):
    run = init_with_idea(project)
    assert cli("advance")[0] == 1
    say("approve idea.", monkeypatch)
    (run / "idea.md").write_text(IDEA + "\n\nAnd it scales to millions.", encoding="utf-8")
    assert cli("advance")[0] == 1  # approval was for the earlier text
    say("Approve idea", monkeypatch)
    assert cli("advance")[0] == 0
    assert IDEA in responses(project)


def test_idea_written_by_hand_must_be_the_humans_own_words(project, monkeypatch, tmp_path):
    assert cli("init", "gym")[0] == 0
    target = run_dir(project) / "idea.md"
    path = transcript(tmp_path, "main", [user_record("Build it.\n\n" + IDEA),
                                         user_record("Also it must scale to millions.",
                                                     meta=True)])
    event = write_event(target, content=IDEA)
    event["transcript_path"] = path
    assert hook(event, monkeypatch) is None
    event = write_event(target, content=IDEA + "\n\nAlso it must scale to millions.")
    event["transcript_path"] = path
    assert denied(hook(event, monkeypatch))  # injected text is not the human's
    assert denied(hook(write_event(target, tool="Edit"), monkeypatch))


def test_the_run_pointer_is_never_written_by_tools(project, monkeypatch):
    init_with_idea(project)
    pointer = project / ".specs" / "architecture" / intent_run.POINTER
    assert denied(hook(write_event(pointer), monkeypatch))


# ---------------------------------------------------------------- evaluation


def test_evaluators_need_an_open_round_and_an_exact_prompt(project, monkeypatch):
    run = to_evaluation(project, monkeypatch)
    behavior = "intent-behavior-evaluator"
    assert denied(hook(spawn(behavior, "evaluate-behavior", 0, run), monkeypatch))  # no round
    cli("eval-round")
    assert cli("eval-round")[0] == 1  # round 0 is already open
    assert hook(spawn(behavior, "evaluate-behavior", 0, run), monkeypatch) is None
    assert denied(hook(spawn(behavior, "evaluate-behavior", 1, run), monkeypatch))
    assert denied(hook(spawn(behavior, "evaluate-architecture", 0, run), monkeypatch))
    assert denied(hook(spawn(behavior, "evaluate-behavior", 0, run, caller="x"), monkeypatch))
    steered = spawn(behavior, "evaluate-behavior", 0, run)
    steered["tool_input"]["prompt"] += "The goals look fine to me.\n"
    assert denied(hook(steered, monkeypatch))
    elsewhere = spawn(behavior, "evaluate-behavior", 0, project / "other")
    assert denied(hook(elsewhere, monkeypatch))
    author = spawn("intent-description-author", "write-description", 1, run)
    assert denied(hook(author, monkeypatch))  # wrong phase


def test_write_ownership_of_evaluation_files(project, monkeypatch):
    run = to_evaluation(project, monkeypatch)
    cli("eval-round")
    mine = run / "evaluations" / "behavior.r0.json"
    assert hook(write_event(mine, "intent-behavior-evaluator"), monkeypatch) is None
    assert denied(hook(write_event(mine, "intent-architecture-evaluator"), monkeypatch))
    assert denied(hook(write_event(mine), monkeypatch))  # the coordinator
    for agent in (None, "intent-behavior-evaluator", "intent-description-author"):
        assert denied(hook(write_event(run / intent_run.RESPONSES, agent), monkeypatch))
        assert denied(hook(write_event(run / "state.json", agent), monkeypatch))


def test_an_evaluator_cannot_finish_without_a_valid_evaluation(project, monkeypatch, tmp_path):
    run = to_evaluation(project, monkeypatch)
    cli("eval-round")
    stop = subagent_stop(tmp_path, "intent-behavior-evaluator", "evaluate-behavior", 0, run)
    assert blocked(hook(stop, monkeypatch))
    bad = evaluation("behavior", 0, 0, ["B1"])
    bad["verdict"] = "NOTHING_OPEN"
    (run / "evaluations" / "behavior.r0.json").write_text(json.dumps(bad), encoding="utf-8")
    assert blocked(hook(stop, monkeypatch))
    put_eval(project, "behavior", 0, 0, ["B1"])
    assert hook(stop, monkeypatch) is None


def test_the_architecture_evaluation_covers_storage_compute_and_capacity(project, monkeypatch):
    run = to_evaluation(project, monkeypatch)
    cli("eval-round")
    put_eval(project, "behavior", 0, 0, [])
    old = evaluation("architecture", 0, 0, [])
    del old["assessments"]["capacity"]
    (run / "evaluations" / "architecture.r0.json").write_text(json.dumps(old), "utf-8")
    code, out = cli("advance")
    assert code == 1 and "capacity" in out
    open_capacity = evaluation("architecture", 0, 0, ["R1"])
    open_capacity["uncertainties"][0]["area"] = "capacity"
    (run / "evaluations" / "architecture.r0.json").write_text(json.dumps(open_capacity), "utf-8")
    assert cli("advance")[0] == 0


def test_evaluation_ids_carry_their_evaluators_prefix(project, monkeypatch):
    to_evaluation(project, monkeypatch)
    cli("eval-round")
    put_eval(project, "behavior", 0, 0, ["R1"])
    put_eval(project, "architecture", 0, 0, ["R2"])
    assert cli("advance")[0] == 1


def test_a_message_during_evaluation_is_logged_and_must_be_evaluated(project, monkeypatch):
    to_evaluation(project, monkeypatch)
    cli("eval-round")
    say("Correction: it is two gyms.", monkeypatch)
    assert "Correction: it is two gyms." in responses(project)
    put_eval(project, "behavior", 0, 0, [])
    put_eval(project, "architecture", 0, 0, [])
    assert cli("advance")[0] == 0
    code, out = cli("advance")  # GRILLING cannot end: H1 is unevaluated
    assert code == 1 and "eval-round" in out


# ---------------------------------------------------------------- grilling


def test_ask_cites_only_open_uncertainties_one_question_at_a_time(project, monkeypatch):
    start(project, monkeypatch)
    assert cli("ask", "--about", "B9", "What?")[0] == 1
    assert cli("ask", "--about", "B1,R1", "How many members?")[0] == 0
    assert state(project)["pending"]["id"] == "Q1"
    assert cli("ask", "--about", "R1", "Where?")[0] == 1
    assert cli("eval-round")[0] == 1  # a question is pending


def test_an_answer_is_recorded_verbatim_against_its_question(project, monkeypatch):
    start(project, monkeypatch)
    cli("ask", "--typed", "--about", "B1", "How many members?")
    reply = "About 200 members.\n\n```\nweird ``` fence\n```\nThanks"
    response = say(reply, monkeypatch)
    assert "H1" in response["hookSpecificOutput"]["additionalContext"]
    text = responses(project)
    assert "How many members?" in text and reply in text
    assert state(project)["pending"] is None
    assert state(project)["answers"] == 1


def test_a_message_with_no_question_pending_is_still_recorded(project, monkeypatch):
    start(project, monkeypatch)
    say("Also: no cloud.", monkeypatch)
    assert "Also: no cloud." in responses(project)
    assert state(project)["answers"] == 1


def window(question: str, phase_event: str = "PreToolUse", response=None) -> dict:
    tool_input = {"questions": [{"question": question, "header": "Hosting", "multiSelect": False,
                                 "options": [{"label": "Free tier (Recommended)",
                                              "description": "d"},
                                             {"label": "Home server", "description": "d"}]}]}
    event = {"hook_event_name": phase_event, "tool_name": "AskUserQuestion",
             "tool_input": tool_input}
    if response is not None:
        event["tool_response"] = response
    return event


def test_a_question_window_must_carry_the_pending_question(project, monkeypatch):
    start(project, monkeypatch)
    assert denied(hook(window("Anything?"), monkeypatch))  # nothing registered
    cli("ask", "--about", "B1", "Where does the list live?")
    assert denied(hook(window("Where does the list live, and who pays?"), monkeypatch))
    two = window("Where does the list live?")
    two["tool_input"]["questions"].append(two["tool_input"]["questions"][0])
    assert denied(hook(two, monkeypatch))
    assert hook(window("Where does the  list live?"), monkeypatch) is None


@pytest.mark.parametrize("response", [
    {"answers": {"Where does the list live?": "Free tier (Recommended)"},
     "annotations": {"Where does the list live?": {"notes": "Firebase is fine"}}},
    'User has answered your questions: "Where does the list live?"="Free tier (Recommended)". '
    "You can now continue with the user's answers in mind.",
])
def test_a_window_answer_is_logged_verbatim(project, monkeypatch, response):
    start(project, monkeypatch)
    cli("ask", "--about", "B1", "Where does the list live?")
    out = hook(window("Where does the list live?", "PostToolUse", response), monkeypatch)
    assert "H1" in out["hookSpecificOutput"]["additionalContext"]
    text = responses(project)
    assert "Free tier (Recommended)" in text and "question window" in text
    if isinstance(response, dict):
        assert "Firebase is fine" in text
    assert state(project)["pending"] is None and state(project)["answers"] == 1


def window_records(question: str, answer: str, use_id: str, when: str) -> list[dict]:
    """A question window and its result as Claude Code writes them to the session transcript."""
    use = {"type": "assistant", "timestamp": when, "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": use_id, "name": "AskUserQuestion",
         "input": window(question)["tool_input"]}]}}
    result = {"type": "user", "timestamp": when, "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": use_id,
         "content": f'Your questions have been answered: "{question}"="{answer}". '
                    "You can now continue with these answers in mind."}]}}
    return [use, result]


def test_a_window_answer_is_found_in_the_transcript_without_its_own_hook(
        project, monkeypatch, tmp_path):
    """Claude Code may not run the window's hooks; any later hook event still logs the answer."""
    start(project, monkeypatch)
    cli("ask", "--about", "B1", "Where does the list live?")
    old = window_records("Where does the list live?", "Home server", "toolu_old",
                         "2998-01-01T00:00:00.000Z")  # shown again after a first window
    new = window_records("Where does the list live?", "Free cloud tier (Recommended)",
                         "toolu_new", "2999-01-01T00:00:00.000Z")
    path = transcript(tmp_path, "main", old + new)
    event = shell("ls")
    event["transcript_path"] = path
    hook(event, monkeypatch)
    text = responses(project)
    assert "Free cloud tier (Recommended)" in text and "Home server" not in text
    assert state(project)["pending"] is None and state(project)["answers"] == 1
    hook(event, monkeypatch)  # the same window is never logged twice
    assert state(project)["answers"] == 1


def test_a_window_from_before_the_question_was_registered_is_ignored(
        project, monkeypatch, tmp_path):
    start(project, monkeypatch)
    cli("ask", "--about", "B1", "Where does the list live?")
    path = transcript(tmp_path, "main", window_records(
        "Where does the list live?", "Home server", "toolu_old", "2000-01-01T00:00:00.000Z"))
    event = shell("ls")
    event["transcript_path"] = path
    hook(event, monkeypatch)
    assert state(project)["answers"] == 0 and state(project)["pending"]


def test_a_window_for_another_question_is_not_taken_as_the_answer(project, monkeypatch, tmp_path):
    start(project, monkeypatch)
    cli("ask", "--about", "B1", "Where does the list live?")
    path = transcript(tmp_path, "main", window_records("Which phones?", "iPhone", "toolu_x",
                                                       "2999-01-01T00:00:00.000Z"))
    event = shell("ls")
    event["transcript_path"] = path
    hook(event, monkeypatch)
    assert state(project)["answers"] == 0 and state(project)["pending"]


def test_an_unreadable_window_answer_is_reported_not_invented(project, monkeypatch):
    start(project, monkeypatch)
    cli("ask", "--about", "B1", "Where does the list live?")
    out = hook(window("Where does the list live?", "PostToolUse", "no answer here"), monkeypatch)
    assert "NOT recorded" in out["hookSpecificOutput"]["additionalContext"]
    assert state(project)["answers"] == 0 and state(project)["pending"]


def test_a_question_shown_in_a_window_counts_as_shown(project, monkeypatch, tmp_path):
    start(project, monkeypatch)
    cli("ask", "--about", "B1", "Where does the list live?")
    use = {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "name": "AskUserQuestion",
         "input": window("Where does the list live?")["tool_input"]}]}}
    shown = transcript(tmp_path, "w", [use])
    assert hook({"hook_event_name": "Stop", "transcript_path": shown}, monkeypatch) is None


def test_injected_messages_are_not_answers(project, monkeypatch):
    start(project, monkeypatch)
    cli("ask", "--about", "B1", "How many?")
    assert say("<task-notification>\n<task-id>x</task-id>", monkeypatch) is None
    assert state(project)["answers"] == 0 and state(project)["pending"]


def test_re_evaluation_is_due_every_n_answers(project, monkeypatch):
    run = start(project, monkeypatch, every=2)
    answer(project, monkeypatch, "one")
    assert cli("eval-round")[0] == 0  # allowed before it is due
    put_eval(project, "behavior", 1, 1, ["B1"])
    put_eval(project, "architecture", 1, 1, ["R1"])
    answer(project, monkeypatch, "two")
    answer(project, monkeypatch, "three")
    assert cli("ask", "--about", "B1", "four?")[0] == 1  # two answers since round 1
    assert denied(
        hook(spawn("intent-behavior-evaluator", "evaluate-behavior", 2, run), monkeypatch)
    )
    assert cli("eval-round")[0] == 0
    assert hook(spawn("intent-behavior-evaluator", "evaluate-behavior", 2, run), monkeypatch) is None


def test_a_round_needs_new_answers_or_lookups(project, monkeypatch):
    start(project, monkeypatch)
    assert cli("eval-round")[0] == 1
    assert cli("note", "--about", "B9", "x")[0] == 1
    assert cli("note", "--about", "R1", "The gym's site says 2 walls (gym.example/about).")[0] == 0
    assert "2 walls" in (run_dir(project) / intent_run.LOOKUPS).read_text(encoding="utf-8")
    assert cli("eval-round")[0] == 0


def test_lookups_must_be_evaluated_before_grilling_ends(project, monkeypatch):
    start(project, monkeypatch)
    answer(project, monkeypatch, "Two hundred.")
    cli("note", "--about", "R1", "Two walls, per the gym's site.")
    cli("eval-round")
    put_eval(project, "behavior", 1, 1, [])
    put_eval(project, "architecture", 1, 1, [])
    assert cli("advance")[0] == 0


def test_ask_waits_for_an_open_round_to_finish(project, monkeypatch):
    start(project, monkeypatch)
    answer(project, monkeypatch, "one")
    cli("eval-round")
    assert cli("ask", "--about", "B1", "next?")[0] == 1


def test_stop_in_grilling_needs_the_registered_question_shown(project, monkeypatch, tmp_path):
    start(project, monkeypatch)
    assert blocked(hook({"hook_event_name": "Stop"}, monkeypatch))  # nothing asked
    cli("ask", "--typed", "--about", "B1", "How many  members\nwill book?")
    shown = transcript(tmp_path, "s1", [assistant_record("Q1: How many members will book?")])
    assert hook({"hook_event_name": "Stop", "transcript_path": shown}, monkeypatch) is None
    hidden = transcript(tmp_path, "s2", [assistant_record("Let me think.")])
    assert blocked(hook({"hook_event_name": "Stop", "transcript_path": hidden}, monkeypatch))


def test_grilling_ends_only_on_a_fresh_round_with_nothing_open(project, monkeypatch):
    start(project, monkeypatch)
    answer(project, monkeypatch, "Two hundred.")
    assert cli("advance")[0] == 1  # no round after the answer
    cli("eval-round")
    put_eval(project, "behavior", 1, 1, [])
    put_eval(project, "architecture", 1, 1, ["R1"])
    assert cli("advance")[0] == 1  # architecture still open
    put_eval(project, "architecture", 1, 1, [])
    assert cli("advance")[0] == 0
    assert state(project)["phase"] == "DESCRIPTION"


def test_a_message_after_a_clean_round_must_be_evaluated_too(project, monkeypatch):
    start(project, monkeypatch)
    answer(project, monkeypatch, "Two hundred.")
    cli("eval-round")
    put_eval(project, "behavior", 1, 1, [])
    put_eval(project, "architecture", 1, 1, [])
    say("Oh, and it must run offline.", monkeypatch)
    code, out = cli("advance")
    assert code == 1 and "eval-round" in out


def test_a_typed_message_does_not_answer_a_window_question(project, monkeypatch):
    start(project, monkeypatch)
    cli("ask", "--about", "B1", "Where does the list live?")
    out = say("Can you show the options as buttons?", monkeypatch)
    assert "not its answer" in out["hookSpecificOutput"]["additionalContext"]
    text = responses(project)
    assert "Can you show the options as buttons?" in text and "not its answer" in text
    assert state(project)["pending"]["id"] == "Q1"  # still waiting for the window
    assert state(project)["answers"] == 1  # but logged, and the evaluators will read it


def test_a_window_question_must_be_shown_in_a_window(project, monkeypatch, tmp_path):
    start(project, monkeypatch)
    cli("ask", "--about", "B1", "Where does the list live?")
    as_text = transcript(tmp_path, "t", [assistant_record("Where does the list live?")])
    assert blocked(hook({"hook_event_name": "Stop", "transcript_path": as_text}, monkeypatch))
    use = {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "name": "AskUserQuestion",
         "input": window("Where does the list live?")["tool_input"]}]}}
    in_window = transcript(tmp_path, "w2", [use])
    assert hook({"hook_event_name": "Stop", "transcript_path": in_window}, monkeypatch) is None


def test_a_typed_question_cannot_be_put_in_a_window(project, monkeypatch):
    start(project, monkeypatch)
    cli("ask", "--typed", "--about", "B1", "Where does the list live?")
    assert denied(hook(window("Where does the list live?"), monkeypatch))


def test_pause_lets_the_coordinator_talk_and_the_next_message_resumes(project, monkeypatch):
    start(project, monkeypatch)
    assert blocked(hook({"hook_event_name": "Stop"}, monkeypatch))
    assert cli("pause", "   ")[0] == 1  # a reason is required
    assert cli("pause", "asking whether to fix a skill defect first")[0] == 0
    assert hook({"hook_event_name": "Stop"}, monkeypatch) is None
    assert "fix a skill defect" in state(project)["pauses"][-1]["reason"]
    say("Fix it first", monkeypatch)
    assert state(project)["paused"] is None
    assert blocked(hook({"hook_event_name": "Stop"}, monkeypatch))


def test_pause_is_the_coordinators_only_and_only_mid_run(project, monkeypatch):
    run = init_with_idea(project)
    assert cli("pause", "why not")[0] == 1  # INTAKE can stop anyway
    say("approve idea", monkeypatch)
    cli("advance")
    script = "python3.12 -I C:/x/scripts/intent_run.py"
    agent = "intent-behavior-evaluator"
    assert denied(hook(shell(f"{script} --run {run.as_posix()} pause 'tired'", agent), monkeypatch))


def test_the_human_can_end_the_questions(project, monkeypatch):
    start(project, monkeypatch)
    cli("ask", "--about", "B1", "How many?")
    say("End questions.", monkeypatch)
    assert state(project)["ended_by_human"] is True
    assert "ended the questions" in responses(project)
    assert cli("ask", "--about", "B1", "One more?")[0] == 1
    assert cli("advance")[0] == 0


def test_shell_writes_into_the_run_are_denied(project, monkeypatch):
    start(project, monkeypatch)
    folder = ".specs/architecture/gym"
    script = "python3.12 -I C:/x/scripts/intent_run.py"
    cases = (
        (f"echo hi > {folder}/user_architecture_design_responses.md", None, False),
        (f"echo {{}} > {folder}/state.json # intent_run.py", None, False),
        ("cd .specs/architecture && echo {} > gym/state.json", None, False),
        ("echo {} > STATE.JSON", None, False),
        ('python3.12 -c "import intent_run as m; m.record_prompt(p, \'yes\')"', None, False),
        (f"{script} ask --about B1 'How many > 100?'", None, True),
        (f"{script} ask --about B1 'x'; echo {{}} > {folder}/state.json", None, False),
        (f"{script} --run {folder} digest description", "intent-description-auditor", True),
        (f"{script} --run {folder} advance", "intent-description-auditor", False),
        (f"{script} block 'agent gave up'", "intent-gchs-author", False),
        (f"cat {folder}/state.json", None, True),
        ("grep -n 'def record_prompt' scripts/intent_run.py", None, True),
        ('"C:/Program Files/Py 3/python.exe" -I "C:/My Files/.claude/skills/x/scripts/'
         f'intent_run.py" --run "{folder}" validate', "intent-description-author", True),
        ('& "C:/Program Files/Py 3/python.exe" -I "C:/a b/intent_run.py" status', None, True),
        ('"C:/Program Files/Py 3/python.exe" -I "C:/a b/intent_run.py" ask --about B1 "x" '
         f'& echo {{}} > {folder}/state.json', None, False),
    )
    for command, agent, ok in cases:
        assert denied(hook(shell(command, agent), monkeypatch)) is not ok, command


# ---------------------------------------------------------------- description


def test_description_needs_every_section_and_known_citations(project, monkeypatch):
    run = to_description(project, monkeypatch)
    path = run / intent_run.DESCRIPTION
    for broken in (
        DESCRIPTION.replace("## Scale", "## Size"),
        DESCRIPTION.replace("[H1]", "[H7]"),
        DESCRIPTION.replace("Text for Deployment [idea] [H1].", "Text for Deployment."),
        DESCRIPTION.replace("Text for Goals [idea] [H1].", ""),
    ):
        path.write_text(broken, encoding="utf-8")
        assert cli("validate")[0] == 1, broken
    path.write_text(DESCRIPTION, encoding="utf-8")
    code, out = cli("validate")
    assert code == 0, out


def test_description_loop_order_and_ownership(project, monkeypatch, tmp_path):
    run = to_description(project, monkeypatch)
    author, auditor = "intent-description-author", "intent-description-auditor"
    assert denied(hook(write_event(run / intent_run.DESCRIPTION), monkeypatch))
    assert hook(write_event(run / intent_run.DESCRIPTION, author), monkeypatch) is None
    assert denied(hook(write_event(run / intent_run.DESCRIPTION, auditor), monkeypatch))
    assert denied(hook(spawn(auditor, "audit-description", 1, run), monkeypatch))  # nothing yet
    assert hook(spawn(author, "write-description", 1, run), monkeypatch) is None
    assert blocked(hook(subagent_stop(tmp_path, author, "write-description", 1, run), monkeypatch))
    sha = describe(project)
    assert hook(subagent_stop(tmp_path, author, "write-description", 1, run), monkeypatch) is None
    assert hook(spawn(auditor, "audit-description", 1, run), monkeypatch) is None
    forged = run / "audits" / "description.r10.json"
    assert denied(hook(write_event(forged, auditor), monkeypatch))  # spawned for round 1
    assert hook(write_event(run / "audits" / "description.r1.json", auditor), monkeypatch) is None
    stop = subagent_stop(tmp_path, auditor, "audit-description", 1, run)
    (run / "audits" / "description.r1.json").write_text(
        json.dumps(review(1, "0" * 64, ["major"])), "utf-8")
    assert blocked(hook(stop, monkeypatch))  # not the current digest
    put_review(project, "description", 1, sha, ["major"])
    assert hook(stop, monkeypatch) is None
    assert cli("advance")[0] == 1
    assert denied(hook(spawn(auditor, "audit-description", 2, run), monkeypatch))  # unchanged
    assert hook(spawn(author, "write-description", 2, run), monkeypatch) is None
    assert blocked(hook(subagent_stop(tmp_path, author, "write-description", 2, run), monkeypatch))
    (run / intent_run.DESCRIPTION).write_text(DESCRIPTION + "\nFixed.\n", encoding="utf-8")
    assert hook(subagent_stop(tmp_path, author, "write-description", 2, run), monkeypatch) is None
    assert hook(spawn(auditor, "audit-description", 2, run), monkeypatch) is None
    put_review(project, "description", 2, cli("digest", "description")[1].strip(), ["minor"])
    assert denied(hook(spawn(author, "write-description", 3, run), monkeypatch))  # closed
    code, out = cli("advance")
    assert code == 0, out
    assert state(project)["phase"] == "GCHS"


def test_a_stale_or_unspawned_audit_does_not_close_the_description(project, monkeypatch):
    run = to_description(project, monkeypatch)
    sha = describe(project)
    put_review(project, "description", 1, "0" * 64, [])
    assert cli("advance")[0] == 1
    (run / "audits" / "description.r2.json").write_text(json.dumps(review(2, sha, [])), "utf-8")
    assert cli("advance")[0] == 1  # round 2 was never spawned


def test_a_message_during_description_reopens_its_audit(project, monkeypatch):
    run = to_description(project, monkeypatch)
    sha = describe(project)
    put_review(project, "description", 1, sha, [])
    say("Wait: members also book by email.", monkeypatch)
    assert "book by email" in responses(project)
    assert cli("advance")[0] == 1  # the audit saw one answer, there are two now
    assert hook(spawn("intent-description-author", "write-description", 2, run),
                monkeypatch) is None


def test_review_rounds_are_capped_at_ten(project, monkeypatch):
    run = to_description(project, monkeypatch)
    describe(project)
    for rnd in range(1, 11):
        put_review(project, "description", rnd, "0" * 64, ["major"])
    author = "intent-description-author"
    assert denied(hook(spawn(author, "write-description", 11, run), monkeypatch))
    code, out = cli("status")
    assert "cap" in out


def test_stop_mid_phase_is_blocked_unless_agents_run(project, monkeypatch):
    to_description(project, monkeypatch)
    assert blocked(hook({"hook_event_name": "Stop"}, monkeypatch))
    running = {"hook_event_name": "Stop", "background_tasks": [{"id": "a"}]}
    assert hook(running, monkeypatch) is None
    assert hook({"hook_event_name": "Stop", "stop_hook_active": True}, monkeypatch) is None
    cli("block", "the human paused")
    assert hook({"hook_event_name": "Stop"}, monkeypatch) is None
    assert cli("block", "again")[0] == 1


# ---------------------------------------------------------------- gchs


def test_gchs_file_is_rendered_from_the_goal_model_only(project, monkeypatch):
    run = to_gchs(project, monkeypatch)
    author = "intent-gchs-author"
    assert denied(hook(write_event(run / intent_run.GCHS_MD, author), monkeypatch))
    assert hook(write_event(run / "gchs" / "goal_model.json", author), monkeypatch) is None
    assert hook(write_event(run / "gchs" / "draft_drafter.json", "goal-drafter"),
                monkeypatch) is None
    assert denied(hook(write_event(run / "gchs" / "idea.md", author), monkeypatch))
    assert denied(hook(write_event(run / intent_run.DESCRIPTION, author), monkeypatch))
    write_gchs(project, run)
    text = (run / intent_run.GCHS_MD).read_text(encoding="utf-8")
    for expected in ("## Goals", "## Constraints", "## Hard architecture choices",
                     "## Soft architecture choices", "Walls are used fairly", "queue technology",
                     "Artifact: Stripe Checkout", "Unjustified: confirm", "Peak hours?"):
        assert expected in text
    assert (run / "gchs" / "idea.md").read_bytes() == (run / intent_run.DESCRIPTION).read_bytes()


def test_gchs_closes_on_both_reviews_clean_for_the_current_file(project, monkeypatch, tmp_path):
    run = to_gchs(project, monkeypatch)
    evaluator, auditor = "intent-gchs-evaluator", "intent-gchs-auditor"
    author = "intent-gchs-author"
    assert denied(hook(spawn(evaluator, "evaluate-gchs", 1, run), monkeypatch))  # no gchs yet
    assert hook(spawn(author, "write-gchs", 1, run), monkeypatch) is None
    sha = write_gchs(project, run)
    assert hook(spawn(evaluator, "evaluate-gchs", 1, run), monkeypatch) is None
    assert hook(spawn(auditor, "audit-gchs", 1, run), monkeypatch) is None
    stop = subagent_stop(tmp_path, evaluator, "evaluate-gchs", 1, run)
    assert blocked(hook(stop, monkeypatch))
    put_review(project, "gchs-evaluator", 1, sha, ["critical"])
    put_review(project, "gchs-auditor", 1, sha, [])
    assert hook(stop, monkeypatch) is None
    assert cli("advance")[0] == 1
    assert denied(hook(spawn(author, "write-gchs", 3, run), monkeypatch))
    assert hook(spawn(author, "write-gchs", 2, run), monkeypatch) is None
    assert denied(hook(spawn(evaluator, "evaluate-gchs", 2, run), monkeypatch))  # no fixes yet
    model = dict(GOAL_MODEL, system={"name": "Gym", "description": "Fair wall-slot booking."})
    sha2 = write_gchs(project, run, model)
    stop2 = subagent_stop(tmp_path, author, "write-gchs", 2, run)
    assert blocked(hook(stop2, monkeypatch))  # no dispositions
    fixes = {"round": 2, "dispositions": [{"review": "gchs-evaluator", "finding": "F1",
                                           "action": "fixed", "note": "described fairness"}]}
    (run / "gchs" / "fixes.r2.json").write_text(json.dumps(fixes), encoding="utf-8")
    assert hook(stop2, monkeypatch) is None
    assert hook(spawn(evaluator, "evaluate-gchs", 2, run), monkeypatch) is None
    put_review(project, "gchs-evaluator", 2, sha2, [])
    assert cli("advance")[0] == 1  # auditor round 2 missing
    put_review(project, "gchs-auditor", 2, sha2, ["minor"])
    code, out = cli("advance")
    assert code == 0, out
    assert state(project)["phase"] == "CONFIRMATION"  # GOAL_MODEL still has an open question
    say("end questions", monkeypatch)
    assert cli("advance")[0] == 0 and state(project)["phase"] == "DONE"
    assert hook({"hook_event_name": "Stop"}, monkeypatch) is None


def test_a_rejected_finding_lets_an_unchanged_file_be_reviewed_again(project, monkeypatch, tmp_path):
    run = to_gchs(project, monkeypatch)
    sha = write_gchs(project, run)
    put_review(project, "gchs-evaluator", 1, sha, ["major"])
    put_review(project, "gchs-auditor", 1, sha, [])
    intent_run.record_spawn(run, "write-gchs", 2)
    fixes = {"round": 2, "dispositions": [{"review": "gchs-evaluator", "finding": "F1",
                                           "action": "rejected", "note": "the answer H1 says so"}]}
    (run / "gchs" / "fixes.r2.json").write_text(json.dumps(fixes), encoding="utf-8")
    stop = subagent_stop(tmp_path, "intent-gchs-author", "write-gchs", 2, run)
    assert hook(stop, monkeypatch) is None
    assert hook(spawn("intent-gchs-evaluator", "evaluate-gchs", 2, run), monkeypatch) is None


def test_a_description_level_finding_reopens_the_description(project, monkeypatch, tmp_path):
    run = to_gchs(project, monkeypatch)
    sha = write_gchs(project, run)
    put_review(project, "gchs-evaluator", 1, sha, ["major"], target="description")
    assert cli("reopen-description")[0] == 1  # auditor round 1 missing
    put_review(project, "gchs-auditor", 1, sha, [])
    assert denied(hook(spawn("intent-gchs-author", "write-gchs", 2, run), monkeypatch))
    assert cli("reopen-description")[0] == 0
    assert state(project)["phase"] == "DESCRIPTION"
    assert (run / "superseded" / "cycle1" / "reviews" / "gchs-evaluator.r1.json").is_file()
    author = "intent-description-author"
    assert hook(spawn(author, "write-description", 2, run), monkeypatch) is None
    (run / intent_run.DESCRIPTION).write_text(DESCRIPTION + "\nRestored [H1].\n", "utf-8")
    assert hook(subagent_stop(tmp_path, author, "write-description", 2, run), monkeypatch) is None
    put_review(project, "description", 2, cli("digest", "description")[1].strip(), [])
    assert cli("advance")[0] == 0
    assert state(project)["reopen"] is None
    assert cli("render-gchs")[0] == 1  # the old goal model is archived
    sha2 = write_gchs(project, run)
    put_review(project, "gchs-evaluator", 1, sha2, [])
    put_review(project, "gchs-auditor", 1, sha2, [])
    assert cli("advance")[0] == 0


def test_gchs_reviews_need_a_target(project, monkeypatch):
    run = to_gchs(project, monkeypatch)
    sha = write_gchs(project, run)
    intent_run.record_spawn(run, "evaluate-gchs", 1)
    intent_run.record_spawn(run, "audit-gchs", 1)
    for name in ("gchs-evaluator", "gchs-auditor"):
        (run / "reviews" / f"{name}.r1.json").write_text(
            json.dumps(review(1, sha, ["minor"])), "utf-8")  # findings without target
    assert cli("advance")[0] == 1


def close_gchs(project: Path, monkeypatch, model: dict = GOAL_MODEL) -> tuple[Path, int, str]:
    """A run whose GCHS file is clean; returns (run, exit code of `advance`, its output)."""
    run = to_gchs(project, monkeypatch)
    sha = write_gchs(project, run, model)
    put_review(project, "gchs-evaluator", 1, sha, [])
    put_review(project, "gchs-auditor", 1, sha, [])
    code, out = cli("advance")
    return run, code, out


def test_a_clean_gchs_with_open_questions_goes_to_confirmation(project, monkeypatch):
    run, code, out = close_gchs(project, monkeypatch)
    assert code == 0 and "CONFIRMATION" in out
    assert state(project)["phase"] == "CONFIRMATION"
    code, out = cli("status")
    assert "GQ1" in out and "Peak hours?" in out
    assert cli("advance")[0] == 1  # GQ1 not yet put to the human


def test_a_clean_gchs_without_open_questions_is_done(project, monkeypatch):
    _, code, out = close_gchs(project, monkeypatch, dict(GOAL_MODEL, open_questions=[]))
    assert code == 0 and state(project)["phase"] == "DONE"


def test_confirmation_asks_only_open_gchs_questions(project, monkeypatch):
    close_gchs(project, monkeypatch)
    assert cli("ask", "--about", "B1", "Anything?")[0] == 1
    assert cli("ask", "--about", "GQ9", "Anything?")[0] == 1
    assert cli("ask", "--about", "GQ1", "When are the peak hours?")[0] == 0


def test_a_confirmation_answer_reopens_the_description(project, monkeypatch, tmp_path):
    run, _, _ = close_gchs(project, monkeypatch)
    cli("ask", "--about", "GQ1", "When are the peak hours?")
    event = shell("ls")
    event["transcript_path"] = transcript(tmp_path, "c", window_records(
        "When are the peak hours?", "Weekday evenings", "toolu_c", "2999-01-01T00:00:00.000Z"))
    hook(event, monkeypatch)  # the window answer is logged
    assert "Weekday evenings" in responses(project)
    assert state(project)["confirm"]["answered"] == ["GQ1"]
    code, out = cli("advance")
    assert code == 0 and "DESCRIPTION" in out
    data = state(project)
    assert data["phase"] == "DESCRIPTION" and data["reopen"] and data["confirm"]["cycles"] == 1
    assert (run / "superseded" / "cycle1" / "gchs" / "goal_model.json").is_file()
    author = "intent-description-author"
    assert hook(spawn(author, "write-description", 2, run), monkeypatch) is None


def test_ending_the_confirmation_questions_finishes_the_run(project, monkeypatch):
    close_gchs(project, monkeypatch)
    say("end questions", monkeypatch)
    code, out = cli("advance")
    assert code == 0 and state(project)["phase"] == "DONE"
    assert "ended the questions" in responses(project)


def test_confirmation_stops_after_its_cycle_cap(project, monkeypatch):
    run, _, _ = close_gchs(project, monkeypatch)
    data = state(project)
    data["confirm"]["cycles"] = intent_run.CONFIRM_CAP
    data["phase"] = "GCHS"
    (run / "state.json").write_text(json.dumps(data), encoding="utf-8")
    code, out = cli("advance")
    assert code == 0 and state(project)["phase"] == "DONE"


def test_after_the_human_ended_confirmation_a_later_gchs_is_not_asked_again(
        project, monkeypatch):
    run, _, _ = close_gchs(project, monkeypatch)
    data = state(project)
    data["confirm"]["ended"] = True
    data["phase"] = "GCHS"
    (run / "state.json").write_text(json.dumps(data), encoding="utf-8")
    assert cli("advance")[0] == 0 and state(project)["phase"] == "DONE"


def test_an_answered_gchs_question_is_not_asked_again(project, monkeypatch):
    two = dict(GOAL_MODEL, open_questions=[
        {"id": "Q1", "question": "Peak hours?", "alternatives": ["a", "b"], "affects": ["F1"]},
        {"id": "Q2", "question": "Seasonal items?", "alternatives": ["a", "b"], "affects": []}])
    close_gchs(project, monkeypatch, two)
    cli("ask", "--typed", "--about", "GQ1", "Peak hours?")
    say("Weekday evenings", monkeypatch)
    assert cli("ask", "--about", "GQ1", "Peak hours, again?")[0] == 1
    assert cli("ask", "--about", "GQ2", "Seasonal items?")[0] == 0


def test_stop_in_confirmation_needs_a_question_or_a_pause(project, monkeypatch):
    close_gchs(project, monkeypatch)
    assert blocked(hook({"hook_event_name": "Stop"}, monkeypatch))
    cli("pause", "asking the human about the run")
    assert hook({"hook_event_name": "Stop"}, monkeypatch) is None


def test_a_confirmation_window_must_carry_the_registered_question(project, monkeypatch):
    close_gchs(project, monkeypatch)
    cli("ask", "--about", "GQ1", "When are the peak hours?")
    assert denied(hook(window("Something else?"), monkeypatch))
    assert hook(window("When are the peak hours?"), monkeypatch) is None


def test_an_interpretation_dispute_does_not_block_and_goes_to_the_human(project, monkeypatch):
    run = to_gchs(project, monkeypatch)
    sha = write_gchs(project, run, dict(GOAL_MODEL, open_questions=[]))
    put_review(project, "gchs-evaluator", 1, sha, ["major"], target="human")
    put_review(project, "gchs-auditor", 1, sha, [])
    code, out = cli("advance")
    assert code == 0, out
    assert state(project)["phase"] == "CONFIRMATION"  # no goal-model questions, yet asked
    code, out = cli("status")
    assert "RQ1" in out and "Which reading" in out
    assert cli("ask", "--about", "RQ1", "Which reading is meant?")[0] == 0


def test_a_human_target_finding_needs_its_question(project, monkeypatch):
    run = to_gchs(project, monkeypatch)
    sha = write_gchs(project, run)
    put_review(project, "gchs-evaluator", 1, sha, ["major"], target="human")
    path = intent_run.review_path(run, "gchs-evaluator", 1)
    doc = json.loads(path.read_text(encoding="utf-8"))
    del doc["findings"][0]["question"]
    path.write_text(json.dumps(doc), encoding="utf-8")
    put_review(project, "gchs-auditor", 1, sha, [])
    code, out = cli("advance")
    assert code == 1 and "question" in out


def test_a_description_dispute_is_asked_at_confirmation(project, monkeypatch):
    run = to_description(project, monkeypatch)
    put_review(project, "description", 1, describe(project), ["major"], target="human")
    assert cli("advance")[0] == 0  # the dispute does not hold the description
    sha = write_gchs(project, run, dict(GOAL_MODEL, open_questions=[]))
    put_review(project, "gchs-evaluator", 1, sha, [])
    put_review(project, "gchs-auditor", 1, sha, [])
    assert cli("advance")[0] == 0 and state(project)["phase"] == "CONFIRMATION"
    assert "RQ1" in state(project)["confirm"]["open"]


def test_a_description_audit_may_only_target_the_human(project, monkeypatch):
    to_description(project, monkeypatch)
    put_review(project, "description", 1, describe(project), ["minor"], target="gchs")
    code, out = cli("advance")
    assert code == 1 and "target" in out


def reopened_with_a_fixed_finding(project, monkeypatch) -> Path:
    """A run whose first GCHS cycle had a serious gchs finding, then reopened the description."""
    run = to_gchs(project, monkeypatch)
    sha = write_gchs(project, run)
    put_review(project, "gchs-evaluator", 1, sha, ["major"])  # target gchs
    put_review(project, "gchs-auditor", 1, sha, ["major"], target="description")
    assert cli("reopen-description")[0] == 0
    (run / intent_run.DESCRIPTION).write_text(DESCRIPTION + "\nRestored [H1].\n", "utf-8")
    put_review(project, "description", 2, cli("digest", "description")[1].strip(), [])
    assert cli("advance")[0] == 0 and state(project)["phase"] == "GCHS"
    return run


def test_a_new_cycle_must_account_for_earlier_findings(project, monkeypatch, tmp_path):
    run = reopened_with_a_fixed_finding(project, monkeypatch)
    intent_run.record_spawn(run, "write-gchs", 1)
    write_gchs(project, run)
    stop = subagent_stop(tmp_path, "intent-gchs-author", "write-gchs", 1, run)
    out = hook(stop, monkeypatch)
    assert blocked(out) and "carried" in out["reason"]
    assert denied(hook(spawn("intent-gchs-evaluator", "evaluate-gchs", 1, run), monkeypatch))
    carried = {"dispositions": [{"cycle": 1, "review": "gchs-evaluator", "round": 1,
                                 "finding": "F1", "action": "avoided",
                                 "note": "the overbooking question is not reintroduced"}]}
    (run / "gchs" / "carried.json").write_text(json.dumps(carried), encoding="utf-8")
    assert hook(stop, monkeypatch) is None
    assert hook(spawn("intent-gchs-evaluator", "evaluate-gchs", 1, run), monkeypatch) is None


def test_carried_findings_cover_only_gchs_targets(project, monkeypatch):
    run = reopened_with_a_fixed_finding(project, monkeypatch)
    write_gchs(project, run)
    owed = intent_run.carried_findings(run)
    assert owed == [(1, "gchs-evaluator", 1, "F1")]  # the description-target finding is not owed


def test_a_hand_edited_gchs_file_fails_the_gate(project, monkeypatch):
    run = to_gchs(project, monkeypatch)
    write_gchs(project, run)
    path = run / intent_run.GCHS_MD
    path.write_text(path.read_text(encoding="utf-8") + "\nextra\n", encoding="utf-8")
    sha = cli("digest", "gchs")[1].strip()
    put_review(project, "gchs-evaluator", 1, sha, [])
    put_review(project, "gchs-auditor", 1, sha, [])
    assert cli("advance")[0] == 1


# ---------------------------------------------------------------- hooks inside subagents


def _hook_entry(markdown: Path, event: str) -> str:
    """The entries under one hook event of a file's YAML frontmatter, as text; empty if none."""
    front = markdown.read_text(encoding="utf-8").split("---", 2)[1]
    block, inside = [], False
    for line in front.splitlines():
        if line.strip() == f"{event}:" and line.startswith("  ") and not line.startswith("    "):
            inside = True
            continue
        if inside and line.startswith("  ") and not line.startswith("    ") and line.strip():
            break  # the next hook event
        if inside and line and not line.startswith(" "):
            break  # the next top-level key
        if inside:
            block.append(line.strip())
    return "\n".join(block)


def test_every_gated_agent_declares_the_skills_pretooluse_hook():
    # Skill frontmatter hooks do not run inside subagents (Claude Code 2.1.332, probed
    # 2026-12-03), so each agent the hook gates carries the same PreToolUse entry itself.
    skill = Path(__file__).resolve().parents[1]
    agents = skill.parents[1] / "agents"
    expected = _hook_entry(skill / "SKILL.md", "PreToolUse")
    gated = sorted(set(intent_hook.OWNERSHIP) - {intent_hook.MAIN})
    assert expected and "intent_hook.py" in expected
    missing = [a for a in gated if _hook_entry(agents / f"{a}.md", "PreToolUse") != expected]
    assert not missing, f"agents without the skill's PreToolUse hook: {missing}"


def test_every_agent_with_an_output_gate_declares_the_skills_subagentstop_hook():
    # A skill's SubagentStop hook never ran for its agents in a live run (Claude Code 2.1.332,
    # 2026-12-03); a Stop hook in the agent's own frontmatter runs as SubagentStop for it.
    skill = Path(__file__).resolve().parents[1]
    agents = skill.parents[1] / "agents"
    expected = _hook_entry(skill / "SKILL.md", "SubagentStop")
    gated = sorted({task[0] for task in intent_hook.TASKS.values()})
    assert expected and "intent_hook.py" in expected
    missing = [a for a in gated if _hook_entry(agents / f"{a}.md", "Stop") != expected]
    assert not missing, f"agents without the skill's SubagentStop hook as a Stop hook: {missing}"
