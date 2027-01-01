"""The completion audit of a testing-skills run: its re-run and its checks.

INTENT: Give the fresh completion auditor of a testing-skills run one recorded proof command, the
    audit re-run, that re-derives the run's behavioural evidence instead of trusting the run's
    git-ignored skill folders: every registered test rerun in a new `execute-testing-forces` run
    inside a `git archive` copy of the state key, the registered files and the mutation report
    checked against what the hooks recorded, and changed production code that no registered test
    reaches rejected.
OWNS: The audit re-run (the command `run_state.audit_rerun_command` records), its 30-minute cap and
    its report; check 3 of §12.12 (changed production files, the imports-and-definitions exemption,
    reach in `depmap.json`); the audit's comparisons of blob ids, expected outcomes and the
    `report.json` digest.
INPUTS: The run the session in `CLAUDE_CODE_SESSION_ID` is bound to under the directory the
    command's `--project-dir` names (`run_binding`; Bash commands get no `CLAUDE_PROJECT_DIR`,
    checked live 2026-12-21), else INCONCLUSIVE: the run
    file's `base_commit`, the expectation log, the ledger rows `deploy-done`, `scope-start`,
    `scope-merged` and `report-digest`, the final verification (`stop_routes`), and the skill run
    folders they name; the copy's own `ptm_run.py`, else the installed one. `CODE_COMMANDER_AUDIT_RERUN_SECONDS`, which may
    lower the cap, never raise it.
OUTPUTS: On stdout the audit report as JSON (verdict, findings `{code, subject}`, informational
    changed files, evidence set), then, when ACCEPTED, `AUDIT_KEY: <the audit key of the state and
    records it verified>`, then the line `AUDIT_RERUN: <verdict>`; its result file
    (`evidence_binding.write_audit_result`: verdict, the key when ACCEPTED, the `audit-start` count
    it followed); exit 0 ACCEPTED, 1 REJECTED, 3 INCONCLUSIVE.
INVARIANTS: Writes nothing in the checkout but its result file in the git-ignored run folder: the
    re-run's folder is inside the copy, and the copy is removed. Reuses no record of the run's skill
    runs. Mutation is never rerun. A verdict is REJECTED if any check rejects, else INCONCLUSIVE if
    any is inconclusive, else ACCEPTED; a check that rejects or cannot run before the re-run ends
    the audit without it. A state key or evidence records that change while it runs, or a re-run
    without a readable `depmap.json`, make it INCONCLUSIVE. A re-run still running at its cap is
    stopped with every process it started (`audit_copy`), and INCONCLUSIVE (`rerun-cap`); a copy
    that cannot be removed is reported (`copy-left`); a skill command that blocks the run ends it
    INCONCLUSIVE (`blocked`).
ASSUMES: A subagent's Bash command carries its parent session's `CLAUDE_CODE_SESSION_ID`, the
    id the hook binds (a subagent's events carry it): observed live 2026-12-21 in a subagent's
    Bash, equal to its parent's id; the reference says only "the current session ID". The
    skills' run-folder shapes (`skill_runs`), `ptm_run.py`'s CLI and phases
    (`init`, `advance`; INIT, BASELINE, MUTATION, DIAGNOSIS, WAITING_BUILDER, BLOCKED) and its
    `depmap.json` (`production` {path: sha}, `tests` {id: {lines: {path: [lines]} | None}}), as of
    2026-12-20. The interpreter that runs the project's tests is the one the final verification
    recorded at its `init` (`state.python`).
EXCLUDES: The auditor's judgement checks 1, 2, 4-6 of §12.12 (cc-completion-auditor); recording
    verdicts and gating COMPLETE (`claude_hook`); writing the expectation rows (`skill_records`);
    the fallback's map commands; which `--full` run is the final verification (`stop_routes`);
    the evidence set, audit key and verdict binding (`evidence_binding`).
DEPENDS_ON: git (`diff`, `hash-object` through `run_state`); `audit_copy` (the copy, the
    cap's process-tree end), `run_binding.bound_run` (the session's run),
    `run_state`, `evidence_binding`, `skill_records`, `skill_runs`, `stop_routes`.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §3.6.1 "Evidence" and "At the end" (the final
    verification), §3.6.2 (the rows' proof command), §11.1 (blob and expected-outcome rejections),
    §11.2 (base commit), §11.3 (records changed under the audit), §11.7 (the audit re-run, the
    report digest), §12.12 check 3 (the imports-and-definitions exemption is derived, not ruled);
    CC3-22, CC3-35, CC3-36; the 30-minute cap is the Architect's ruling (b), 2026-12-20, not yet in
    the contract.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from tools.code_commander import (
    audit_copy,
    evidence_binding,
    skill_records,
    skill_runs,
    stop_routes,
)
from tools.code_commander.run_binding import BindingError, bound_run
from tools.code_commander.run_state import (
    ACCEPTED,
    AUDIT_PROJECT_FLAG,
    AUDIT_VERDICT_PREFIX,
    ActiveRun,
    RunStateError,
    audit_project_argument,
    base_commit,
    blob_id,
    expectation_rows,
    rows_of_kind,
    shipped_file,
    state_key,
)

REJECTED = "REJECTED"
INCONCLUSIVE = "INCONCLUSIVE"
EXIT_CODES = {ACCEPTED: 0, REJECTED: 1, INCONCLUSIVE: 3}
VERDICT_PREFIX = AUDIT_VERDICT_PREFIX
AUDIT_RUN_ID = "cc-audit"
EXECUTE_CLI = Path(".claude/skills/execute-testing-forces/scripts/ptm_run.py")
EXECUTE_ROOT = Path(".proving_tests")
DEPMAP_FILE = "depmap.json"
# `advance` steps the re-run may take from INIT to past BASELINE; the skill refuses an INIT it
# cannot measure a bounded number of times, so this only stops a skill that never settles.
MAX_ADVANCES = 12
RERUN_CAP_SECONDS = 1800  # the Architect's cap on one audit re-run (ruling (b))
RERUN_CAP_SETTING = "CODE_COMMANDER_AUDIT_RERUN_SECONDS"  # may lower the cap, never raise it
RERUN_CAP = "rerun-cap"
# git diff --name-status letters of a file that exists at the state key (a rename or copy names
# its destination last); D is a deletion and never a changed production file.
PRESENT_STATUSES = frozenset("AMRCT")
# Statements that only bind names, which coverage marks run at import (derived, not ruled).
DEFINITIONS = (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
               ast.Pass)
BLOCKED = "BLOCKED"  # the skill's phase for a blocked run (tf_loop.block)
FULL_RUN = "--full run"  # the subject of `no-final-verification`
# Finding codes and the verdict each forces.
REJECTING = frozenset({"blob-mismatch", "report-digest-missing", "report-digest-mismatch",
                       "unauthorised-expected-change", "unbuilt-stub", "not-green",
                       "unreached-production", "no-registered-contract", "no-final-verification",
                       "stale-final-verification"})
INCONCLUSIVE_CODES = frozenset({"no-base-commit", "not-testing-skills-run", "refused",
                                "blocked", "no-interpreter", "evidence-changed", RERUN_CAP})


@dataclass
class AuditReport:
    """What the audit re-run found: its findings, the changed files it lists, its evidence."""

    findings: list[dict[str, str]] = field(default_factory=list)
    informational: list[str] = field(default_factory=list)
    evidence_set: list[dict[str, str]] = field(default_factory=list)
    audit_key: str | None = None  # the key of the state and records it verified, when accepted

    def add(self, code: str, subject: str) -> None:
        self.findings.append({"code": code, "subject": subject})

    @property
    def verdict(self) -> str:
        found = {finding["code"] for finding in self.findings}
        if found & REJECTING:
            return REJECTED
        return INCONCLUSIVE if found else ACCEPTED

    def as_json(self) -> str:
        return json.dumps({"verdict": self.verdict, "findings": self.findings,
                           "informational": self.informational,
                           "evidence_set": self.evidence_set}, indent=1)


# --- Checks before the re-run (§11.1, §11.7) ----------------------------------------------------


def _hook_rows(run: ActiveRun) -> list[dict[str, str]]:
    return [row for row in expectation_rows(run) if row.get("kind") == "claim"
            and skill_runs.in_skill_folder(row.get("map_entry", ""))]


def _blobs(row: dict[str, str]) -> dict[str, str]:
    return dict(entry.split("=", 1) for entry in row.get("blobs", "").split(";") if "=" in entry)


def check_blobs(run: ActiveRun, report: AuditReport) -> None:
    """Reject each registered file whose blob differs from the latest row of any test that
    uses it: a step that changed one test's expected outcome without authority leaves that
    test's latest row at the contract's old blob (`skill_records.sync_expectations`)."""
    mismatched = set()
    for row in skill_records.deploy_rows(run).values():
        for path, recorded in _blobs(row).items():
            target = run.root / path
            if not target.is_file() or blob_id(run.root, target) != recorded:
                mismatched.add(path)
    for path in sorted(mismatched):
        report.add("blob-mismatch", path)


def check_expected_history(run: ActiveRun, report: AuditReport) -> None:
    """Reject a row that changes a test's expected outcome unless a scoped deploy run whose
    recorded entry list holds the test wrote it (§11.1): the hook appends a merge's rows, then
    its `scope-merged` row with each entry's registered outcome, so the authorising merge is
    the first one naming the test at or after the row, recorded that outcome, and has no later
    row of the test before it; each merge authorises at most one change per test."""
    merges = [(row.get("ts", ""), skill_records.merged_outcomes(row))
              for row in rows_of_kind(run, "scope-merged")]
    rows = _hook_rows(run)
    previous: dict[str, str] = {}
    for position, row in enumerate(rows):
        claim, expected = row.get("claim", ""), row.get("expected", "")
        if claim in previous and previous[claim] != expected and not _authorised(
                merges, rows[position + 1:], row):
            report.add("unauthorised-expected-change", claim)
        previous[claim] = expected


def _authorised(merges: list[tuple[str, dict[str, str]]], later: list[dict[str, str]],
                row: dict[str, str]) -> bool:
    """Return whether a merge wrote `row`: the first merge naming its test at or after it
    registered that very outcome, and no later row of the test comes before that merge."""
    claim, written = row.get("claim", ""), row.get("ts", "")
    merge = next(((ts, outcomes) for ts, outcomes in merges
                  if claim in outcomes and ts >= written), None)
    if merge is None or merge[1][claim] != skill_records.outcome_digest(row.get("expected", "")):
        return False
    return not any(other.get("claim") == claim and other.get("ts", "") <= merge[0]
                   for other in later)


def check_report_digest(run: ActiveRun, report: AuditReport, key: str) -> None:
    """Accept only the final verification's mutation report, at the digest the hook recorded
    at its DONE (§3.6.1 At the end, §11.7), and only for the state it ran on: a focused run's
    DONE never counts, and a state change after its `init` leaves it stale (CC3-16, CC3-17,
    §12.11)."""
    final = stop_routes.final_verification(run)
    if final is None:
        report.add("no-final-verification", FULL_RUN)
        return
    claim = skill_records.relative(run, final) or final.as_posix()
    digests = [row for row in rows_of_kind(run, "report-digest") if row.get("claim") == claim]
    if not digests:
        report.add("report-digest-missing", f"{claim}/{skill_runs.REPORT_FILE}")
    elif skill_runs.report_digest(final) != digests[-1].get("evidence"):
        report.add("report-digest-mismatch", f"{claim}/{skill_runs.REPORT_FILE}")
    elif {digests[-1].get("state_key"), _started_at(run, claim)} != {key}:
        report.add("stale-final-verification", claim)


def _started_at(run: ActiveRun, claim: str) -> str | None:
    """Return the state key the final run's `--full init` recorded (`stop_routes`)."""
    starts = [row for row in rows_of_kind(run, stop_routes.FULL_RUN_KIND)
              if row.get("claim") == claim]
    return starts[-1].get("state_key") if starts else None


def run_interpreter(run: ActiveRun) -> str | None:
    """Return the interpreter the final verification recorded at its `init`."""
    final = stop_routes.final_verification(run)
    python = skill_runs.state(final).get("python") if final is not None else None
    return str(python) if python else None


def pre_checks(run: ActiveRun, report: AuditReport, key: str) -> None:
    """The checks decided before any test runs."""
    if not evidence_binding.testing_skills_run(run):
        report.add("not-testing-skills-run", run.directory.name)
        return
    if skill_records.registered_contract(run) is None:
        report.add("no-registered-contract", "test_contract.json")
        return
    check_blobs(run, report)
    check_expected_history(run, report)
    check_report_digest(run, report, key)
    if base_commit(run) is None:
        report.add("no-base-commit", "run.json")
    if run_interpreter(run) is None and not report.findings:
        report.add("no-interpreter", "state.python")


# --- The re-run in a copy of the state key (§11.7) ----------------------------------------------


@dataclass(frozen=True)
class Rerun:
    """The end of the copy's execute run: its phase, green tests and run folder."""

    phase: str
    green: frozenset[str]
    folder: Path


def rerun_cap(environ: dict[str, str]) -> float:
    """Return the re-run's cap in seconds: the setting when it lowers the cap, else the cap."""
    try:
        seconds = float(environ.get(RERUN_CAP_SETTING, RERUN_CAP_SECONDS))
    except ValueError:
        return RERUN_CAP_SECONDS
    return seconds if 0 < seconds <= RERUN_CAP_SECONDS else RERUN_CAP_SECONDS


def execute_cli(copy: Path) -> Path:
    """Return the copy's own `ptm_run.py`, or the installed one for a project that holds none."""
    own = copy / EXECUTE_CLI
    return own if own.is_file() else shipped_file(*EXECUTE_CLI.parts[1:])


def _execute(copy: Path, deadline: float, *argv: str) -> int:
    """Run one skill command in the copy; once `deadline` has passed, end its whole process tree
    (the project's test runs and their workers too) and raise TimeoutExpired."""
    script = execute_cli(copy)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise subprocess.TimeoutExpired(str(script), 0)
    return audit_copy.run_until([sys.executable, "-I", str(script), *argv], copy,
                                dict(os.environ, CLAUDE_PROJECT_DIR=str(copy)), remaining)


def rerun(copy: Path, contract: Path, python: str, deadline: float) -> Rerun | None:
    """Start a new execute run in the copy and advance it through BASELINE, without mutation;
    None when the skill refused a command (`_refused`)."""
    if not execute_cli(copy).is_file():
        return None
    folder = copy / EXECUTE_ROOT / AUDIT_RUN_ID
    if _execute(copy, deadline, "init", AUDIT_RUN_ID, "--contract", str(contract), "--python",
                python):
        return _refused(folder)
    for _ in range(MAX_ADVANCES):
        if skill_runs.phase(folder) not in ("INIT", "BASELINE"):
            break
        if _execute(copy, deadline, "--run", str(folder), "advance"):
            return _refused(folder)
    state = skill_runs.state(folder)
    return Rerun(str(state.get("phase")), frozenset(skill_runs.green_tests(folder)), folder)


def _refused(folder: Path) -> Rerun | None:
    """The end of a re-run whose command exited non-zero: BLOCKED when the skill blocked the run
    (it exits 1 as it blocks; §10 Auditor re-execution), else None for a refusal."""
    return Rerun(BLOCKED, frozenset(), folder) if skill_runs.phase(folder) == BLOCKED else None


def judge_rerun(result: Rerun | None, registered: set[str], report: AuditReport) -> bool:
    """Record what the re-run's end means; return whether every registered test was green."""
    if result is None:
        report.add("refused", "ptm_run.py")
        return False
    if result.phase == "WAITING_BUILDER":
        report.add("unbuilt-stub", "init")
        return False
    if result.phase == BLOCKED:
        report.add("blocked", "ptm_run.py")
        return False
    not_green = sorted(registered - result.green)
    for test_id in not_green:
        report.add("not-green", test_id)
    if result.phase != "MUTATION" and not not_green:
        report.add("refused", f"phase {result.phase}")
    return result.phase == "MUTATION" and not not_green


# --- Check 3 of §12.12: changed production code no registered test reaches ----------------------


def changed_files(root: Path, base: str, key: str) -> list[tuple[bool, str]]:
    """Return each file changed between `base` and `key` with whether it is present at `key`
    (added or modified); a rename or copy is an addition of its destination."""
    result = subprocess.run(["git", "diff", "--name-status", "-z", base, key], cwd=root,
                            capture_output=True, check=False)
    if result.returncode != 0:
        raise RunStateError(f"git diff {base} {key} failed: {result.stderr.decode().strip()}")
    fields = result.stdout.decode("utf-8").split("\0")
    changed, index = [], 0
    while index < len(fields) - 1:
        status = fields[index]
        width = 2 if status[:1] in ("R", "C") else 1
        paths = fields[index + 1:index + 1 + width]
        changed.append((status[:1] in PRESENT_STATUSES, paths[-1]))
        index += 1 + width
    return changed


def _docstring(statement: ast.stmt) -> bool:
    return (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant)
            and isinstance(statement.value.value, str))


def _ellipsis(statement: ast.stmt) -> bool:
    return (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant)
            and statement.value.value is Ellipsis)


def has_executable_statement(source: str) -> bool:
    """Return whether a module has a statement other than imports, definitions, docstrings and
    placeholders (`pass`, `...`), at any depth; an unparsable file counts as executable."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return True
    for node in ast.walk(tree):
        if not isinstance(node, ast.stmt) or isinstance(node, DEFINITIONS):
            continue
        if _docstring(node) or _ellipsis(node):
            continue
        if isinstance(node, ast.AnnAssign) and node.value is None:
            continue
        return True
    return False


def read_depmap(folder: Path) -> dict:
    """Return the re-run's `depmap.json`; a missing or malformed map is no reach evidence, so it
    raises (INCONCLUSIVE) rather than let check 3 pass on an empty map (§12.12 check 3)."""
    path = folder / DEPMAP_FILE
    if not path.is_file():
        raise RunStateError(f"the audit re-run wrote no {DEPMAP_FILE}")
    depmap = json.loads(path.read_text(encoding="utf-8"))
    if not (isinstance(depmap, dict) and isinstance(depmap.get("production"), dict)
            and isinstance(depmap.get("tests"), dict)):
        raise RunStateError(f"the audit re-run's {DEPMAP_FILE} has no production and tests maps")
    return depmap


def reached(depmap: dict, path: str) -> bool:
    """Return whether any test of the re-run reached a line of `path`."""
    return any(isinstance(entry, dict) and isinstance(entry.get("lines"), dict)
               and entry["lines"].get(path) for entry in depmap["tests"].values())


def check_changed_production(copy: Path, changed: list[tuple[bool, str]], depmap: dict,
                             report: AuditReport) -> None:
    """Reject each changed production file with an executable statement no test reached; list
    every other changed file, a deleted one included, for the Architect's information (§12.12
    check 3)."""
    for present, path in changed:
        if not present or path not in depmap["production"] or not path.endswith(".py"):
            report.informational.append(path)
            continue
        source = (copy / path).read_text(encoding="utf-8", errors="replace")
        if has_executable_statement(source) and not reached(depmap, path):
            report.add("unreached-production", path)


# --- The audit ----------------------------------------------------------------------------------


def run_audit(run: ActiveRun, cap: float = RERUN_CAP_SECONDS) -> AuditReport:
    """Audit the run's testing-skills evidence at the state key it starts from; on acceptance,
    report the audit key of that state and the records it verified (CC3-35)."""
    deadline = time.monotonic() + cap
    key, folders = state_key(run.root), evidence_binding.folder_names(run)
    report = AuditReport(evidence_set=evidence_binding.evidence_set(run))
    pre_checks(run, report, key)
    if report.findings:
        return report
    base = base_commit(run)
    contract = skill_records.registered_contract(run)
    scratch = Path(tempfile.mkdtemp(prefix="cc-audit-"))
    try:
        copy = scratch / "copy"
        copy.mkdir()
        audit_copy.extract_state(run.root, key, copy)
        try:
            result = rerun(copy, contract.resolve(), run_interpreter(run), deadline)
        except subprocess.TimeoutExpired:  # past the cap: the coordinator checks for drift
            report.add(RERUN_CAP, f"{cap:g} seconds")
            return report
        if judge_rerun(result, skill_records.registered_tests(run), report):
            check_changed_production(copy, changed_files(run.root, base, key),
                                     read_depmap(result.folder), report)
    finally:
        left = audit_copy.remove(scratch)
        report.informational.extend([left] if left else [])
    if state_key(run.root) != key:  # the re-run tested the tree it extracted, not this one
        report.add("evidence-changed", "state key")
    if evidence_binding.evidence_set(run) != report.evidence_set:  # changed under the re-run
        report.add("evidence-changed", "evidence set")
    report.audit_key = evidence_binding.key_of(key, report.evidence_set, folders)
    return report


def session_run(arguments: list[str]) -> ActiveRun | None:
    """Return the live run the session running the audit is bound to under the project directory
    its command names (`run_state.audit_rerun_command`), or None, saying why."""
    project_dir = audit_project_argument(arguments)
    session_id = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if project_dir is None or not session_id:
        print(f"the audit needs {AUDIT_PROJECT_FLAG} <directory> and CLAUDE_CODE_SESSION_ID to "
              "find the session's run")
        return None
    try:
        run = bound_run(project_dir, session_id)
    except (BindingError, RunStateError, OSError, UnicodeDecodeError) as error:  # unreadable
        print(error)
        return None
    if run is None:
        print(f"no live Code Commander run is bound to session {session_id} under {project_dir}")
    return run


def main(arguments: list[str]) -> int:
    run = session_run(arguments)
    if run is None:
        return EXIT_CODES[INCONCLUSIVE]
    start = evidence_binding.claim_start(run)  # the audit-start this re-run follows, marked read
    try:
        report = run_audit(run, rerun_cap(os.environ))
    except (RunStateError, OSError, ValueError, tarfile.TarError,
            subprocess.TimeoutExpired) as error:  # any audit that cannot finish is inconclusive
        report = AuditReport()
        report.add("refused", str(error))
    evidence_binding.write_audit_result(run, start, report.verdict, report.audit_key)
    print(report.as_json())
    if report.verdict == ACCEPTED and report.audit_key:  # for the auditor; its result binds
        print(f"{evidence_binding.AUDIT_KEY_PREFIX}{report.audit_key}")
    print(f"{VERDICT_PREFIX}{report.verdict}")
    return EXIT_CODES[report.verdict]


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
