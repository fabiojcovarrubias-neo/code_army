"""The repair-one-test step of a DONE deploy-testing-forces run (the REPAIR phase).

INTENT: Write one designed test fix, or one designed suite-improvement test with its contract
    entry, after the code has replaced the stubs, and accept it only on evidence measured from
    disk: it fails for the right reason at its kept stub in a working-tree copy, passes on the
    real code and, for a fix, is no weaker than its contract entry (Code Commander contract v3.2
    §3.6.1, §3.6.3 item 5, §4.3 "Fixing a test found wrong").
OWNS: The `repair-test` command and its entry refusals; REPAIR's hand-out (`hand_out`, `item`)
    and its one acceptance (`advance_repair`); the order of its checks (ICAA outcome, the row,
    the files changed, no weaker, source checks, kept-stub red check, real-code green check);
    `repair/r<n>.json` (the author's), `repair/r<n>.design*` (the design as given),
    `repair/r<n>/tree.json` (the working tree's digests at open), `repair/r<n>/before/` (the
    copied files as they were) and `repair/r<n>/refused/` (what a
    refused round wrote); the records `state.repair` (open) and `state.repairs` (ended); the
    improvement's entry write to `test_contract.json`.
INPUTS: An lt_run `Run` in DONE (or REPAIR); the design file; the author's repair file and edits.
OUTPUTS: CLI text; GateError on a refusal (exit 1 through lt_run).
INVARIANTS: One call is one round with one acceptance or one refusal, and either ends the round
    back in DONE; a round accepted changed only its own test function; a refusal restores every
    copied file, moves away every new one, names any other changed file, and leaves
    `test_contract.json` byte-identical; a fix never writes `test_contract.json`; only an accepted
    improvement adds an entry, and every other entry stays as it was; the step counts no rounds
    and caps none (the 8-round cycle is Code Commander's hook's, contract §4.3, §11.8).
ASSUMES: One writer per run folder (lt_run's rule); a DONE run made by this skill's `finish`,
    which keeps the stubs (lt_kept.keep).
EXCLUDES: Designing the fix (execute-testing-forces, the pair, the Architect); writing the test
    (lt-author); the kept files and the checks themselves (lt_kept); the row format
    (lt_formats.check_added_row); the projection (lt_contract); paths, the ledger, status and the
    other phases (lt_run).
DEPENDS_ON: lt_run's `Run`, duck-typed (`state`, `folder`, `project`, `file`, `evaluation`,
    `save`); lt_kept, lt_formats, lt_contract, lt_boundaries, lt_source_checks; testing-forces
    tf_evidence, tf_loop.
SOURCE_OF_TRUTH: references/schema.md "Repair one test"; Code Commander contract v3.2 §3.6.1
    ("a test fix or suite improvement", "no weaker"), §3.6.3 item 5, §4.3.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

import lt_kept
from lt_boundaries import boundary_bindings
from lt_contract import CONTRACT_FILE, UndeterminedSeamResources, project_rows
from lt_formats import VERIFIED, check_added_row, check_icaa
from lt_source_checks import settings_errors
from tf_evidence import write_json_atomic
from tf_loop import GateError, read_json

if TYPE_CHECKING:
    from lt_run import Run

REPAIR = "repair"
TREE = "tree.json"  # a round's working-tree digests at open, in its round folder
TEST_ID = re.compile(r"T[1-9]\d*")
CONFIG_FILES = ("pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini")  # pytest's options
# Why these and only these: each is a failure a round's files or checks can raise, and the
# schema makes every failure of a round its refusal, never a run left in REPAIR.
ROUND_FAILURES = (OSError, ValueError, KeyError, AttributeError, TypeError, StopIteration,
                  SyntaxError, subprocess.CalledProcessError)


# ---------------------------------------------------------------- entry


def cmd_repair_test(run: Run, test_id: str, design: str, improve: bool,
                    fix_digest: str | None) -> str:
    """Open one round on a DONE run: the design kept, the watched files snapshotted."""
    if reason := _entry_refusal(run, test_id, Path(design), improve, fix_digest):
        raise GateError(reason)
    round_no = len(run.state.get("repairs", [])) + 1
    kept_design = Path(REPAIR) / f"r{round_no}.design{Path(design).suffix}"
    (run.folder / kept_design).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(design, run.folder / kept_design)
    tree = lt_kept.tree_digests(run.project)
    write_json_atomic(_round_folder(run, round_no) / TREE, tree)
    watched = _watched(run, tree)
    for rel in watched:
        _copy(run.project / rel, _round_folder(run, round_no) / "before" / rel)
    run.state.update(phase="REPAIR", repair={
        "round": round_no, "attempt": 1, "test": test_id, "kind": "improve" if improve else "fix",
        "design": kept_design.as_posix(), "fix_digest": fix_digest, "watched": watched})
    run.save()
    return f"Repair round {round_no} of {test_id} is open. Next: run status."


def _entry_refusal(run: Run, test_id: str, design: Path, improve: bool,
                   fix_digest: str | None) -> str:
    if run.state["phase"] != "DONE":
        return f"repair-test runs on a DONE run; the run is in {run.state['phase']}"
    if not lt_kept.is_kept(run.folder):
        return "the run keeps no stubs (it reached DONE before the repair step existed)"
    if not TEST_ID.fullmatch(test_id):
        return f"{test_id}: a test id is T<k>"
    if not design.is_file():
        return f"the design {design} does not exist"
    if fix_digest and fix_digest != hashlib.sha256(design.read_bytes()).hexdigest():
        return f"the fix digest {fix_digest} does not match the design {design}"
    entries = {t["id"] for t in read_json(run.folder / CONTRACT_FILE)["tests"]}
    if improve:
        taken = test_id in entries or test_id in run.state.get("cut", [])
        return f"{test_id} is already an entry or a cut id; an improvement needs a new id" \
            if taken else ""
    return _fix_refusal(run, test_id, entries)


def _fix_refusal(run: Run, test_id: str, entries: set[str]) -> str:
    if test_id not in entries:
        return f"{test_id} is not an entry of the contract"
    row = next((r for r in lt_kept.kept_rows(run.folder) if r["id"] == test_id), None)
    if row is None:
        return f"{test_id}: the run keeps no row for the entry"
    return "\n".join(lt_kept.missing_stubs(run.folder, row))


def _watched(run: Run, tree: dict[str, str]) -> list[str]:
    """The working-tree files whose bytes a refusal restores: every `.py` file in the kept tests'
    folders, every conftest, the stub (now production) files and the pytest configuration."""
    rows = lt_kept.kept_rows(run.folder)
    folders = {Path(r["test_file"]).parent.as_posix() for r in rows}
    stubs = {s["path"] for r in rows for s in r["stubs"]}
    return sorted(rel for rel in tree if rel in stubs or rel in CONFIG_FILES
                  or Path(rel).name == "conftest.py"
                  or (rel.endswith(".py") and _under(rel, folders)))


def _under(rel: str, folders: set[str]) -> bool:
    return any(folder == "." or Path(rel).is_relative_to(folder) for folder in folders)


# ---------------------------------------------------------------- status


def hand_out(run: Run) -> tuple[str, str, Path] | None:
    if run.file("repair").exists():
        return None
    task = "improve-test" if run.state["repair"]["kind"] == "improve" else "repair-test"
    return "lt-author", task, run.file("repair")


def item(run: Run) -> str:
    return run.state["repair"]["test"]


# ---------------------------------------------------------------- the round


def advance_repair(run: Run) -> str:
    """Accept the round, or refuse it and restore what it changed."""
    work = run.file("repair")
    if not work.exists():
        return "Nothing to accept yet. Next: run status."
    try:
        doc = read_json(work)
        if errors := _icaa_errors(doc, run.state["repair"]["round"]):
            refuse_repair(run, errors)
        row = _repaired_row(run, doc)
        projected = project_rows([row], run.evaluation())
        for check in (_changed_errors, _weaker_errors, _source_errors, _red_errors, _green_errors):
            if errors := check(run, row, projected):
                refuse_repair(run, errors)
        return _accept(run, row, projected[0])
    except (GateError, UndeterminedSeamResources) as exc:
        if run.state["phase"] != "REPAIR":  # refuse_repair has already ended the round
            raise
        refuse_repair(run, [str(exc)])
    except ROUND_FAILURES as exc:
        refuse_repair(run, [f"the round failed: {exc!r}"])


def _icaa_errors(doc: dict, round_no: int) -> list[str]:
    """The author's ICAA outcome, as in WRITE (schema "ICAA outcome"), but every non-clean one is
    the round's refusal: a repair has no attempts to retry."""
    if not isinstance(doc, dict):
        return ["the repair file must be a JSON object"]
    errors = check_icaa(doc) + ([] if doc.get("round") == round_no else [
        f"round must be {round_no}"])
    if errors:
        return errors
    if doc["icaa_outcome"] not in VERIFIED:
        return [f"ICAA outcome {doc['icaa_outcome']}; its open findings:"] + doc["icaa_open"]
    if doc["icaa_open"] or doc["evaluation_defects"]:
        return ["a verified outcome leaves no open finding and no evaluation defect"] \
            + doc["icaa_open"] + doc["evaluation_defects"]
    return [] if doc["icaa_audits"] >= 1 else ["icaa_audits: a verified outcome needs an audit"]


def _repaired_row(run: Run, doc: dict) -> dict:
    """A fix's row is its kept row; an improvement's is the one row the author wrote."""
    repair, rows = run.state["repair"], lt_kept.kept_rows(run.folder)
    if repair["kind"] == "fix":
        return next(r for r in rows if r["id"] == repair["test"])
    added = doc.get("tests")
    if not isinstance(added, list) or len(added) != 1:
        refuse_repair(run, ["tests: an improvement writes exactly one row"])
    errors = check_added_row(added[0], rows, run.evaluation(), repair["test"])
    opened = read_json(_round_folder(run, repair["round"]) / TREE)
    errors = errors or lt_kept.test_file_errors(added[0], opened, rows)
    if errors := errors or lt_kept.missing_stubs(run.folder, added[0]):
        refuse_repair(run, errors)
    return added[0]


def _changed_errors(run: Run, row: dict, _projected: list[dict]) -> list[str]:
    """A round changes only its own test: never production code, configuration, a conftest,
    another test file, or another test or module constant of its own file."""
    errors = [f"{rel}: changed by the repair; a repair changes only {row['test_name']} in "
              f"{row['test_file']}" for rel in _changed(run) if rel != row["test_file"]]
    before = _round_folder(run, run.state["repair"]["round"]) / "before" / row["test_file"]
    if not before.is_file():
        return errors
    was = lt_kept.statements(before, {row["test_name"]})
    now = lt_kept.statements(run.project / row["test_file"], {row["test_name"]})
    if was is None or now is None:
        return errors + [f"{row['test_file']}: does not parse; a repair keeps it readable"]
    moved = lt_kept.statement_changes(was, now)
    return errors + [f"{row['test_file']}: {', '.join(moved)} changed outside {row['test_name']} "
                     "(its other tests, fixtures, module constants or imports); a repair changes "
                     "only that test"] if moved else errors


def _weaker_errors(run: Run, row: dict, _projected: list[dict]) -> list[str]:
    if run.state["repair"]["kind"] != "fix":
        return []
    entry = next(t for t in read_json(run.folder / CONTRACT_FILE)["tests"] if t["id"] == row["id"])
    kept = lt_kept.kept_expectations(run.folder).get(row["id"])
    return lt_kept.weaker_errors(row["id"], kept, lt_kept.expectations(run.project, row),
                                 entry["then"])


def _source_errors(run: Run, row: dict, _projected: list[dict]) -> list[str]:
    """The gate's source checks on the one row; the bindings of only the boundaries it claims,
    since the other rows claim the rest and are not rewritten."""
    evaluation = run.evaluation()
    claimed = [b for b in evaluation.get("boundaries", []) if b["id"] in row["boundaries"]]
    _, errors = boundary_bindings(run.project, [row], dict(evaluation, boundaries=claimed))
    return errors or settings_errors(run.project, [row], run.state["base_commit"])


def _red_errors(run: Run, _row: dict, projected: list[dict]) -> list[str]:
    label = f"repair-r{run.state['repair']['round']}-kept-stub"
    return lt_kept.red_at_kept_stubs(run.project, run.folder, run.state, projected, label)


def _green_errors(run: Run, _row: dict, projected: list[dict]) -> list[str]:
    label = f"repair-r{run.state['repair']['round']}-real-code"
    return lt_kept.green_errors(run.project, run.folder, run.state, projected, label)


def _accept(run: Run, row: dict, entry: dict) -> str:
    if run.state["repair"]["kind"] == "improve":
        contract = read_json(run.folder / CONTRACT_FILE)
        contract["tests"].append(entry)
        lt_kept.keep_row(run.folder, run.project, row)  # first: the contract is written last
        write_json_atomic(run.folder / CONTRACT_FILE, contract)
    test_id = row["id"]
    _end(run, "accepted", [])
    return f"{test_id}: the test fails at its kept stub and passes on the real code; accepted."


# ---------------------------------------------------------------- ending a round


def refuse_repair(run: Run, errors: list[str]) -> NoReturn:
    """The round's refusal (its test-fix round fails, contract §4.3): what it changed is restored
    or moved to `refused/`, the contract is untouched, the run is DONE again; always raises."""
    errors = errors + _restore(run)
    _end(run, "refused", errors)
    raise GateError("Refused (the round fails; the tests and the contract are as they were):\n"
                    + "\n".join(errors))


def _restore(run: Run) -> list[str]:
    """Each changed copied file back to its copy and each new test file (a `.py` file in the
    kept tests' folders or a conftest) out of the project, both copied to `refused/` first; any
    other changed or new file may be another writer's, so it is named, never deleted. Returns
    those names."""
    folder = _round_folder(run, run.state["repair"]["round"])
    before, refused = folder / "before", folder / "refused"
    opened = read_json(folder / TREE) if (folder / TREE).is_file() else {}
    test_folders = {Path(r["test_file"]).parent.as_posix() for r in lt_kept.kept_rows(run.folder)}
    unrestored = []
    for rel in _changed(run):
        current = run.project / rel
        new_test = rel not in opened and (Path(rel).name == "conftest.py" or (
            rel.endswith(".py") and _under(rel, test_folders)))
        if not (before / rel).is_file() and not new_test:
            unrestored.append(f"{rel}: changed by the round and left as it is (not the round's "
                              "to restore or remove)")
            continue
        if current.is_file():
            _copy(current, refused / rel)
            current.unlink()
        if (before / rel).is_file():
            _copy(before / rel, current)
    return unrestored


def _changed(run: Run) -> list[str]:
    """Working-tree files added, removed or changed since the round opened."""
    opened = read_json(_round_folder(run, run.state["repair"]["round"]) / TREE)
    now = lt_kept.tree_digests(run.project)
    return sorted(rel for rel in opened.keys() | now.keys() if opened.get(rel) != now.get(rel))


def _end(run: Run, outcome: str, errors: list[str]) -> None:
    repair = run.state.pop("repair")
    record = {k: repair[k] for k in ("round", "test", "kind", "design", "fix_digest")}
    run.state.setdefault("repairs", []).append(dict(record, outcome=outcome, errors=errors))
    run.state["phase"] = "DONE"
    run.save()


def _round_folder(run: Run, round_no: int) -> Path:
    return run.folder / REPAIR / f"r{round_no}"


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
