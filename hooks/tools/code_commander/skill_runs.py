"""Read-only view of the testing skills' commands and run folders, as the hooks need them.

INTENT: Keep every assumption about how `deploy-testing-forces` (`lt_run.py`) and
    `execute-testing-forces` (`ptm_run.py`) are called, and where they keep their state, in one
    place, so the Code Commander gates read plain facts: which skill a command drives, its
    subcommand and arguments, the run folder it acts on, that folder's phase, its contract's
    tests and its report digest, and the route §3.6.1 gives the stop the folder holds.
OWNS: Recognising a skill command in a Bash command line, and one the shell would hide; its
    `--run` folder or the skill's `current` pointer; reading `state.json`, `test_contract.json`
    and `report.json`; the stop-to-route view (`deploy_stop`, `execute_stop`: each stop of
    either skill, deploy's open questions among them, to its route, refusing an unknown phase
    or a missing file the phase requires, `StopError`); recognising a test run or a test file
    outside the skills.
INPUTS: A Bash command line; the project root.
OUTPUTS: `SkillCommand`, phases, contract entries, digests, `SkillStop`.
INVARIANTS: Reads only. An unreadable state or contract file is `None` or empty, never a guess;
    the stop view refuses it instead (`StopError`), so a route is never guessed.
ASSUMES: The skills' CLIs as of 2026-12-20: `lt_run.py [--run F] <sub> ...`, `ptm_run.py [--run
    F] [--full] <sub> ...` (argparse: an option may be abbreviated or written `--opt=value`),
    `lt_run.py repair-test <test_id> --design <file> [--improve] [--fix-digest <d>]`, `init`
    creating `<id>` whatever `--run` says; run folders `.lean_tests/<id>` and
    `.proving_tests/<id>` with a `current` pointer file; a `lean-tests/1` contract whose `tests`
    entries carry `id`, `test_file` and `then`, and whose `open_questions` lists strings; the
    phases and stop files of `lt_run.py` and `ptm_run.py` (`defects.json`, `spec_gaps.json`,
    `cc_contract.md` `## Phase FIX-<test>`/`IMPROVE-<item>`, `report.json`), as captured in
    `tests/fixtures/code_commander/skill_stops/`.
EXCLUDES: Every gate and ledger write (`testing_run`, `repair_cycle`, `claude_hook`); running
    a skill (`skill_probe` alone runs one, for its capabilities).
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §3.6.1 "What the skills' stops mean", §11.1,
    §11.7; §10 row "Runner stops routed"; Appendix A row "Test writing and running" (a
    read-only view in `tools/code_commander/`).
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

DEPLOY_SCRIPT = "lt_run.py"
EXECUTE_SCRIPT = "ptm_run.py"
FOLDERS = {DEPLOY_SCRIPT: ".lean_tests", EXECUTE_SCRIPT: ".proving_tests"}
CONTRACT_FILE = "test_contract.json"
REPORT_FILE = "report.json"
SEGMENT_SPLIT = re.compile(r"&&|\|\||[;|\n]")
TEST_RUNNER = re.compile(r"(?<![\w.-])(pytest|py\.test|gremlins|unittest)(?![\w-])")
# The skills' options that take a value (lt_run.py and ptm_run.py argument parsers).
VALUE_OPTIONS = frozenset({"--run", "--spec", "--python", "--contract", "--design",
                           "--fix-digest", "--improvement-scope", "--reply", "--adjudication",
                           "--scope", "--entries", "--mutants"})
TEST_FILE = re.compile(r"(^|/)(test_[^/]*\.py|[^/]*_test\.py|conftest\.py)$")


@dataclass(frozen=True)
class SkillCommand:
    """One call of a testing skill's CLI: the script, its subcommand and its arguments."""

    script: str
    script_path: str
    subcommand: str
    arguments: tuple[str, ...]
    run_folder: str | None

    def flag(self, name: str) -> str | None:
        """Return the value after `name`, or None when the flag is absent."""
        values = list(self.arguments)
        return values[values.index(name) + 1] if name in values[:-1] else None

    def has(self, name: str) -> bool:
        return name in self.arguments

    def abbreviates(self, *names: str) -> bool:
        """Return whether an option is a shortened form of one of `names`, which argparse
        would accept but this reading would miss."""
        return any(len(value) > 2 and value.startswith("--") and value not in names
                   and name.startswith(value) for value in self.arguments for name in names)

    def repeats(self, *names: str) -> bool:
        """Return whether an option is given twice; argparse keeps the last, `flag` the first."""
        return any(self.arguments.count(name) > 1 for name in names)

    def positionals(self) -> list[str]:
        """Return the subcommand's positional arguments, skipping each option's value."""
        found, values = [], iter(self.arguments)
        for value in values:
            if value in VALUE_OPTIONS:
                next(values, None)
            elif not value.startswith("--"):
                found.append(value)
        return found


def _tokens(segment: str) -> list[str]:
    try:
        return shlex.split(segment.replace("\\", "/"))
    except ValueError:
        return segment.split()


def skill_commands(command: str) -> list[SkillCommand]:
    """Return every testing-skill call in a command line, in order."""
    found = []
    for segment in SEGMENT_SPLIT.split(command):
        parsed = _skill_command(_split_option_values(_tokens(segment)))
        if parsed is not None:
            found.append(parsed)
    return found


def hides_a_skill_call(command: str) -> bool:
    """Return whether a command names a skill script more often than it calls one directly, or
    gives a skill call a value the shell expands."""
    calls = skill_commands(command)
    named = sum(command.count(script) for script in (DEPLOY_SCRIPT, EXECUTE_SCRIPT))
    expanded = any(mark in token for skill_call in calls for token in (
        skill_call.script_path, skill_call.run_folder or "", skill_call.subcommand,
        *skill_call.arguments) for mark in ("$", "`", "*"))
    return named > len(calls) or expanded


def _split_option_values(tokens: list[str]) -> list[str]:
    """Read `--option=value` as argparse does: the option, then its value."""
    split: list[str] = []
    for token in tokens:
        split += token.split("=", 1) if token.startswith("--") and "=" in token else [token]
    return split


def _skill_command(tokens: list[str]) -> SkillCommand | None:
    scripts = [i for i, token in enumerate(tokens) if PurePosixPath(token).name in FOLDERS]
    if not scripts:
        return None
    rest = tokens[scripts[0] + 1:]
    run_folder = None
    options = []
    while rest and rest[0].startswith("--"):
        option = rest.pop(0)
        if len(option) > 2 and "--run".startswith(option) and rest:  # argparse's abbreviation
            run_folder = rest.pop(0)
        else:
            options.append(option)
    subcommand = rest[0] if rest else ""
    token = tokens[scripts[0]]
    return SkillCommand(PurePosixPath(token).name, token, subcommand,
                        tuple(options + rest[1:]), run_folder)


def run_folder(root: Path, call: SkillCommand) -> Path | None:
    """Return the run folder a skill call acts on: its `--run`, the folder `init` creates, else
    the skill's current run."""
    base = root / FOLDERS[call.script]
    if call.subcommand == "init":  # the skill ignores `--run` here and creates `<id>`
        return base / call.positionals()[0] if call.positionals() else None
    if call.run_folder:
        folder = Path(call.run_folder)
        return folder if folder.is_absolute() else root / folder
    pointer = base / "current"
    if not pointer.is_file():
        return None
    run_id = pointer.read_text(encoding="utf-8").strip()
    return base / run_id if run_id else None


def _json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def state(folder: Path) -> dict:
    """Return a skill run's `state.json`; empty when it is unreadable."""
    return _json(folder / "state.json") or {}


def phase(folder: Path) -> str | None:
    """Return a skill run's phase from its `state.json`, or None when it is unreadable."""
    state = _json(folder / "state.json")
    return str(state["phase"]) if state and "phase" in state else None


def green_tests(folder: Path) -> set[str]:
    """Return the tests an `execute-testing-forces` run currently holds green."""
    state = _json(folder / "state.json") or {}
    green = state.get("green")
    return {str(test_id) for test_id in green} if isinstance(green, dict) else set()


def undecided_test(folder: Path) -> str | None:
    """Return the test an `execute-testing-forces` run holds BLOCKED on an undecided verdict."""
    state = _json(folder / "state.json") or {}
    held = state.get("blocked_on")
    if state.get("phase") == "BLOCKED" and isinstance(held, dict) and held.get(
            "kind") == "undecided" and held.get("test"):
        return str(held["test"])
    return None


def contract_tests(contract: Path) -> list[dict]:
    """Return the test entries of a `test_contract.json`; empty when it is unreadable."""
    data = _json(contract) or {}
    tests = data.get("tests")
    return [entry for entry in tests if isinstance(entry, dict)] if isinstance(tests, list) else []


def report_digest(folder: Path) -> str | None:
    """Return the SHA-256 of a skill run's `report.json`, or None when it has none."""
    report = folder / REPORT_FILE
    return hashlib.sha256(report.read_bytes()).hexdigest() if report.is_file() else None


def runs_tests_directly(command: str) -> bool:
    """Return whether a command line runs a test runner other than through `ptm_run.py`."""
    for segment in SEGMENT_SPLIT.split(command):
        if TEST_RUNNER.search(segment) and EXECUTE_SCRIPT not in segment:
            return True
    return False


def is_test_file(relative: str) -> bool:
    """Return whether a repository-relative path is a test file or lies under a tests folder."""
    return TEST_FILE.search(relative) is not None or "tests" in PurePosixPath(relative).parts[:-1]


def in_skill_folder(relative: str) -> bool:
    """Return whether a repository-relative path lies in one of the skills' run folders."""
    parts = PurePosixPath(relative).parts
    return bool(parts) and parts[0] in FOLDERS.values()


# --- The skills' stops and their routes (§3.6.1, §10 "Runner stops routed") -------------------

ADVANCE = "advance"  # a working phase: no stop, the skill goes on
CONVERGE = "converging"  # deploy DONE with no open question; a focused execute run's DONE
VERIFIED = "verified"  # DONE of the final `--full` run (§4.5 step 2)
OPEN_QUESTIONS = "open-questions"  # HUMAN_DECISION before any code (CC3-30)
IMPLEMENTER_REPAIR = "implementer-repair"  # WAITING_BUILDER: one repair handoff (§4.3)
FINAL_FAILED = "final-failed"  # WAITING_BUILDER in the final `--full` run: FAILED → DIAGNOSING
SPEC_QUESTION = "spec-question"  # WAITING_SPEC: a semantic question for the Architect (CC3-18)
REPAIR_ONE_TEST = "repair-one-test"  # a FIX- or IMPROVE- phase of `cc_contract.md`
UNDECIDED_RESUME = "undecided-resume"  # the pair's undecided verdict: resume as the next round
HUMAN_DECISION = "human-decision"  # every other BLOCKED of either skill
DEPLOY_WORKING = frozenset({"EVALUATE", "WRITE", "AUDIT", "AMEND", "REPAIR"})
EXECUTE_WORKING = frozenset({"INIT", "BASELINE", "DIAGNOSIS", "MUTATION", "COMPARISON",
                             "IMPROVEMENT", "FINAL"})
# The working phases whose step is a stop: (phase, step) -> the `cc_contract.md` phase prefix.
TEST_WRITE_STEPS = {("DIAGNOSIS", "fix"): "FIX-", ("IMPROVEMENT", "write"): "IMPROVE-"}


class StopError(ValueError):
    """A run folder the view refuses: an unknown phase, or a missing file its phase requires."""


@dataclass(frozen=True)
class SkillStop:
    """Where a skill run stands and the route §3.6.1 gives it."""

    phase: str
    route: str
    tests: tuple[str, ...] = ()  # the red tests a repair names, or the test a stop holds
    item: str = ""  # the `FIX-`/`IMPROVE-` phase of `cc_contract.md`
    questions: tuple[str, ...] = ()  # deploy's open questions, or what each spec gap leaves open


def _required(folder: Path, name: str) -> dict:
    data = _json(folder / name)
    if data is None:
        raise StopError(f"{folder / name} is missing or unreadable; its phase requires it")
    return data


def _strings(values: object, key: str = "") -> tuple[str, ...]:
    items = values if isinstance(values, list) else []
    return tuple(str(item.get(key) if key and isinstance(item, dict) else item) for item in items)


def open_questions(contract: Path) -> tuple[str, ...]:
    """Return the open questions a `test_contract.json` lists; none when it lists none."""
    return _strings((_json(contract) or {}).get("open_questions"))


def deploy_stop(folder: Path) -> SkillStop:
    """Map a `deploy-testing-forces` run folder to its route."""
    phase = str(_required(folder, "state.json").get("phase"))
    if phase in DEPLOY_WORKING:
        return SkillStop(phase, ADVANCE)
    if phase == "BLOCKED":
        return SkillStop(phase, HUMAN_DECISION)
    if phase != "DONE":
        raise StopError(f"{folder}: deploy-testing-forces has no phase {phase!r}")
    questions = _strings(_required(folder, CONTRACT_FILE).get("open_questions"))
    return SkillStop(phase, OPEN_QUESTIONS if questions else CONVERGE, questions=questions)


def execute_stop(folder: Path, final: bool = False) -> SkillStop:
    """Map an `execute-testing-forces` run folder to its route; `final` marks the final
    `--full` run, where a WAITING_BUILDER is FAILED and DONE is VERIFIED."""
    state = _required(folder, "state.json")
    phase, step = str(state.get("phase")), state.get("step")
    if (phase, step) in TEST_WRITE_STEPS:
        return _test_write_stop(folder, phase, TEST_WRITE_STEPS[phase, step] + str(state["item"]))
    if phase in EXECUTE_WORKING:
        return SkillStop(phase, ADVANCE)
    if phase == "WAITING_BUILDER":
        tests = tuple(dict.fromkeys(_strings(_required(folder, "defects.json").get("defects"),
                                             "test")))
        return SkillStop(phase, FINAL_FAILED if final else IMPLEMENTER_REPAIR, tests=tests)
    if phase == "WAITING_SPEC":
        gaps = _required(folder, "spec_gaps.json").get("gaps")
        return SkillStop(phase, SPEC_QUESTION, questions=_strings(gaps, "behaviour"))
    if phase == "BLOCKED":
        return SkillStop(phase, *_blocked_route(state))
    if phase == "DONE":
        _required(folder, REPORT_FILE)
        return SkillStop(phase, VERIFIED if final else CONVERGE)
    raise StopError(f"{folder}: execute-testing-forces has no phase {phase!r}")


def _test_write_stop(folder: Path, phase: str, item: str) -> SkillStop:
    """A designed test fix or suite improvement, which `cc_contract.md` must hold as a phase."""
    try:
        contract = (folder / "cc_contract.md").read_text(encoding="utf-8")
    except OSError as error:
        raise StopError(f"{folder}/cc_contract.md is missing; phase {item} requires it") from error
    if f"## Phase {item}\n" not in contract.replace("\r\n", "\n"):
        raise StopError(f"{folder}/cc_contract.md has no phase {item}")
    tests = (item.removeprefix("FIX-"),) if item.startswith("FIX-") else ()
    return SkillStop(phase, REPAIR_ONE_TEST, tests=tests, item=item)


def _blocked_route(state: dict) -> tuple[str, tuple[str, ...]]:
    held = state.get("blocked_on")
    if isinstance(held, dict) and held.get("kind") == "undecided" and held.get("test"):
        return UNDECIDED_RESUME, (str(held["test"]),)
    return HUMAN_DECISION, ()
