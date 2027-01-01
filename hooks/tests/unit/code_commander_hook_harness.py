"""Drive the Code Commander hook through its real entry point for the testing-skills rules.

INTENT: Give the testing-skills hook tests one way to build a run, the testing skills' run
    folders and host events, and to read the ledger and expectation log back, so each test
    states only the behaviour it discriminates.
OWNS: The scratch repository, run-file, skill-run-folder and event builders these tests share.
INPUTS: Hook events captured verbatim from Claude Code 2.1.293
    (`tests/fixtures/code_commander/claude_code_hook_events.json`). The PostToolUse Bash and
    Write events and the SubagentStop event are not captured yet: they reuse a captured
    envelope with the event name, the tool response and the agent fields the hooks
    documentation names (see `host_events` ASSUMES).
OUTPUTS: Helpers; no tests.
EXCLUDES: Assertions; the hook's own rules.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §10 rows "Operational budgets", "Pair record",
    "Code only where tests exist", "Proof before implementation", "Fallback gate".
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
EVENTS = json.loads((REPO_ROOT / "tests" / "fixtures" / "code_commander"
                     / "claude_code_hook_events.json").read_text(encoding="utf-8"))["events"]
RUN_ID = "run-1"
EXPECTATION_HEADER = "ts\tkind\tclaim\tmap_entry\tcommand\texpected\tsupersedes\tblobs\n"
LT_RUN = ".claude/skills/deploy-testing-forces/scripts/lt_run.py"
PTM_RUN = ".claude/skills/execute-testing-forces/scripts/ptm_run.py"
TEST_IDS = ("T1", "T2")


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True,
                          text=True).stdout.strip()


def make_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    git(root, "init", "-q")
    (root / ".gitignore").write_text(".code_commander/\n.lean_tests/\n.proving_tests/\n"
                                     "__pycache__/\n", encoding="utf-8")
    (root / "pkg" / "a.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "tests").mkdir()
    for test_id in TEST_IDS:
        (root / "tests" / f"test_{test_id.lower()}.py").write_text(
            f"def test_{test_id.lower()}():\n    assert False\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
    return root


def run_dir(root: Path) -> Path:
    return root / ".code_commander" / "runs" / RUN_ID


def start_run(root: Path, phase: str = "AUTHORING_PROOF", **fields) -> Path:
    directory = run_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    (root / ".code_commander" / "current").write_text(RUN_ID, encoding="utf-8")
    write_run_file(root, phase, **fields)
    if not (directory / "expectations.tsv").exists():
        (directory / "expectations.tsv").write_text(EXPECTATION_HEADER, encoding="utf-8")
    return directory


def write_run_file(root: Path, phase: str, **fields) -> None:
    run = {"run_id": RUN_ID, "contract": "contract.md", "phase": phase,
           "inventory": [{"source_ref": "CC3-07", "status": "PARTIAL"}],
           "audit_partitions": ["all"], "question": None, "blocker": None}
    run.update(fields)
    (run_dir(root) / "run.json").write_text(json.dumps(run), encoding="utf-8")


def lean_run(root: Path, phase: str = "DONE", run_id: str = "cc") -> Path:
    """A deploy-testing-forces run folder in `phase`, with its contract once DONE."""
    folder = root / ".lean_tests" / run_id
    folder.mkdir(parents=True, exist_ok=True)
    (root / ".lean_tests" / "current").write_text(run_id, encoding="utf-8")
    (folder / "state.json").write_text(json.dumps({"run_id": run_id, "phase": phase}),
                                       encoding="utf-8")
    if phase == "DONE":
        tests = [{"id": test_id, "test_file": f"tests/test_{test_id.lower()}.py",
                  "then": [f"{test_id} holds"], "stubs": []} for test_id in TEST_IDS]
        (folder / "test_contract.json").write_text(
            json.dumps({"schema": "lean-tests/1", "run_id": run_id, "tests": tests}),
            encoding="utf-8")
    return folder


def installed_settings(python: str = sys.executable) -> dict:
    """Return the settings `install.py` writes for a user install: the hooks block it prints."""
    spec = importlib.util.spec_from_file_location("code_army_install_h", REPO_ROOT.parent / "install.py")
    install = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = install
    spec.loader.exec_module(install)
    values = install.placeholders(REPO_ROOT.parent / ".claude", python, False)
    return {"hooks": install.hooks_block(values, False)}


CAPABILITIES = json.loads((REPO_ROOT / "tests" / "fixtures" / "code_commander"
                           / "skill_capabilities.json").read_text(encoding="utf-8"))


def stand_in_cli(root: Path, relative: str, answer: dict | None, exit_code: int = 0) -> None:
    """A skill CLI at `relative` that prints `answer` for `capabilities` (the boundary)."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(answer) if answer is not None else "capabilities: all"
    path.write_text(f"import sys\nprint({text!r})\nsys.exit({exit_code})\n", encoding="utf-8")


def stand_in_skills(root: Path) -> None:
    """Both skill CLIs, answering `capabilities` as the real ones did when captured."""
    stand_in_cli(root, LT_RUN, CAPABILITIES["lt_run"])
    stand_in_cli(root, PTM_RUN, CAPABILITIES["ptm_run"])


def lean_state(root: Path, run_id: str = "cc", **fields) -> Path:
    """Update a deploy-testing-forces run's `state.json` as its scripts do (`repairs`, `scope`)."""
    folder = root / ".lean_tests" / run_id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "state.json"
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"run_id": run_id}
    state.update(fields)
    path.write_text(json.dumps(state), encoding="utf-8")
    return folder


def proving_run(root: Path, phase: str, run_id: str = "cc", green: tuple[str, ...] = (),
                blocked_on: dict | None = None, rerun: bool = True) -> Path:
    """An execute-testing-forces run folder in `phase`, with its green tests and report; each
    call is one more checkpoint unless `rerun` is False (a command that reran nothing)."""
    folder = root / ".proving_tests" / run_id
    folder.mkdir(parents=True, exist_ok=True)
    (root / ".proving_tests" / "current").write_text(run_id, encoding="utf-8")
    previous = folder / "state.json"
    counter = json.loads(previous.read_text(encoding="utf-8")).get("checkpoint", 0) if (
        previous.is_file()) else 0
    state = {"run_id": run_id, "phase": phase, "green": {t: "key" for t in green},
             "blocked_on": blocked_on, "checkpoint": counter + (1 if rerun else 0)}
    (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
    if phase == "DONE":
        (folder / "report.json").write_text('{"verdict": "PASS"}', encoding="utf-8")
    return folder


def execute_init(root: Path, run_id: str = "cc") -> None:
    """The coordinator's execute-testing-forces `init`, seen by the hook at checkpoint 0."""
    proving_run(root, "INIT", run_id=run_id, rerun=False)
    run_hook(post_bash(root, f"python {PTM_RUN} init {run_id} --contract c.json"), root)


def event(name: str, root: Path, *, agent_type: str | None = None, **tool_input) -> dict:
    payload = copy.deepcopy(EVENTS[name])
    payload["cwd"] = str(root)
    payload.pop("agent_id", None)
    payload.pop("agent_type", None)
    if agent_type is not None:
        payload["agent_id"] = f"id-{agent_type}"
        payload["agent_type"] = agent_type
    if tool_input:
        payload["tool_input"] = {**payload.get("tool_input", {}), **tool_input}
    return payload


def bash(root: Path, command: str, agent_type: str | None = None) -> dict:
    return event("pre_bash_auditor", root, agent_type=agent_type, command=command)


def failed_bash(root: Path, command: str, agent_type: str | None = None,
                exit_code: int = 1) -> dict:
    """A PostToolUseFailure Bash event: the command exited non-zero, so no `tool_response`."""
    payload = bash(root, command, agent_type)
    payload.update(hook_event_name="PostToolUseFailure", error=f"Exit code {exit_code}",
                   is_interrupt=False)
    return payload


def post_bash(root: Path, command: str, agent_type: str | None = None,
              exit_code: int | None = None) -> dict:
    if exit_code:  # a non-zero exit arrives as PostToolUseFailure (captured, Claude Code 2.1.345)
        return failed_bash(root, command, agent_type, exit_code)
    payload = bash(root, command, agent_type)
    payload["hook_event_name"] = "PostToolUse"
    # The success response captured on Claude Code 2.1.345 (fixtures/code_commander/host_events)
    payload["tool_response"] = {"stdout": "", "stderr": "", "interrupted": False, "isImage": False}
    return payload


def post_write(root: Path, path: Path, content: str, agent_type: str | None = None) -> dict:
    """A PostToolUse Write event; the file is written first, as the host does before it fires."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))
    payload = event("pre_write", root, agent_type=agent_type, file_path=str(path),
                    content=content)
    payload["hook_event_name"] = "PostToolUse"
    payload["tool_response"] = {"type": "create", "filePath": str(path)}
    return payload


def spawn(root: Path, subagent: str, prompt: str, agent_type: str | None = None) -> dict:
    return event("pre_agent", root, agent_type=agent_type, subagent_type=subagent, prompt=prompt)


def finished(root: Path, subagent: str, prompt: str, agent_id: str = "impl-1") -> dict:
    payload = copy.deepcopy(EVENTS["post_agent_auditor"])
    payload["cwd"] = str(root)
    payload["tool_input"].update(subagent_type=subagent, prompt=prompt)
    payload["tool_response"].update(agentId=agent_id, agentType=subagent, prompt=prompt)
    payload["tool_response"]["content"] = [{"type": "text", "text": "done"}]
    return payload


def subagent_stop(root: Path, agent_type: str, agent_id: str) -> dict:
    payload = copy.deepcopy(EVENTS["stop"])
    payload["cwd"] = str(root)
    payload["hook_event_name"] = "SubagentStop"
    payload["agent_id"] = agent_id
    payload["agent_type"] = agent_type
    return payload


def stop_event(root: Path) -> dict:
    return event("stop", root)


def answer(root: Path, text: str) -> dict:
    payload = event("user_prompt", root)
    payload["prompt"] = text
    return payload


def run_hook(payload: dict, root: Path, **env) -> subprocess.CompletedProcess[str]:
    environment = {**os.environ, "CLAUDE_PROJECT_DIR": str(root), **env}
    return subprocess.run([sys.executable, "-m", "tools.code_commander.claude_hook"],
                          cwd=REPO_ROOT, input=json.dumps(payload), env=environment,
                          check=False, capture_output=True, text=True)


def output(result: subprocess.CompletedProcess[str]) -> dict:
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout) if result.stdout.strip() else {}


def decision(result: subprocess.CompletedProcess[str]) -> str | None:
    return output(result).get("hookSpecificOutput", {}).get("permissionDecision")


def reason(result: subprocess.CompletedProcess[str]) -> str:
    return output(result).get("hookSpecificOutput", {}).get("permissionDecisionReason", "")


def blocks_stop(result: subprocess.CompletedProcess[str]) -> bool:
    return output(result).get("decision") == "block"


def ledger(root: Path) -> list[dict[str, str]]:
    path = run_dir(root) / "ledger.tsv"
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    header = lines[0].split("\t")
    return [dict(zip(header, line.split("\t"))) for line in lines[1:] if line]


def kinds(root: Path, kind: str) -> list[dict[str, str]]:
    return [row for row in ledger(root) if row["kind"] == kind]


def expectations(root: Path) -> list[dict[str, str]]:
    lines = (run_dir(root) / "expectations.tsv").read_text(encoding="utf-8").splitlines()
    header = lines[0].split("\t")
    return [dict(zip(header, line.split("\t"))) for line in lines[1:] if line]


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def deploy_done(root: Path) -> Path:
    """Finish the run's deploy-testing-forces run and let the hook record it, as at DONE."""
    stand_in_skills(root)
    init = f"python {LT_RUN} init cc --spec spec.md"
    assert decision(run_hook(bash(root, init), root)) is None
    lean_run(root, "WRITE")
    run_hook(post_bash(root, init), root)
    folder = lean_run(root, "DONE")
    assert decision(run_hook(post_bash(root, f"python {LT_RUN} advance"), root)) is None
    return folder


def handoff(*test_ids: str, digests: tuple[str, ...] = ()) -> str:
    lines = [f"TEST: {test_id}" for test_id in test_ids]
    lines += [f"FIX-DIGEST: {digest}" for digest in digests]
    return "\n".join([*lines, "Build or repair the unit."])


def build_unit(root: Path, *test_ids: str) -> None:
    """Hand the implementer the unit of `test_ids` and let its return make it built."""
    prompt = handoff(*test_ids)
    assert decision(run_hook(spawn(root, "cc-implementer", prompt), root)) is None
    run_hook(finished(root, "cc-implementer", prompt), root)


def pair_file(root: Path, claim: str, ladder: str, round_no: int, outcome: str,
              name: str = "") -> tuple[Path, str]:
    path = run_dir(root) / "pair" / (name or f"{claim}-{ladder}-{round_no}-{outcome}.md")
    text = (f"CLAIM: {claim}\nLADDER: {ladder}\nROUND: {round_no}\nOUTCOME: {outcome}\n"
            f"The fix for round {round_no}.\n")
    return path, text


def record_pair(root: Path, claim: str, ladder: str, round_no: int,
                outcome: str = "ACCEPTED-FIX", writer: str | None = "cc-pair-auditor") -> str:
    """Have `writer` write a pair file; return the file's digest."""
    path, text = pair_file(root, claim, ladder, round_no, outcome)
    run_hook(post_write(root, path, text, agent_type=writer), root)
    return sha256(text)


def evaluator(claim: str, ladder: str, round_no: int) -> str:
    return f"CLAIM: {claim}\nLADDER: {ladder}\nROUND: {round_no}\nRecommend one fix."
