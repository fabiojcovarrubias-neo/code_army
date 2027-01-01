"""Claude Code hook that holds a C4 design run to its procedure.

INTENT: Make the designing-c4-architecture procedure hold whatever the model remembers: the human
    approves the brief before design starts, each agent runs only in its phase, from its spawner
    and in the rounds of the current container pass, each agent writes only the run files it
    owns, a designer cannot start a component before the previous one's audit is closed, an
    agent cannot finish without its output, and the coordinator cannot stop mid-run.
OWNS: Translation of hook events (UserPromptSubmit, PreToolUse, SubagentStop, Stop) into
    approval records and deny / block responses during an active run.
INPUTS: One hook event as JSON on stdin; `CLAUDE_PROJECT_DIR`.
OUTPUTS: A JSON hook response on stdout, or nothing; `approval.json` in the run folder.
INVARIANTS: Does nothing when no run is active. Never emits `allow`. Never writes `state.json`.
    An unreadable event exits 1 with C4_HOOK_ANOMALY; an unreadable run file fails open with a
    note on stderr, because a gate without state cannot know what to enforce.
ASSUMES: Subagent tool calls carry `agent_type` in their PreToolUse input; the main session's do
    not. A subagent's spawn prompt appears verbatim in its transcript.
EXCLUDES: Phase gates and model checks (c4_model.py owns them); shell commands that write without
    naming the run folder, which no hook can see.
SOURCE_OF_TRUTH: the skill's SKILL.md (Task lines, Ownership), c4_model.py and c4_challenge.py.
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script folder

import c4_challenge as ch  # noqa: E402
import c4_model as m  # noqa: E402

ANOMALY = "C4_HOOK_ANOMALY"
MAIN = "main"
APPROVE = "approve brief"
TASK_LINE = re.compile(r"^C4_(TASK|TARGET|ROUND):[ \t]*(\S+)[ \t]*$", re.MULTILINE)
WRITE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})
SHELL_TOOLS = frozenset({"Bash", "PowerShell"})
SHELL_WRITES = re.compile(
    r">|\b(rm|mv|cp|tee|touch|mkdir|sed\s+-i|Set-Content|Add-Content|Out-File|"
    r"Remove-Item|Move-Item|Copy-Item|New-Item|Rename-Item)\b|\bopen\(|write_text"
)

# task -> (agent, phase, spawner, needs round)
TASKS = {
    "design-containers": ("c4-architect", "CONTAINERS", MAIN, False),
    "challenge-containers": ("c4-challenge-evaluator", "CHALLENGE", MAIN, True),
    "audit-challenge": ("c4-challenge-auditor", "CHALLENGE", MAIN, True),
    "rework-containers": ("c4-architect", "CONTAINERS", MAIN, True),
    "audit-container": ("c4-container-auditor", "CONTAINERS", "c4-architect", True),
    "design-components": ("c4-component-designer", "COMPONENTS", MAIN, False),
    "audit-component": ("c4-component-auditor", "COMPONENTS", "c4-component-designer", False),
    "integrate-container": ("c4-container-integrator", "CONTAINER_INTEGRATION", MAIN, True),
    "fix-container-integration": ("c4-component-designer", "CONTAINER_INTEGRATION", MAIN, True),
    "integrate-global": ("c4-global-integrator", "GLOBAL_INTEGRATION", MAIN, True),
    "fix-global": ("c4-architect", "GLOBAL_INTEGRATION", MAIN, True),
    "resolve-escalations": ("c4-architect", ("COMPONENTS", "CONTAINER_INTEGRATION"), MAIN, False),
}

# What the architect may write while resolving designers' escalations.
ESCALATION_WRITES = (
    r"model/(context|containers)\.json",
    r"model/components/[^/]+/[^/]+\.json",
    r"decisions/escalations\.[a-z_]+\.json",
)

# agent -> {phase: path patterns (relative to the run folder) it may write}
OWNERSHIP = {
    MAIN: {"INTAKE": (r"brief\.json",)},
    "c4-architect": {
        "CONTAINERS": (
            r"model/(context|containers)\.json",
            r"decisions/containers\.r\d+\.json",
            r"decisions/challenge\.c\d+\.json",
        ),
        "COMPONENTS": ESCALATION_WRITES,
        "CONTAINER_INTEGRATION": ESCALATION_WRITES,
        "GLOBAL_INTEGRATION": (
            r"model/(context|containers)\.json",
            r"model/components/[^/]+/[^/]+\.json",
            r"decisions/global\.r\d+\.json",
        ),
    },
    "c4-container-auditor": {"CONTAINERS": (r"audits/containers/[^/]+\.r\d+\.json",)},
    "c4-challenge-evaluator": {"CHALLENGE": (r"challenge/containers\.c\d+\.json",)},
    "c4-challenge-auditor": {"CHALLENGE": (r"challenge/containers\.c\d+\.audit\.json",)},
    "c4-component-designer": {
        "COMPONENTS": (
            r"model/components/[^/]+/[^/]+\.json",
            r"decisions/components/[^/]+\.r1\.json",
        ),
        "CONTAINER_INTEGRATION": (
            r"model/components/[^/]+/[^/]+\.json",
            r"decisions/integration/[^/]+\.r\d+\.json",
        ),
    },
    "c4-component-auditor": {"COMPONENTS": (r"audits/components/[^/]+\.r1\.json",)},
    "c4-container-integrator": {
        "CONTAINER_INTEGRATION": (r"integration/(?!global\.)[^/]+\.r\d+\.json",)
    },
    "c4-global-integrator": {"GLOBAL_INTEGRATION": (r"integration/global\.r\d+\.json",)},
}


def deny(reason: str) -> dict:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"designing-c4-architecture: {reason}",
        }
    }


def block(reason: str) -> dict:
    return {"decision": "block", "reason": f"designing-c4-architecture: {reason}"}


def task_lines(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for key, value in TASK_LINE.findall(text or ""):
        found.setdefault(key, value)
    return found


# ---------------------------------------------------------------- UserPromptSubmit


def on_prompt(event: dict, run: Path, phase: str) -> dict | None:
    if phase != "INTAKE" or str(event.get("prompt", "")).strip().strip(".").lower() != APPROVE:
        return None
    errors, _ = m.check_model(run, "brief")
    if errors:
        note = "the brief has errors, so the approval was NOT recorded: " + "; ".join(errors)
    else:
        record = {
            "brief_sha256": m.digest(run / "brief.json"),
            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        (run / "approval.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        note = "the human approved the current brief.json; run `c4_model.py advance`"
    return {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": f"designing-c4-architecture: {note}",
        }
    }


# ---------------------------------------------------------------- PreToolUse


def check_spawn(event: dict, run: Path, phase: str) -> dict | None:
    tool_input = event.get("tool_input") or {}
    agent = str(tool_input.get("subagent_type", ""))
    if not agent.startswith("c4-"):
        return None
    lines = task_lines(str(tool_input.get("prompt", "")))
    task = lines.get("TASK")
    if task not in TASKS:
        return deny(f"a {agent} prompt needs a `C4_TASK: <task>` line; tasks: {', '.join(TASKS)}")
    owner, task_phases, spawner, needs_round = TASKS[task]
    task_phases = (task_phases,) if isinstance(task_phases, str) else task_phases
    caller = event.get("agent_type") or MAIN
    if owner != agent:
        return deny(f"task {task} belongs to {owner}, not {agent}")
    if phase not in task_phases:
        return deny(f"task {task} runs in phase {' or '.join(task_phases)}; the run is in {phase}")
    if spawner != caller:
        return deny(f"task {task} is started by {spawner}, not {caller}")
    if not lines.get("TARGET"):
        return deny("the prompt needs a `C4_TARGET: <id>` line")
    if needs_round and not re.fullmatch(r"[1-9]\d*", lines.get("ROUND", "")):
        return deny(f"task {task} needs a `C4_ROUND: <n>` line")
    allowed = allowed_rounds(task, run) if needs_round else ()
    if needs_round and int(lines["ROUND"]) not in allowed:
        return deny(
            f"task {task} may run only in round {' or '.join(map(str, allowed)) or 'none'} now; "
            "record the decision and advance"
        )
    return None


def allowed_rounds(task: str, run: Path) -> tuple[int, ...]:
    """The rounds a task may run in now: container audits and the challenge follow the pass."""
    pass_ = ch.container_pass(run)
    if task == "audit-container":
        return ch.pass_rounds(pass_)
    if task in ("challenge-containers", "audit-challenge"):
        return (pass_,)
    if task == "rework-containers":
        return (pass_,) if pass_ > 1 else ()
    return tuple(range(1, m.REVIEW_CAP + 1))


def _relative(path_text: str, run: Path) -> str | None:
    if not path_text:
        return None
    path = Path(path_text)
    path = (path if path.is_absolute() else m.project_dir() / path).resolve()
    try:
        return path.relative_to(run.resolve()).as_posix()
    except ValueError:
        return None


def check_write(event: dict, run: Path, phase: str) -> dict | None:
    tool_input = event.get("tool_input") or {}
    target = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
    root = (run.parent).resolve()
    if target and Path(target).resolve().parent == root:
        return deny("the run pointer belongs to c4_model.py")
    rel = _relative(target, run)
    if rel is None:
        return None
    agent = event.get("agent_type") or MAIN
    patterns = OWNERSHIP.get(agent, {}).get(phase, ())
    if not any(re.fullmatch(p, rel) for p in patterns):
        return deny(f"{agent} may not write {rel} in phase {phase}")
    if agent == "c4-component-designer" and phase == "COMPONENTS":
        return check_component_order(run, rel)
    return None


def check_component_order(run: Path, rel: str) -> dict | None:
    """A new component waits until every earlier component of its container has a closed audit."""
    match = re.fullmatch(r"model/components/([^/]+)/([^/]+)\.json", rel)
    if not match or (run / rel).exists():
        return None
    errors: list[str] = []
    model = m.check_containers(run, errors)
    m.load_components(run, model, errors)
    open_ones = m.unclosed_components(run, match.group(1), model)
    if not open_ones:
        return None
    return deny(
        f"close the audit of {', '.join(open_ones)} (audit file, and dispositions for "
        "its findings) before writing the next component"
    )


def check_shell(event: dict, run: Path) -> dict | None:
    command = str((event.get("tool_input") or {}).get("command", ""))
    if m.ROOT in command and "c4_model.py" not in command and SHELL_WRITES.search(command):
        return deny("write run files with the file tools or c4_model.py, never the shell")
    return None


def on_pre_tool(event: dict, run: Path, phase: str) -> dict | None:
    tool = event.get("tool_name")
    if tool in ("Agent", "Task"):
        return check_spawn(event, run, phase)
    if tool in WRITE_TOOLS:
        return check_write(event, run, phase)
    if tool in SHELL_TOOLS and phase not in ("DONE", "BLOCKED"):  # a finished run is only read
        return check_shell(event, run)
    return None


# ---------------------------------------------------------------- SubagentStop / Stop


def output_gaps(run: Path, task: str, target: str, rnd: int) -> list[str]:
    """What the finishing agent still owes for its task; empty when its output is in place."""
    errors: list[str] = []
    review = {
        "audit-container": run / "audits" / "containers" / f"{target}.r{rnd}.json",
        "audit-component": run / "audits" / "components" / f"{target}.r1.json",
        "integrate-container": run / "integration" / f"{target}.r{rnd}.json",
        "integrate-global": run / "integration" / f"global.r{rnd}.json",
    }.get(task)
    if review is not None:
        findings = m.check_review(review, errors)
        if task == "integrate-container":
            errors += unreported_gaps(run, target, findings)
        return errors
    if task in ("design-containers", "rework-containers"):
        return m.gate(run, "CONTAINERS")
    if task == "challenge-containers":
        ch.check_proposals(ch.proposals_file(run, rnd), errors)
        return errors
    if task == "audit-challenge":
        return m.gate(run, "CHALLENGE")
    model_errors, model = m.check_model(run, "components")
    if task == "resolve-escalations":
        return model_errors + m.escalation_gaps(run, m.state(run)["phase"])
    if task in ("design-components", "fix-container-integration"):
        mine = [
            e
            for e in model_errors
            if f"model/components/{target}/" in e or e.startswith(f"container {target}:")
        ]
        if task == "design-components":
            return mine + [
                f"component {c} has no closed audit"
                for c in m.unclosed_components(run, target, model)
            ]
        decisions = run / "decisions" / "integration" / f"{target}.r{rnd}.json"
        m.check_decisions(decisions, [run / "integration" / f"{target}.r{rnd}.json"], run, mine)
        return mine
    m.check_decisions(
        run / "decisions" / f"global.r{rnd}.json",
        [run / "integration" / f"global.r{rnd}.json"],
        run,
        model_errors,
    )
    return model_errors


def unreported_gaps(run: Path, cid: str, findings: list[dict]) -> list[str]:
    """Uncarried ids of container `cid` its integration review does not report as major or worse.

    Model errors are ignored here; the phase gate reports them (c4_brief_coverage_spec (iii))."""
    _, model = m.check_model(run, "components")
    reported = [
        ref
        for f in findings
        if f.get("severity") in ("critical", "major") and isinstance(f.get("refs"), list)
        for ref in f["refs"]
    ]
    return [
        f"container {cid}: serves {ident} but no component of it carries it; report it as a "
        f"major finding with {ident} in refs"
        for owner, ident in m.uncarried(model)
        if owner == cid and ident not in reported
    ]


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


def spawn_prompt(event: dict) -> str:
    """The first transcript text carrying a C4_TASK line: the agent's spawn prompt."""
    path = event.get("agent_transcript_path")
    if not path or not Path(path).is_file():
        return ""
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        if "C4_TASK" not in line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        found = next((s for s in _strings(record) if TASK_LINE.search(s)), None)
        if found:
            return found
    return ""


def on_subagent_stop(event: dict, run: Path) -> dict | None:
    if not str(event.get("agent_type", "")).startswith("c4-") or event.get("stop_hook_active"):
        return None
    lines = task_lines(spawn_prompt(event))
    task, target = lines.get("TASK"), lines.get("TARGET", "")
    if task not in TASKS:
        print(
            f"{ANOMALY}: no C4_TASK line found in the transcript of {event.get('agent_type')}",
            file=sys.stderr,
        )
        return None
    gaps = output_gaps(run, task, target, int(lines.get("ROUND", "1") or 1))
    return (
        block(f"task {task} for {target} is not finished:\n- " + "\n- ".join(gaps))
        if gaps
        else None
    )


def on_stop(event: dict, run: Path, phase: str) -> dict | None:
    if phase in m.STOPPABLE or event.get("stop_hook_active"):
        return None
    if event.get("background_tasks"):  # agents still working; their completion wakes the session
        return None
    gaps = m.gate(run, phase)
    todo = "\n- ".join(gaps) if gaps else "the exit gate holds; run `c4_model.py advance`"
    return block(
        f"the run is in phase {phase}; continue it, or record a blocker with "
        f'`c4_model.py block "<reason>"`. Next:\n- {todo}'
    )


def main() -> int:
    try:
        event = json.loads(sys.stdin.read() or "{}")
    except ValueError as exc:
        print(f"{ANOMALY}: unreadable hook event: {exc}", file=sys.stderr)
        return 1
    run = m.active_run()
    if run is None:
        return 0
    try:
        phase = m.state(run)["phase"]
        name = event.get("hook_event_name")
        response = (
            on_prompt(event, run, phase)
            if name == "UserPromptSubmit"
            else on_pre_tool(event, run, phase)
            if name == "PreToolUse"
            else on_subagent_stop(event, run)
            if name == "SubagentStop"
            else on_stop(event, run, phase)
            if name == "Stop"
            else None
        )
    except (m.C4Error, KeyError, OSError) as exc:
        print(
            f"designing-c4-architecture hook: run files unreadable, not enforcing: {exc}",
            file=sys.stderr,
        )
        return 0
    if response:
        print(json.dumps(response))
    return 0


if __name__ == "__main__":
    sys.exit(main())
