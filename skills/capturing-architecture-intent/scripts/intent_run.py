"""Validate an architecture-intent run and move it through its phases.

INTENT: Give the capturing-architecture-intent skill one deterministic authority for what its run
    files must contain and when a phase is finished, so the procedure (evaluate, grill, describe,
    distil, review) does not depend on any agent remembering it.
OWNS: The run-file layout, the JSON schemas of the evaluation, review and fixes files, the
    required sections of the general description, the rendering of architecture_design_gchs.md
    from the goal model, the answer log `user_architecture_design_responses.md` and the lookup
    log `lookups.md`, the spawn record, the phase gates, and `state.json`
    (only this module writes it; the hook calls into it).
INPUTS: The run folder `<project>/.specs/architecture/<run-id>/` named by
    `<project>/.specs/architecture/.intent_current`; `CLAUDE_PROJECT_DIR` (else the working
    directory) as the project; distilling-goals' `goal_model.py` for goal-model validation.
OUTPUTS: CLI subcommands (see `main`); exit 0 on success, 1 when a check or gate fails (the
    reasons on stdout), 2 on misuse.
INVARIANTS: A phase advances only when its gate holds on the files as they are now. The answer
    log is append-only and holds the human's words verbatim. A review closes a file only for the
    digest and the answer count it names, and only for a round that was spawned. No review loop
    runs past its round limit (intent_rounds.py); the description's rounds count across reopenings.
EXCLUDES: Judging the quality of an evaluation, description or goal model (the subagents do
    that); deciding when the human has spoken (the hook records the human's own prompt); any
    network or LLM call.
SOURCE_OF_TRUTH: the skill's SKILL.md and references/schema.md.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script folder
import intent_rounds as loops  # noqa: E402
from intent_rounds import review_path  # noqa: E402

ROOT = ".specs/architecture"
POINTER = ".intent_current"
PHASES = ("INTAKE", "EVALUATION", "GRILLING", "DESCRIPTION", "GCHS", "CONFIRMATION", "DONE")
STOPPABLE = frozenset({"INTAKE", "DONE", "BLOCKED"})
LOGGED_PHASES = frozenset({"EVALUATION", "GRILLING", "DESCRIPTION", "GCHS", "CONFIRMATION"})
QUESTION_PHASES = frozenset({"GRILLING", "CONFIRMATION"})  # phases where questions are asked
CONFIRM_CAP = 3  # times the GCHS open questions go back to the human
DEFAULT_EVERY = 3  # human messages between re-evaluations
IDEA = "idea.md"
RESPONSES = "user_architecture_design_responses.md"
LOOKUPS = "lookups.md"
DESCRIPTION = "architecture_general_description.md"
GCHS_MD = "architecture_design_gchs.md"
GCHS_DIR = "gchs"
APPROVE_IDEA = "approve idea"
END_QUESTIONS = "end questions"
RUN_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
SHA = re.compile(r"^[0-9a-f]{64}$")
SEVERITIES = ("critical", "major", "minor")
SERIOUS = frozenset({"critical", "major"})
HUMAN = "human"  # a finding only the human can settle: it turns on how their words are read
TARGETS = ("gchs", "description", HUMAN)
ACTIONS = ("fixed", "rejected")
CARRIED_ACTIONS = ("avoided", "not-applicable")
EVALUATORS = {
    "behavior": ("B", ("goals", "constraints", "hard_choices", "soft_choices")),
    "architecture": ("R", ("scale", "deployment", "integrations", "trade_offs", "data_storage",
                           "compute", "capacity")),
}
GCHS_REVIEWERS = ("gchs-evaluator", "gchs-auditor")
# task -> the name its rounds are recorded under
TASK_NAMES = {
    "write-description": "description-author",
    "audit-description": "description",
    "write-gchs": "gchs-author",
    "evaluate-gchs": "gchs-evaluator",
    "audit-gchs": "gchs-auditor",
}
COORDINATOR_COMMANDS = frozenset({"init", "advance", "block", "eval-round", "ask", "note",
                                  "reopen-description", "pause", "standing-rule"})
DESCRIPTION_SECTIONS = (
    "System purpose",
    "Goals",
    "Constraints",
    "Hard architecture choices",
    "Soft architecture choices",
    "Scale",
    "Deployment",
    "External integrations",
    "Critical trade-offs",
    "Open points",
)
UNCITED_SECTIONS = frozenset({"Open points"})
CITATION = re.compile(r"\[(idea|H(\d+)|L(\d+))\]")
INJECTED = re.compile(r"^\s*<(task-notification|side-sessions-event|agent-message|"
                      r"ci-monitor-event|system-reminder)\b")


class IntentError(RuntimeError):
    """A run file is missing or unreadable."""


# ---------------------------------------------------------------- run files


def project_dir() -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())


def root_dir(project: Path | None = None) -> Path:
    return (project or project_dir()) / ROOT


def active_run(project: Path | None = None) -> Path | None:
    """The active run folder, or None when no run is active."""
    pointer = root_dir(project) / POINTER
    if not pointer.is_file():
        return None
    run_id = pointer.read_text(encoding="utf-8").strip()
    run = root_dir(project) / run_id
    return run if RUN_ID.match(run_id) and (run / "state.json").is_file() else None


def load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise IntentError(f"missing {path.name}") from None
    except (OSError, ValueError) as exc:
        raise IntentError(f"unreadable {path.name}: {exc}") from None


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def state(run: Path) -> dict:
    return load(run / "state.json")


def write_state(run: Path, data: dict) -> None:
    (run / "state.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


# ---------------------------------------------------------------- spawn record


def record_spawn(run: Path, task: str, rnd: int) -> None:
    """Remember the latest round each review task was started with; write checks rely on it."""
    name = TASK_NAMES.get(task)
    if name is None:
        return
    data = state(run)
    data.setdefault("spawned", {})[name] = rnd
    write_state(run, data)


def spawned_round(run: Path, name: str) -> int:
    return int(state(run).get("spawned", {}).get(name, 0))


# ---------------------------------------------------------------- evaluations


def eval_path(run: Path, kind: str, rnd: int) -> Path:
    return run / "evaluations" / f"{kind}.r{rnd}.json"


def check_evaluation(run: Path, kind: str, rnd: int, answers_seen: int) -> list[str]:
    """Why the `kind` evaluation of round `rnd` is not acceptable; empty when it is."""
    where = f"evaluations/{kind}.r{rnd}.json"
    try:
        doc = load(eval_path(run, kind, rnd))
    except IntentError as exc:
        return [f"{where}: {exc}"]
    prefix, keys = EVALUATORS[kind]
    errors = []
    if doc.get("round") != rnd or doc.get("evaluator") != kind:
        errors.append(f"{where}: round must be {rnd} and evaluator {kind!r}")
    if doc.get("answers_seen") != answers_seen:
        errors.append(f"{where}: answers_seen must be {answers_seen} (the answers of this round)")
    assessments = doc.get("assessments")
    if not isinstance(assessments, dict) or set(assessments) != set(keys):
        errors.append(f"{where}: assessments must have exactly the keys {', '.join(keys)}")
    elif not all(_text(v) for v in assessments.values()):
        errors.append(f"{where}: every assessment needs text")
    items = doc.get("uncertainties")
    if not isinstance(items, list):
        return errors + [f"{where}: uncertainties must be a list"]
    seen: set[str] = set()
    for item in items:
        uid = str(item.get("id", "")) if isinstance(item, dict) else ""
        if not re.fullmatch(prefix + r"[1-9]\d*", uid) or uid in seen:
            errors.append(f"{where}: uncertainty id {uid!r} must be unique and {prefix}<n>")
            continue
        seen.add(uid)
        if item.get("area") not in keys:
            errors.append(f"{where}: {uid} area must be one of {', '.join(keys)}")
        if not (_text(item.get("uncertainty")) and _text(item.get("why_it_matters"))):
            errors.append(f"{where}: {uid} needs uncertainty and why_it_matters")
    verdict = "OPEN" if items else "NOTHING_OPEN"
    if doc.get("verdict") != verdict:
        errors.append(f"{where}: verdict must be {verdict} for {len(items)} uncertainties")
    return errors


def latest_round(data: dict) -> dict | None:
    rounds = data.get("rounds") or []
    return rounds[-1] if rounds else None


def round_gaps(run: Path, record: dict) -> list[str]:
    return [
        e
        for kind in EVALUATORS
        for e in check_evaluation(run, kind, record["round"], record["answers_seen"])
    ]


def open_uncertainties(run: Path, record: dict) -> dict[str, str]:
    """The uncertainties a complete round left open, by id."""
    found: dict[str, str] = {}
    for kind in EVALUATORS:
        for item in load(eval_path(run, kind, record["round"])).get("uncertainties", []):
            found[item["id"]] = item["uncertainty"]
    return found


def answers_since(data: dict) -> int:
    record = latest_round(data)
    return data["answers"] - (record["answers_seen"] if record else 0)


def unevaluated(data: dict) -> bool:
    record = latest_round(data)
    return record is None or (record["answers_seen"], record.get("lookups_seen", 0)) != (
        data["answers"], data.get("lookups", 0))


# ---------------------------------------------------------------- answer and lookup logs


def _fenced(text: str) -> str:
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{text}\n{fence}"


def _append(run: Path, name: str, section: str) -> None:
    with (run / name).open("a", encoding="utf-8", newline="\n") as log:
        log.write(section)


def record_approval(run: Path) -> str:
    data = state(run)
    idea = run / IDEA
    if not idea.is_file() or not idea.read_text(encoding="utf-8").strip():
        return f"{IDEA} is not written yet, so the approval was NOT recorded"
    data["idea_sha256"] = digest(idea)
    write_state(run, data)
    return f"the human approved the current {IDEA}; run `intent_run.py advance`"


def record_choice(run: Path, question: str, answer: str) -> str:
    """Log the human's reply to the pending question given in the question window."""
    data = state(run)
    pending = data.get("pending")
    if data["phase"] not in QUESTION_PHASES or not pending or normalise(question) != normalise(
            pending["text"]):
        return "the question window did not carry the pending question; nothing was recorded"
    return record_prompt(run, answer, via="the question window") or ""


def record_prompt(run: Path, prompt: str, via: str = "") -> str | None:
    """Log one human message verbatim; return a note for the coordinator, or None to ignore it."""
    if INJECTED.match(prompt or ""):
        return None
    data = state(run)
    phase = data["phase"]
    if phase == "INTAKE":
        return record_approval(run) if normalise(prompt).rstrip(".!") == APPROVE_IDEA else None
    if phase not in LOGGED_PHASES:
        return None
    pending = data.get("pending")
    if phase in QUESTION_PHASES and normalise(prompt).rstrip(".!") == END_QUESTIONS:
        if phase == "GRILLING":
            data["ended_by_human"] = True
        else:
            data["confirm"]["ended"] = True
        data["pending"] = None
        _append(run, RESPONSES, "\n## The human ended the questions\n\n" + _fenced(prompt) + "\n")
        write_state(run, data)
        return "the human ended the questions; run `intent_run.py advance`"
    data["answers"] += 1
    hid = f"H{data['answers']}"
    data["paused"] = None  # any human message resumes a paused run
    if pending and pending.get("channel", "typed") == "window" and not via:
        head = (f"\n## {hid}: message while {pending['id']} was pending (not its answer: it is "
                "answered in the question window)\n\n**Verbatim:**\n\n")
        _append(run, RESPONSES, head + _fenced(prompt) + "\n")
        write_state(run, data)
        return (f"recorded the human's message as {hid} in {RESPONSES}, not its answer to "
                f"{pending['id']}, which still waits for the question window. Respond to the "
                f"message, then put {pending['id']} to the human again in a window")
    if pending:
        about = ", ".join(pending["about"])
        head = f"\n## {hid}: answer to {pending['id']} (about {about})\n\n"
        source = f", given in {via}" if via else ""
        head += f"**Question {pending['id']}:** {pending['text']}\n\n**Answer, verbatim{source}:**\n\n"
    else:
        head = f"\n## {hid}: message in phase {phase}, no question pending\n\n**Verbatim:**\n\n"
    _append(run, RESPONSES, head + _fenced(prompt) + "\n")
    if pending and phase == "CONFIRMATION":
        answered = data["confirm"]["answered"]
        answered += [i for i in pending["about"] if i not in answered]
    data["pending"] = None
    write_state(run, data)
    if phase == "CONFIRMATION":
        after = "ask the next open GCHS question with `intent_run.py ask`, or run `advance`"
    elif phase == "GRILLING":
        after = (
            "re-evaluation is due: run `intent_run.py eval-round` and start both evaluators"
            if answers_since(data) >= data["every"]
            else "ask the next question with `intent_run.py ask`, or open a round early"
        )
    elif phase == "EVALUATION":
        after = "the evaluators of the next round will read it"
    else:
        after = (f"every {phase.lower()} review must now be redone against {hid}; "
                 "start the next author or review round")
    return f"recorded the human's message as {hid} in {RESPONSES}; {after}"


def add_lookup(run: Path, about: str, text: str) -> tuple[bool, str]:
    data = state(run)
    if data["phase"] != "GRILLING" or data.get("pending"):
        return False, "lookups are recorded in GRILLING, with no question pending"
    record = latest_round(data)
    if round_gaps(run, record):
        return False, f"round {record['round']} is still open"
    ids = [i.strip() for i in about.split(",") if i.strip()]
    still = open_uncertainties(run, record)
    if not ids or any(i not in still for i in ids) or not text.strip():
        return False, f"cite open uncertainties ({', '.join(still) or 'none'}) and give the fact"
    data["lookups"] = data.get("lookups", 0) + 1
    lid = f"L{data['lookups']}"
    if not (run / LOOKUPS).is_file():
        (run / LOOKUPS).write_text(
            "# Facts the coordinator looked up\n\nNot the human's words: each says where it "
            "comes from.\n", encoding="utf-8", newline="\n")
    _append(run, LOOKUPS, f"\n## {lid} (about {', '.join(ids)})\n\n{text.strip()}\n")
    write_state(run, data)
    return True, f"{lid} recorded; the next evaluation round will read it"


# ---------------------------------------------------------------- reviews


def last_round(run: Path, name: str) -> int:
    """The latest round of `name` with a file, among the rounds that were spawned."""
    return loops.latest_file(run, name, spawned_round(run, name))


def check_review(path: Path, rnd: int, gchs: bool) -> tuple[list[str], dict]:
    where = "/".join(path.parts[-2:])
    try:
        doc = load(path)
    except IntentError as exc:
        return [f"{where}: {exc}"], {}
    errors = []
    if doc.get("round") != rnd:
        errors.append(f"{where}: round must be {rnd}")
    if not SHA.match(str(doc.get("reviewed_sha256", ""))):
        errors.append(f"{where}: reviewed_sha256 must be the 64-hex digest of the reviewed file")
    if not isinstance(doc.get("answers_seen"), int):
        errors.append(f"{where}: answers_seen must be the number of answers checked against")
    findings = doc.get("findings")
    if not isinstance(findings, list):
        return errors + [f"{where}: findings must be a list"], doc
    for item in findings:
        fields = ("id", "location", "problem", "evidence", "fix")
        if not isinstance(item, dict) or not all(_text(item.get(f)) for f in fields):
            errors.append(f"{where}: every finding needs {', '.join(fields)}")
            continue
        if item.get("severity") not in SEVERITIES:
            errors.append(f"{where}: {item['id']} severity must be one of {', '.join(SEVERITIES)}")
        allowed = TARGETS if gchs else (None, HUMAN)
        if item.get("target") not in allowed:
            names = ", ".join(t for t in allowed if t)
            errors.append(f"{where}: {item['id']} target must be {names}")
        if item.get("target") == HUMAN and not _text(item.get("question")):
            errors.append(f"{where}: {item['id']} targets the human, so it needs the question "
                          "to put to them")
    serious = any(isinstance(f, dict) and blocking(f) for f in findings)
    verdict = "ISSUES" if serious else "CLEAN"
    if doc.get("verdict") != verdict:
        errors.append(f"{where}: verdict must be {verdict}")
    return errors, doc


def blocking(finding: dict) -> bool:
    """A critical or major finding holds its loop, unless only the human can settle it."""
    return finding.get("severity") in SERIOUS and finding.get("target") != HUMAN


def review_doc(run: Path, name: str, rnd: int) -> dict:
    try:
        return load(review_path(run, name, rnd))
    except IntentError:
        return {}


def reviewed_current(run: Path, name: str, rnd: int, current: str) -> bool:
    """Round `rnd` of `name` saw this file digest and every answer there is now."""
    doc = review_doc(run, name, rnd)
    return doc.get("reviewed_sha256") == current and doc.get("answers_seen") == state(run)[
        "answers"]


def closure_gaps(run: Path, names: tuple[str, ...], current: str, what: str) -> list[str]:
    """Why the latest review round of `names` does not close the file whose digest is `current`."""
    rnd = max(last_round(run, n) for n in names)
    if rnd == 0:
        return [f"{what}: no review yet; start round 1"]
    errors = []
    gchs = what == "gchs"
    for name in names:
        doc_errors, doc = check_review(review_path(run, name, rnd), rnd, gchs)
        if doc_errors:
            errors += doc_errors
        elif not reviewed_current(run, name, rnd, current):
            errors.append(f"{what}: {name} round {rnd} reviewed an older version or fewer "
                          "answers; review again")
        elif doc["verdict"] != "CLEAN":
            errors.append(f"{what}: {name} round {rnd} has critical or major findings")
    return loops.with_limit(state(run), what, rnd, errors)


def apply_standing_rule(run: Path, rule: str, why: str) -> tuple[bool, str]:
    """Let the current loop, at its cap with findings open, go on; its findings stay open."""
    data, loop = state(run), state(run)["phase"].lower()
    names, target = {"description": (("description",), DESCRIPTION),
                     "gchs": (GCHS_REVIEWERS, GCHS_MD)}.get(loop, ((), ""))
    rnd = min((last_round(run, n) for n in names), default=0)
    if data.get("paused") or rnd < loops.round_limit(data, loop) or not closure_gaps(
            run, names, digest(run / target), loop):
        return False, "the run is not at its cap with findings open; any other stop is the human's"
    refusal = loops.continue_loop(data, loop, rnd, rule, why)
    if not refusal:
        write_state(run, data)
    return not refusal, refusal or f"{loop}: cap recorded as reached; its findings stay open"


def serious_findings(run: Path, rnd: int) -> list[tuple[str, dict]]:
    return [
        (name, f)
        for name in GCHS_REVIEWERS
        for f in review_doc(run, name, rnd).get("findings", [])
        if isinstance(f, dict) and blocking(f)
    ]


def reviewer_questions(run: Path) -> dict[str, str]:
    """Questions the latest description audit and gchs reviews leave to the human, as RQ<n>."""
    docs = [review_doc(run, "description", last_round(run, "description"))]
    rnd = max(last_round(run, n) for n in GCHS_REVIEWERS)
    docs += [review_doc(run, n, rnd) for n in GCHS_REVIEWERS]
    asked = [str(f["question"]) for doc in docs for f in doc.get("findings", [])
             if isinstance(f, dict) and f.get("target") == HUMAN and _text(f.get("question"))]
    return {f"RQ{n}": q for n, q in enumerate(dict.fromkeys(asked), 1)}


def carried_findings(run: Path) -> list[tuple[int, str, int, str]]:
    """(cycle, reviewer, round, finding) of every blocking gchs finding of an archived cycle."""
    found = []
    for path in sorted((run / "superseded").glob("cycle*/reviews/*.r*.json")):
        match = re.fullmatch(r"([a-z-]+)\.r(\d+)\.json", path.name)
        cycle = re.fullmatch(r"cycle(\d+)", path.parent.parent.name)
        if not match or not cycle:
            continue
        try:
            doc = load(path)
        except IntentError:
            continue
        found += [(int(cycle.group(1)), match.group(1), int(match.group(2)), str(f.get("id")))
                  for f in doc.get("findings", [])
                  if isinstance(f, dict) and blocking(f) and f.get("target") == "gchs"]
    return found


def carried_gaps(run: Path) -> list[str]:
    """A new GCHS cycle says, for every earlier blocking gchs finding, how it is avoided."""
    owed = carried_findings(run)
    if not owed:
        return []
    where = f"{GCHS_DIR}/carried.json"
    try:
        doc = load(run / GCHS_DIR / "carried.json")
    except IntentError as exc:
        return [f"{where}: {exc}; account for {len(owed)} finding(s) of earlier cycles"]
    answered = {
        (d.get("cycle"), d.get("review"), d.get("round"), d.get("finding"))
        for d in doc.get("dispositions", [])
        if isinstance(d, dict) and d.get("action") in CARRIED_ACTIONS and _text(d.get("note"))
    }
    return [f"{where}: no disposition (avoided or not-applicable, with a note) for cycle {c} "
            f"{name} round {r} {fid}" for c, name, r, fid in owed if (c, name, r, fid) not in answered]


# ---------------------------------------------------------------- description


def check_description(run: Path, data: dict) -> list[str]:
    path = run / DESCRIPTION
    if not path.is_file():
        return [f"{DESCRIPTION} is not written"]
    text = path.read_text(encoding="utf-8")
    sections: dict[str, list[str]] = {}
    current = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(line)
    errors = [f"{DESCRIPTION}: section `## {s}` is missing" for s in DESCRIPTION_SECTIONS
              if s not in sections]
    for name in DESCRIPTION_SECTIONS:
        body = "\n".join(sections.get(name, [])).strip()
        if name in sections and not body:
            errors.append(f"{DESCRIPTION}: section `## {name}` is empty")
        elif body and name not in UNCITED_SECTIONS and not CITATION.search(body):
            errors.append(f"{DESCRIPTION}: section `## {name}` cites no source "
                          "([idea], [H<n>] or [L<n>])")
    limits = {2: ("H", data["answers"]), 3: ("L", data.get("lookups", 0))}
    for match in CITATION.finditer(text):
        for group, (prefix, top) in limits.items():
            if match.group(group) and not 1 <= int(match.group(group)) <= top:
                errors.append(f"{DESCRIPTION}: cites {match.group(0)}, but {prefix}1-{prefix}{top} "
                              "exist")
    return errors


# ---------------------------------------------------------------- gchs


def goal_model_module():
    """distilling-goals' checker: beside this skill, else in the user's Claude folder."""
    here = Path(__file__).resolve().parents[2]
    for base in (here, Path.home() / ".claude" / "skills"):
        path = base / "distilling-goals" / "scripts" / "goal_model.py"
        if path.is_file():
            spec = importlib.util.spec_from_file_location("goal_model", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise IntentError("distilling-goals is not installed (scripts/goal_model.py not found)")


def _items(model: dict, kind: str) -> list[dict]:
    return [i for i in model.get("items", []) if i.get("kind") == kind]


def _item_line(item: dict) -> str:
    mark = "conjecture: confirm" if item.get("provenance") == "conjecture" else item.get(
        "provenance", "")
    line = f"- **{item['id']}** ({mark}) {item['text']}"
    if item.get("refines"):
        line += f" Serves {', '.join(item['refines'])}."
    if item.get("imposed_by"):
        line += f" Imposed by {item['imposed_by']}."
    return line


def render_gchs(model: dict) -> str:
    """architecture_design_gchs.md: the goal model as goals, constraints, hard and soft choices."""
    system = model.get("system", {})
    out = [
        f"# Goals, constraints and architecture choices: {system.get('name', '')}",
        "",
        system.get("description", ""),
        "",
        f"Rendered by intent_run.py from `{GCHS_DIR}/goal_model.json`. Edit the goal model and "
        "re-render; never edit this file.",
        "",
        "## Goals",
    ]
    for kind, title in (
        ("fundamental_goal", "Fundamental goals"),
        ("means_goal", "Means goals"),
        ("preference", "Preferences"),
        ("domain_assumption", "Domain assumptions"),
    ):
        out += ["", f"### {title}", ""] + ([_item_line(i) for i in _items(model, kind)] or ["None."])
    out += ["", "## Constraints", ""]
    out += [_item_line(i) for i in _items(model, "hard_constraint")] or ["None."]
    choices = model.get("architecture_choices", [])
    for kind, title in (("hard", "Hard architecture choices"), ("soft", "Soft architecture choices")):
        out += ["", f"## {title}", ""]
        lines = []
        for c in (c for c in choices if c.get("kind") == kind):
            line = f"- **{c['id']}** {c['text']}"
            if kind == "hard":
                line += f" Artifact: {c.get('artifact', '')}."
            else:
                line += f" Left open: {'; '.join(c.get('left_open', []))}."
            line += (" **Unjustified: confirm.**" if c.get("unjustified")
                     else f" Serves {', '.join(c.get('serves', []))}.")
            lines.append(line)
        out += lines or ["None."]
    unjustified = [w for w in model.get("wishes", []) if w.get("unjustified")]
    out += ["", "## Wishes found unjustified", ""]
    out += [f"- **{w['id']}** {w['text']} {w.get('reason', '')}".rstrip() for w in unjustified] or [
        "None."]
    out += ["", "## Open questions", ""]
    out += [
        f"- **{q['id']}** {q['question']} Alternatives: {'; '.join(q.get('alternatives', []))}."
        for q in model.get("open_questions", [])
    ] or ["None."]
    return "\n".join(out) + "\n"


def gchs_gaps(run: Path) -> list[str]:
    """Why the gchs file is not a faithful render of a valid goal model of the description."""
    gdir = run / GCHS_DIR
    idea = gdir / IDEA
    if not idea.is_file() or idea.read_bytes() != (run / DESCRIPTION).read_bytes():
        return [f"{GCHS_DIR}/{IDEA} is not the current description; run `intent_run.py prepare-gchs`"]
    try:
        model = load(gdir / "goal_model.json")
    except IntentError as exc:
        return [f"{GCHS_DIR}/{exc}"]
    defects = goal_model_module().validate(model, idea.read_text(encoding="utf-8"))
    if defects:
        return [f"goal_model.json: {d}" for d in defects]
    md = run / GCHS_MD
    if not md.is_file() or md.read_text(encoding="utf-8") != render_gchs(model):
        return [f"{GCHS_MD} is not the render of goal_model.json; run `intent_run.py render-gchs`"]
    return []


def fixes_gaps(run: Path, rnd: int) -> list[str]:
    """Round `rnd` of the gchs author answers every serious finding of round rnd-1."""
    where = f"{GCHS_DIR}/fixes.r{rnd}.json"
    try:
        doc = load(run / GCHS_DIR / f"fixes.r{rnd}.json")
    except IntentError as exc:
        return [f"{where}: {exc}"]
    answered = {
        (d.get("review"), d.get("finding"))
        for d in doc.get("dispositions", [])
        if isinstance(d, dict) and d.get("action") in ACTIONS and _text(d.get("note"))
    }
    return [
        f"{where}: no disposition (fixed or rejected, with a note) for {name} {f.get('id')}"
        for name, f in serious_findings(run, rnd - 1)
        if (name, f.get("id")) not in answered
    ]


def description_findings(run: Path) -> list[tuple[str, dict]]:
    rnd = max(last_round(run, n) for n in GCHS_REVIEWERS)
    return [(n, f) for n, f in serious_findings(run, rnd) if f.get("target") == "description"]


def reopen_description(run: Path) -> tuple[bool, str]:
    """Send serious description-level GCHS findings back to the description author."""
    data = state(run)
    if data["phase"] != "GCHS":
        return False, "the description is reopened only from GCHS"
    rnd = max(last_round(run, n) for n in GCHS_REVIEWERS)
    if rnd == 0 or any(last_round(run, n) < rnd for n in GCHS_REVIEWERS):
        return False, "both gchs reviews of the latest round must finish first"
    if not description_findings(run):
        return False, "no critical or major gchs finding targets the description"
    cycle = archive_gchs(run, data)
    write_state(run, data)
    return True, (f"GCHS archived to superseded/cycle{cycle}; phase DESCRIPTION. Start "
                  "intent-description-author with the next round")


def archive_gchs(run: Path, data: dict) -> int:
    """Move this GCHS cycle's files aside and send the run back to DESCRIPTION; `data` is updated."""
    cycle = data.get("cycles", 0) + 1
    archive = run / "superseded" / f"cycle{cycle}"
    archive.mkdir(parents=True)
    for name in (GCHS_DIR, "reviews", GCHS_MD):
        if (run / name).exists():
            shutil.move(str(run / name), str(archive / name))
    (run / GCHS_DIR).mkdir()
    (run / "reviews").mkdir()
    spawned = data.get("spawned", {})
    for name in ("gchs-author", *GCHS_REVIEWERS):
        spawned.pop(name, None)
    loops.reopen(data, f"superseded/cycle{cycle}/reviews", last_round(run, "description"))
    data.update(phase="DESCRIPTION", cycles=cycle)
    return cycle


# ---------------------------------------------------------------- confirmation


def gchs_open_questions(run: Path) -> dict[str, str]:
    """The current goal model's open questions, as `GQ<n>` ids for the confirmation phase."""
    model = load(run / GCHS_DIR / "goal_model.json")
    return {f"G{q['id']}": q["question"] for q in model.get("open_questions", [])
            if isinstance(q, dict) and _text(q.get("question"))}


def confirm_state(data: dict) -> dict:
    return data.setdefault("confirm", {"open": {}, "answered": [], "ended": False, "cycles": 0})


def unasked(data: dict) -> dict[str, str]:
    confirm = confirm_state(data)
    return {k: v for k, v in confirm["open"].items() if k not in confirm["answered"]}


def leave_gchs(run: Path, data: dict) -> str:
    """Where a closed GCHS goes: its open questions back to the human, or DONE."""
    confirm = confirm_state(data)
    open_now = gchs_open_questions(run) | reviewer_questions(run)
    if open_now and not confirm["ended"] and confirm["cycles"] < CONFIRM_CAP:
        confirm.update(open=open_now, answered=[])
        return "CONFIRMATION"
    return "DONE"


def leave_confirmation(run: Path, data: dict) -> str:
    """Answers go back through the description and GCHS; with none, the run is done."""
    confirm = confirm_state(data)
    if not confirm["answered"]:
        return "DONE"
    confirm["cycles"] += 1
    archive_gchs(run, data)
    return "DESCRIPTION"


# ---------------------------------------------------------------- spawn order


def spawn_gaps(run: Path, task: str, rnd: int) -> list[str]:
    """Why task `task` may not start round `rnd` now; empty when it may."""
    data = state(run)
    if task.removeprefix("evaluate-") in EVALUATORS:
        record = latest_round(data)
        if record is None or not round_gaps(run, record):
            return ["no evaluation round is open; run `intent_run.py eval-round`"]
        if record["round"] != rnd:
            return [f"the open evaluation round is {record['round']}"]
        return []
    loop = "gchs" if task.endswith("gchs") else "description"
    if over := loops.at_limit(data, loop, rnd - 1):
        return over
    if task in ("write-description", "audit-description"):
        last = last_round(run, "description")
        if rnd != last + 1:
            return [f"the next description round is {last + 1}"]
        current = digest(run / DESCRIPTION)
        closed = last and not closure_gaps(run, ("description",), current, "description")
        if task == "write-description":
            if closed:
                return ["the description is already closed; run `intent_run.py advance`"]
            return []
        errors = check_description(run, data)
        if errors:
            return errors
        if last and reviewed_current(run, "description", last, current):
            return [f"the description and the answers have not changed since audit round {last}"]
        return []
    if task == "write-gchs":
        last = max(last_round(run, n) for n in GCHS_REVIEWERS)
        if rnd != last + 1:
            return [f"the next gchs round is {last + 1}"]
        if last and any(last_round(run, n) < last for n in GCHS_REVIEWERS):
            return [f"both gchs reviews of round {last} must finish first"]
        if last and not closure_gaps(run, GCHS_REVIEWERS, digest(run / GCHS_MD), "gchs"):
            return ["the gchs file is already closed; run `intent_run.py advance`"]
        if description_findings(run):
            return ["a finding targets the description; run `intent_run.py reopen-description`"]
        return []
    if task in ("evaluate-gchs", "audit-gchs"):
        name = TASK_NAMES[task]
        own = last_round(run, name)
        if rnd != own + 1:
            return [f"the next {name} round is {own + 1}"]
        if rnd > max(spawned_round(run, "gchs-author"), 1) or (
                rnd > 1 and fixes_gaps(run, rnd)):
            return [f"the gchs author's round {rnd} must finish first"]
        if rnd == 1 and carried_gaps(run):
            return ["the gchs author must first account for earlier cycles' findings in "
                    f"{GCHS_DIR}/carried.json"]
        return gchs_gaps(run)
    return [f"unknown task {task}"]


def output_gaps(run: Path, task: str, rnd: int) -> list[str]:
    """What an agent finishing `task` round `rnd` still owes; empty when its output is in place."""
    data = state(run)
    kind = task.removeprefix("evaluate-")
    if kind in EVALUATORS:
        record = next((r for r in data.get("rounds", []) if r["round"] == rnd), None)
        if record is None:
            return [f"evaluation round {rnd} was never opened"]
        return check_evaluation(run, kind, rnd, record["answers_seen"])
    if task == "write-description":
        errors = check_description(run, data)
        if not errors and rnd > 1 and reviewed_current(run, "description", rnd - 1,
                                                       digest(run / DESCRIPTION)):
            errors.append(f"the description is unchanged since audit round {rnd - 1}")
        return errors
    if task == "write-gchs":
        return gchs_gaps(run) + (fixes_gaps(run, rnd) if rnd > 1 else carried_gaps(run))
    name = TASK_NAMES[task]
    target = DESCRIPTION if name == "description" else GCHS_MD
    errors, doc = check_review(review_path(run, name, rnd), rnd, name != "description")
    if not errors and not reviewed_current(run, name, rnd, digest(run / target)):
        errors.append(f"reviewed_sha256 must be the digest of the current {target} and "
                      f"answers_seen must be {data['answers']}")
    return errors


# ---------------------------------------------------------------- gates


def gate(run: Path, phase: str) -> list[str]:
    """Why `phase` cannot be left yet; empty when its exit gate holds."""
    data = state(run)
    if phase == "INTAKE":
        idea = run / IDEA
        if not idea.is_file() or not idea.read_text(encoding="utf-8").strip():
            return [f"{IDEA} is not written: the human's idea, verbatim"]
        if data.get("idea_sha256") != digest(idea):
            return [f"the human has not approved the current {IDEA}: show it and ask them to "
                    f"reply `{APPROVE_IDEA}`"]
        return []
    if phase == "EVALUATION":
        record = latest_round(data)
        if record is None:
            return ["round 0 is not open; run `intent_run.py eval-round`"]
        return round_gaps(run, record)
    if phase == "GRILLING":
        if data.get("pending"):
            return [f"{data['pending']['id']} is waiting for the human's answer"]
        if data.get("ended_by_human"):
            return []
        record = latest_round(data)
        errors = round_gaps(run, record)
        if errors:
            return errors
        if unevaluated(data):
            return ["some answers or lookups are not evaluated; run `intent_run.py eval-round`"]
        still = open_uncertainties(run, record)
        return [f"{uid} is open: {text}" for uid, text in still.items()]
    if phase == "DESCRIPTION":
        errors = check_description(run, data)
        return errors or closure_gaps(run, ("description",), digest(run / DESCRIPTION),
                                      "description")
    if phase == "GCHS":
        errors = gchs_gaps(run)
        return errors or closure_gaps(run, GCHS_REVIEWERS, digest(run / GCHS_MD), "gchs")
    if phase == "CONFIRMATION":
        if data.get("pending"):
            return [f"{data['pending']['id']} is waiting for the human's answer"]
        if confirm_state(data)["ended"]:
            return []
        return [f"{gid} is not yet put to the human: {text}" for gid, text in unasked(data).items()]
    return [f"phase {phase} has no exit"]


def advance(run: Path) -> tuple[bool, str]:
    data = state(run)
    phase = data["phase"]
    if phase in ("DONE", "BLOCKED"):
        return False, f"phase {phase} is final"
    gaps = gate(run, phase)
    if gaps:
        return False, "\n".join(gaps)
    if phase == "INTAKE":
        idea = (run / IDEA).read_text(encoding="utf-8")
        (run / RESPONSES).write_text(
            f"# Architecture design responses: {data['run_id']}\n\n"
            "Written by intent_run.py: the idea, then every message the human sent during the "
            f"run, verbatim.\n\n## The idea, verbatim\n\n{_fenced(idea)}\n",
            encoding="utf-8",
            newline="\n",
        )
    if phase == "DESCRIPTION":
        data["reopen"] = None
    if phase == "GCHS":
        data["phase"] = leave_gchs(run, data)
    elif phase == "CONFIRMATION":
        data["phase"] = leave_confirmation(run, data)
    else:
        data["phase"] = PHASES[PHASES.index(phase) + 1]
    write_state(run, data)
    return True, f"{phase} -> {data['phase']}"


# ---------------------------------------------------------------- commands


def init_run(project: Path, run_id: str, every: int, idea_file: str | None) -> int:
    current = active_run(project)
    if current is not None and state(current)["phase"] not in ("DONE", "BLOCKED"):
        print(f"run {current.name} is still active; finish it or block it first")
        return 2
    run = root_dir(project) / run_id
    if not RUN_ID.match(run_id) or run.exists() or every < 1:
        print(f"run id {run_id!r} is invalid or already used, or --every is below 1")
        return 2
    for sub in ("evaluations", "audits", "reviews", GCHS_DIR):
        (run / sub).mkdir(parents=True)
    if idea_file:
        shutil.copyfile(idea_file, run / IDEA)
    write_state(run, {"run_id": run_id, "phase": "INTAKE", "every": every, "answers": 0,
                      "lookups": 0, "questions": 0, "pending": None, "rounds": [],
                      "ended_by_human": False, "spawned": {}, "cycles": 0, "reopen": None})
    (root_dir(project) / POINTER).write_text(run_id + "\n", encoding="utf-8")
    print(f"run folder: {run.as_posix()}")
    return 0


def open_round(run: Path) -> tuple[bool, str]:
    data = state(run)
    record = latest_round(data)
    if data["phase"] == "EVALUATION":
        if record is not None:
            return False, "round 0 is already open"
        number = 0
    elif data["phase"] == "GRILLING":
        if data.get("pending"):
            return False, f"{data['pending']['id']} is waiting for the human's answer"
        if round_gaps(run, record):
            return False, f"round {record['round']} is still open"
        if not unevaluated(data):
            return False, "no new answers or lookups since the last round"
        number = record["round"] + 1
    else:
        return False, f"no evaluation rounds in phase {data['phase']}"
    data["rounds"].append({"round": number, "answers_seen": data["answers"],
                           "lookups_seen": data.get("lookups", 0)})
    write_state(run, data)
    return True, (f"round {number} open (answers_seen {data['answers']}); start "
                  "intent-behavior-evaluator and intent-architecture-evaluator with "
                  f"INTENT_ROUND: {number}")


def pause(run: Path, reason: str) -> tuple[bool, str]:
    """Let the coordinator stop to talk with the human; their next message resumes the run."""
    data = state(run)
    if data["phase"] not in LOGGED_PHASES:
        return False, f"no pause is needed in phase {data['phase']}: the coordinator may stop"
    if not reason.strip():
        return False, "give the reason for pausing"
    at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    data["paused"] = {"reason": reason.strip(), "at": at, "phase": data["phase"]}
    data.setdefault("pauses", []).append(data["paused"])
    write_state(run, data)
    return True, "paused; the human's next message resumes the run"


def askable(run: Path, data: dict) -> tuple[str, dict[str, str]]:
    """Why no question may be asked now (empty when one may), and the ids it may cite."""
    if data["phase"] == "CONFIRMATION":
        if confirm_state(data)["ended"]:
            return "the human ended the questions", {}
        return "", unasked(data)
    if data["phase"] != "GRILLING" or data.get("ended_by_human"):
        return "questions are asked only in GRILLING and CONFIRMATION, before the human ends them", {}
    record = latest_round(data)
    if round_gaps(run, record):
        return f"round {record['round']} is still open; wait for both evaluators", {}
    if answers_since(data) >= data["every"]:
        return "re-evaluation is due; run `intent_run.py eval-round` first", {}
    return "", open_uncertainties(run, record)


def ask(run: Path, about: str, text: str, typed: bool = False) -> tuple[bool, str]:
    data = state(run)
    if data.get("pending"):
        return False, f"{data['pending']['id']} is still waiting for the human's answer"
    refusal, still = askable(run, data)
    if refusal:
        return False, refusal
    ids = [i.strip() for i in about.split(",") if i.strip()]
    unknown = [i for i in ids if i not in still]
    if not ids or unknown or not text.strip():
        return False, (f"cite open uncertainties ({', '.join(still) or 'none'}) and give the "
                       f"question; not open: {', '.join(unknown)}")
    data["questions"] += 1
    asked_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    channel = "typed" if typed else "window"
    data["pending"] = {"id": f"Q{data['questions']}", "text": text.strip(), "about": ids,
                       "asked_at": asked_at, "channel": channel}
    write_state(run, data)
    how = ("show it as text; the human's next typed message is its answer" if typed
           else "put it to the human in an AskUserQuestion window, worded exactly as registered")
    return True, f"Q{data['questions']} registered; {how}"


def print_status(run: Path) -> int:
    data = state(run)
    phase = data["phase"]
    print(f"run {run.name}: phase {phase}")
    if phase in ("DONE", "BLOCKED"):
        print(f"- the run is {phase.lower()}" + (f": {data.get('blocker')}"
                                                 if phase == "BLOCKED" else ""))
        return 0
    if phase == "GRILLING":
        record = latest_round(data)
        print(f"- human messages {data['answers']}, {answers_since(data)} since round "
              f"{record['round']}; re-evaluate every {data['every']}")
        if not round_gaps(run, record):
            for uid, text in open_uncertainties(run, record).items():
                print(f"- open {uid}: {text}")
    if phase == "CONFIRMATION":
        for gid, text in unasked(data).items():
            print(f"- open {gid}: {text}")
    if data.get("reopen"):
        print(f"- reopened: the description author must address {data['reopen']}")
    gaps = gate(run, phase)
    print("\n".join(f"- {g}" for g in gaps) or "- exit gate holds; run `advance`")
    return 0


def run_command(run: Path, args: argparse.Namespace) -> int:
    data = state(run)
    if args.cmd == "status":
        return print_status(run)
    actions = {
        "advance": lambda: advance(run),
        "eval-round": lambda: open_round(run),
        "ask": lambda: ask(run, args.about, args.question, args.typed),
        "pause": lambda: pause(run, args.reason),
        "note": lambda: add_lookup(run, args.about, args.fact),
        "reopen-description": lambda: reopen_description(run),
        "standing-rule": lambda: apply_standing_rule(run, args.rule, args.why),
    }
    if args.cmd in actions:
        ok, message = actions[args.cmd]()
        print(message)
        return 0 if ok else 1
    if args.cmd == "block":
        if data["phase"] in ("DONE", "BLOCKED"):
            print(f"phase {data['phase']} is final")
            return 1
        data.update(phase="BLOCKED", blocked_in=data["phase"], blocker=args.reason)
        write_state(run, data)
        print(f"blocked: {args.reason}")
        return 0
    if args.cmd == "validate":
        errors = check_description(run, data) if data["phase"] == "DESCRIPTION" else (
            gchs_gaps(run) if data["phase"] == "GCHS" else gate(run, data["phase"]))
        print("\n".join(errors) or "valid")
        return 1 if errors else 0
    if args.cmd == "digest":
        value = digest(run / (DESCRIPTION if args.target == "description" else GCHS_MD))
        print(value or f"{args.target} file is not written")
        return 0 if value else 1
    if data["phase"] != "GCHS":
        print(f"{args.cmd} runs only in phase GCHS")
        return 1
    if args.cmd == "prepare-gchs":
        shutil.copyfile(run / DESCRIPTION, run / GCHS_DIR / IDEA)
        print(f"copied {DESCRIPTION} to {GCHS_DIR}/{IDEA}")
        return 0
    model = load(run / GCHS_DIR / "goal_model.json")
    defects = goal_model_module().validate(model, (run / GCHS_DIR / IDEA).read_text(
        encoding="utf-8"))
    if defects:
        print("\n".join(defects))
        return 1
    (run / GCHS_MD).write_text(render_gchs(model), encoding="utf-8", newline="\n")
    print(f"wrote {GCHS_MD}")
    return 0


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="intent_run.py")
    cli.add_argument("--run", help="run folder (the INTENT_RUN line); default: the active run")
    sub = cli.add_subparsers(dest="cmd", required=True)
    init = sub.add_parser("init")
    init.add_argument("run_id")
    init.add_argument("--every", type=int, default=DEFAULT_EVERY)
    init.add_argument("--idea-file")
    sub.add_parser("status")
    sub.add_parser("advance")
    sub.add_parser("block").add_argument("reason")
    sub.add_parser("eval-round")
    question = sub.add_parser("ask")
    question.add_argument("--about", required=True, help="open uncertainty ids, comma-separated")
    question.add_argument("--typed", action="store_true",
                          help="answered by the next typed message; only when no window tool")
    question.add_argument("question")
    sub.add_parser("pause").add_argument("reason")
    note = sub.add_parser("note")
    note.add_argument("--about", required=True, help="open uncertainty ids, comma-separated")
    note.add_argument("fact", help="the fact and where it comes from")
    sub.add_parser("reopen-description")
    loops.add_parser(sub)
    sub.add_parser("validate")
    sub.add_parser("digest").add_argument("target", choices=("description", "gchs"))
    sub.add_parser("prepare-gchs")
    sub.add_parser("render-gchs")
    return cli


def main(argv: list[str]) -> int:
    args = parser().parse_args(argv)
    project = project_dir()
    if args.cmd == "init":
        return init_run(project, args.run_id, args.every, args.idea_file)
    run = Path(args.run) if args.run else active_run(project)
    if run is None or not (run / "state.json").is_file():
        print("no architecture-intent run: pass --run <run folder> or start from the project")
        return 2
    try:
        return run_command(run, args)
    except IntentError as exc:
        print(str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
