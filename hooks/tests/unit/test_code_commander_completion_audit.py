"""The testing-skills completion audit: its re-run in a copy, the audit key and check 3.

INTENT: Discriminate the completion audit of a testing-skills run (CODE_COMMANDER_CONTRACT_V3.2
    §11.3, §11.7, §12.11, §12.12 check 3): every registered test rerun in a new
    `execute-testing-forces` run inside a `git archive` copy of the state key, the registered
    files and the mutation report bound by blob id and digest, changed production code that no
    registered test reaches rejected, and COMPLETE bound to the audit key of the evidence the
    verdict read.
OWNS: Behavioural checks of `tools.code_commander.completion_audit` through its command (the
    recorded proof command) and of the hook's audit-key and allowlist rules through the hook's
    real entry point.
INPUTS: `code_commander_hook_harness` (captured event envelopes, scratch repository); a target
    project whose `test_contract.json` is written by the testing-forces skill's own merge
    (`execute-testing-forces/tests/conftest.py::pass1_contract`); the real skill scripts, copied
    into the project as a checkout tracks them. The coordinator's skill run folders' `state.json`
    are built to the shapes the skills write (a recorded design risk, as in the harness).
OUTPUTS: Pass/fail per behaviour.
EXCLUDES: The skills' own behaviour (their suites); the subprocess-line counting of the
    dependency map (`test_ptm_cc_flow`).
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §3.6.1 "Evidence", §3.6.2, §11.1, §11.2, §11.3,
    §11.6, §11.7, §12.11, §12.12 check 3; CC3-22, CC3-35, CC3-36; §10 rows "Evidence binding",
    "Auditor re-execution", "Code only where tests exist", "Mutation report record",
    "Expectation freeze", "Auditor command allowlist".
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from tempfile import mkdtemp

import pytest
from code_commander_hook_harness import (
    EVENTS,
    LT_RUN,
    PTM_RUN,
    REPO_ROOT,
    answer,
    bash,
    blocks_stop,
    decision,
    deploy_done,
    event,
    expectations,
    git,
    kinds,
    lean_run,
    lean_state,
    make_repo,
    post_bash,
    proving_run,
    run_dir,
    run_hook,
    start_run,
    stop_event,
    write_run_file,
)

AUDIT_MODULE = "tools.code_commander.completion_audit"
HOOK_SESSION = EVENTS["pre_bash_auditor"]["session_id"]  # the hook binds it at the first event
SKILLS = ("execute-testing-forces", "testing-forces", "deploy-testing-forces")
_SPEC = importlib.util.spec_from_file_location(
    "execute_testing_forces_conftest",
    REPO_ROOT.parent / "skills" / "execute-testing-forces" / "tests" / "conftest.py")
ETF = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ETF)

CORE = "def is_adult(age):\n    return age >= 18\n\n\ndef total(a, b):\n    return a + b\n"
PROJECT_FILES = {
    "src/calc/__init__.py": "",
    "src/calc/legacy.py": "LEGACY_LIMIT = 18 * 2\n",
    "src/calc/old.py": "OLD = 1\n",
    "tests/__init__.py": "",
    "tests/factories.py": "def pair():\n    return 2, 3\n",
    "tests/test_adult.py": ("from calc.core import is_adult\n\n\n"
                            "def test_adult():\n    assert is_adult(30) is True\n"),
    "tests/test_total.py": ("from calc.core import total\nfrom tests.factories import pair\n\n\n"
                            "def test_total():\n    assert total(*pair()) == 5\n"),
}
TESTS = [
    {"file": "tests/test_adult.py", "name": "test_adult",
     "stubs": [("src/calc/core.py", "is_adult", "def is_adult(age)")]},
    {"file": "tests/test_total.py", "name": "test_total",
     "stubs": [("src/calc/core.py", "total", "def total(a, b)")]},
]
IGNORED = (".code_commander/\n.lean_tests/\n.proving_tests/\n.testing_forces/\n__pycache__/\n"
           ".pytest_cache/\ncoverage/\n")
EXECUTE_FOLDER = ".proving_tests/cc"


# --- Builders --------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _no_session_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run every test as no session: the session running pytest passes its own id to its Bash
    commands, which the audit reads; a test that needs one sets it."""
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copy_skill_scripts(root: Path) -> None:
    """The skills as a checkout tracks them: the copy's own `ptm_run.py` runs the re-run."""
    for skill in SKILLS:
        source = REPO_ROOT.parent / "skills" / skill / "scripts"
        shutil.copytree(source, root / ".claude" / "skills" / skill / "scripts",
                        ignore=shutil.ignore_patterns("__pycache__"))


def target_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, core: str = CORE) -> Path:
    """A committed target project with the real skill scripts; returns its root."""
    root = tmp_path / "repo"
    ETF.make_project(root, {**PROJECT_FILES, "src/calc/core.py": core})
    (root / ".gitignore").write_text(IGNORED, encoding="utf-8")
    _copy_skill_scripts(root)
    ETF.pass1_contract(root, TESTS, monkeypatch)
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")
    return root


def deploy_real_contract(root: Path) -> Path:
    """The coordinator's whole-scope deploy run to DONE, its contract the skill's own merge."""
    init = f"python {LT_RUN} init cc --spec spec.md"
    assert decision(run_hook(bash(root, init), root)) is None
    lean_run(root, "WRITE")
    run_hook(post_bash(root, init), root)
    folder = lean_run(root, "DONE")
    shutil.copyfile(root / ".testing_forces" / "p1" / "test_contract.json",
                    folder / "test_contract.json")
    assert decision(run_hook(post_bash(root, f"python {LT_RUN} advance"), root)) is None
    return folder


def full_init(root: Path, run_id: str = "cc") -> None:
    """The coordinator's `--full init` of a new run, which the hook records as a full run."""
    init = f"python {PTM_RUN} --full init {run_id} --contract c.json --mutants critical.json"
    assert decision(run_hook(bash(root, init), root)) is None


def final_execute_done(root: Path, python: str = sys.executable, during=None) -> Path:
    """The coordinator's final `--full` run at DONE, its report digest recorded by the hook;
    `during` changes the checkout between its `init` and its DONE."""
    full_init(root)
    if during is not None:
        during(root)
    folder = proving_run(root, "DONE", green=("T1", "T2"))
    state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    state["python"] = Path(python).as_posix()
    (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
    (folder / "evidence").mkdir(exist_ok=True)
    (folder / "evidence" / "green-T1.json").write_text('{"test": "T1", "verdict": "green"}',
                                                       encoding="utf-8")
    command = f"python {PTM_RUN} --full --run {EXECUTE_FOLDER} advance"
    run_hook(post_bash(root, command), root)
    assert kinds(root, "report-digest"), "the hook recorded no report digest"
    return folder


def audited_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, core: str = CORE,
                python: str = sys.executable, changes=None, during_final=None) -> Path:
    """A testing-skills run at its completion audit: deploy DONE, then `changes` (the units'
    production work), then the final run DONE at that state."""
    root = target_project(tmp_path, monkeypatch, core)
    base = git(root, "rev-parse", "HEAD")
    start_run(root, "AUTHORING_PROOF", base_commit=base)
    deploy_real_contract(root)
    if changes is not None:
        changes(root)
    final_execute_done(root, python, during_final)
    write_run_file(root, "FINAL_COMPLETION_AUDIT", base_commit=base)
    return root


def audit(root: Path, **environment: str) -> dict:
    """Run the recorded proof command as the auditor does, in a Bash command carrying the
    session id the hook bound and no `CLAUDE_PROJECT_DIR` (checked live, 2026-12-21); return
    its report and verdict."""
    command = proof_command(root)
    temp = str(audit_temp(root))
    bash_environment = {key: value for key, value in os.environ.items()
                        if key != "CLAUDE_PROJECT_DIR"}
    result = subprocess.run([shutil.which("bash") or "bash", "-c", command], cwd=REPO_ROOT,
                            capture_output=True, text=True, timeout=900, check=False,
                            env={**bash_environment, "CLAUDE_CODE_SESSION_ID": HOOK_SESSION,
                                 "TMPDIR": temp, "TEMP": temp, "TMP": temp, **environment})
    lines = result.stdout.strip().splitlines()
    assert lines and lines[-1].startswith("AUDIT_RERUN: "), result.stdout + result.stderr
    key_line = len(lines) > 1 and lines[-2].startswith("AUDIT_KEY: ")
    report = json.loads("\n".join(lines[:-2] if key_line else lines[:-1]))
    report["line_verdict"] = lines[-1].split()[1]
    report["key_line"] = lines[-2] if key_line else None
    report["exit"] = result.returncode
    return report


AUDIT_TEMPS: dict[Path, Path] = {}


def audit_temp(root: Path) -> Path:
    """This test's own temporary folder for the audit's copy, so no other test's audit is seen;
    short and at the system temp root, as the copy's own paths are deep (Windows MAX_PATH)."""
    if root not in AUDIT_TEMPS:
        AUDIT_TEMPS[root] = Path(mkdtemp(prefix="cca-"))
    return AUDIT_TEMPS[root]


def proof_command(root: Path) -> str:
    commands = {row["command"] for row in expectations(root) if row["kind"] == "claim"}
    assert len(commands) == 1, commands
    return commands.pop()


def codes(report: dict) -> set[str]:
    return {finding["code"] for finding in report["findings"]}


def subjects(report: dict, code: str) -> set[str]:
    return {finding["subject"] for finding in report["findings"] if finding["code"] == code}


def folder_bytes(root: Path) -> dict[str, bytes]:
    """Every file of the run's skill folders, to show the audit wrote none of them."""
    return {path.relative_to(root).as_posix(): path.read_bytes()
            for base in (".lean_tests", ".proving_tests") for path in (root / base).rglob("*")
            if path.is_file()}


def state_key(root: Path) -> str:
    from tools.code_commander.run_state import state_key as compute

    return compute(root)


# --- The proof command and the auditor allowlist (§3.6.2, §11.7) ------------------------------


def test_each_registered_test_row_carries_the_audit_rerun_as_its_proof_command(
        tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    rows = [row for row in expectations(repo) if row["kind"] == "claim"]
    assert {row["claim"] for row in rows} == {"T1", "T2"}
    commands = {row["command"] for row in rows}
    assert len(commands) == 1 and AUDIT_MODULE in commands.pop()


def test_the_auditor_may_run_the_audit_rerun_and_nothing_else(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    command = proof_command(repo)
    auditor = "cc-completion-auditor"
    assert decision(run_hook(bash(repo, command, auditor), repo)) is None
    assert decision(run_hook(bash(repo, command + " --skip", auditor), repo)) == "deny"
    assert decision(run_hook(bash(repo, f"python {PTM_RUN} advance", auditor), repo)) == "deny"


def test_the_auditor_may_diff_the_base_commit_against_the_current_state_key_only(
        tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    base = git(repo, "rev-parse", "HEAD")
    start_run(repo, "AUTHORING_PROOF", base_commit=base)
    deploy_done(repo)
    (repo / "pkg" / "b.py").write_text("B = 2\n", encoding="utf-8")
    key = state_key(repo)
    auditor = "cc-completion-auditor"
    allowed = f"git diff --name-status {base} {key}"
    assert decision(run_hook(bash(repo, allowed, auditor), repo)) is None
    other_base = f"git diff --name-status {key} {key}"
    assert decision(run_hook(bash(repo, other_base, auditor), repo)) == "deny"
    stale = f"git diff --name-status {base} {git(repo, 'rev-parse', 'HEAD^{tree}')}"
    assert decision(run_hook(bash(repo, stale, auditor), repo)) == "deny"
    patch = f"git diff {base} {key}"
    assert decision(run_hook(bash(repo, patch, auditor), repo)) == "deny"


def test_without_a_base_commit_the_auditor_gets_no_diff(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    key = state_key(repo)
    command = f"git diff --name-status None {key}"
    assert decision(run_hook(bash(repo, command, "cc-completion-auditor"), repo)) == "deny"


# --- Evidence set and audit key (§11.3, §11.6, §12.11, CC3-35) -------------------------------


def _auditor_bash(root: Path, hook_event: str, **fields) -> dict:
    """The auditor's audit re-run as one hook event, with the real capture's agent id."""
    payload = event("pre_bash_auditor", root, command=proof_command(root))
    payload.update(agent_id=EVENTS["pre_bash_auditor"]["agent_id"],
                   agent_type="cc-completion-auditor", hook_event_name=hook_event, **fields)
    return payload


def _accepted_stdout(root: Path, key_line: str | None = None) -> str:
    """What an accepting audit re-run prints at exit: its report, its key line, its verdict;
    the key is the one the audit verified for the records as they are now."""
    from tools.code_commander import evidence_binding
    from tools.code_commander.run_state import active_run

    if key_line is None:
        key_line = f"AUDIT_KEY: {evidence_binding.audit_key(active_run(root), state_key(root))}"
    return f'{{"verdict": "ACCEPTED"}}\n{key_line}\nAUDIT_RERUN: ACCEPTED\n'


def _auditor_reports(root: Path, stdout: str) -> None:
    """The auditor's audit re-run finishing with `stdout`, as the host captured it."""
    run_hook(_auditor_bash(root, "PostToolUse", tool_response={
        "stdout": stdout, "stderr": "", "interrupted": False, "isImage": False}), root)


EXIT_VERDICTS = {0: "ACCEPTED", 1: "REJECTED", 3: "INCONCLUSIVE"}


def _audit_process_ends(root: Path, verdict: str = "ACCEPTED") -> None:
    """What the audit process records as it exits, through its own production writer: its
    verdict and, when ACCEPTED, the audit key of the records as they are now."""
    from tools.code_commander import evidence_binding
    from tools.code_commander.run_state import active_run

    run = active_run(root)
    key = evidence_binding.audit_key(run, state_key(root)) if verdict == "ACCEPTED" else None
    evidence_binding.write_audit_result(run, evidence_binding.start_count(run), verdict, key)


def _audit_results(root: Path) -> list[dict]:
    from tools.code_commander import evidence_binding
    from tools.code_commander.run_state import active_run

    folder = evidence_binding.results_folder(active_run(root))
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("*"))]


def _auditor_runs_the_audit(root: Path, exit_code: int | None = 0) -> None:
    """The auditor's audit re-run: allowed, then finished with `exit_code` (0 is ACCEPTED,
    1 REJECTED, 3 INCONCLUSIVE; None never finishes)."""
    assert decision(run_hook(_auditor_bash(root, "PreToolUse"), root)) is None
    if exit_code is not None:
        _audit_process_ends(root, EXIT_VERDICTS[exit_code])
    if exit_code == 0:
        _auditor_reports(root, _accepted_stdout(root))
    elif exit_code is not None:
        run_hook(_auditor_bash(root, "PostToolUseFailure", error=f"Exit code {exit_code}",
                               is_interrupt=False), root)


def _auditor_finishes(root: Path, verdict: str = "ACCEPTED", ran_the_audit: bool = True) -> None:
    if ran_the_audit:
        _auditor_runs_the_audit(root)
    payload = event("post_agent_auditor", root)
    payload["tool_input"]["prompt"] = "RUN: run-1\nPARTITION: all"
    payload["tool_response"]["content"] = [{"type": "text",
                                            "text": f"CC_AUDIT_VERDICT: all {verdict}"}]
    run_hook(payload, root)


def _testing_skills_run_at_audit(tmp_path: Path) -> Path:
    repo = make_repo(tmp_path)
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    full_init(repo)
    proving_run(repo, "DONE", green=("T1", "T2"))
    (repo / EXECUTE_FOLDER / "evidence").mkdir()
    (repo / EXECUTE_FOLDER / "evidence" / "green-T1.json").write_text("{}", encoding="utf-8")
    run_hook(post_bash(repo, f"python {PTM_RUN} --full --run {EXECUTE_FOLDER} advance"), repo)
    write_run_file(repo, "FINAL_COMPLETION_AUDIT")
    return repo


def test_an_accepted_verdict_at_the_current_audit_key_lets_complete_stop(tmp_path: Path) -> None:
    repo = _testing_skills_run_at_audit(tmp_path)
    _auditor_finishes(repo)
    write_run_file(repo, "COMPLETE")
    assert not blocks_stop(run_hook(stop_event(repo), repo))


@pytest.mark.parametrize("record", [f"{EXECUTE_FOLDER}/evidence/green-T1.json",
                                    f"{EXECUTE_FOLDER}/state.json",
                                    f"{EXECUTE_FOLDER}/report.json",
                                    ".lean_tests/cc/state.json",
                                    ".lean_tests/cc/test_contract.json"])
def test_a_changed_evidence_record_voids_the_accepted_verdict_with_the_tree_unchanged(
        tmp_path: Path, record: str) -> None:
    repo = _testing_skills_run_at_audit(tmp_path)
    _auditor_finishes(repo)
    key = state_key(repo)
    path = repo / record
    path.write_bytes(path.read_bytes() + b" ")
    assert state_key(repo) == key
    write_run_file(repo, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(repo), repo))


def test_an_accepted_verdict_without_the_audit_re_run_never_supports_complete(
        tmp_path: Path) -> None:
    repo = _testing_skills_run_at_audit(tmp_path)
    _auditor_finishes(repo, ran_the_audit=False)
    write_run_file(repo, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(repo), repo))


@pytest.mark.parametrize("exit_code", [1, 3, None])
def test_an_accepted_verdict_after_a_re_run_that_did_not_accept_never_supports_complete(
        tmp_path: Path, exit_code: int | None) -> None:
    """The verdict binds only an audit re-run that ended `AUDIT_RERUN: ACCEPTED` (exit 0)."""
    repo = _testing_skills_run_at_audit(tmp_path)
    _auditor_runs_the_audit(repo, exit_code)
    _auditor_finishes(repo, ran_the_audit=False)
    write_run_file(repo, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(repo), repo))


def test_an_accepted_verdict_after_a_backgrounded_re_run_never_supports_complete(
        tmp_path: Path) -> None:
    """A re-run launched in the background reports at launch, before any test runs."""
    repo = _testing_skills_run_at_audit(tmp_path)
    assert decision(run_hook(_auditor_bash(repo, "PreToolUse"), repo)) is None
    run_hook(_auditor_bash(repo, "PostToolUse", tool_response={"backgroundTaskId": "x"}), repo)
    _auditor_finishes(repo, ran_the_audit=False)
    write_run_file(repo, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(repo), repo))


@pytest.mark.parametrize("edited", ["pkg/a.py", f"{EXECUTE_FOLDER}/evidence/green-T1.json"])
def test_a_change_between_the_audit_exit_and_the_hook_is_not_bound(tmp_path: Path,
                                                                   edited: str) -> None:
    """The verdict binds the key the audit verified and printed, never one the hook recomputes
    after the audit exited (CC3-35)."""
    repo = _testing_skills_run_at_audit(tmp_path)
    assert decision(run_hook(_auditor_bash(repo, "PreToolUse"), repo)) is None
    captured = _accepted_stdout(repo)  # printed at the audit's exit
    _audit_process_ends(repo)  # recorded at the audit's exit
    path = repo / edited
    path.write_bytes(path.read_bytes() + b"\n# edited after the audit exited\n")
    _auditor_reports(repo, captured)
    _auditor_finishes(repo, ran_the_audit=False)
    write_run_file(repo, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(repo), repo))


@pytest.mark.parametrize("stdout", [
    '{"verdict": "ACCEPTED"}\nAUDIT_RERUN: ACCEPTED\n',
    '{"verdict": "ACCEPTED"}\nAUDIT_KEY: ' + "a" * 63 + "\nAUDIT_RERUN: ACCEPTED\n",
    '{"verdict": "ACCEPTED"}\nAUDIT_KEY: ' + "A" * 64 + "\nAUDIT_RERUN: ACCEPTED\n"])
def test_an_accepted_re_run_without_a_well_formed_key_line_binds_nothing(tmp_path: Path,
                                                                        stdout: str) -> None:
    repo = _testing_skills_run_at_audit(tmp_path)
    assert decision(run_hook(_auditor_bash(repo, "PreToolUse"), repo)) is None
    _auditor_reports(repo, stdout)
    _auditor_finishes(repo, ran_the_audit=False)
    write_run_file(repo, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(repo), repo))


def test_a_key_line_anywhere_but_before_the_verdict_binds_nothing(tmp_path: Path) -> None:
    repo = _testing_skills_run_at_audit(tmp_path)
    key_line = _accepted_stdout(repo).splitlines()[1]
    assert decision(run_hook(_auditor_bash(repo, "PreToolUse"), repo)) is None
    _auditor_reports(repo, f'{key_line}\n{{"verdict": "ACCEPTED"}}\nAUDIT_RERUN: ACCEPTED\n')
    _auditor_finishes(repo, ran_the_audit=False)
    write_run_file(repo, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(repo), repo))


def test_a_backgrounded_re_run_binds_once_its_process_records_its_result(tmp_path: Path) -> None:
    """A re-run of up to 30 minutes runs in the background; its own result binds (ruling (b))."""
    repo = _testing_skills_run_at_audit(tmp_path)
    launch = _auditor_bash(repo, "PreToolUse")
    launch["tool_input"]["run_in_background"] = True
    assert decision(run_hook(launch, repo)) is None
    run_hook(_auditor_bash(repo, "PostToolUse", tool_response={"backgroundTaskId": "x"}), repo)
    _audit_process_ends(repo)
    _auditor_finishes(repo, ran_the_audit=False)
    write_run_file(repo, "COMPLETE")
    assert not blocks_stop(run_hook(stop_event(repo), repo))


def test_two_results_after_one_start_bind_nothing(tmp_path: Path) -> None:
    """A result binds the start it followed only when it is that start's one result."""
    repo = _testing_skills_run_at_audit(tmp_path)
    assert decision(run_hook(_auditor_bash(repo, "PreToolUse"), repo)) is None
    _audit_process_ends(repo)
    _audit_process_ends(repo, "REJECTED")
    _auditor_finishes(repo, ran_the_audit=False)
    write_run_file(repo, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(repo), repo))


def _registered_test(root: Path) -> str:
    """A file the auditor may `git hash-object` (§11.7): one registered with the run."""
    from tools.code_commander.run_state import active_run, registered_files

    files = sorted(registered_files(active_run(root)))
    assert files, "the run registered no file"
    return files[0]


def test_the_auditors_other_allowed_commands_leave_its_audit_bound(tmp_path: Path) -> None:
    repo = _testing_skills_run_at_audit(tmp_path)
    _auditor_runs_the_audit(repo)
    other = event("pre_bash_auditor", repo, command=f"git hash-object {_registered_test(repo)}")
    other.update(agent_id=EVENTS["pre_bash_auditor"]["agent_id"],
                 agent_type="cc-completion-auditor")
    assert decision(run_hook(other, repo)) is None
    _auditor_finishes(repo, ran_the_audit=False)
    write_run_file(repo, "COMPLETE")
    assert not blocks_stop(run_hook(stop_event(repo), repo))


def test_the_auditor_makes_no_audit_result_but_through_the_exact_audit_command(
        tmp_path: Path) -> None:
    """Only the audit process writes a result; the hook never takes one from stdout, and no
    context may write the results folder with a file tool (§11.2, §11.7)."""
    from tools.code_commander import evidence_binding
    from tools.code_commander.run_state import active_run

    repo = _testing_skills_run_at_audit(tmp_path)
    command = proof_command(repo)
    writer = "from tools.code_commander import evidence_binding as e; e.write_audit_result()"
    for forged in (f"{command} --verdict ACCEPTED", f"{command}; echo done", f"cd . && {command}",
                   f"{command} > out.txt", f'python -c "{writer}"'):
        assert decision(run_hook(_auditor_bash(repo, "PreToolUse", tool_input={
            "command": forged, "description": "x"}), repo)) == "deny", forged
    _auditor_reports(repo, _accepted_stdout(repo))
    assert _audit_results(repo) == []
    result = evidence_binding.results_folder(active_run(repo)) / "1-1-1.json"
    for agent_type in (None, "cc-completion-auditor", "cc-implementer"):
        write = event("pre_write", repo, agent_type=agent_type, file_path=str(result),
                      content='{"start": 1, "verdict": "ACCEPTED"}')
        assert decision(run_hook(write, repo)) == "deny", agent_type
    _auditor_finishes(repo, ran_the_audit=False)
    write_run_file(repo, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(repo), repo))


def test_a_later_failed_re_run_voids_an_earlier_accepted_one(tmp_path: Path) -> None:
    repo = _testing_skills_run_at_audit(tmp_path)
    _auditor_runs_the_audit(repo, 0)
    _auditor_runs_the_audit(repo, 1)
    _auditor_finishes(repo, ran_the_audit=False)
    write_run_file(repo, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(repo), repo))


def test_a_record_changed_after_the_audit_read_it_voids_the_verdict(tmp_path: Path) -> None:
    """The verdict binds the evidence the audit read, not what lies there when it reports."""
    repo = _testing_skills_run_at_audit(tmp_path)
    _auditor_runs_the_audit(repo)
    record = repo / EXECUTE_FOLDER / "evidence" / "green-T1.json"
    record.write_text('{"forged": true}', encoding="utf-8")
    _auditor_finishes(repo, ran_the_audit=False)
    write_run_file(repo, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(repo), repo))


def test_an_added_evidence_record_voids_the_accepted_verdict(tmp_path: Path) -> None:
    repo = _testing_skills_run_at_audit(tmp_path)
    _auditor_finishes(repo)
    (repo / EXECUTE_FOLDER / "evidence" / "forged.json").write_text("{}", encoding="utf-8")
    write_run_file(repo, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(repo), repo))


def test_a_verdict_that_read_no_evidence_never_supports_complete(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    shutil.rmtree(repo / ".lean_tests")  # the registered run's folder, and so all its records
    assert kinds(repo, "deploy-done")
    write_run_file(repo, "FINAL_COMPLETION_AUDIT")
    _auditor_finishes(repo)
    write_run_file(repo, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(repo), repo))


def test_a_run_without_deploy_rows_or_a_fallback_approval_is_bound_by_the_audit_key(
        tmp_path: Path) -> None:
    """§3.6: a run is a testing-skills run unless the fallback was approved, so an ACCEPTED
    verdict on a run with no evidence set binds nothing (§11.3, §11.6)."""
    repo = make_repo(tmp_path)
    start_run(repo, "FINAL_COMPLETION_AUDIT")
    _auditor_finishes(repo, ran_the_audit=False)
    write_run_file(repo, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(repo), repo))


def test_a_fallback_run_completes_on_the_state_key_alone(tmp_path: Path) -> None:
    """§11.6: the audit key binds a testing-skills run only; from the fallback approval on it is
    a fallback run (§3.6.2)."""
    repo = _testing_skills_run_at_audit(tmp_path)
    question = {"kind": "fallback", "text": "The skill crashed. A) use the fallback B) stop",
                "approve_option": "A", "stop_option": "B", "approval_files": []}
    write_run_file(repo, "HUMAN_DECISION", question=question)
    run_hook(answer(repo, "A"), repo)
    assert kinds(repo, "fallback-approval")
    write_run_file(repo, "FINAL_COMPLETION_AUDIT")
    shutil.rmtree(repo / ".lean_tests")
    shutil.rmtree(repo / ".proving_tests")
    _auditor_finishes(repo)
    write_run_file(repo, "COMPLETE")
    assert not blocks_stop(run_hook(stop_event(repo), repo))


# --- The audit re-run's checks before the re-run (§3.6.2, §11.1, §11.7) ----------------------
# The project is real, but each of these is decided before any test runs.


def test_a_registered_test_file_changed_after_its_row_is_rejected(tmp_path: Path,
                                                                  monkeypatch) -> None:
    root = audited_run(tmp_path, monkeypatch)
    path = root / "tests" / "test_total.py"
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    report = audit(root)
    assert report["line_verdict"] == "REJECTED" and report["exit"] != 0
    assert subjects(report, "blob-mismatch") == {"tests/test_total.py"}


def test_the_registered_test_contract_changed_after_its_row_is_rejected(tmp_path: Path,
                                                                        monkeypatch) -> None:
    root = audited_run(tmp_path, monkeypatch)
    path = root / ".lean_tests" / "cc" / "test_contract.json"
    path.write_bytes(path.read_bytes() + b"\n")
    report = audit(root)
    assert report["line_verdict"] == "REJECTED"
    assert subjects(report, "blob-mismatch") == {".lean_tests/cc/test_contract.json"}


def test_a_report_changed_after_its_recorded_digest_is_rejected(tmp_path: Path,
                                                                monkeypatch) -> None:
    root = audited_run(tmp_path, monkeypatch)
    (root / EXECUTE_FOLDER / "report.json").write_text('{"verdict": "PASS", "x": 1}',
                                                       encoding="utf-8")
    report = audit(root)
    assert report["line_verdict"] == "REJECTED"
    assert codes(report) == {"report-digest-mismatch"}


def test_a_report_with_no_recorded_digest_is_rejected(tmp_path: Path, monkeypatch) -> None:
    root = audited_run(tmp_path, monkeypatch)
    ledger = run_dir(root) / "ledger.tsv"
    rows = ledger.read_text(encoding="utf-8").splitlines(keepends=True)
    ledger.write_text("".join(row for row in rows if "\treport-digest\t" not in row),
                      encoding="utf-8")
    report = audit(root)
    assert report["line_verdict"] == "REJECTED"
    assert codes(report) == {"report-digest-missing"}


def test_a_row_changing_an_expected_outcome_no_scoped_run_wrote_is_rejected(
        tmp_path: Path, monkeypatch) -> None:
    root = audited_run(tmp_path, monkeypatch)
    log = run_dir(root) / "expectations.tsv"
    latest = [row for row in expectations(root) if row["claim"] == "T1"][-1]
    forged = dict(latest, ts="2026-12-20T09:00:00Z", expected="a weaker result",
                  supersedes=latest["ts"])
    columns = log.read_text(encoding="utf-8").splitlines()[0].split("\t")
    with log.open("a", encoding="utf-8") as handle:
        handle.write("\t".join(forged[column] for column in columns) + "\n")
    report = audit(root)
    assert report["line_verdict"] == "REJECTED"
    assert subjects(report, "unauthorised-expected-change") == {"T1"}


def _register_contract_step(root: Path, written: set[str], changeable: set[str]) -> None:
    """Register the rows a skill step makes current, through the hook's own registration."""
    from tools.code_commander import skill_records
    from tools.code_commander.run_state import active_run

    run = active_run(root)
    skill_records.sync_expectations(run, skill_records.registered_contract(run), written=written,
                                    changeable=changeable)


def _set_then(root: Path, test_id: str, then: list[str]) -> None:
    path = root / ".lean_tests" / "cc" / "test_contract.json"
    contract = json.loads(path.read_text(encoding="utf-8"))
    for entry in contract["tests"]:
        if entry["id"] == test_id:
            entry["then"] = then
    path.write_text(json.dumps(contract), encoding="utf-8")


def test_an_expected_outcome_edited_outside_the_skill_is_rejected_after_a_later_step(
        tmp_path: Path, monkeypatch) -> None:
    """A later step registers the contract's new blob for the other tests, never for the test
    whose expected outcome changed without authority (§3.6.2, §11.1)."""
    root = audited_run(tmp_path, monkeypatch)
    _set_then(root, "T1", ["a weaker result"])
    _register_contract_step(root, written={"T2"}, changeable=set())  # a fix of T2 elsewhere
    report = audit(root)
    assert report["line_verdict"] == "REJECTED"
    assert subjects(report, "blob-mismatch") == {".lean_tests/cc/test_contract.json"}


def _scoped_change_of_t1(root: Path, then: list[str] | None = ("the stricter result",),
                         edits: bool = True) -> None:
    """The Architect approves a change of T1's entry; a scoped deploy run makes it (or, without
    `edits`, leaves every registered byte as it was) and merges."""
    question = {"kind": "entry-change", "entries": ["T1"], "text": "T1 needs a new outcome. "
                "A) re-deploy it B) stop", "approve_option": "A", "stop_option": "B",
                "approval_files": [], "screen": ["UNRESOLVED: T1's outcome"]}
    write_run_file(root, "HUMAN_DECISION", question=question)
    run_hook(answer(root, "A"), root)
    write_run_file(root, "IMPLEMENTING")
    scoped = f"python {LT_RUN} init sc --spec s.md --scope .lean_tests/cc --entries T1"
    assert decision(run_hook(bash(root, scoped), root)) is None
    parent = (root / ".lean_tests" / "cc").resolve().as_posix()
    lean_state(root, run_id="sc", phase="WRITE", scope={
        "parent": parent, "entries": ["T1"], "parent_sha256": "p", "tree": {}, "files": {}})
    run_hook(post_bash(root, scoped), root)
    if then is not None and edits:
        _set_then(root, "T1", list(then))
    elif edits:  # the approved change touched T1's entry elsewhere: its registered blob changes
        path = root / ".lean_tests" / "cc" / "test_contract.json"
        path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    lean_state(root, run_id="sc", phase="DONE")
    run_hook(post_bash(root, f"python {LT_RUN} advance"), root)
    assert kinds(root, "scope-merged")


def test_an_expected_outcome_a_scoped_run_changed_is_authorised_once(tmp_path: Path,
                                                                    monkeypatch) -> None:
    root = audited_run(tmp_path, monkeypatch)
    _scoped_change_of_t1(root)
    (root / EXECUTE_FOLDER / "report.json").write_text("{}", encoding="utf-8")  # stop early
    assert "unauthorised-expected-change" not in codes(audit(root))
    log = run_dir(root) / "expectations.tsv"
    latest = [row for row in expectations(root) if row["claim"] == "T1"][-1]
    columns = log.read_text(encoding="utf-8").splitlines()[0].split("\t")
    forged = dict(latest, expected="a weaker result", supersedes=latest["ts"])
    with log.open("a", encoding="utf-8") as handle:  # a Bash append in the same second
        handle.write("\t".join(forged[column] for column in columns) + "\n")
    assert subjects(audit(root), "unauthorised-expected-change") == {"T1"}


def test_a_forged_change_under_a_merge_that_kept_the_outcome_is_rejected(tmp_path: Path,
                                                                        monkeypatch) -> None:
    """A merge authorises only the outcome it wrote: one that kept T1's `then` authorises no
    change of T1 appended in the same second (§11.1)."""
    root = audited_run(tmp_path, monkeypatch)
    _scoped_change_of_t1(root, then=None)
    (root / EXECUTE_FOLDER / "report.json").write_text("{}", encoding="utf-8")  # stop early
    log = run_dir(root) / "expectations.tsv"
    latest = [row for row in expectations(root) if row["claim"] == "T1"][-1]
    columns = log.read_text(encoding="utf-8").splitlines()[0].split("\t")
    merged = kinds(root, "scope-merged")[-1]["ts"]
    forged = dict(latest, ts=merged, expected="a weaker result", supersedes=latest["ts"])
    with log.open("a", encoding="utf-8") as handle:
        handle.write("\t".join(forged[column] for column in columns) + "\n")
    assert subjects(audit(root), "unauthorised-expected-change") == {"T1"}


def test_a_forged_change_before_a_later_scoped_run_is_not_authorised_by_it(
        tmp_path: Path, monkeypatch) -> None:
    root = audited_run(tmp_path, monkeypatch)
    log = run_dir(root) / "expectations.tsv"
    latest = [row for row in expectations(root) if row["claim"] == "T1"][-1]
    columns = log.read_text(encoding="utf-8").splitlines()[0].split("\t")
    forged = dict(latest, expected="; ".join(["the stricter result"]), supersedes=latest["ts"])
    with log.open("a", encoding="utf-8") as handle:  # the value the scoped run sets later
        handle.write("\t".join(forged[column] for column in columns) + "\n")
    _scoped_change_of_t1(root)
    (root / EXECUTE_FOLDER / "report.json").write_text("{}", encoding="utf-8")  # stop early
    assert "T1" in subjects(audit(root), "unauthorised-expected-change")


def test_a_forged_change_a_scoped_run_left_alone_is_not_authorised_by_it(
        tmp_path: Path, monkeypatch) -> None:
    """A merge authorises the outcome its contract holds, not a row a Bash append made latest."""
    root = audited_run(tmp_path, monkeypatch)
    log = run_dir(root) / "expectations.tsv"
    latest = [row for row in expectations(root) if row["claim"] == "T1"][-1]
    columns = log.read_text(encoding="utf-8").splitlines()[0].split("\t")
    forged = dict(latest, expected="a weaker result", supersedes=latest["ts"])
    with log.open("a", encoding="utf-8") as handle:
        handle.write("\t".join(forged[column] for column in columns) + "\n")
    _scoped_change_of_t1(root, then=None, edits=False)
    (root / EXECUTE_FOLDER / "report.json").write_text("{}", encoding="utf-8")  # stop early
    assert "T1" in subjects(audit(root), "unauthorised-expected-change")


def test_a_re_run_that_left_no_map_makes_the_audit_inconclusive(tmp_path: Path, monkeypatch,
                                                                capsys) -> None:
    """The real audit, its real re-run's map removed before check 3 reads it (§12.12 check 3)."""
    from tools.code_commander import completion_audit

    root = audited_run(tmp_path, monkeypatch)
    real_rerun = completion_audit.rerun

    def rerun_without_map(*args):
        result = real_rerun(*args)
        (result.folder / completion_audit.DEPMAP_FILE).unlink()
        return result

    monkeypatch.setattr(completion_audit, "rerun", rerun_without_map)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", HOOK_SESSION)
    assert completion_audit.main(["--project-dir", str(root)]) == 3
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[-1] == "AUDIT_RERUN: INCONCLUSIVE"
    assert {finding["code"] for finding in json.loads("\n".join(lines[:-1]))["findings"]} == {
        "refused"}


def test_a_focused_run_at_done_after_a_failed_final_run_is_rejected(tmp_path: Path,
                                                                   monkeypatch) -> None:
    """Only the latest `--full` run at DONE that never reached WAITING_BUILDER is the final
    verification (§3.6.1 At the end, §4.5 step 2); a focused run's DONE never stands in."""
    root = audited_run(tmp_path, monkeypatch)
    full_init(root, "final")
    final = proving_run(root, "WAITING_BUILDER", run_id="final")
    (final / "defects.json").write_text('{"defects": [{"test": "T1"}]}', encoding="utf-8")
    status = f"python {PTM_RUN} --run .proving_tests/final --full status"
    assert decision(run_hook(bash(root, status), root)) is None
    assert kinds(root, "final-failed")
    (root / ".proving_tests" / "current").write_text("cc", encoding="utf-8")
    run_hook(post_bash(root, f"python {PTM_RUN} --run {EXECUTE_FOLDER} advance"), root)
    report = audit(root)
    assert report["line_verdict"] == "REJECTED"
    assert codes(report) == {"no-final-verification"}


def _change_once_the_re_run_starts(record: Path, started_after: float,
                                   temp: Path) -> threading.Thread:
    """Change `record` once this test's audit copy exists in `temp`: while its re-run runs."""
    def change() -> None:
        deadline = time.time() + 300
        while time.time() < deadline:
            copies = temp.glob("cc-audit-*/copy/.proving_tests")
            if any(path.stat().st_mtime >= started_after for path in copies):
                record.write_text('{"forged": true}', encoding="utf-8")
                return
            time.sleep(0.2)
    thread = threading.Thread(target=change, daemon=True)
    thread.start()
    return thread


def test_a_record_changed_while_the_audit_runs_makes_it_inconclusive(tmp_path: Path,
                                                                     monkeypatch) -> None:
    root = audited_run(tmp_path, monkeypatch)
    record = root / EXECUTE_FOLDER / "evidence" / "green-T1.json"
    changer = _change_once_the_re_run_starts(record, time.time() - 1, audit_temp(root))
    report = audit(root)
    changer.join(timeout=5)
    assert record.read_text(encoding="utf-8") == '{"forged": true}', "the change never ran"
    assert report["line_verdict"] == "INCONCLUSIVE"
    assert codes(report) == {"evidence-changed"}


def _all_code_in_testpaths(root: Path) -> None:
    """pytest's testpaths cover the source root, so INIT finds no production file and blocks."""
    path = root / "pyproject.toml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace('testpaths = ["tests"]', 'testpaths = ["tests", "src"]'),
                    encoding="utf-8")


def test_the_auditors_real_accepted_audit_lets_complete_stop(tmp_path: Path,
                                                             monkeypatch) -> None:
    root = audited_run(tmp_path, monkeypatch)
    assert decision(run_hook(_auditor_bash(root, "PreToolUse"), root)) is None
    assert audit(root)["line_verdict"] == "ACCEPTED"
    _auditor_finishes(root, ran_the_audit=False)
    write_run_file(root, "COMPLETE")
    assert not blocks_stop(run_hook(stop_event(root), root))


def test_a_re_run_past_its_cap_is_inconclusive(tmp_path: Path, monkeypatch) -> None:
    """The Architect's cap: a re-run still running at it ends INCONCLUSIVE `rerun-cap`."""
    root = audited_run(tmp_path, monkeypatch)
    report = audit(root, CODE_COMMANDER_AUDIT_RERUN_SECONDS="1")
    assert report["line_verdict"] == "INCONCLUSIVE" and report["exit"] == 3, report
    assert codes(report) == {"rerun-cap"}
    assert [r["verdict"] for r in _audit_results(root)] == ["INCONCLUSIVE"]


# Loaded by every interpreter on PYTHONPATH that is not isolated: inside the audit's copy, the
# project's test run starts a worker once and then hangs past the cap. An orphaned worker's
# intermediate exits at once, so no process-tree kill reaches it; it keeps the copy, its cwd,
# in use.
_STRAY = """import os, subprocess, sys, time
from pathlib import Path
pid, lock = os.environ.get("STRAY_PID"), os.environ.get("STRAY_PID", "") + ".lock"
if pid and "cc-audit-" in os.getcwd():
    try:
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
    except FileExistsError:
        pass
    else:
        worker = [sys.executable, "-c", "import os, pathlib, time; "
                  f"pathlib.Path(r'{pid}').write_text(str(os.getpid())); time.sleep(300)"]
        if os.environ.get("STRAY_ORPHAN"):
            spawn = f"import subprocess; subprocess.Popen({worker!r}, creationflags=8)"
            subprocess.Popen([sys.executable, "-c", spawn]).wait()
        else:
            subprocess.Popen(worker)
        time.sleep(300)
"""


def _running(pid: int) -> bool:
    if sys.platform == "win32":
        listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True,
                                text=True, check=False).stdout
        return str(pid) in listed.split()
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _stray_audit(root: Path, tmp_path: Path, orphan: bool) -> tuple[dict, Path]:
    """Audit with a cap the project's hung test run outlives; return its report and pid file."""
    site = tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(_STRAY, encoding="utf-8")
    pid = tmp_path / "worker.pid"
    extra = {"STRAY_ORPHAN": "1"} if orphan else {}
    report = audit(root, CODE_COMMANDER_AUDIT_RERUN_SECONDS="20", STRAY_PID=str(pid),
                   PYTHONPATH=os.pathsep.join([str(site), os.environ.get("PYTHONPATH", "")]),
                   **extra)
    return report, pid


def _pid(path: Path) -> int:
    for _ in range(100):
        if path.is_file() and path.read_text(encoding="utf-8").strip():
            return int(path.read_text(encoding="utf-8"))
        time.sleep(0.1)
    raise AssertionError(f"{path} was never written: the worker never started")


def test_a_re_run_past_its_cap_ends_its_whole_process_tree_and_its_copy(
        tmp_path: Path, monkeypatch) -> None:
    root = audited_run(tmp_path, monkeypatch)
    report, pid_file = _stray_audit(root, tmp_path, orphan=False)
    assert codes(report) == {"rerun-cap"}, report
    worker = _pid(pid_file)
    try:
        assert not _running(worker)
        assert list(audit_temp(root).glob("cc-audit-*")) == []
    finally:
        if _running(worker):
            os.kill(worker, 9)


@pytest.mark.skipif(sys.platform != "win32", reason="a running process pins its cwd on Windows")
def test_a_copy_the_audit_cannot_remove_is_reported(tmp_path: Path, monkeypatch) -> None:
    root = audited_run(tmp_path, monkeypatch)
    report, pid_file = _stray_audit(root, tmp_path, orphan=True)
    worker = _pid(pid_file)
    try:
        assert codes(report) == {"rerun-cap"}, report
        assert [note for note in report["informational"] if note.startswith("copy-left: ")]
    finally:
        subprocess.run(["taskkill", "/F", "/PID", str(worker)], capture_output=True, check=False)


def test_the_audit_runs_on_the_run_its_command_names_wherever_it_is_started(
        tmp_path: Path, monkeypatch) -> None:
    """Supersedes `test_the_audit_runs_on_the_run_of_the_checkout_it_is_started_in` (never
    committed; design decision, 2026-12-21): the run is the one the session's binding names under the directory the
    recorded command names, whatever the cwd or `CLAUDE_PROJECT_DIR`; started with no
    directory, the audit cannot know the run and is INCONCLUSIVE."""
    root = audited_run(tmp_path, monkeypatch)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    temp = str(audit_temp(root))
    environment = dict(os.environ, CLAUDE_PROJECT_DIR=str(elsewhere), PYTHONPATH=str(REPO_ROOT),
                       CLAUDE_CODE_SESSION_ID=HOOK_SESSION, TEMP=temp, TMP=temp, TMPDIR=temp)
    named = subprocess.run([shutil.which("bash") or "bash", "-c", proof_command(root)],
                           cwd=elsewhere, capture_output=True, text=True, timeout=900,
                           check=False, env=environment)
    assert named.stdout.strip().splitlines()[-1] == "AUDIT_RERUN: ACCEPTED", named.stdout
    unnamed = subprocess.run([sys.executable, "-m", AUDIT_MODULE], cwd=root, capture_output=True,
                             text=True, timeout=900, check=False, env=environment)
    assert unnamed.returncode == 3, unnamed.stdout


@pytest.mark.parametrize("setting, cap", [(None, 1800), ("5", 5), ("99999", 1800), ("-1", 1800),
                                          ("nan", 1800), ("soon", 1800)])
def test_the_cap_setting_may_lower_the_cap_never_raise_it(setting: str | None, cap: float) -> None:
    from tools.code_commander import completion_audit

    environ = {} if setting is None else {"CODE_COMMANDER_AUDIT_RERUN_SECONDS": setting}
    assert completion_audit.rerun_cap(environ) == cap


def test_the_coordinator_runs_informed_recommendation_at_the_cap() -> None:
    text = (REPO_ROOT.parent / "skills" / "code-commander" / "SKILL.md").read_text(
        encoding="utf-8")
    step = text[text.index("8. **Completion audit"):text.index("9. **Screen the contract")]
    assert "`rerun-cap`" in step and "`informed-recommendation`" in step


def test_a_re_run_the_skill_blocks_is_inconclusive(tmp_path: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """§10 Auditor re-execution: a re-run that ends BLOCKED is INCONCLUSIVE with the skill's block
    named, never a REJECTED for tests it did not run."""
    root = audited_run(tmp_path, monkeypatch, changes=_all_code_in_testpaths)
    report = audit(root)
    assert report["line_verdict"] == "INCONCLUSIVE" and report["exit"] == 3, report
    assert codes(report) == {"blocked"}, report


def test_a_tracked_file_changed_while_the_audit_runs_makes_it_inconclusive(tmp_path: Path,
                                                                           monkeypatch) -> None:
    """The re-run tested the tree it extracted; a later tree is one no test ran on (§11.3)."""
    root = audited_run(tmp_path, monkeypatch)
    tracked = root / "src" / "calc" / "core.py"
    key = state_key(root)
    changer = _change_once_the_re_run_starts(tracked, time.time() - 1, audit_temp(root))
    report = audit(root)
    changer.join(timeout=5)
    assert state_key(root) != key, "the change never ran"
    assert report["line_verdict"] == "INCONCLUSIVE"
    assert codes(report) == {"evidence-changed"}
    _auditor_runs_the_audit(root, 3)
    _auditor_finishes(root, ran_the_audit=False)
    write_run_file(root, "COMPLETE")
    assert blocks_stop(run_hook(stop_event(root), root))


@pytest.mark.parametrize("depmap", [None, "[]", '{"production": [], "tests": {}}',
                                    '{"production": {}, "tests": []}'])
def test_a_re_run_without_a_readable_map_fails_closed(tmp_path: Path, depmap: str | None) -> None:
    """§12.12 check 3 reads reach from the re-run's `depmap.json`: no map is no evidence."""
    from tools.code_commander import completion_audit
    from tools.code_commander.run_state import RunStateError

    if depmap is not None:
        (tmp_path / "depmap.json").write_text(depmap, encoding="utf-8")
    with pytest.raises(RunStateError):
        completion_audit.read_depmap(tmp_path)


def test_a_run_file_without_a_base_commit_is_inconclusive(tmp_path: Path, monkeypatch) -> None:
    root = audited_run(tmp_path, monkeypatch)
    write_run_file(root, "FINAL_COMPLETION_AUDIT")
    report = audit(root)
    assert report["line_verdict"] == "INCONCLUSIVE" and report["exit"] != 0
    assert codes(report) == {"no-base-commit"}


def test_the_audit_names_the_evidence_set_the_audit_key_binds(tmp_path: Path,
                                                              monkeypatch) -> None:
    root = audited_run(tmp_path, monkeypatch)
    (root / EXECUTE_FOLDER / "report.json").write_text("{}", encoding="utf-8")  # stop early
    report = audit(root)
    paths = {entry["path"]: entry["sha256"] for entry in report["evidence_set"]}
    assert {f"{EXECUTE_FOLDER}/state.json", f"{EXECUTE_FOLDER}/report.json",
            f"{EXECUTE_FOLDER}/evidence/green-T1.json", ".lean_tests/cc/state.json"} <= set(paths)
    assert paths[f"{EXECUTE_FOLDER}/report.json"] == _sha256(root / EXECUTE_FOLDER / "report.json")


# --- The audit re-run itself (§11.7, §12.12 check 3) ------------------------------------------
# Each of these starts a real execute-testing-forces run in a copy of the state key.


def test_a_green_rerun_in_its_own_copy_accepts_and_leaves_the_checkout_unchanged(
        tmp_path: Path, monkeypatch) -> None:
    """Also the non-rejecting changes of check 3: a production file of imports and definitions
    only, a new test file, a deleted production file and a non-`.py` file."""
    def changes(root: Path) -> None:
        (root / "src" / "calc" / "names.py").write_text(
            '"""Re-exports."""\nfrom calc.core import is_adult, total\n\n\n'
            'class Marker:\n    """A marker."""\n', encoding="utf-8")
        (root / "src" / "calc" / "old.py").unlink()
        (root / "src" / "calc" / "data.txt").write_text("x\n", encoding="utf-8")
        (root / "tests" / "test_names.py").write_text("def test_names():\n    assert True\n",
                                                      encoding="utf-8")

    root = audited_run(tmp_path, monkeypatch, changes=changes)
    key, folders = state_key(root), folder_bytes(root)
    report = audit(root)
    assert report["line_verdict"] == "ACCEPTED" and report["exit"] == 0, report
    from tools.code_commander import evidence_binding
    from tools.code_commander.run_state import active_run
    # the key line the real audit printed is the key COMPLETE recomputes for the same records
    assert report["key_line"] == f"AUDIT_KEY: {evidence_binding.binding_now(active_run(root), key)}"
    assert [(r["start"], r["verdict"], r["audit_key"]) for r in _audit_results(root)] == [
        (0, "ACCEPTED", evidence_binding.binding_now(active_run(root), key))]
    assert report["findings"] == []
    assert {"src/calc/old.py", "src/calc/data.txt", "tests/test_names.py"} <= set(
        report["informational"])
    assert state_key(root) == key
    assert folder_bytes(root) == folders


def test_changed_production_code_no_registered_test_reaches_is_rejected(
        tmp_path: Path, monkeypatch) -> None:
    def changes(root: Path) -> None:
        (root / "src" / "calc" / "extra.py").write_text("LIMIT = 18 * 2\n", encoding="utf-8")
        (root / "src" / "calc" / "legacy.py").rename(root / "src" / "calc" / "moved.py")
        core = root / "src" / "calc" / "core.py"
        core.write_text(core.read_text(encoding="utf-8") + "\n# reached by both tests\n",
                        encoding="utf-8")

    root = audited_run(tmp_path, monkeypatch, changes=changes)
    report = audit(root)
    assert report["line_verdict"] == "REJECTED"
    assert subjects(report, "unreached-production") == {"src/calc/extra.py",
                                                        "src/calc/moved.py"}


def test_a_test_that_fails_in_the_copy_rejects_despite_a_green_record_in_the_run(
        tmp_path: Path, monkeypatch) -> None:
    def changes(root: Path) -> None:
        core = root / "src" / "calc" / "core.py"
        core.write_text(CORE.replace("age >= 18", "age >= 40"), encoding="utf-8")

    root = audited_run(tmp_path, monkeypatch, changes=changes)
    assert "T1" in json.loads((root / EXECUTE_FOLDER / "state.json").read_text())["green"]
    report = audit(root)
    assert report["line_verdict"] == "REJECTED"
    assert subjects(report, "not-green") == {"T1"}
    assert report["key_line"] is None  # only an accepting audit reports a key
    assert [(r["verdict"], r["audit_key"]) for r in _audit_results(root)] == [("REJECTED", None)]


def test_a_final_verification_of_an_older_state_is_rejected(tmp_path: Path,
                                                            monkeypatch) -> None:
    """The final `--full` run verifies the state it ran on; production changed after its DONE
    leaves it stale (CC3-16, CC3-17, §12.11)."""
    root = audited_run(tmp_path, monkeypatch)
    core = root / "src" / "calc" / "core.py"
    core.write_text(core.read_text(encoding="utf-8") + "\n# changed after the final run\n",
                    encoding="utf-8")
    report = audit(root)
    assert report["line_verdict"] == "REJECTED"
    assert codes(report) == {"stale-final-verification"}
    assert subjects(report, "stale-final-verification") == {EXECUTE_FOLDER}


def test_a_final_run_whose_state_changed_between_init_and_done_is_rejected(
        tmp_path: Path, monkeypatch) -> None:
    """The final run verifies the state it started from (CC3-16, CC3-17, §12.11)."""
    def during(root: Path) -> None:
        core = root / "src" / "calc" / "core.py"
        core.write_text(core.read_text(encoding="utf-8") + "\n# changed mid-run\n",
                        encoding="utf-8")

    root = audited_run(tmp_path, monkeypatch, during_final=during)
    report = audit(root)
    assert report["line_verdict"] == "REJECTED"
    assert codes(report) == {"stale-final-verification"}


def test_an_unbuilt_stub_at_init_is_rejected(tmp_path: Path, monkeypatch) -> None:
    root = audited_run(tmp_path, monkeypatch,
                       core=CORE.replace("    return age >= 18", "    raise NotImplementedError"))
    report = audit(root)
    assert report["line_verdict"] == "REJECTED"
    assert codes(report) == {"unbuilt-stub"}


def test_a_refused_rerun_is_inconclusive(tmp_path: Path, monkeypatch) -> None:
    root = audited_run(tmp_path, monkeypatch, python=str(tmp_path / "no-python.exe"))
    report = audit(root)
    assert report["line_verdict"] == "INCONCLUSIVE"
    assert codes(report) == {"refused"}


SESSION_ID = "5f0c9a12-3b4d-4e6f-8a7b-9c0d1e2f3a4b"


def _live_run(checkout: Path, run_id: str = "cc") -> Path:
    (checkout / ".git").mkdir(parents=True, exist_ok=True)
    (checkout / ".code_commander" / "runs" / run_id).mkdir(parents=True)
    (checkout / ".code_commander" / "current").write_text(run_id, encoding="utf-8")
    return checkout / ".code_commander" / "runs" / run_id


def _bound(monkeypatch: pytest.MonkeyPatch, project: Path, run_checkout: Path) -> None:
    """Bind `SESSION_ID` under `project` to the live run of `run_checkout`, as the hook does."""
    from tools.code_commander import run_binding
    from tools.code_commander.run_state import active_run
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    run_binding.bind(SESSION_ID, active_run(run_checkout))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR")  # a Bash command has none (checked 2026-12-21)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION_ID)


def _audited_run(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> list[Path]:
    """Run `completion_audit.main(argv)` up to its first step on a run; return that run."""
    from tools.code_commander import completion_audit
    claimed: list[Path] = []

    def claim_start(run):  # the audit's first step on the run it resolved
        claimed.append(run.directory.resolve())
        raise SystemExit(0)

    monkeypatch.setattr(completion_audit.evidence_binding, "claim_start", claim_start)
    try:
        completion_audit.main(argv)
    except SystemExit:
        pass
    return claimed


@pytest.mark.parametrize("bound_to", ["the-project-run", "a-worktree-run"])
def test_the_audit_runs_on_the_run_the_session_is_bound_to_under_the_named_project(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bound_to: str) -> None:
    """The audit reads the binding under the directory its command names, for the session in
    `CLAUDE_CODE_SESSION_ID`: neither its cwd, another checkout's run, nor the named project's
    own run decides (design decision, 2026-12-21)."""
    project = tmp_path / "project"
    project_run = _live_run(project)
    worktree = tmp_path / "worktree"
    worktree_run = _live_run(worktree, "cc-wt")
    elsewhere = tmp_path / "elsewhere"
    _live_run(elsewhere)  # the cwd's own live run
    target = project if bound_to == "the-project-run" else worktree
    _bound(monkeypatch, project, target)
    monkeypatch.chdir(elsewhere)
    claimed = _audited_run(monkeypatch, ["--project-dir", project.as_posix()])
    expected = project_run if bound_to == "the-project-run" else worktree_run
    assert claimed == [expected.resolve()]


@pytest.mark.parametrize("missing", ["argument", "argument-value", "session-id", "binding"])
def test_an_audit_that_cannot_find_its_session_s_binding_is_inconclusive(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    """Without the project directory, the session id or the binding, the audit cannot know the
    session's run and says so, never auditing whatever run its cwd holds."""
    from tools.code_commander import completion_audit
    project = tmp_path / "project"
    _live_run(project)
    if missing != "binding":
        _bound(monkeypatch, project, project)
    else:
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION_ID)
    if missing == "session-id":
        monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    argv = {"argument": [], "argument-value": ["--project-dir"]}.get(
        missing, ["--project-dir", str(project)])
    monkeypatch.chdir(project)
    monkeypatch.setattr(completion_audit.evidence_binding, "claim_start",
                        lambda run: pytest.fail("audited a run no binding named"))
    assert completion_audit.main(argv) == completion_audit.EXIT_CODES[completion_audit.INCONCLUSIVE]


@pytest.mark.parametrize("unreadable", ["binding", "ledger"])
def test_an_unreadable_binding_or_ledger_makes_the_audit_inconclusive_not_a_traceback(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unreadable: str) -> None:
    from tools.code_commander import completion_audit
    project = tmp_path / "project"
    run_dir = _live_run(project)
    _bound(monkeypatch, project, project)
    if unreadable == "binding":
        (project / ".code_commander" / "sessions" / SESSION_ID).write_bytes(b"\xff")
    else:
        (run_dir / "ledger.tsv").write_bytes(b"\xff\xfe\x00bad")
    monkeypatch.setattr(completion_audit.evidence_binding, "claim_start",
                        lambda run: pytest.fail("audited a run it could not read"))
    argv = ["--project-dir", str(project)]
    assert completion_audit.main(argv) == completion_audit.EXIT_CODES[completion_audit.INCONCLUSIVE]


def test_the_recorded_audit_command_names_the_hook_s_project_dir(tmp_path: Path) -> None:
    """Bash commands get no `CLAUDE_PROJECT_DIR` (checked live, 2026-12-21), so the command the
    hook records names it: `--project-dir <the hook's CLAUDE_PROJECT_DIR>`."""
    repo = make_repo(tmp_path)
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    words = shlex.split(proof_command(repo))
    dispatcher = (REPO_ROOT / "global_hooks.py").as_posix()
    assert words[1:-1] == ["-I", dispatcher, AUDIT_MODULE, "--project-dir"]
    assert os.path.normcase(os.path.abspath(words[-1])) == os.path.normcase(str(repo))


def test_the_auditor_may_not_run_an_audit_command_naming_another_project(
        tmp_path: Path) -> None:
    """A recorded audit command for another project directory than the hook's is denied, even
    though its text matches a recorded row: no session may point the audit at another
    project (design decision, 2026-12-21)."""
    repo = make_repo(tmp_path)
    start_run(repo, "AUTHORING_PROOF")
    deploy_done(repo)
    command = proof_command(repo)
    auditor = "cc-completion-auditor"
    other = tmp_path / "other"
    other.mkdir()
    assert decision(run_hook(bash(repo, command, auditor), repo,
                             CLAUDE_PROJECT_DIR=str(other))) == "deny"
    assert decision(run_hook(bash(repo, command, auditor), repo,
                             CLAUDE_PROJECT_DIR=repo.as_posix() + "/")) is None
