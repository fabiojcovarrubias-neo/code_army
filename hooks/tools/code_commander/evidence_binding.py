"""The binding of a testing-skills run's audit verdict to the evidence records it read.

INTENT: Make an ACCEPTED audit verdict of a testing-skills run stand only for the skill records an
    accepting audit re-run verified: the evidence set and its audit key, the start of each re-run
    the auditor runs, the result the audit process itself records, and whether a verdict still binds
    the records present now; and let the auditor see check 3's changed files through the one diff
    command it may run.
OWNS: Which runs the audit key binds (`testing_skills_run`); the evidence set and audit key (§11.3);
    the ledger row `audit-start` (the auditor's agent id) and when another auditor's start must
    wait (`busy_audit_start`); the audit process's result files in the run's `audit-results/`,
    its read markers in `audit-reads/`, and which result a verdict binds; the `audit key` field
    of a verdict row's evidence and its comparison at COMPLETE; the auditor's base-commit diff
    command, which shows check 3's changed files (§11.2, §12.12).
INPUTS: The auditor's allowed Bash call (`host_events.ToolCall`); the audit process's verdict and
    key; the active run: its ledger rows `deploy-init`, `deploy-done`, `scope-start`,
    `fallback-approval`, `audit-start` and those `stop_routes.final_verification` reads; the
    registered deploy folders (`skill_records`) and the final verification (`stop_routes`), each
    read for `state.json`, `report.json`, `test_contract.json` and `evidence/**`.
OUTPUTS: Ledger rows `audit-start` (hook-written) or the reason a start must wait; result files and
    read markers (written by the audit process); the evidence set, audit keys and binding
    suffixes.
INVARIANTS: An auditor's audit re-run starts only while every other auditor's latest start
    has been read by its process (or is older than the start-up window), so parallel partition
    audits never share a start ordinal. An empty evidence set has no audit key and binds
    nothing. A verdict binds only the key of the one ACCEPTED result that names its auditor's
    latest `audit-start` as the start it followed; no result, an unreadable one, two results for
    that start, a later start, or any stdout binds nothing, and nothing the hook recomputes
    after the audit exited is ever bound. The ledger stays hook-written (§11.2): the audit
    process writes only its own read marker and result file, and the hook denies every
    file-tool write there. Outside a testing-skills run the state key alone binds.
ASSUMES: The audit process reads its start (`claim_start`) after the hook appended the auditor's
    `audit-start` (PreToolUse runs before the tool), within the start-up window. Declared debt
    (§11.2, the ledger and the results are written only by hooks and the audit): the
    coordinator's own Bash is not gated, so it could append a ledger row or write a result
    file; pre-existing for every ledger row, recorded on the
    coordinator's direction (2026-12-20), not fixed now, no ledger id assigned.
EXCLUDES: Running the audit and its checks (`completion_audit`); recording verdicts and gating
    COMPLETE (`claude_hook`).
DEPENDS_ON: `host_events`, `run_state`, `skill_records`, `skill_runs`, `stop_routes`,
    `testing_run`.
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §3.6 (a run is a testing-skills run unless its
    fallback was approved) and §11.6 (which runs the audit key binds), §11.3 (evidence set, audit
    key), CC3-35.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

from tools.code_commander import skill_records, skill_runs, stop_routes, testing_run
from tools.code_commander.host_events import ToolCall
from tools.code_commander.run_state import (
    ACCEPTED,
    ActiveRun,
    append_ledger,
    audit_rerun_command,
    base_commit,
    ledger_locked,
    row_epoch,
    rows_of_kind,
    state_key,
)

EVIDENCE_DIR = "evidence"
# The files of a skill run folder a verdict reads besides its `evidence/` records (§11.3); the
# registered `test_contract.json` is read by the re-run's `init`.
RUN_RECORDS = ("state.json", skill_runs.REPORT_FILE, skill_runs.CONTRACT_FILE)
# The hook's row for each audit re-run the auditor starts; a result names the one it followed.
AUDIT_START_KIND = "audit-start"
# How long a start holds other auditors' starts while its process has not read its ordinal: the
# race is only that start-up window (CC3-35). A start never read past it (a refused or killed
# Bash call) frees the others; a process that reads later shares an ordinal and binds nothing.
AUDIT_START_WINDOW_SECONDS = 60
# The audit process's read markers, one per process that has read its start ordinal.
READS_DIR = "audit-reads"
# The audit process's own results, one file each: the ledger is written only by hooks (§11.2).
RESULTS_DIR = "audit-results"
# The line an accepting audit re-run prints just before its verdict, for the auditor to read.
AUDIT_KEY_PREFIX = "AUDIT_KEY: "
HEX_KEY = re.compile(r"[0-9a-f]{64}")
AUDIT_KEY_LABEL = "audit key"
AUDIT_KEY_FIELD = re.compile(rf"{AUDIT_KEY_LABEL} ([0-9a-f]{{64}})")
# What COMPLETE is compared with when the evidence set is empty: no recorded key equals it.
EMPTY_EVIDENCE = "empty evidence set"


def testing_skills_run(run: ActiveRun) -> bool:
    """Return whether the audit key binds the run: every run is a testing-skills run until the
    Architect approves the fallback (§3.6, §3.6.2, §11.6); `testing_run` owns that mode."""
    return not testing_run.fallback_approved(run)


def auditor_diff_commands(run: ActiveRun) -> set[str]:
    """Return the changed-files command a testing-skills run's auditor may run: from the run
    file's base commit to the current state key (§11.2, §11.7); none without a base commit."""
    base = base_commit(run)
    if base is None or not testing_skills_run(run):
        return set()
    return {f"git diff --name-status {base} {state_key(run.root)}"}


def evidence_folders(run: ActiveRun) -> list[Path]:
    """Return the skill run folders a verdict reads: the registered deploy run and its scoped
    runs, and the final verification (`stop_routes.final_verification`)."""
    folders = set(skill_records.deploy_folders(run))
    if (final := stop_routes.final_verification(run)) is not None:
        folders.add(final)
    return sorted(folders)


def _records(folder: Path) -> list[Path]:
    found = [folder / name for name in RUN_RECORDS if (folder / name).is_file()]
    evidence = folder / EVIDENCE_DIR
    if evidence.is_dir():
        found += [path for path in evidence.rglob("*") if path.is_file()]
    return found


def evidence_set(run: ActiveRun) -> list[dict[str, str]]:
    """Return the path and SHA-256 of every evidence record, state file and report a verdict
    reads, sorted by path."""
    entries = []
    for folder in evidence_folders(run):
        for path in _records(folder):
            relative = skill_records.relative(run, path) or path.as_posix()
            entries.append({"path": relative,
                            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    return sorted(entries, key=lambda entry: entry["path"])


def folder_names(run: ActiveRun) -> list[str]:
    """Return the evidence folders' paths as the audit key names them."""
    return sorted(skill_records.relative(run, folder) or folder.as_posix()
                  for folder in evidence_folders(run))


def key_of(key: str, entries: list[dict[str, str]], folders: list[str]) -> str | None:
    """Return the audit key of state key `key`, an evidence set and its folders: the SHA-256 of
    the key, the set's digest and the folders; None for an empty set, which binds nothing
    (§11.3). The audit and the hook both call it, so the same records give the same key."""
    if not entries:
        return None
    digest = hashlib.sha256("".join(f"{e['path']}\0{e['sha256']}\n" for e in entries).encode())
    return hashlib.sha256(f"{key}\n{digest.hexdigest()}\n{';'.join(folders)}".encode()).hexdigest()


def audit_key(run: ActiveRun, key: str) -> str | None:
    """Return the audit key of the run's records as they are now, at state key `key`."""
    return key_of(key, evidence_set(run), folder_names(run))


def start_count(run: ActiveRun) -> int:
    """Return how many audit re-runs the hook has seen start: a result's `start` ordinal."""
    return len(rows_of_kind(run, AUDIT_START_KIND))


def claim_start(run: ActiveRun) -> int:
    """Return the start ordinal the audit process follows, read as it begins, and mark it read
    so the hook may let another auditor's re-run start (`busy_audit_start`)."""
    with ledger_locked(run):
        start = start_count(run)
        folder = run.directory / READS_DIR
        folder.mkdir(exist_ok=True)
        (folder / f"{start}-{os.getpid()}-{time.time_ns()}").touch()
    return start


def _start_read(run: ActiveRun, ordinal: int) -> bool:
    return any(any(folder.glob(f"{ordinal}-*"))
               for folder in (run.directory / READS_DIR, results_folder(run)))


def busy_audit_start(run: ActiveRun, agent_id: str, now: float | None = None) -> str | None:
    """Return why auditor `agent_id` may not start an audit re-run now: another auditor's latest
    start, younger than the start-up window, has no process that read its ordinal yet, so both
    processes could read the same one; None when the re-run may start."""
    now = time.time() if now is None else now
    latest = {row.get("claim"): (ordinal, row)
              for ordinal, row in enumerate(rows_of_kind(run, AUDIT_START_KIND), 1)}
    for claim, (ordinal, row) in latest.items():
        if (claim != agent_id and now - row_epoch(row) < AUDIT_START_WINDOW_SECONDS
                and not _start_read(run, ordinal)):
            return (f"another auditor's audit re-run (start {ordinal}) has not begun yet; run "
                    "the audit re-run again in a few seconds, so each result names its own "
                    "start (CC3-35).")
    return None


def record_audit_start(run: ActiveRun, call: ToolCall, auditor: str) -> str | None:
    """Record the auditor's allowed audit re-run as it starts, foreground or background, and
    return None; or return why it must wait (`busy_audit_start`) and record nothing. Any other
    command, actor or run records nothing and returns None. Checked and recorded under one hold
    of the ledger lock, so re-runs started at once never share a start ordinal."""
    agent_id = call.actor.agent_id
    if not (agent_id and call.actor.agent_type == auditor
            and call.command == audit_rerun_command() and testing_skills_run(run)):
        return None
    with ledger_locked(run):
        if (reason := busy_audit_start(run, agent_id)) is not None:
            return reason
        append_ledger(run, AUDIT_START_KIND, claim=agent_id)
    return None


def results_folder(run: ActiveRun) -> Path:
    return run.directory / RESULTS_DIR


def is_audit_result(run: ActiveRun, path: Path) -> bool:
    """Return whether `path` lies in the audit process's results or read-marker folder."""
    folders = (results_folder(run).resolve(), (run.directory / READS_DIR).resolve())
    return any(folder in path.resolve().parents for folder in folders)


def write_audit_result(run: ActiveRun, start: int, verdict: str, key: str | None) -> Path:
    """Record, as the audit process exits, its verdict and the audit key it verified, after the
    start ordinal `start` it read when it began; only an ACCEPTED result carries a key."""
    folder = results_folder(run)
    folder.mkdir(exist_ok=True)
    path = folder / f"{start}-{os.getpid()}-{time.time_ns()}.json"
    doc = {"start": start, "verdict": verdict, "audit_key": key if verdict == ACCEPTED else None}
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def accepted_key(run: ActiveRun, start: int) -> str | None:
    """Return the key of the one result that followed start `start`, if it ACCEPTED; none when
    no result, an unreadable one or more than one followed it (fail closed)."""
    results = []
    for path in results_folder(run).glob(f"{start}-*.json"):
        try:
            results.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return None
    if len(results) != 1 or not isinstance(results[0], dict):
        return None
    doc = results[0]
    key = doc.get("audit_key")
    accepted = doc.get("start") == start and doc.get("verdict") == ACCEPTED
    return key if accepted and isinstance(key, str) and HEX_KEY.fullmatch(key) else None


def verdict_binding(run: ActiveRun, agent_id: str) -> str:
    """Return the suffix a verdict row's `evidence` carries: empty outside a testing-skills run,
    else the audit key of the one accepting result of the auditor's latest audit re-run, or
    `none`, which binds nothing (CC3-35)."""
    if not testing_skills_run(run):
        return ""
    starts = [n for n, row in enumerate(rows_of_kind(run, AUDIT_START_KIND), 1)
              if row.get("claim") == agent_id]
    key = accepted_key(run, starts[-1]) if agent_id and starts else None
    return f"; {AUDIT_KEY_LABEL} {key or 'none'}"


def binding_now(run: ActiveRun, key: str) -> str | None:
    """Return the audit key a verdict needs to support COMPLETE now: None when the run is not a
    testing-skills run, so the state key alone binds it (§11.6)."""
    if not testing_skills_run(run):
        return None
    return audit_key(run, key) or EMPTY_EVIDENCE


def bound_to(row: dict[str, str], current: str | None) -> bool:
    """Return whether a verdict row was recorded at the audit key `current`; an empty evidence
    set (`EMPTY_EVIDENCE`) matches no recorded key."""
    if current is None:
        return True
    match = AUDIT_KEY_FIELD.search(row.get("evidence", ""))
    return match is not None and match.group(1) == current
