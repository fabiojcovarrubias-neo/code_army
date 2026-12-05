"""Behaviour of the use-code-army handoff (code_army_handoff.py) between a finished
capturing-architecture-intent run and a designing-c4-architecture run.

The capture run is a snapshot of a real finished run (`fixtures/trial-grocery-list`). Every test
drives the real CLIs (`code_army_handoff.py`, `c4_model.py`) and the real hooks of both skills,
with hook events shaped as Claude Code sends them.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shutil
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[1]
FIXTURE = HERE / "fixtures" / "trial-grocery-list"
RUN_ID = "trial-grocery-list"


def _load(name: str, path: Path):
    sys.path.insert(0, str(path.parent))  # the hooks import their sibling scripts
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


handoff = _load("code_army_handoff", SKILLS / "use-code-army" / "scripts" / "code_army_handoff.py")
# The two skills exactly as the handoff found them (beside it, else installed), with their hooks.
c4_model = handoff.c4_model
intent_run = handoff.intent_run
c4_hook = _load("c4_hook", Path(c4_model.__file__).with_name("c4_hook.py"))
intent_hook = _load("intent_hook", Path(intent_run.__file__).with_name("intent_hook.py"))
goal_model = intent_run.goal_model_module()


# ---------------------------------------------------------------- harness


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A project holding the finished capture run as the active intent run."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    for var in ("HOME", "USERPROFILE"):  # preflight reads user settings; never the real ones
        monkeypatch.setenv(var, str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    root = tmp_path / ".specs" / "architecture"
    shutil.copytree(FIXTURE, root / RUN_ID)
    (root / ".intent_current").write_text(RUN_ID + "\n", encoding="utf-8")
    return tmp_path


def capture(project: Path) -> Path:
    return project / ".specs" / "architecture" / RUN_ID


def call(main, argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(argv)
    return code, out.getvalue()


def run_hook(module, event: dict, monkeypatch) -> dict | None:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert module.main() == 0
    text = out.getvalue().strip()
    return json.loads(text) if text else None


def both_hooks(event: dict, monkeypatch) -> dict:
    return {"intent": run_hook(intent_hook, event, monkeypatch),
            "c4": run_hook(c4_hook, event, monkeypatch)}


def derived_brief() -> dict:
    code, out = call(handoff.main, ["brief", RUN_ID])
    assert code == 0, out
    return json.loads(out)


def start_c4(project: Path) -> Path:
    """What the coordinator does: init the C4 run, then write the derived brief with Write."""
    assert call(c4_model.main, ["init", RUN_ID])[0] == 0
    brief = derived_brief()
    run = project / ".c4_design" / RUN_ID
    (run / "brief.json").write_text(json.dumps(brief, indent=2) + "\n", encoding="utf-8")
    return run


def set_phase(run: Path, phase: str) -> None:
    data = json.loads((run / "state.json").read_text(encoding="utf-8"))
    data["phase"] = phase
    (run / "state.json").write_text(json.dumps(data), encoding="utf-8")


def rerender(project: Path, model: dict) -> None:
    """Change the goal model the way the GCHS author does: edit it, then render the gchs file."""
    run = capture(project)
    (run / "gchs" / "goal_model.json").write_text(json.dumps(model, indent=2), encoding="utf-8")
    (run / "architecture_design_gchs.md").write_text(intent_run.render_gchs(model),
                                                     encoding="utf-8", newline="\n")


def model_of(project: Path) -> dict:
    return json.loads((capture(project) / "gchs" / "goal_model.json").read_text(encoding="utf-8"))


def ids(entries: list[dict]) -> list[str]:
    return [e["id"] for e in entries]


# ---------------------------------------------------------------- the brief


def test_the_brief_keeps_every_goal_constraint_and_choice_distilling_goals_maps(project):
    brief = derived_brief()
    base = goal_model.to_brief(model_of(project))
    assert brief["system"] == base["system"]
    assert brief["goals"] == base["goals"]
    assert brief["choices"] == base["choices"]
    assert brief["constraints"][: len(base["constraints"])] == base["constraints"]


def test_domain_assumptions_reach_the_brief_as_constraints(project):
    constraints = derived_brief()["constraints"]
    assumptions = {c["id"]: c["text"] for c in constraints if "(from D" in c["text"]}
    assert list(assumptions) == ["C3", "C4", "C5"]
    assert all(t.startswith(handoff.ASSUMPTION_PREFIX) for t in assumptions.values())
    assert "Mobile reception in the store is bad." in assumptions["C4"]
    assert assumptions["C5"].endswith("(from D3)")


def test_open_questions_travel_with_the_brief_ids_they_affect(project):
    questions = derived_brief()["open_questions"]
    assert ids(questions) == ["Q1", "Q2", "Q3", "Q4", "Q6"]
    by_id = {q["id"]: q for q in questions}
    model_q = {q["id"]: q for q in model_of(project)["open_questions"]}
    assert by_id["Q1"]["question"] == model_q["Q1"]["question"]
    assert by_id["Q1"]["alternatives"] == model_q["Q1"]["alternatives"]
    # every affected goal-model id is translated to the brief id that carries it
    brief = derived_brief()
    carried = {e["text"].rsplit("(from ", 1)[1].rstrip(")"): e["id"]
               for s in ("goals", "constraints", "choices") for e in brief[s]}
    for qid, q in by_id.items():
        expected = [carried[a] for a in model_q[qid]["affects"] if a in carried]
        assert q["affects"] == expected


def test_the_brief_names_its_source_so_the_approval_binds_it(project):
    source = derived_brief()["source"]
    run = capture(project)
    assert source["capture_run"] == f".specs/architecture/{RUN_ID}"
    assert source["goal_model_sha256"] == intent_run.digest(run / "gchs" / "goal_model.json")
    assert source["gchs_sha256"] == intent_run.digest(run / "architecture_design_gchs.md")


def test_the_brief_is_derived_from_the_goal_model_not_a_stale_brief_file(project):
    stale = capture(project) / "gchs" / "brief.json"
    stale.write_text(json.dumps({"system": {"name": "x", "description": "y"}, "goals": [],
                                 "constraints": [], "choices": []}), encoding="utf-8")
    assert ids(derived_brief()["goals"]) == ["G1", "G2", "G3", "G4", "G5", "G6", "G7"]


def test_an_unfinished_capture_is_not_handed_off(project):
    set_phase(capture(project), "CONFIRMATION")
    code, out = call(handoff.main, ["brief", RUN_ID])
    assert code == 1
    assert "CONFIRMATION" in out


def test_a_hand_edited_gchs_file_is_not_handed_off(project):
    gchs = capture(project) / "architecture_design_gchs.md"
    gchs.write_text(gchs.read_text(encoding="utf-8") + "\n- extra\n", encoding="utf-8")
    code, out = call(handoff.main, ["brief", RUN_ID])
    assert code == 1
    assert "architecture_design_gchs.md" in out


def test_a_missing_capture_run_is_reported(project):
    code, out = call(handoff.main, ["brief", "no-such-run"])
    assert code == 2
    assert "no-such-run" in out


# ---------------------------------------------------------------- C4 intake


def test_the_derived_brief_passes_the_c4_brief_check(project):
    run = start_c4(project)
    code, out = call(c4_model.main, ["validate", "--level", "brief"])
    assert (code, out.strip()) == (0, "valid")
    assert c4_model.active_run() == run


def test_check_confirms_the_written_brief_and_lists_what_intake_must_settle(project):
    start_c4(project)
    code, out = call(handoff.main, ["check", RUN_ID])
    assert code == 0, out
    assert "brief.json is the capture's brief" in out
    for conjecture in ("G1", "G2", "G4"):
        assert conjecture in out
    assert "Q6" in out
    assert "not approved" in out


def test_check_names_each_entry_the_human_changed_at_intake(project):
    run = start_c4(project)
    brief = json.loads((run / "brief.json").read_text(encoding="utf-8"))
    brief["goals"][0]["text"] = "The household never forgets an item."
    brief["choices"] = brief["choices"][:-1]
    (run / "brief.json").write_text(json.dumps(brief, indent=2), encoding="utf-8")
    code, out = call(handoff.main, ["check", RUN_ID])
    assert code == 1
    assert "changed G1" in out
    assert "removed A5" in out


def test_an_unjustified_choice_must_be_settled_at_intake(project):
    model = model_of(project)
    choice = model["architecture_choices"][0]
    choice.update(unjustified=True, serves=[], reason="Only because a friend uses it.")
    rerender(project, model)
    start_c4(project)
    code, out = call(handoff.main, ["check", RUN_ID])
    assert code == 0, out
    assert "unjustified" in out and "A1" in out


def test_the_human_approval_reaches_c4_and_not_the_capture_log(project, monkeypatch):
    run = start_c4(project)
    log = capture(project) / "user_architecture_design_responses.md"
    before = log.read_bytes()
    replies = both_hooks({"hook_event_name": "UserPromptSubmit", "prompt": "approve brief"},
                         monkeypatch)
    assert replies["intent"] is None
    assert "approved" in replies["c4"]["hookSpecificOutput"]["additionalContext"]
    assert log.read_bytes() == before
    assert call(c4_model.main, ["advance"])[0] == 0
    assert c4_model.state(run)["phase"] == "CONTAINERS"
    code, out = call(handoff.main, ["check", RUN_ID])
    assert code == 0 and "approved" in out and "not approved" not in out


# ---------------------------------------------------------------- hooks of both skills


def test_neither_hook_blocks_the_intake_turn(project, monkeypatch):
    run = start_c4(project)
    stop = both_hooks({"hook_event_name": "Stop", "stop_hook_active": False}, monkeypatch)
    assert stop == {"intent": None, "c4": None}
    write = both_hooks({"hook_event_name": "PreToolUse", "tool_name": "Write",
                        "tool_input": {"file_path": str(run / "brief.json"), "content": "{}"}},
                       monkeypatch)
    assert write == {"intent": None, "c4": None}
    window = both_hooks({"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion",
                         "tool_input": {"questions": [{"question": "Keep A1?"}]}}, monkeypatch)
    assert window == {"intent": None, "c4": None}
    shell = both_hooks({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                        "tool_input": {"command": "python3.12 -I code_army_handoff.py check "
                                                  + RUN_ID}}, monkeypatch)
    assert shell == {"intent": None, "c4": None}


def test_the_finished_capture_stays_read_only_during_the_design(project, monkeypatch):
    start_c4(project)
    target = capture(project) / "architecture_design_gchs.md"
    reply = run_hook(intent_hook, {"hook_event_name": "PreToolUse", "tool_name": "Write",
                                   "tool_input": {"file_path": str(target), "content": "x"}},
                     monkeypatch)
    assert reply["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_an_unfinished_capture_would_block_the_c4_intake_turn(project, monkeypatch):
    """Why the handoff refuses an unfinished capture: its Stop hook holds every turn."""
    set_phase(capture(project), "GCHS")
    reply = run_hook(intent_hook, {"hook_event_name": "Stop", "stop_hook_active": False},
                     monkeypatch)
    assert reply["decision"] == "block"


# ---------------------------------------------------------------- preflight


def test_preflight_passes_with_no_other_run_in_flight(project):
    code, out = call(handoff.main, ["preflight"])
    assert code == 0, out


def test_preflight_refuses_a_design_run_left_mid_phase(project, monkeypatch):
    """A C4 run left in CONTAINERS would block every interview turn through its Stop hook."""
    run = start_c4(project)
    set_phase(run, "CONTAINERS")
    reply = run_hook(c4_hook, {"hook_event_name": "Stop", "stop_hook_active": False},
                     monkeypatch)
    assert reply["decision"] == "block"
    code, out = call(handoff.main, ["preflight"])
    assert code == 1
    assert RUN_ID in out and "CONTAINERS" in out


def test_preflight_refuses_another_capture_in_flight(project):
    set_phase(capture(project), "GRILLING")
    code, out = call(handoff.main, ["preflight"])
    assert code == 1
    assert "GRILLING" in out


def test_preflight_lets_the_named_capture_resume(project):
    set_phase(capture(project), "GRILLING")
    code, out = call(handoff.main, ["preflight", "--capture", RUN_ID])
    assert code == 0, out
    assert "resume" in out


def test_preflight_resumes_a_design_intake_of_the_same_id(project):
    start_c4(project)
    code, out = call(handoff.main, ["preflight", "--capture", RUN_ID])
    assert code == 0, out
    assert "INTAKE" in out


def test_preflight_refuses_a_capture_id_whose_design_is_finished(project):
    set_phase(start_c4(project), "DONE")
    code, out = call(handoff.main, ["preflight", "--capture", RUN_ID])
    assert code == 1
    assert "DONE" in out


# ---------------------------------------------------------------- subagent gates
# Claude Code runs a skill's frontmatter hooks in the main session only; inside the subagents it
# starts, only hooks from settings files run. preflight reports which skills' gates a settings
# file wires for subagents; it never wires them (the skills' owner decides).


def write_settings(path: Path, events: str | tuple[str, ...], script: str,
                   matcher: str = "*") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    hook = {"type": "command", "command": f"python3.12 -I /x/scripts/{script}"}
    events = (events,) if isinstance(events, str) else events
    entry = [{"matcher": matcher, "hooks": [hook]}]
    path.write_text(json.dumps({"hooks": {e: entry for e in events}}), encoding="utf-8")


def gate_line(out: str, skill: str) -> str:
    return next(line for line in out.splitlines() if line.startswith(f"{skill} subagent gates"))


def test_preflight_reports_gates_held_in_the_main_session_only(project):
    code, out = call(handoff.main, ["preflight"])
    assert code == 0, out
    for skill in (handoff.CAPTURE_SKILL, handoff.DESIGN_SKILL):
        assert "not wired" in gate_line(out, skill) and "main session only" in gate_line(out, skill)


def test_preflight_names_a_project_settings_file_that_wires_a_gate(project):
    write_settings(project / ".claude" / "settings.json",
                   ("PreToolUse", "PostToolUse", "SubagentStop"), "intent_hook.py")
    code, out = call(handoff.main, ["preflight"])
    assert code == 0, out
    line = gate_line(out, handoff.CAPTURE_SKILL)
    assert "wired by" in line and "not wired" not in line and "partly" not in line
    assert "PreToolUse" in line and ".claude/settings.json" in line
    assert "not wired" in gate_line(out, handoff.DESIGN_SKILL)


def test_preflight_reads_the_user_settings_and_the_local_project_settings(project):
    write_settings(project / "home" / ".claude" / "settings.json", "SubagentStop", "c4_hook.py")
    write_settings(project / ".claude" / "settings.local.json", "PostToolUse", "intent_hook.py")
    _, out = call(handoff.main, ["preflight"])
    assert "SubagentStop" in gate_line(out, handoff.DESIGN_SKILL)
    assert "PostToolUse" in gate_line(out, handoff.CAPTURE_SKILL)


def test_a_hook_on_a_main_session_event_does_not_wire_subagent_gates(project):
    write_settings(project / ".claude" / "settings.json", "UserPromptSubmit", "intent_hook.py")
    _, out = call(handoff.main, ["preflight"])
    assert "not wired" in gate_line(out, handoff.CAPTURE_SKILL)


def test_the_next_step_stays_the_last_line_after_the_gate_report(project):
    code, out = call(handoff.main, ["preflight", "--capture", RUN_ID])
    assert code == 0, out
    assert out.strip().splitlines()[-1].startswith(f"capture run {RUN_ID}")


def test_a_gate_wired_for_some_of_its_events_is_reported_partly_wired(project):
    write_settings(project / ".claude" / "settings.json", "SubagentStop", "intent_hook.py")
    _, out = call(handoff.main, ["preflight"])
    line = gate_line(out, handoff.CAPTURE_SKILL)
    assert "partly wired" in line and "PreToolUse" in line and "PostToolUse" in line


@pytest.mark.parametrize("disabled", [False, True])
def test_a_gate_wired_for_every_event_is_wired_unless_hooks_are_disabled(project, disabled):
    write_settings(project / ".claude" / "settings.json", ("PreToolUse", "SubagentStop"), "c4_hook.py")
    (project / "home" / ".claude").mkdir(parents=True)
    (project / "home" / ".claude" / "settings.json").write_text(
        json.dumps({"disableAllHooks": disabled}), encoding="utf-8")
    line = gate_line(call(handoff.main, ["preflight"])[1], handoff.DESIGN_SKILL)
    wired = line.startswith(f"{handoff.DESIGN_SKILL} subagent gates: wired by")
    assert ("not wired" in line and "disableAllHooks" in line) if disabled else wired, line


@pytest.mark.parametrize("text", [
    "{not json", '{"hooks": []}', '{"hooks": {"PreToolUse": ["x"]}}', '{"disableAllHooks": "yes"}',
    '{"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": 5}]}]}}',
    '{"hooks": {"PreToolUse": [{"matcher": 3, "hooks": []}]}}',
    '{"hooks": {"PreToolUse": [{"hooks": ["x"]}]}}', '{"hooks": {"PreToolUse": [{"hooks": "x"}]}}'])
def test_an_unreadable_settings_file_is_reported_and_does_not_stop_the_run(project, text):
    path = project / ".claude" / "settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    code, out = call(handoff.main, ["preflight"])
    assert code == 0, out
    line = gate_line(out, handoff.CAPTURE_SKILL)
    assert "unknown" in line and ".claude/settings.json" in line


def test_a_wired_gate_does_not_hide_a_run_left_mid_phase(project):
    write_settings(project / ".claude" / "settings.json", "PreToolUse", "intent_hook.py")
    set_phase(capture(project), "GRILLING")
    code, out = call(handoff.main, ["preflight"])
    assert code == 1 and "GRILLING" in out


@pytest.mark.parametrize("matcher", ["Write|Edit|Bash", "AskUserQuestion"])
def test_a_matcher_narrower_than_the_skills_own_does_not_count_as_wired(project, matcher):
    """The skill gates Agent, Write, Edit, Bash... on PreToolUse; a subset or another tool does not."""
    write_settings(project / ".claude" / "settings.json", "PreToolUse", "c4_hook.py",
                   matcher=matcher)
    write_settings(project / ".claude" / "settings.local.json", "SubagentStop", "c4_hook.py")
    _, out = call(handoff.main, ["preflight"])
    line = gate_line(out, handoff.DESIGN_SKILL)
    assert "partly wired" in line, line
    assert "not wired for PreToolUse" in line, line


def test_a_matcher_naming_every_tool_the_skill_gates_counts_as_wired(project):
    tools = "Agent|Task|Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell"
    write_settings(project / ".claude" / "settings.json", "PreToolUse", "c4_hook.py", matcher=tools)
    write_settings(project / ".claude" / "settings.local.json", "SubagentStop", "c4_hook.py")
    _, out = call(handoff.main, ["preflight"])
    assert gate_line(out, handoff.DESIGN_SKILL).startswith(
        f"{handoff.DESIGN_SKILL} subagent gates: wired by")


def frontmatter_gates(text: str, script: str) -> dict[str, frozenset[str] | None]:
    """The agent-facing events a SKILL.md frontmatter runs `script` on, with its matcher's tools;
    an event with several groups fails, so GATE_EVENTS is reviewed rather than half-copied."""
    gates: dict[str, frozenset[str] | None] = {}
    event = matcher = None
    for line in text.split("\n---", 1)[0].splitlines():
        if line.startswith("  ") and not line.startswith("   ") and line.rstrip().endswith(":"):
            event = line.strip()[:-1]
        elif line.startswith("    - "):
            text = line.strip()[2:]
            matcher = text.split(":", 1)[1].strip().strip('"') if text.startswith("matcher:") else None
        elif script in line and event not in ("UserPromptSubmit", "Stop"):
            assert event not in gates, f"{event}: several hook groups run {script}"
            gates[event] = frozenset(matcher.split("|")) if matcher else None
    return gates


def test_the_frontmatter_check_fails_on_an_event_with_two_groups():
    group = '    - matcher: "{}"\n      hooks:\n        - command: python x/c4_hook.py\n'
    text = "---\nhooks:\n  PreToolUse:\n" + group.format("Read") + group.format("Write") + "---\n"
    with pytest.raises(AssertionError):
        frontmatter_gates(text, "c4_hook.py")


@pytest.mark.parametrize("skill, module", [(handoff.CAPTURE_SKILL, intent_run),
                                           (handoff.DESIGN_SKILL, c4_model)])
def test_the_gates_preflight_checks_are_the_ones_each_skill_declares(skill, module):
    """GATE_EVENTS copies the skills' frontmatter; a skill changing its gates must fail here."""
    text = (Path(module.__file__).parents[1] / "SKILL.md").read_text(encoding="utf-8")
    assert frontmatter_gates(text, handoff.HOOK_SCRIPT[skill]) == handoff.GATE_EVENTS[skill]


def test_a_subagent_stop_hook_for_some_agents_only_does_not_count_as_wired(project):
    tools = "Agent|Task|Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell"
    write_settings(project / ".claude" / "settings.json", "PreToolUse", "c4_hook.py", matcher=tools)
    write_settings(project / ".claude" / "settings.local.json", "SubagentStop", "c4_hook.py",
                   matcher="c4-architect")
    _, out = call(handoff.main, ["preflight"])
    assert "not wired for SubagentStop" in gate_line(out, handoff.DESIGN_SKILL)
