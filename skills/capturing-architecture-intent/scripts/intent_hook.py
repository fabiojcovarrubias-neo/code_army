"""Claude Code hook that holds an architecture-intent run to its procedure.

INTENT: Make the capturing-architecture-intent procedure hold whatever the model remembers: the
    idea is the human's own words, every message the human sends while being questioned is logged
    verbatim the moment it arrives, each agent runs only in its phase, round and order, each agent
    writes only the run files it owns, an agent cannot finish without its output, a question is
    shown to the human exactly as registered, and the coordinator cannot stop mid-run.
OWNS: Translation of hook events (UserPromptSubmit, PreToolUse, SubagentStop, Stop) into answer-log
    entries and deny / block responses during an active run.
INPUTS: One hook event as JSON on stdin; `CLAUDE_PROJECT_DIR`.
OUTPUTS: A JSON hook response on stdout, or nothing; answer-log entries through intent_run.
INVARIANTS: Does nothing when no run is active. Never emits `allow`. An unreadable event exits 1
    with INTENT_HOOK_ANOMALY; an unreadable run file fails open with a note on stderr, because a
    gate without state cannot know what to enforce.
ASSUMES: Subagent tool calls carry `agent_type` in their PreToolUse input; the main session's do
    not. A subagent's spawn prompt appears verbatim in its transcript. Transcript lines are JSON
    records with `type` user/assistant and a `message.content` string or block list.
EXCLUDES: Phase gates and file checks (intent_run.py owns them); shell commands that write without
    naming the run folder, which no hook can see.
SOURCE_OF_TRUTH: the skill's SKILL.md (Task lines, Ownership) and intent_run.py.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script folder

import intent_run as m  # noqa: E402

ANOMALY = "INTENT_HOOK_ANOMALY"
MAIN = "main"
SKILL = "capturing-architecture-intent"
TASK_LINE = re.compile(r"^INTENT_(TASK|ROUND|RUN):[ \t]*(\S+)[ \t]*$", re.MULTILINE)
QUESTION_TOOL = "AskUserQuestion"
WRITE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})
SHELL_TOOLS = frozenset({"Bash", "PowerShell"})
SHELL_WRITES = re.compile(  # matched against the lower-cased command
    r">|\b(rm|mv|cp|tee|touch|mkdir|sed\s+-i|set-content|add-content|out-file|remove-item|"
    r"move-item|copy-item|new-item|rename-item|python[\d.]*|py)\b|\bopen\(|write_text|write_bytes"
)
RUN_FILE_MARKS = (
    ".specs",
    m.POINTER,
    "state.json",
    m.IDEA,
    m.RESPONSES,
    m.LOOKUPS,
    m.DESCRIPTION,
    m.GCHS_MD,
    "evaluations",
    "audits",
    "reviews",
    "goal_model.json",
    "fixes.r",
    "superseded",
)

# task -> (agent, phases)
TASKS = {
    "evaluate-behavior": ("intent-behavior-evaluator", ("EVALUATION", "GRILLING")),
    "evaluate-architecture": ("intent-architecture-evaluator", ("EVALUATION", "GRILLING")),
    "write-description": ("intent-description-author", ("DESCRIPTION",)),
    "audit-description": ("intent-description-auditor", ("DESCRIPTION",)),
    "write-gchs": ("intent-gchs-author", ("GCHS",)),
    "evaluate-gchs": ("intent-gchs-evaluator", ("GCHS",)),
    "audit-gchs": ("intent-gchs-auditor", ("GCHS",)),
}

# agent -> {phase: path patterns (relative to the run folder) it may write with the file tools}
_EVAL = {"EVALUATION": None, "GRILLING": None}
OWNERSHIP = {
    MAIN: {"INTAKE": (r"idea\.md",)},
    "intent-behavior-evaluator": dict.fromkeys(_EVAL, (r"evaluations/behavior\.r\d+\.json",)),
    "intent-architecture-evaluator": dict.fromkeys(
        _EVAL, (r"evaluations/architecture\.r\d+\.json",)
    ),
    "intent-description-author": {"DESCRIPTION": (re.escape(m.DESCRIPTION),)},
    "intent-description-auditor": {"DESCRIPTION": (r"audits/description\.r\d+\.json",)},
    "intent-gchs-author": {"GCHS": (r"gchs/(?!idea\.md$)[^/]+",)},
    "goal-drafter": {"GCHS": (r"gchs/draft_drafter\.json",)},
    "intent-gchs-evaluator": {"GCHS": (r"reviews/gchs-evaluator\.r\d+\.json",)},
    "intent-gchs-auditor": {"GCHS": (r"reviews/gchs-auditor\.r\d+\.json",)},
}


def deny(reason: str) -> dict:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"{SKILL}: {reason}",
        }
    }


def block(reason: str) -> dict:
    return {"decision": "block", "reason": f"{SKILL}: {reason}"}


def task_lines(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for key, value in TASK_LINE.findall(text or ""):
        found.setdefault(key, value)
    return found


# ---------------------------------------------------------------- transcripts


def _records(path: str | None) -> list[dict]:
    if not path or not Path(path).is_file():
        return []
    records = []
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def _texts(record: dict) -> list[str]:
    """The text a user or assistant record carries; tool results excluded."""
    content = (record.get("message") or {}).get("content")
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
    return []


def user_texts(path: str | None) -> list[str]:
    """What the human typed: user records that are not injected (skill bodies, hook notes)."""
    return [
        t
        for r in _records(path)
        if r.get("type") == "user" and not r.get("isMeta")
        for t in _texts(r)
        if not m.INJECTED.match(t)
    ]


def last_turn_text(path: str | None) -> str:
    """Everything the assistant said since the human's last own message."""
    said: list[str] = []
    for record in _records(path):
        texts = _texts(record)
        if record.get("type") == "user" and texts:
            said = []
        elif record.get("type") == "assistant":
            said += texts + window_questions(record)
    return "\n".join(said)


def last_turn_windows(path: str | None) -> list[str]:
    """The questions put in question windows since the human's last own message."""
    asked: list[str] = []
    for record in _records(path):
        if record.get("type") == "user" and _texts(record):
            asked = []
        elif record.get("type") == "assistant":
            asked += window_questions(record)
    return asked


def window_questions(record: dict) -> list[str]:
    """The questions an assistant record put to the human in a question window."""
    content = (record.get("message") or {}).get("content")
    return [
        str(q.get("question", ""))
        for block in (content if isinstance(content, list) else [])
        if isinstance(block, dict) and block.get("type") == "tool_use"
        and block.get("name") == QUESTION_TOOL
        for q in (block.get("input") or {}).get("questions", [])
        if isinstance(q, dict)
    ]


def spawn_prompt(path: str | None) -> str:
    for record in _records(path):
        for text in _texts(record):
            if TASK_LINE.search(text):
                return text
    return ""


# ---------------------------------------------------------------- UserPromptSubmit


def on_prompt(event: dict, run: Path, phase: str) -> dict | None:
    note = m.record_prompt(run, str(event.get("prompt", "")))
    if note is None:
        return None
    return {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": f"{SKILL}: {note}",
        }
    }


# ---------------------------------------------------------------- PreToolUse


def check_spawn(event: dict, run: Path, phase: str) -> dict | None:
    tool_input = event.get("tool_input") or {}
    agent = str(tool_input.get("subagent_type", ""))
    if not agent.startswith("intent-"):
        return None
    lines = task_lines(str(tool_input.get("prompt", "")))
    task = lines.get("TASK")
    if task not in TASKS:
        return deny(f"a {agent} prompt needs an `INTENT_TASK: <task>` line; tasks: {', '.join(TASKS)}")
    owner, phases = TASKS[task]
    if owner != agent:
        return deny(f"task {task} belongs to {owner}, not {agent}")
    if phase not in phases:
        return deny(f"task {task} runs in phase {' or '.join(phases)}; the run is in {phase}")
    if (event.get("agent_type") or MAIN) != MAIN:
        return deny(f"task {task} is started by the coordinator only")
    prompt = str(tool_input.get("prompt", ""))
    extra = [ln for ln in prompt.splitlines() if ln.strip() and not TASK_LINE.fullmatch(ln.strip())]
    if extra or len(TASK_LINE.findall(prompt)) != 3:
        return deny("the prompt is exactly the INTENT_TASK, INTENT_ROUND and INTENT_RUN lines; "
                    f"remove: {extra[0][:60] if extra else 'duplicate or missing lines'}")
    if not re.fullmatch(r"\d+", lines.get("ROUND", "")):
        return deny("INTENT_ROUND must be a number")
    if _relative(lines.get("RUN", ""), run) != ".":
        return deny(f"INTENT_RUN must be the active run folder, {run.as_posix()}")
    rnd = int(lines["ROUND"])
    gaps = m.spawn_gaps(run, task, rnd)
    if gaps:
        return deny(f"task {task} round {rnd} cannot start: " + "; ".join(gaps))
    m.record_spawn(run, task, rnd)
    return None


def _relative(path_text: str, run: Path) -> str | None:
    if not path_text:
        return None
    path = Path(path_text)
    path = (path if path.is_absolute() else m.project_dir() / path).resolve()
    try:
        return path.relative_to(run.resolve()).as_posix()
    except ValueError:
        return None


def check_idea(event: dict) -> dict | None:
    """The idea is the human's own words: each paragraph appears in one of their messages."""
    if event.get("tool_name") != "Write":
        return deny(f"write {m.IDEA} whole with Write, or use `init --idea-file`")
    said = m.normalise("\n".join(user_texts(event.get("transcript_path"))))
    content = str((event.get("tool_input") or {}).get("content", ""))
    paragraphs = [p for p in re.split(r"\n\s*\n", content) if p.strip()]
    missing = [p for p in paragraphs if m.normalise(p) not in said]
    if not paragraphs or missing:
        return deny(
            f"{m.IDEA} must be the human's idea verbatim; not found in their messages: "
            + (missing[0][:80] if missing else "(empty)")
            + ". If the idea is in a file, use `intent_run.py init --idea-file <path>`"
        )
    return None


def check_write(event: dict, run: Path, phase: str) -> dict | None:
    tool_input = event.get("tool_input") or {}
    target = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
    if target and Path(target).name == m.POINTER:
        return deny("the run pointer belongs to intent_run.py")
    rel = _relative(target, run)
    if rel is None:
        return None
    agent = event.get("agent_type") or MAIN
    patterns = OWNERSHIP.get(agent, {}).get(phase) or ()
    if not any(re.fullmatch(p, rel) for p in patterns):
        return deny(f"{agent} may not write {rel} in phase {phase}")
    review = re.fullmatch(r"(?:audits|reviews)/([a-z-]+)\.r(\d+)\.json", rel)
    if review and int(review.group(2)) != m.spawned_round(run, review.group(1)):
        return deny(f"{agent} was started for round {m.spawned_round(run, review.group(1))}, "
                    f"not round {review.group(2)}")
    return check_idea(event) if rel == m.IDEA else None


def _outside_quotes(command: str) -> str:
    """The command's text outside quotes, keeping backticks and `$(` found in double quotes."""
    kept, quote = [], None
    for i, char in enumerate(command):
        if quote is None and char in "'\"":
            quote = char
        elif char == quote:
            quote = None
        elif quote is None or (quote == '"' and (char == "`" or command[i:i + 2] == "$(")):
            kept.append(char)
    return "".join(kept)


SCRIPT_CALL = re.compile(  # interpreter and script paths may be double-quoted, with spaces
    r'\s*(?:&\s*)?(?:"[^"]*python[^"]*"|[^\s"]*python[^\s"]*)\s+(?:-I\s+)?'
    r'(?:"[^"]*?(intent_run|goal_model)\.py"|[^\s"]*?(intent_run|goal_model)\.py)'
    r'(?:\s+--run\s+(?:"[^"]*"|\S+))?(?:\s+([a-z-]+)\b.*)?',
    re.DOTALL,
)


def script_call(command: str) -> tuple[str, str] | None:
    """(script, subcommand) when the command is one plain call of intent_run.py or goal_model.py."""
    body = re.sub(r"^\s*&\s*", "", command)  # PowerShell's call operator
    if re.search(r"[;&|<>`\n]|\$\(", _outside_quotes(body)):
        return None
    match = SCRIPT_CALL.fullmatch(body)
    return (match.group(1) or match.group(2), match.group(3) or "") if match else None


def check_shell(event: dict, run: Path) -> dict | None:
    command = str((event.get("tool_input") or {}).get("command", "")).replace("\\", "/")
    low = command.lower()
    agent = event.get("agent_type") or MAIN
    runs_python = re.search(r"""(?:^|[\s;&|(/"'])(?:py|python[\d.]*)(?:\.exe)?(?=[\s"']|$)""", low)
    if runs_python and re.search(
            r"import\s+intent_|intent_hook|record_(prompt|choice|spawn|approval)|write_state", low):
        return deny("the run's state changes only through the intent_run.py commands")
    call = script_call(command)
    if call is not None:
        script, sub = call
        if script == "intent_run" and sub in m.COORDINATOR_COMMANDS and agent != MAIN:
            return deny(f"`intent_run.py {sub}` is the coordinator's; {agent} may not run it")
        return None
    if any(mark.lower() in low for mark in RUN_FILE_MARKS) and SHELL_WRITES.search(low):
        return deny("write run files with the file tools or one plain intent_run.py call, "
                    "never other shell commands")
    return None


def check_question(event: dict, run: Path, phase: str) -> dict | None:
    """A question window carries exactly the pending question, so its answer can be logged."""
    if phase in m.STOPPABLE:
        return None
    pending = m.state(run).get("pending")
    questions = (event.get("tool_input") or {}).get("questions") or []
    if phase not in m.QUESTION_PHASES or not pending:
        return deny("register the question first with `intent_run.py ask`; only a registered "
                    "question may be put to the human in a question window")
    if pending.get("channel") == "typed":
        return deny(f"{pending['id']} was registered with --typed; ask it as text, or register "
                    "it again without --typed")
    if len(questions) != 1 or m.normalise(str(questions[0].get("question", ""))) != m.normalise(
            pending["text"]):
        return deny(f"the window must hold one question, worded exactly as {pending['id']}: "
                    f"{pending['text']}")
    return None


def _pairs(text: str) -> dict[str, str]:
    """`"question"="answer"` pairs from a question window's text result."""
    return {
        q.replace('\\"', '"'): a.replace('\\"', '"')
        for q, a in re.findall(r'"((?:[^"\\]|\\.)*)"\s*=\s*"((?:[^"\\]|\\.)*)"', text, re.DOTALL)
    }


def window_answer(event: dict, question: str) -> str | None:
    """The human's answer to `question` in a finished question window, with any notes."""
    tool_input = event.get("tool_input") or {}
    response = event.get("tool_response")
    answers: dict = {}
    notes: dict = {}
    for source in (response, tool_input):
        if isinstance(source, dict):
            answers = answers or source.get("answers") or {}
            notes = notes or source.get("annotations") or {}
    if not answers and isinstance(response, (str, list)):
        text = response if isinstance(response, str) else json.dumps(response)
        answers = _pairs(text)
    wanted = m.normalise(question)
    answer = next((str(a) for q, a in answers.items() if m.normalise(str(q)) == wanted), None)
    if answer is None:
        return None
    note = next((n for q, n in notes.items() if m.normalise(str(q)) == wanted), None)
    if isinstance(note, dict) and str(note.get("notes", "")).strip():
        answer += f"\n\nNotes: {note['notes']}"
    return answer


def _result_text(block: dict) -> str:
    content = block.get("content")
    if isinstance(content, list):
        return "\n".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
    return str(content or "")


def sweep_window_answer(event: dict, run: Path) -> str | None:
    """Log the pending question's answer from the transcript, when a window already returned it.

    Claude Code may not run the window's own hooks (a skill's hooks are fixed when it first
    loads in a session), so any hook event checks the transcript too. Only a window opened after
    the question was registered, carrying exactly its text, counts.
    """
    pending = m.state(run).get("pending")
    if not pending:
        return None
    wanted = m.normalise(pending["text"])
    since = pending.get("asked_at", "")
    windows: list[str] = []
    results: dict[str, str] = {}
    for record in _records(event.get("transcript_path")):
        content = (record.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if (block.get("type") == "tool_use" and block.get("name") == QUESTION_TOOL
                    and str(record.get("timestamp", "")) >= since
                    and any(m.normalise(str(q.get("question", ""))) == wanted
                            for q in (block.get("input") or {}).get("questions", [])
                            if isinstance(q, dict))):
                windows.append(str(block.get("id")))
            elif block.get("type") == "tool_result":
                results[str(block.get("tool_use_id"))] = _result_text(block)
    for use_id in reversed(windows):
        answers = {m.normalise(q): a for q, a in _pairs(results.get(use_id, "")).items()}
        if wanted in answers:
            return m.record_choice(run, pending["text"], answers[wanted])
    return None


def on_post_tool(event: dict, run: Path, phase: str) -> dict | None:
    if event.get("tool_name") != QUESTION_TOOL or phase not in m.QUESTION_PHASES:
        return None
    pending = m.state(run).get("pending")
    if not pending:
        return None
    answer = window_answer(event, pending["text"])
    if answer is None:
        note = (f"the answer to {pending['id']} could not be read from the question window, so "
                "it was NOT recorded; ask the human to type their answer")
        print(f"{ANOMALY}: {note}", file=sys.stderr)
    else:
        note = m.record_choice(run, pending["text"], answer)
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                   "additionalContext": f"{SKILL}: {note}"}}


def on_pre_tool(event: dict, run: Path, phase: str) -> dict | None:
    tool = event.get("tool_name")
    if tool == QUESTION_TOOL:
        return check_question(event, run, phase)
    if tool in ("Agent", "Task"):
        return check_spawn(event, run, phase)
    if tool in WRITE_TOOLS:
        return check_write(event, run, phase)
    if tool in SHELL_TOOLS and phase not in ("DONE", "BLOCKED"):
        return check_shell(event, run)
    return None


# ---------------------------------------------------------------- SubagentStop / Stop


def on_subagent_stop(event: dict, run: Path) -> dict | None:
    agent = str(event.get("agent_type", ""))
    if not agent.startswith("intent-") or event.get("stop_hook_active"):
        return None
    lines = task_lines(spawn_prompt(event.get("agent_transcript_path")))
    task = lines.get("TASK")
    if task not in TASKS or not re.fullmatch(r"\d+", lines.get("ROUND", "")):
        print(f"{ANOMALY}: no INTENT_TASK/INTENT_ROUND lines in the transcript of {agent}",
              file=sys.stderr)
        return None
    gaps = m.output_gaps(run, task, int(lines["ROUND"]))
    return block(f"task {task} round {lines['ROUND']} is not finished:\n- " + "\n- ".join(gaps)) \
        if gaps else None


def on_stop(event: dict, run: Path, phase: str) -> dict | None:
    if phase in m.STOPPABLE or event.get("stop_hook_active") or event.get("background_tasks"):
        return None
    pending = m.state(run).get("pending")
    if m.state(run).get("paused"):
        return None
    if phase in m.QUESTION_PHASES and pending:
        path = event.get("transcript_path")
        if pending.get("channel", "typed") == "window":
            shown = [m.normalise(q) for q in last_turn_windows(path)]
            if m.normalise(pending["text"]) in shown:
                return None
            return block(f"put {pending['id']} to the human in an AskUserQuestion window, worded "
                         f"exactly as registered: {pending['text']}")
        if m.normalise(pending["text"]) in m.normalise(last_turn_text(path)):
            return None
        return block(f"show {pending['id']} to the human exactly as registered: {pending['text']}")
    gaps = m.gate(run, phase)
    if phase == "GRILLING" and gaps:
        todo = ["ask the next question with `intent_run.py ask`, or run `intent_run.py "
                "eval-round` when answers are unevaluated", *gaps]
    elif phase == "CONFIRMATION" and gaps:
        todo = ["put the next open GCHS question to the human with `intent_run.py ask`", *gaps]
    else:
        todo = gaps or ["the exit gate holds; run `intent_run.py advance`"]
    return block(f"the run is in phase {phase}; continue it, or record a blocker with "
                 '`intent_run.py block "<reason>"`. Next:\n- ' + "\n- ".join(todo))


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
        if phase in m.QUESTION_PHASES and not (name == "PostToolUse"
                                        and event.get("tool_name") == QUESTION_TOOL):
            swept = sweep_window_answer(event, run)
            if swept:
                print(f"{SKILL}: {swept}", file=sys.stderr)
        response = (
            on_prompt(event, run, phase)
            if name == "UserPromptSubmit"
            else on_pre_tool(event, run, phase)
            if name == "PreToolUse"
            else on_post_tool(event, run, phase)
            if name == "PostToolUse"
            else on_subagent_stop(event, run)
            if name == "SubagentStop"
            else on_stop(event, run, phase)
            if name == "Stop"
            else None
        )
    except (m.IntentError, KeyError, OSError) as exc:
        print(f"{SKILL} hook: run files unreadable, not enforcing: {exc}", file=sys.stderr)
        return 0
    if response:
        print(json.dumps(response))
    return 0


if __name__ == "__main__":
    sys.exit(main())
