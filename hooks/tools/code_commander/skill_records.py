"""What the coordinator's testing-skill commands leave behind, recorded for the run and its audit.

INTENT: Bind the testing skills' results to the Code Commander run from their own run folders:
    register the tests `deploy-testing-forces` wrote in the expectation log, and record a test
    seen green, an accepted test fix, a skill's BLOCKED and the final `report.json`, so the hooks
    and the audit read facts the skills produced, never the coordinator's account of them.
OWNS: The registered contract and test set; the hook-written expectation rows (`map_entry` in a
    skill folder, the audit re-run as their proof command) and when they are appended; the
    ledger rows `deploy-init`, `deploy-done`, `step-open`, `checkpoint-seen`,
    `repair-recorded`, `scope-start`, `scope-merged`, `report-digest` and `skill-blocked`; which
    approval lets a scoped run change registered entries (`scope_authority`, `approval_denial`).
    It records the success rows `green` and `test-fix-ok`, which `repair_cycle` owns, and the
    `unit-built` rows of a slice's carried tests, which `testing_run` owns.
INPUTS: A coordinator Bash outcome naming `lt_run.py` or `ptm_run.py`; the skill run folder's
    `state.json`, `test_contract.json` and `report.json`; the run's ledger and expectation log;
    the finished tests a slice's run starts over (`slice_start`).
OUTPUTS: Ledger and expectation-log rows; views of the registered tests and files.
INVARIANTS: Expectation rows are appended only at the run's first whole-scope deploy DONE of a
    folder whose `init` the coordinator ran (`deploy-init`; every test of its contract, never a
    second whole-scope run's), at a slice's scoped start (each carried test as the base commit
    holds it), for each accepted repair-one-test
    round of the registered folder (the test it wrote) and for each merged scoped deploy run
    over the registered run (its entries), never on
    another command (§11.1). Only the entries a step
    may change are registered with new expected values; every other test gains a row for the
    contract's new blob only while its `then` still equals its recorded expectation, with its
    file's new blob only when the step wrote that file (a shared test file) and the file still
    had its registered blob when the step opened; an accepted fix registers nothing if the
    contract's blob changed, since a fix never writes the contract. A Bash edit therefore stays
    visible to the audit's blob check. Each repair round, each merge and each hold of a
    BLOCKED is recorded once. A slice's scoped run registers the finished contract when it is
    DONE, its `deploy-done` row last, so a stop on the way leaves the rest to the next command;
    a carried test it does not name counts as built, and a repair the finished run already held
    is recorded without its effects. A scoped run is recorded at an `init` that exits 0, with the
    Architect's entry approval that authorised a change to registered entries, or as adding
    new entries only (a slice's scoped start: with the accepted plan's digest, then the approval
    of the carried tests it names); its `scope-merged` row names each merged entry with the
    digest of the expected outcome the merged contract holds for it (`merged_outcomes`). A
    `report-digest` row carries the state key current at the DONE it records: the state that
    run verified.
ASSUMES: Only the coordinator's outcomes reach this module, each naming its run folder; the
    run-folder shapes of `deploy-testing-forces` (`state.repairs`, `state.scope`) and of
    `execute-testing-forces` (`state.green`, `state.blocked_on`, `state.checkpoint`) as their
    scripts write them: the counter rises once per checkpoint, which rewrites every test's green,
    so a green counts as a success only at a counter this module saw rise.
EXCLUDES: Gating any tool call (`testing_run`); round numbering (`repair_cycle`); event shapes
    (`host_events`); the audit's own blob check (§11.7).
SOURCE_OF_TRUTH: CODE_COMMANDER_CONTRACT_V3.2.md §3.6.1 "Changing entries", §3.6.2, §4.3,
    §11.1, §11.7; CC3-28, CC3-35; Appendix A rows "Expectation freeze", "Mutation report
    record"; cc-slicing/slice_run_start.md SS-15 to SS-22.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tools.code_commander import repair_cycle, skill_runs, slice_start
from tools.code_commander.host_events import ToolOutcome
from tools.code_commander.run_state import (
    ActiveRun,
    append_expectation,
    append_ledger,
    audit_rerun_command,
    blob_id,
    expectation_rows,
    ledger_rows,
    rows_of_kind,
    state_key,
)

SKILL_BLOCKED = "BLOCKED"
# The Architect's approving answer to an entry-change question, for the entries it names.
ENTRY_APPROVAL = "entry-approval"
# The question that asks the Architect to approve a change to named contract entries (§4.3).
ENTRY_CHANGE_QUESTION = "entry-change"
NEW_ENTRIES_ONLY = "new entries only"
SKILL_BLOCKED_KIND = "skill-blocked"
CHECKPOINT_SEEN = "checkpoint-seen"  # an execute run's checkpoint counter, once per value
BLOCK_ANSWERS = frozenset({SKILL_BLOCKED_KIND, ENTRY_CHANGE_QUESTION})
ACCEPTED_REPAIR = "accepted"


def relative(run: ActiveRun, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(run.root.resolve()).as_posix()
    except ValueError:
        return None


def registered_contract(run: ActiveRun) -> Path | None:
    """Return the `test_contract.json` the run's deploy DONE registered, if any."""
    done = rows_of_kind(run, "deploy-done")
    return run.root / done[-1]["evidence"] if done else None


def registered_tests(run: ActiveRun) -> set[str]:
    """Return the test ids of the registered `test_contract.json`."""
    contract = registered_contract(run)
    if contract is None:
        return set()
    return {str(entry.get("id")) for entry in skill_runs.contract_tests(contract)}


def deploy_rows(run: ActiveRun) -> dict[str, dict[str, str]]:
    """Return the latest hook-written expectation row per test: map entry in a skill folder."""
    latest: dict[str, dict[str, str]] = {}
    for row in expectation_rows(run):
        if row.get("kind") == "claim" and skill_runs.in_skill_folder(row.get("map_entry", "")):
            latest[row.get("claim", "")] = row
    return latest


def deploy_folders(run: ActiveRun) -> set[Path]:
    """Return the run's deploy run folders: the registered whole-scope run and each scoped run."""
    folders = {(run.root / row.get("evidence", "")).parent
               for row in rows_of_kind(run, "deploy-done")}
    return folders | {run.root / row.get("claim", "") for row in rows_of_kind(run, "scope-start")}


def deploy_registered_files(run: ActiveRun) -> set[str]:
    """Return the files the deploy run's expectation rows register: its tests and contract."""
    files: set[str] = set()
    for row in deploy_rows(run).values():
        files.update(entry.split("=", 1)[0] for entry in row.get("blobs", "").split(";"))
    return files


def _recorded_blob(row: dict[str, str] | None, path: str) -> str | None:
    blobs = dict(entry.split("=", 1) for entry in (row or {}).get("blobs", "").split(";")
                 if "=" in entry)
    return blobs.get(path)


def record_step_open(run: ActiveRun) -> None:
    """Record, as a step that writes tests opens, which registered test files are unedited."""
    clean = sorted(path for path in deploy_registered_files(run)
                   if _clean(run, path) and not path.endswith(skill_runs.CONTRACT_FILE))
    append_ledger(run, "step-open", evidence=json.dumps(clean))


def _clean(run: ActiveRun, path: str) -> bool:
    recorded = {_recorded_blob(row, path) for row in deploy_rows(run).values()} - {None}
    return len(recorded) == 1 and blob_id(run.root, run.root / path) in recorded


def _clean_at_open(run: ActiveRun) -> set[str]:
    opened = rows_of_kind(run, "step-open")
    return set(json.loads(opened[-1].get("evidence") or "[]")) if opened else set()


def sync_expectations(run: ActiveRun, contract: Path, written: set[str] | None = None,
                      changeable: set[str] | None = None) -> None:
    """Append the rows one skill step makes current (see INVARIANTS).

    `written` names the tests the step wrote (None: all, at a first DONE); `changeable` the
    entries whose expected values the step may set (None: all).
    """
    contract_rel = relative(run, contract) or contract.as_posix()
    contract_blob = blob_id(run.root, contract)
    latest = deploy_rows(run)
    entries = skill_runs.contract_tests(contract)
    shared = {str(e.get("test_file", "")) for e in entries
              if written is not None and str(e.get("id")) in written} & _clean_at_open(run)
    for entry in entries:
        test_id, test_file = str(entry.get("id")), str(entry.get("test_file", ""))
        previous, expected = latest.get(test_id), expected_outcome(entry)
        may_change = changeable is None or test_id in changeable
        if previous is None and not may_change:
            continue
        if previous is not None and not may_change and previous.get("expected") != expected:
            continue  # an expected value no step changed: left for the audit to reject
        fresh = (written is None or test_id in written or previous is None
                 or test_file in shared)
        test_blob = (blob_id(run.root, run.root / test_file) if fresh
                     else _recorded_blob(previous, test_file))
        blobs = f"{test_file}={test_blob};{contract_rel}={contract_blob}"
        if test_blob is None or (previous is not None and previous.get("blobs") == blobs):
            continue
        append_expectation(run, kind="claim", claim=test_id, map_entry=contract_rel,
                           command=audit_rerun_command(), expected=expected, blobs=blobs,
                           supersedes=previous.get("ts", "") if previous else "")


def record_skill_outcome(outcome: ToolOutcome, run: ActiveRun) -> None:
    """Record what the coordinator's skill command left in the skill's run folder."""
    if outcome.tool != "Bash" or not outcome.actor.is_coordinator:
        return
    for call in skill_runs.skill_commands(outcome.command):
        folder = skill_runs.run_folder(run.root, call)
        if folder is None:
            continue
        _record_block(run, folder)
        if not outcome.succeeded:
            continue
        if call.script == skill_runs.EXECUTE_SCRIPT:
            _record_execute_state(run, call, folder)
            continue
        if call.subcommand == "init" and call.flag("--scope"):
            _record_scope_start(run, folder)
        elif call.subcommand == "init" and not rows_of_kind(run, "deploy-done"):
            append_ledger(run, "deploy-init", claim=relative(run, folder) or folder.as_posix())
        elif skill_runs.phase(folder) == "DONE":
            _record_deploy_state(run, folder)
        _record_scope_merges(run)


def _record_block(run: ActiveRun, folder: Path) -> None:
    """Record each hold of a skill's BLOCKED once; an undecided verdict is resumed, never asked
    (§3.6.1)."""
    if skill_runs.phase(folder) != SKILL_BLOCKED or skill_runs.undecided_test(folder):
        return
    claim, hold = relative(run, folder) or str(folder), hold_identity(folder)
    if not any(row.get("claim") == claim and row.get("evidence") == hold
               for row in rows_of_kind(run, SKILL_BLOCKED_KIND)):
        append_ledger(run, SKILL_BLOCKED_KIND, claim=claim, evidence=hold)


def _record_execute_state(run: ActiveRun, call: skill_runs.SkillCommand, folder: Path) -> None:
    if _new_checkpoint(run, folder):  # `state.green` holds the last checkpoint's verdicts
        for test_id in skill_runs.green_tests(folder) & registered_tests(run):
            repair_cycle.record_success(run, test_id, repair_cycle.REPAIR)
    if call.subcommand == "advance" and skill_runs.phase(folder) == "DONE":
        digest = skill_runs.report_digest(folder)
        if digest is not None:
            append_ledger(run, "report-digest", claim=relative(run, folder) or str(folder),
                          evidence=digest, state_key=state_key(run.root))  # the state it verified


def _new_checkpoint(run: ActiveRun, folder: Path) -> bool:
    """Record and return whether the folder ran a checkpoint since the last one recorded."""
    counter = skill_runs.state(folder).get("checkpoint")
    claim = relative(run, folder) or folder.as_posix()
    seen = [row.get("evidence") for row in rows_of_kind(run, CHECKPOINT_SEEN)
            if row.get("claim") == claim]
    if not isinstance(counter, int) or (seen and str(counter) == seen[-1]):
        return False
    append_ledger(run, CHECKPOINT_SEEN, claim=claim, evidence=str(counter))
    return bool(seen)  # a first sight is the baseline: its greens were never rerun here


def _record_deploy_state(run: ActiveRun, folder: Path) -> None:
    folder_rel = relative(run, folder) or folder.as_posix()
    state = skill_runs.state(folder)
    contract = folder / skill_runs.CONTRACT_FILE
    if isinstance(state.get("scope"), dict):
        return  # registered by `_record_scope_merges`, for the entries the Architect authorised
    started = {row.get("claim") for row in rows_of_kind(run, "deploy-init")}
    if folder_rel in started and contract.is_file() and not rows_of_kind(run, "deploy-done"):
        sync_expectations(run, contract)  # the run's one whole-scope deploy, started by it
        append_ledger(run, "deploy-done", evidence=relative(run, contract) or str(contract))
    registered = registered_contract(run)
    if registered is not None and registered.resolve() == contract.resolve():
        _record_repairs(run, folder_rel, contract, state.get("repairs") or [])


def _record_repairs(run: ActiveRun, folder_rel: str, contract: Path, repairs: list) -> None:
    """Register each ended repair-one-test round once; an accepted fix ends its round green."""
    for repair in _unrecorded_repairs(run, folder_rel, repairs):
        _record_repair(run, folder_rel, repair)
        if repair.get("outcome") == ACCEPTED_REPAIR and contract.is_file():
            _register_accepted_repair(run, contract, repair)


def _unrecorded_repairs(run: ActiveRun, folder_rel: str, repairs: list) -> list[dict]:
    done = {row.get("evidence") for row in rows_of_kind(run, "repair-recorded")
            if row.get("claim") == folder_rel}
    return [repair for repair in repairs
            if isinstance(repair, dict) and str(repair.get("round")) not in done]


def _record_repair(run: ActiveRun, folder_rel: str, repair: dict) -> None:
    append_ledger(run, "repair-recorded", claim=folder_rel, evidence=str(repair.get("round")),
                  verdict=str(repair.get("outcome", "")))


def _register_accepted_repair(run: ActiveRun, contract: Path, repair: dict) -> None:
    test_id = str(repair.get("test", ""))
    if repair.get("kind") == "improve":
        sync_expectations(run, contract, written={test_id}, changeable={test_id})
        return
    recorded = _recorded_blob(deploy_rows(run).get(test_id),
                              relative(run, contract) or contract.as_posix())
    if recorded == blob_id(run.root, contract):  # a fix never writes the contract
        sync_expectations(run, contract, written={test_id}, changeable=set())
    repair_cycle.record_success(run, test_id, repair_cycle.TEST_FIX)


def entry_ids(value: str | None) -> set[str]:
    """Read an `--entries` list as `deploy-testing-forces` does: comma-separated, stripped."""
    return {entry.strip() for entry in (value or "").split(",")} - {""}


def scope_authority(run: ActiveRun, entries: set[str]) -> str | None:
    """Return the ts of the Architect's approval, since the last scoped run, of a change to
    every one of `entries`, if there is one."""
    rows = ledger_rows(run)
    starts = [index for index, row in enumerate(rows) if row.get("kind") == "scope-start"]
    later = rows[starts[-1] + 1:] if starts else rows
    approvals = [row for row in later if row.get("kind") == ENTRY_APPROVAL
                 and row.get("writer") == "human" and entries <= entry_ids(row.get("claim"))]
    return approvals[-1].get("ts") if approvals else None


def approval_denial(run: ActiveRun, changed: set[str]) -> str | None:
    """Return why a scoped run may not change these entries; None when it changes none, or the
    Architect approved them all since the last scoped run."""
    if not changed or scope_authority(run, changed) is not None:
        return None
    return ("changing a registered entry needs the Architect's approving letter on an "
            f"`{ENTRY_CHANGE_QUESTION}` question naming {', '.join(sorted(changed))} "
            "since the last scoped run (§10 Test-change route, §11.1).")


def _record_scope_start(run: ActiveRun, folder: Path) -> None:
    """Record a started scoped deploy run: its folder, entries and authorising record (§11.1)."""
    scope = skill_runs.state(folder).get("scope")
    if not isinstance(scope, dict):
        return
    registered = registered_contract(run)
    if registered is None:
        _record_slice_start(run, folder, scope)
        return
    if not _scopes(run, scope, registered):
        return  # a scoped run over another run's tests registers nothing (§3.6.1)
    if scope.get("entries"):
        entries = set(map(str, scope["entries"]))
        changed = entries & registered_tests(run)
        authority = scope_authority(run, changed) if changed else NEW_ENTRIES_ONLY
        append_ledger(run, "scope-start", claim=relative(run, folder) or folder.as_posix(),
                      verdict=",".join(sorted(entries)), evidence=authority or "")


def _scopes(run: ActiveRun, scope: dict, contract: Path) -> bool:
    return (run.root / str(scope.get("parent", ""))).resolve() == contract.parent.resolve()


def _record_slice_start(run: ActiveRun, folder: Path, scope: dict) -> None:
    """Record a slice's scoped start: the carried tests as its base commit holds them, then what
    it names and what authorised it, then the test files still as registered (SS-15 to SS-17)."""
    finished = slice_start.finished_tests(run)
    if finished is None or not _scopes(run, scope, finished.contract):
        return
    carried = slice_start.carried_tests(run, finished)
    named = _named_ids(scope)
    changed = named & {str(test.entry.get("id")) for test in carried}
    authority = [finished.plan_digest, scope_authority(run, changed) if changed else None]
    asked = sorted(named) + ([slice_start.NEW] if "named" in scope else [])
    _register_carried(run, relative(run, finished.contract) or "", carried)
    append_ledger(run, "scope-start", claim=relative(run, folder) or folder.as_posix(),
                  verdict=",".join(asked), evidence=",".join(filter(None, authority)))
    record_step_open(run)


def _named_ids(scope: dict) -> set[str]:
    """The ids `--entries` gave the scoped run; a split names its source, while the scope's entries
    are the tests its ruling makes of it."""
    if isinstance(scope.get("split"), dict):
        return {str(scope["split"].get("source"))}
    return set(map(str, scope.get("named", scope.get("entries")) or []))


def _register_carried(run: ActiveRun, contract_rel: str,
                      carried: list[slice_start.CarriedTest]) -> None:
    """Append the row of each carried test whose latest row holds other blobs; the contract's blob
    among them stands for the expected outcome too."""
    latest = deploy_rows(run)
    for test in carried:
        test_id = str(test.entry.get("id"))
        previous = latest.get(test_id, {})
        if previous.get("blobs") != test.blobs:
            append_expectation(run, kind="claim", claim=test_id, map_entry=contract_rel,
                               command=audit_rerun_command(), expected=expected_outcome(test.entry),
                               blobs=test.blobs, supersedes=previous.get("ts", ""))


def _record_scope_merges(run: ActiveRun) -> None:
    """Register each started scoped run that reached DONE once, for the entries it started with;
    in a run without its `deploy-done` row it is a slice's, which registers the whole contract.

    Its final `advance` points the skill back at the parent run, so the scoped folder is read
    from its `scope-start` row, never from the command."""
    merged = {row.get("claim") for row in rows_of_kind(run, "scope-merged")}
    for start in rows_of_kind(run, "scope-start"):
        folder = run.root / start.get("claim", "")
        if skill_runs.phase(folder) != "DONE":
            continue
        scope = skill_runs.state(folder).get("scope", {})
        contract = run.root / str(scope.get("parent", "")) / skill_runs.CONTRACT_FILE
        entries = entry_ids(start.get("verdict"))
        if not rows_of_kind(run, "deploy-done"):
            _record_slice_done(run, start.get("claim", ""), entries, scope, contract)
            continue
        if start.get("claim") in merged:
            continue
        if start.get("evidence") in ("", NEW_ENTRIES_ONLY):  # no approval: new entries only
            entries -= set(deploy_rows(run))  # the tests registered before the merge
        _record_merge(run, start.get("claim", ""), entries, contract)


def _record_merge(run: ActiveRun, claim: str, entries: set[str], contract: Path) -> None:
    """Register a merged scoped run's entries, then its `scope-merged` row with their outcomes."""
    outcomes = {}
    if contract.is_file():
        sync_expectations(run, contract, written=entries, changeable=entries)
        outcomes = {str(entry.get("id")): expected_outcome(entry)
                    for entry in skill_runs.contract_tests(contract)}
    append_ledger(run, "scope-merged", claim=claim, evidence=",".join(
        f"{test_id}={outcome_digest(outcomes.get(test_id, ''))}" for test_id in sorted(entries)))


def _record_slice_done(run: ActiveRun, claim: str, asked: set[str], scope: dict,
                       contract: Path) -> None:
    """Record a slice's scoped run that is DONE (SS-18 to SS-22). `asked` is what its start named.
    Each step skips what an interrupted hook already wrote; the `deploy-done` row comes last."""
    carried = slice_start.carried_ids(run, contract)
    entries = named = asked - {slice_start.NEW}
    new_tests = set(map(str, scope.get("entries") or [])) - set(carried)
    if "split" in scope:  # its source, the named test, left the contract
        entries = new_tests
    elif slice_start.NEW in asked:
        entries = named | new_tests
    if claim not in {row.get("claim") for row in rows_of_kind(run, "scope-merged")}:
        _record_merge(run, claim, entries, contract)
    built = named | {row.get("claim", "") for row in rows_of_kind(run, "unit-built")}
    for test_id in carried:
        if test_id not in built:
            append_ledger(run, "unit-built", claim=test_id)
    folder_rel = relative(run, contract.parent) or contract.parent.as_posix()
    repairs = skill_runs.state(contract.parent).get("repairs") or []
    for repair in _unrecorded_repairs(run, folder_rel, repairs):  # never replayed (SS-21)
        _record_repair(run, folder_rel, repair)
    append_ledger(run, "deploy-done", evidence=relative(run, contract) or str(contract))


def expected_outcome(entry: dict) -> str:
    """Return a contract entry's expected outcome as an expectation row records it."""
    return "; ".join(map(str, entry.get("then") or []))


def outcome_digest(expected: str) -> str:
    """Return the digest a `scope-merged` row records for one entry's expected outcome."""
    return hashlib.sha256(expected.encode("utf-8")).hexdigest()


def merged_outcomes(row: dict[str, str]) -> dict[str, str]:
    """Return a `scope-merged` row's entries with the digest of the outcome each registered."""
    outcomes = {}
    for item in (row.get("evidence") or "").split(","):
        test_id, _, digest = item.partition("=")
        if digest:
            outcomes[test_id.strip()] = digest
    return outcomes


def skill_blocked_unanswered(run: ActiveRun) -> bool:
    """Return whether a testing skill's last BLOCKED has no later answer to its question."""
    rows = ledger_rows(run)
    blocks = [index for index, row in enumerate(rows) if row.get("kind") == SKILL_BLOCKED_KIND]
    return bool(blocks) and not any(  # the set entry-change question answers a block (§3.6.1)
        row.get("kind") == "answer" and row.get("question") in BLOCK_ANSWERS
        for row in rows[blocks[-1] + 1:])


def hold_identity(folder: Path) -> str:
    """Return the identity of a skill's current hold: the digest of its `state.json`."""
    path = folder / "state.json"
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""
