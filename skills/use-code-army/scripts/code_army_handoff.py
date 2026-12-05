"""Hand a finished capturing-architecture-intent run to designing-c4-architecture.

INTENT: Make the use-code-army chain lose nothing between its two skills. The C4 brief is derived
    deterministically from the capture's checked goal model, so every goal, constraint, choice,
    domain assumption and open question reaches the design, bound to the exact capture output the
    human approves. Neither skill's run is started while the other is in a phase whose hooks
    would hold the session.
OWNS: The capture -> C4 brief mapping beyond distilling-goals' `to_brief` (domain assumptions,
    open questions, source); the preflight rule for running both skills in one session; the
    comparison of the C4 brief.json with the derived brief; the report of whether settings wire
    each skill's gates inside subagents.
INPUTS: `<project>/.specs/architecture/<run-id>/` (a capture run), `<project>/.c4_design/`;
    `CLAUDE_PROJECT_DIR` (else the working directory) as the project; the hooks of
    `~/.claude/settings.json`, `<project>/.claude/settings.json` and
    `<project>/.claude/settings.local.json`.
OUTPUTS: `preflight`: the state of both skills' runs, and whether the settings files run each
    skill's hook script inside subagents on every event and tool its frontmatter gates (wired,
    partly wired, not wired (also when one sets `disableAllHooks`), or unknown when one is
    unreadable or not the shape Claude Code reads; a report only, it never changes the exit
    code); exit 1 when a run would hold the session.
    `brief <run-id>`: the C4 brief.json on stdout. `check <run-id>`: whether the C4 run's
    brief.json is the derived brief, what intake must settle, and the approval; exit 1 when they
    differ. Exit 2 on misuse.
INVARIANTS: Writes nothing; the coordinator writes brief.json with its file tools and only the
    human's `approve brief` approves it. A brief is derived only from a capture run at DONE whose
    gchs file is the render of a valid goal model of its description.
EXCLUDES: Judging the goal model (the capture's reviewers did), recording approvals (the C4 hook
    does), any phase gate of either skill (intent_run.py and c4_model.py own them), and wiring
    or changing either skill's hooks (their owner decides; managed policy and plugin hooks are
    not read).
SOURCE_OF_TRUTH: use-code-army SKILL.md; designing-c4-architecture references/schema.md
    (brief.json); distilling-goals references/schema.md (goal_model.json, brief.json).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

CAPTURE_SKILL = "capturing-architecture-intent"
DESIGN_SKILL = "designing-c4-architecture"
ASSUMPTION_PREFIX = "[domain assumption: the design relies on it] "
OPEN_QUESTION_STATUS = "unanswered at capture; the brief entries it affects stand as written"
FINAL = frozenset({"DONE", "BLOCKED"})
# Phases in which a run's own Stop hook lets the session end its turn.
IDLE = {CAPTURE_SKILL: frozenset({"INTAKE", "DONE", "BLOCKED"}),
        DESIGN_SKILL: frozenset({"INTAKE", "DONE", "BLOCKED"})}
SECTIONS = ("goals", "constraints", "choices")
MARKERS = {"[conjecture: confirm]": "conjecture", "[unjustified: confirm]": "unjustified choice"}
# A skill's frontmatter hooks did not run for its agents' tool calls or stops (observed on Claude
# Code 2.1.332); settings, managed and plugin hooks do (code.claude.com/docs/en/hooks).
HOOK_SCRIPT = {CAPTURE_SKILL: "intent_hook.py", DESIGN_SKILL: "c4_hook.py"}
# The agent-facing events each skill's SKILL.md frontmatter declares for its hook script, with the
# tools its matcher names (None: no matcher, so only a match-all settings matcher covers it).
GATE_EVENTS: dict[str, dict[str, frozenset[str] | None]] = {
    CAPTURE_SKILL: {"PreToolUse": frozenset("Agent Task Write Edit MultiEdit NotebookEdit Bash "
                                            "PowerShell AskUserQuestion".split()),
                    "PostToolUse": frozenset({"AskUserQuestion"}),
                    "SubagentStop": None},
    DESIGN_SKILL: {"PreToolUse": frozenset("Agent Task Write Edit MultiEdit NotebookEdit Bash "
                                           "PowerShell".split()),
                   "SubagentStop": None},
}
MATCH_ALL = frozenset({"", "*"})


class SettingsUnreadable(ValueError):
    """A settings file is not the JSON shape Claude Code reads hooks from."""


class HandoffError(RuntimeError):
    """The capture run cannot be handed off as it is."""


def _skill_module(skill: str, script: str):
    """A sibling skill's script: beside this skill, else in the user's Claude folder."""
    for base in (Path(__file__).resolve().parents[2], Path.home() / ".claude" / "skills"):
        path = base / skill / "scripts" / f"{script}.py"
        if path.is_file():
            sys.path.insert(0, str(path.parent))  # its own sibling imports
            if script in sys.modules:  # already loaded, e.g. by that skill's own hook
                return sys.modules[script]
            spec = importlib.util.spec_from_file_location(script, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[script] = module  # dataclasses resolve their module by name
            spec.loader.exec_module(module)
            return module
    raise HandoffError(f"{skill} is not installed (scripts/{script}.py not found)")


intent_run = _skill_module(CAPTURE_SKILL, "intent_run")
c4_model = _skill_module(DESIGN_SKILL, "c4_model")


# ---------------------------------------------------------------- the brief


def capture_run(run_id: str) -> Path:
    run = intent_run.root_dir() / run_id
    if not intent_run.RUN_ID.match(run_id) or not (run / "state.json").is_file():
        raise FileNotFoundError(f"no capture run {run_id!r} in {intent_run.ROOT}")
    return run


def capture_gaps(run: Path) -> list[str]:
    """Why the capture run cannot be handed off; empty when it can."""
    phase = intent_run.state(run)["phase"]
    if phase != "DONE":
        return [f"capture run {run.name} is in phase {phase}; only a DONE capture hands off"]
    return intent_run.gchs_gaps(run)


def _origin(entry: dict) -> str:
    """The goal-model id distilling-goals keeps as the `(from <id>)` suffix of a brief entry."""
    return entry["text"].rsplit("(from ", 1)[1].rstrip(")")


def derive_brief(run: Path) -> dict:
    """The C4 brief.json of a finished capture run; raises HandoffError when it is not one."""
    gaps = capture_gaps(run)
    if gaps:
        raise HandoffError("\n".join(gaps))
    model = intent_run.load(run / intent_run.GCHS_DIR / "goal_model.json")
    brief = intent_run.goal_model_module().to_brief(model)
    assumptions = [i for i in model["items"] if i["kind"] == "domain_assumption"]
    first = len(brief["constraints"]) + 1
    brief["constraints"] += [
        {"id": f"C{n}", "text": f"{ASSUMPTION_PREFIX}{item['text']} (from {item['id']})"}
        for n, item in enumerate(assumptions, first)
    ]
    carried = {_origin(e): e["id"] for section in SECTIONS for e in brief[section]}
    brief["open_questions"] = [
        {"id": q["id"], "question": q["question"], "alternatives": q.get("alternatives", []),
         "affects": [carried[a] for a in q.get("affects", []) if a in carried],
         "status": OPEN_QUESTION_STATUS}
        for q in model.get("open_questions", [])
    ]
    brief["source"] = {
        "capture_run": f"{intent_run.ROOT}/{run.name}",
        "goal_model_sha256": intent_run.digest(run / intent_run.GCHS_DIR / "goal_model.json"),
        "gchs_sha256": intent_run.digest(run / intent_run.GCHS_MD),
    }
    return brief


# ---------------------------------------------------------------- comparison


def brief_changes(written: dict, derived: dict) -> list[str]:
    """Each entry the written brief changed, added or removed against the derived one."""
    changes: list[str] = []
    for section in SECTIONS:
        old = {e.get("id"): e for e in derived.get(section, [])}
        new = {e.get("id"): e for e in written.get(section, []) if isinstance(e, dict)}
        changes += [f"removed {i}" for i in old if i not in new]
        changes += [f"added {i}" for i in new if i not in old]
        changes += [f"changed {i}" for i in old if i in new and new[i] != old[i]]
    changes += [f"changed {key}" for key in ("system", "open_questions", "source")
                if written.get(key) != derived.get(key)]
    return changes


def to_settle(brief: dict) -> list[str]:
    """What the human should settle at C4 intake: marked entries and open questions."""
    lines = [f"{kind} {e['id']}: {e['text']}"
             for section in SECTIONS for e in brief.get(section, [])
             for marker, kind in MARKERS.items() if marker in e.get("text", "")]
    lines += [f"open question {q['id']} (affects {', '.join(q['affects']) or 'no brief entry'}): "
              f"{q['question']}" for q in brief.get("open_questions", [])]
    return lines


def check(run_id: str) -> tuple[int, list[str]]:
    derived = derive_brief(capture_run(run_id))
    design = c4_model.project_dir() / c4_model.ROOT / run_id
    path = design / "brief.json"
    if not path.is_file():
        return 1, [f"{path.as_posix()} is not written; write the output of `brief {run_id}`"]
    written = json.loads(path.read_text(encoding="utf-8"))
    changes = brief_changes(written, derived)
    lines = (["brief.json differs from the capture's brief: " + "; ".join(changes)] if changes
             else ["brief.json is the capture's brief"])
    lines += [f"to settle at intake: {line}" for line in to_settle(written)]
    approval = design / "approval.json"
    approved = approval.is_file() and json.loads(approval.read_text(encoding="utf-8")).get(
        "brief_sha256") == c4_model.digest(path)
    lines.append("the human approved this brief.json" if approved
                 else "brief.json is not approved: the human replies `approve brief`")
    return (1 if changes else 0), lines


# ---------------------------------------------------------------- preflight


def _active(skill: str) -> tuple[str, str] | None:
    module = intent_run if skill == CAPTURE_SKILL else c4_model
    run = module.active_run()
    return (run.name, module.state(run)["phase"]) if run else None


def preflight(capture_id: str | None) -> tuple[int, list[str]]:
    """Whether both skills can run in this session now; the next step for `capture_id`. Also
    reports each skill's subagent gates, which never affect the exit code."""
    problems: list[str] = []
    lines: list[str] = []
    for skill in (CAPTURE_SKILL, DESIGN_SKILL):
        active = _active(skill)
        if active is None:
            lines.append(f"{skill}: no active run")
            continue
        name, phase = active
        lines.append(f"{skill}: active run {name} in phase {phase}")
        resuming = name == capture_id
        if phase not in IDLE[skill] and not resuming:
            problems.append(f"{skill} run {name} is in phase {phase}; its hooks hold the session "
                            "until it is finished or blocked. Ask the human what to do with it")
        elif skill == CAPTURE_SKILL and phase not in FINAL and not resuming:
            problems.append(f"{skill} run {name} is unfinished (phase {phase}); a new capture "
                            "cannot start until it is done or blocked")
    lines += [subagent_gates(skill) for skill in (CAPTURE_SKILL, DESIGN_SKILL)]
    if capture_id:
        lines.append(_next_step(capture_id, problems))
    return (1 if problems else 0), lines + problems


def _settings_files() -> list[Path]:
    """The settings files whose hooks Claude Code also runs inside subagents."""
    project = c4_model.project_dir() / ".claude"
    return [Path.home() / ".claude" / "settings.json", project / "settings.json",
            project / "settings.local.json"]


def _hook_pairs(hooks: dict) -> dict[str, list[tuple[str, str]]]:
    """Each event's (matcher, command) pairs; TypeError or AttributeError when the hooks are
    not the shape Claude Code reads."""
    pairs: dict[str, list[tuple[str, str]]] = {}
    for event, groups in hooks.items():
        for group in groups:
            matcher, entries = group.get("matcher", ""), group.get("hooks", [])
            if not isinstance(entries, list) or not all(isinstance(h, dict) for h in entries):
                raise TypeError(f"{event}: a hook group's hooks are not a list of objects")
            commands = [h["command"] for h in entries if "command" in h]
            if not all(isinstance(text, str) for text in [matcher, *commands]):
                raise TypeError(f"{event}: a matcher or command is not text")
            pairs.setdefault(event, []).extend((matcher, c) for c in commands)
    return pairs


def _read_settings(path: Path) -> dict:
    """A settings file's JSON object; SettingsUnreadable when it cannot be read or is not one."""
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:  # unreadable, not UTF-8, not JSON
        raise SettingsUnreadable(f"{path.as_posix()} unreadable ({type(exc).__name__})") from exc
    if not isinstance(settings, dict):
        raise SettingsUnreadable(f"{path.as_posix()} unreadable (not a JSON object)")
    return settings


def _hooks_disabled(settings: dict, path: Path) -> bool:
    """Whether a settings file turns every settings hook off with `disableAllHooks`."""
    flag = settings.get("disableAllHooks", False)
    if not isinstance(flag, bool):
        raise SettingsUnreadable(f"{path.as_posix()} unreadable (disableAllHooks is not a boolean)")
    return flag


def _settings_hooks(settings: dict, path: Path) -> dict[str, list[tuple[str, str]]]:
    """A settings file's hook (matcher, command) pairs by event; SettingsUnreadable when its
    hooks are not the shape Claude Code reads."""
    try:
        return _hook_pairs(settings.get("hooks", {}))
    except (AttributeError, TypeError) as exc:
        raise SettingsUnreadable(f"{path.as_posix()} unreadable ({type(exc).__name__})") from exc


def _runs_script(command: str, script: str) -> bool:
    """Whether a hook command runs `script` (a word of it is a path ending in that file name)."""
    return any(word.strip("\"'").replace("\\", "/").rsplit("/", 1)[-1] == script
               for word in command.split())


def _covers(matcher: str, gated_tools: frozenset[str] | None) -> bool:
    """Whether a settings matcher reaches every tool the skill's own matcher gates."""
    if matcher.strip() in MATCH_ALL:
        return True
    return gated_tools is not None and gated_tools <= set(matcher.split("|"))


def _disabling_file() -> str | None:
    """The first settings file that turns every settings hook off, if any."""
    for path in filter(Path.is_file, _settings_files()):
        if _hooks_disabled(_read_settings(path), path):
            return path.as_posix()
    return None


def _wiring(skill: str) -> dict[str, list[str]]:
    """For each of `skill`'s gate events, the settings files that run its hook script on every
    tool the skill gates there."""
    gates = GATE_EVENTS[skill]
    wiring: dict[str, list[str]] = {event: [] for event in gates}
    for path in filter(Path.is_file, _settings_files()):
        pairs = _settings_hooks(_read_settings(path), path)
        for event, gated_tools in gates.items():
            if any(_runs_script(command, HOOK_SCRIPT[skill]) and _covers(matcher, gated_tools)
                   for matcher, command in pairs.get(event, [])):
                wiring[event].append(path.as_posix())
    return wiring


def subagent_gates(skill: str) -> str:
    """The report line on whether settings run `skill`'s gates inside subagents; never wires them."""
    head = f"{skill} subagent gates:"
    try:
        disabling, wiring = _disabling_file(), _wiring(skill)
    except SettingsUnreadable as exc:
        return f"{head} unknown, {exc}; treat them as not wired"
    if disabling:
        return f"{head} not wired ({disabling} sets disableAllHooks, so no settings hook runs)"
    wired = [f"{', '.join(paths)} ({event})" for event, paths in wiring.items() if paths]
    missing = [event for event, paths in wiring.items() if not paths]
    if not wired:
        return (f"{head} not wired (no settings hook runs {HOOK_SCRIPT[skill]} on every tool it "
                "gates); its hooks hold in the main session only, not inside its agents")
    if missing:
        return (f"{head} partly wired by {'; '.join(wired)}; not wired for {', '.join(missing)}, "
                "so its agents' calls on those events run unchecked")
    return f"{head} wired by {'; '.join(wired)}"


def _next_step(run_id: str, problems: list[str]) -> str:
    capture = intent_run.root_dir() / run_id
    design = c4_model.project_dir() / c4_model.ROOT / run_id
    if (design / "state.json").is_file():
        phase = c4_model.state(design)["phase"]
        if phase in FINAL:
            problems.append(f"design run {run_id} is already {phase}; pick another run id")
            return f"design run {run_id}: {phase}"
        return f"design run {run_id} in phase {phase}: resume the design"
    if not (capture / "state.json").is_file():
        return f"capture run {run_id}: not started; start the capture"
    phase = intent_run.state(capture)["phase"]
    if phase == "DONE":
        return f"capture run {run_id}: DONE; hand it off to the design"
    if phase == "BLOCKED":
        problems.append(f"capture run {run_id} is BLOCKED; ask the human how to proceed")
        return f"capture run {run_id}: BLOCKED"
    return f"capture run {run_id} in phase {phase}: resume the capture"


# ---------------------------------------------------------------- CLI


def main(argv: list[str]) -> int:
    cli = argparse.ArgumentParser(prog="code_army_handoff.py")
    sub = cli.add_subparsers(dest="cmd", required=True)
    sub.add_parser("preflight").add_argument("--capture", help="the run id to start or resume")
    sub.add_parser("brief").add_argument("run_id")
    sub.add_parser("check").add_argument("run_id")
    args = cli.parse_args(argv)
    try:
        if args.cmd == "preflight":
            code, lines = preflight(args.capture)
        elif args.cmd == "brief":
            print(json.dumps(derive_brief(capture_run(args.run_id)), indent=2, ensure_ascii=False))
            return 0
        else:
            code, lines = check(args.run_id)
    except FileNotFoundError as exc:
        print(str(exc).strip("'\""))
        return 2
    except (HandoffError, intent_run.IntentError, c4_model.C4Error) as exc:
        print(str(exc))
        return 1
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
