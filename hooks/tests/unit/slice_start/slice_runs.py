"""Slices' runs in a scratch git repository, driven through the hook in this process.

INTENT: Let each slice-start test state only what it changes: the earlier slices' runs are
    registered by the hook itself, the slicing record is written in CS-2's format, and the deploy
    skill's run folders are built as its scripts leave them.
OWNS: The repository, the record, the run folders, the host events and the readers of a run.
INPUTS: `code_commander_hook_harness` (captured event envelopes, the skills' stand-ins).
EXCLUDES: Assertions about a rule, but `begin`, which requires that a start is allowed.
SOURCE_OF_TRUTH: cc-slicing/slice_run_start.md §3, §5; slicing_record_keeper.md
    §6; deploy-testing-forces references/schema.md "Scoped deploy run".
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest
from code_commander_hook_harness import (
    CAPABILITIES,
    EXPECTATION_HEADER,
    LT_RUN,
    PTM_RUN,
    answer,
    bash,
    git,
    handoff,
    post_bash,
    spawn,
    stand_in_cli,
)

from tools.code_commander import completion_audit, slice_start
from tools.code_commander.claude_hook import respond
from tools.code_commander.host_events import read_event
from tools.code_commander.run_state import ActiveRun, active_run, expectation_rows, ledger_rows

IGNORED = (".code_commander/\n.proving_tests/\n__pycache__/\nlocal/\n"
           "!.lean_tests/*/kept/**\n.lean_tests/*/evidence/\n.lean_tests/current\n")
FINISHED = ".lean_tests/a"
CONTRACT = f"{FINISHED}/test_contract.json"
RECORD = ".code_commander/slicing/p/slicing_record.json"
OTHER_RECORD = ".code_commander/slicing/q/slicing_record.json"
S1_DONE, S2_STARTED = ("S1", "done", "p-S1"), ("S2", "started", "p-S2")
START_KINDS = ("scope-start", "step-open", "deploy-done")

# --- Files and commits --------------------------------------------------------------------------


def put(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def put_json(root: Path, relative: str, data: dict) -> None:
    put(root, relative, json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def read(root: Path, relative: str) -> dict:
    return json.loads((root / relative).read_text(encoding="utf-8"))


def commit(root: Path) -> str:
    """Commit all git tracks or would track; return the commit."""
    git(root, "add", "-A")
    git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "work")
    return git(root, "rev-parse", "HEAD")


def source_of(test_id: str, holds: str = "False") -> str:
    return f"def test_{test_id.lower()}():\n    assert {holds}\n"


def file_of(test_id: str) -> str:
    return f"tests/test_{test_id.lower()}.py"


def new_repository(root: Path, ignored: str = IGNORED) -> None:
    root.mkdir(parents=True)
    git(root, "init", "-q")
    git(root, "config", "core.autocrlf", "false")
    put(root, ".gitignore", ignored)
    put(root, "pkg/a.py", "VALUE = 1\n")
    put(root, "pkg/sub/conftest.py", "LIMIT = 1\n")
    put(root, "conftest.py", "LIMIT = 1\n")
    put(root, ".planning/graphs/graph.json", "{}\n")
    stand_in(root, new_entries="new", stubs_in_existing_files=True)
    commit(root)


def stand_in(root: Path, **scoped_deploy: object) -> None:
    """Both skill scripts, answering `capabilities`; `scoped_deploy` holds the two new values."""
    reported = copy.deepcopy(CAPABILITIES["lt_run"])
    for name in ("new_entries", "stubs_in_existing_files"):
        reported["scoped_deploy"].pop(name, None)
    reported["scoped_deploy"].update(scoped_deploy)
    stand_in_cli(root, LT_RUN, reported)
    stand_in_cli(root, PTM_RUN, CAPABILITIES["ptm_run"])


# --- The record and the runs --------------------------------------------------------------------


def write_record(root: Path, *slices: tuple[str, str, str], digest: str | None = "aa",
                 audited: str | None = None, path: str = RECORD) -> None:
    """A slicing record in CS-2's format; each slice is its id, state and run name. The audited
    plan is the accepted one unless `audited` names another."""
    put_json(root, path, {
        "audited_plan_digest": audited or digest, "accepted_plan_digest": digest,
        "accepted_replan_reasons": [], "verdicts": [], "planning_rounds": 0,
        "slices": [{"slice_id": slice_id, "state": state, "run_name": run_name}
                   for slice_id, state, run_name in slices]})


def run_of(root: Path, run_id: str) -> ActiveRun:
    return ActiveRun(root, root / ".code_commander" / "runs" / run_id)


def activate(root: Path, run_id: str) -> None:
    put(root, ".code_commander/current", run_id)


def start_run(root: Path, run_id: str, base_commit: str | None) -> None:
    activate(root, run_id)
    folder = f".code_commander/runs/{run_id}"
    put(root, f"{folder}/expectations.tsv", EXPECTATION_HEADER)
    put_json(root, f"{folder}/run.json", {
        "run_id": run_id, "contract": "contract.md", "phase": "AUTHORING_PROOF", "inventory": [],
        "audit_partitions": ["all"], "question": None, "blocker": None,
        "base_commit": base_commit})


def set_run_file(root: Path, run_id: str, **fields: object) -> None:
    path = f".code_commander/runs/{run_id}/run.json"
    put_json(root, path, {**read(root, path), **fields})


def entry(test_id: str, *then: str, test_file: str = "") -> dict:
    return {"id": test_id, "test_file": test_file or file_of(test_id),
            "then": list(then) or [f"{test_id} holds"], "stubs": []}


def deploy_run(root: Path, folder: str, entries: list[dict], questions: tuple[str, ...] = (),
               **state: object) -> None:
    """A DONE deploy run folder: contract, state, kept files and evidence, as DONE leaves them."""
    run_id = folder.rsplit("/", 1)[-1]
    put_json(root, f"{folder}/state.json",
             {"run_id": run_id, "phase": "DONE", "cut": [], **state})
    put_json(root, f"{folder}/test_contract.json",
             {"schema": "lean-tests/1", "run_id": run_id, "open_questions": list(questions),
              "tests": entries})
    put(root, f"{folder}/kept/stubs/pkg/a.py", "def a():\n    raise NotImplementedError\n")
    put_json(root, f"{folder}/kept/rows.json", {"rows": []})
    put(root, f"{folder}/evidence/gate-r1.json", "{}\n")
    put(root, ".lean_tests/current", run_id)


def reword_t1(root: Path) -> None:
    """Change T1's expected outcome in the finished contract."""
    contract = read(root, CONTRACT)
    next(test for test in contract["tests"] if test["id"] == "T1")["then"] = ["T1 holds, mostly"]
    put_json(root, CONTRACT, contract)


def finish_slice(root: Path, run_id: str, folder: str, *, registered: bool = True,
                 questions: tuple[str, ...] = (), tests: tuple[dict, ...] = (),
                 **state: object) -> None:
    """A slice's run whose whole-scope deploy of `tests`, or of T2 and T1, in this order, is DONE;
    the hook registers it."""
    start_run(root, run_id, git(root, "rev-parse", "HEAD"))
    name = folder.rsplit("/", 1)[-1]
    hook(post_bash(root, f"python {LT_RUN} init {name} --spec spec.md"))
    tests = tests or (entry("T2", "T2 holds", "T2 holds twice"), entry("T1"))
    for path in {test["test_file"] for test in tests}:
        put(root, path, "".join(source_of(test["id"]) for test in tests
                                if test["test_file"] == path))
    deploy_run(root, folder, list(tests), questions, **state)
    if registered:
        advance(root, folder)


def build_second_slice(root: Path, ignored: str = IGNORED, questions: tuple[str, ...] = (),
                       **state: object) -> None:
    new_repository(root, ignored)
    finish_slice(root, "p-S1", FINISHED, questions=questions, **state)
    write_record(root, S1_DONE, S2_STARTED)
    start_run(root, "p-S2", commit(root))


def commit_as_base(root: Path) -> None:
    """Commit all; p-S2, the active run, now starts from this commit."""
    activate(root, "p-S2")
    set_run_file(root, "p-S2", base_commit=commit(root))


def only_the_working_tree_is_as_the_base(root: Path, *paths: str) -> None:
    """HEAD holds a second version of these files and the index a third; the base commit and the
    working tree keep the first."""
    kept = {path: (root / path).read_bytes() for path in paths}
    for path in paths:
        put(root, path, "IN_HEAD = 1\n")
    commit(root)
    for path in paths:
        put(root, path, "IN_THE_INDEX = 1\n")
    git(root, "add", *paths)
    for path, content in kept.items():
        (root / path).write_bytes(content)


def drop_deploy_done(root: Path, run_id: str) -> bytes:
    """Take the `deploy-done` rows out of a run's ledger; return the ledger as it was."""
    ledger = run_of(root, run_id).ledger
    whole = ledger.read_bytes()
    ledger.write_bytes(b"\n".join(line for line in whole.split(b"\n")
                                  if b"\tdeploy-done\t" not in line))
    return whole


def fixed_by_the_last_slice(root: Path) -> None:
    """S1's run accepted a fix of T1: the hook registers a second row for it."""
    activate(root, "p-S1")
    put(root, file_of("T1"), source_of("T1", "None"))
    put_json(root, f"{FINISHED}/state.json", {**read(root, f"{FINISHED}/state.json"), "repairs": [
        {"round": 1, "test": "T1", "kind": "fix", "outcome": "accepted"}]})
    advance(root, FINISHED)
    assert start_records(root, "p-S1").count("T1") == 2


def build_third_slice(root: Path) -> None:
    new_repository(root)
    finish_slice(root, "p-S1", FINISHED)
    commit(root)
    finish_slice(root, "p-S2", ".lean_tests/b")
    deploy_run(root, ".lean_tests/z", [entry("T1")])
    write_record(root, S1_DONE, ("S2", "done", "p-S2"), ("S3", "started", "p-S3"))
    start_run(root, "p-S3", commit(root))


# --- Host events --------------------------------------------------------------------------------


def hook(payload: dict) -> dict | None:
    """The hook's answer to one host event, in this process, through its real entry point."""
    return respond(read_event(json.dumps(payload).encode("utf-8")))


def denial(payload: dict) -> str | None:
    """The reason the hook denies a tool call for, or None when it lets the call pass."""
    output = (hook(payload) or {}).get("hookSpecificOutput", {})
    return output["permissionDecisionReason"] if output.get("permissionDecision") == "deny" else (
        None)


def init(run_id: str = "s", scope: str | None = FINISHED, entries: str | None = "new") -> str:
    """The deploy `init` command; without `scope` or `entries` that option is absent."""
    return (f"python {LT_RUN} init {run_id} --spec spec.md"
            + (f" --scope {scope}" if scope else "") + (f" --entries {entries}" if entries else ""))


def init_denial(root: Path, **command: str | None) -> str | None:
    return denial(bash(root, init(**command)))


def handoff_denial(root: Path, *test_ids: str) -> str | None:
    return denial(spawn(root, "cc-implementer", handoff(*test_ids)))


def advance(root: Path, folder: str, exit_code: int = 0) -> None:
    """The hook sees `advance` of a deploy run end with `exit_code`."""
    hook(post_bash(root, f"python {LT_RUN} --run {folder} advance", exit_code=exit_code))


def ask(root: Path, run_id: str, question: dict) -> None:
    """The Architect answers `question` with its approving letter."""
    set_run_file(root, run_id, phase="HUMAN_DECISION", question={
        "text": "A) yes B) stop", "approve_option": "A", "stop_option": "B", "approval_files": [],
        **question})
    hook(answer(root, "A"))
    set_run_file(root, run_id, phase="AUTHORING_PROOF", question=None)


def approve(root: Path, *test_ids: str, run_id: str = "p-S2") -> str:
    """The Architect approves a change of these entries; return the approval's `ts`."""
    ask(root, run_id, {"kind": "entry-change", "entries": list(test_ids)})
    return rows(root, "entry-approval", run_id)[-1]["ts"]


def gives(reason: str | None, text: str) -> bool:
    """Whether `reason` holds `text` and names no further path or test id right after it."""
    one_more = r"[\w/-]|\.\w|, (?:T\d|\S*\w[./]\w)"
    return re.search(f"{re.escape(text)}(?!{one_more})", reason or "") is not None


# --- A scoped run -------------------------------------------------------------------------------


def begin(root: Path, entries: str = "new", run_id: str = "s",
          during: Callable[[Path], None] | None = None) -> None:
    """A slice's scoped start that is allowed and exits 0; `during` acts in the same tool call."""
    finished = slice_start.finished_tests(active_run(root))
    assert finished is not None and slice_start.start_fault(active_run(root), finished) is None
    assert init_denial(root, run_id=run_id, entries=entries) is None
    scoped_folder(root, run_id, entries)
    if during is not None:
        during(root)
    hook(post_bash(root, init(run_id=run_id, entries=entries)))


def scoped_folder(root: Path, run_id: str, entries: str) -> None:
    """What the deploy `init` leaves: the scoped run's state with its scope."""
    ids = [item for item in entries.split(",") if item != "new"]
    named = {"named": ids} if "new" in entries.split(",") else {}
    put_json(root, f".lean_tests/{run_id}/state.json", {
        "run_id": run_id, "phase": "EVALUATE", "cut": [],
        "scope": {"parent": (root / FINISHED).resolve().as_posix(), "entries": ids, **named}})
    put(root, ".lean_tests/current", run_id)


def make_the_log_unwritable(root: Path) -> None:
    log = run_of(root, "p-S2").expectations
    log.unlink()
    log.mkdir()


def begin_without_a_log(root: Path, entries: str) -> None:
    """A slice's scoped start that is allowed and exits 0 while the hook cannot write its first
    expectation row; the log is then as it was."""
    log = run_of(root, "p-S2").expectations
    written = log.read_bytes()
    with pytest.raises(OSError):
        begin(root, entries=entries, during=make_the_log_unwritable)
    log.rmdir()
    log.write_bytes(written)


def reach_done(root: Path, *written: dict, run_id: str = "s", merged: tuple[dict, ...] = (),
               scope_entries: tuple[str, ...] = (), questions: tuple[str, ...] = ()) -> None:
    """The scoped run writes the tests `written` and is DONE: its merge leaves their entries, and
    those of `merged`, in the finished contract; the hook sees the last `advance`."""
    for new in written:
        path = root / new["test_file"]
        before = path.read_text(encoding="utf-8") if path.is_file() else ""
        put(root, new["test_file"], f"{before}\n\n{source_of(new['id'], 'True')}")
    contract = read(root, CONTRACT)
    fresh = {item["id"]: item for item in (*written, *merged)}
    tests = [fresh.pop(item["id"], item) for item in contract["tests"]] + list(fresh.values())
    own = f".lean_tests/{run_id}"
    put_json(root, f"{own}/test_contract.json", {**contract, "tests": list(written)})
    put_json(root, CONTRACT, {**contract, "tests": tests,
                              "open_questions": [*contract["open_questions"], *questions]})
    state = read(root, f"{own}/state.json")
    scope = {**state["scope"], "merged": True,
             "entries": list(scope_entries) or [item["id"] for item in written]}
    put_json(root, f"{own}/state.json", {**state, "phase": "DONE", "scope": scope})
    put_json(root, f"{FINISHED}/state.json", {
        **read(root, f"{FINISHED}/state.json"), "evaluation": f"evaluation/scoped-{run_id}.json"})
    put(root, ".lean_tests/current", "a")
    advance(root, own)


def reach_blocked(root: Path, *scope_entries: str, run_id: str = "s") -> None:
    """The scoped run ends BLOCKED, its scope holding `scope_entries`; the hook sees it."""
    own = f".lean_tests/{run_id}"
    state = read(root, f"{own}/state.json")
    put_json(root, f"{own}/state.json", {
        **state, "phase": "BLOCKED",
        "scope": {**state["scope"], "entries": list(scope_entries) or state["scope"]["entries"]}})
    advance(root, own, exit_code=1)


# --- What a run holds ---------------------------------------------------------------------------


def rows(root: Path, kind: str, run_id: str = "p-S2") -> list[dict[str, str]]:
    return [row for row in ledger_rows(run_of(root, run_id)) if row["kind"] == kind]


def registered(root: Path, run_id: str = "p-S2") -> list[dict[str, str]]:
    """The run's expectation rows, in the order written."""
    return expectation_rows(run_of(root, run_id))


def latest(root: Path, test_id: str) -> dict[str, str]:
    return [row for row in registered(root) if row["claim"] == test_id][-1]


def start_records(root: Path, run_id: str = "p-S2") -> list[str]:
    """What a start may leave: the claims of the expectation rows, sorted, since no rule orders
    them, and the kinds of its rows."""
    return sorted(row["claim"] for row in registered(root, run_id)) + [
        row["kind"] for row in ledger_rows(run_of(root, run_id)) if row["kind"] in START_KINDS]


def committed_blobs(root: Path, base: str, *paths: str) -> str:
    """The `blobs` field of an expectation row for `paths` as the commit `base` holds them."""
    return ";".join(f"{path}={git(root, 'rev-parse', f'{base}:{path}')}" for path in paths)


def current_blob(root: Path, path: str) -> str:
    return f"{path}={git(root, 'hash-object', path)}"


def audit_findings(root: Path) -> list[tuple[str, str]]:
    """The completion audit's findings on the registered files and expected outcomes."""
    report = completion_audit.AuditReport()
    completion_audit.check_blobs(active_run(root), report)
    completion_audit.check_expected_history(active_run(root), report)
    return [(finding["code"], finding["subject"]) for finding in report.findings]
