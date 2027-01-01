"""Rebuild, once, the kept files of a DONE run made before the skill kept them, from red evidence.

INTENT: Let a scoped run, a split or a repair use a DONE run whose stubs the code replaced before
    the skill kept them, without trusting any test the DONE run did not accept: its expectations
    come from the current test files only once each is proven, by the sha256 digests of its red
    record and by the target_sha256 of the CLEAN audit that accepted the final round, to be the
    file the run accepted, and its stubs are regenerated from the contract's signatures and proven
    by the red check itself.
OWNS: The `rebuild-kept` command (`cmd_rebuild_kept`) and its refusals (`refuse_rebuild`, the codes
    REBUILD_*, `PRECONDITIONS`, `_projected`); the provenance check (`provenance_errors`,
    ROW_CHECKS, PROVEN_DIGESTS) and its cross-check with the accepted audit (`audit_errors`,
    AUDIT_CHECKS); the regenerated stub files (`regenerated_stubs`, STUB_HEADER);
    the record `state.kept_rebuilt`, which tells rebuilt kept files from originals.
INPUTS: An lt_run `Run`; its accepted write round and evaluation, `test_contract.json`,
    `evidence/red/T<k>.json`, `audit/r<round>.audit.json`; the project's test files, conftests
    and support modules.
OUTPUTS: CLI text and the kept files (lt_kept.keep); GateError on a refusal (exit 1 through lt_run),
    each line starting with its code REBUILD_*.
INVARIANTS: A refusal writes nothing and moves no state; nothing is kept unless the run is DONE,
    holds no `kept/` path, has a red record for every test whose every digest but the stubs'
    (PROVEN_DIGESTS) equals the file or entry now, its contract is its accepted rows projected,
    the final round's CLEAN audit names the tests digest of the files now (each stub as its red
    records digest it), and every test is red at the regenerated stubs; existing kept files are
    never overwritten; `kept_rebuilt` is saved before the first kept file is written. A stub
    whose bytes held CRLF when red-checked fails closed: its red record digests bytes, the audit
    text.
EXCLUDES: The kept files' format, the stub check and the red check (lt_kept, testing-forces
    tf_code_checks, unchanged); the red record and its digests (testing-forces tf_tests_phase);
    the tests digest itself (lt_gate.tests_digest, called, never copied);
    paths, the CLI and state saving (lt_run's `Run`); repairs and scoped runs, which read
    `kept_rebuilt` only as a record.
DEPENDS_ON: lt_run's `Run`, duck-typed (`state`, `folder`, `project`, `file`, `evaluation`,
    `save`); lt_kept, lt_contract, lt_gate; testing-forces tf_tests_phase, tf_loop.
SOURCE_OF_TRUTH: references/schema.md "Repair one test" ("Kept at DONE", rebuild paragraph); Code
    Commander contract v3.2 §3.6.1 ("no weaker"), §3.6.3 item 5.
"""

from __future__ import annotations

import ast
import tempfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, NoReturn

import lt_kept
from lt_contract import CONTRACT_FILE, UndeterminedSeamResources, project_rows
from lt_gate import LeanRun, tests_digest, text_sha256
from tf_loop import GateError, read_json, sha256_file
from tf_tests_phase import red_digests, red_record_path

if TYPE_CHECKING:
    from lt_run import Run

KEPT = PurePosixPath(lt_kept.KEPT_ROWS).parent  # the folder every kept file lives in
# Why the stubs and red key are left out: the code replaced the stub files, and the red key digests
# them; the regenerated stubs are proven by the red check instead.
PROVEN_DIGESTS = ("test_file", "conftests", "support", "contract_entry")
# The refusal codes, one per check: what a caller and a test tell refusals apart by.
NOT_DONE, KEPT_EXISTS = "REBUILD_NOT_DONE", "REBUILD_KEPT_EXISTS"
UNPROJECTABLE, CONTRACT_DRIFT = "REBUILD_UNPROJECTABLE", "REBUILD_CONTRACT_DRIFT"
NO_RED_RECORD, TEST_FILE_MISSING = "REBUILD_NO_RED_RECORD", "REBUILD_TEST_FILE_MISSING"
CHANGED, NOT_RED = "REBUILD_CHANGED", "REBUILD_NOT_RED"
AUDIT_UNPROVEN = "REBUILD_AUDIT_UNPROVEN"
# Why the future import: a signature names annotation types its stub file does not import.
STUB_HEADER = ('"""Rebuilt by deploy-testing-forces rebuild-kept from the contract\'s stub '
               'signatures."""\n\nfrom __future__ import annotations\n')


def cmd_rebuild_kept(run: Run) -> str:
    """Prove the DONE run's tests from their red records, then keep them with regenerated stubs."""
    for precondition in PRECONDITIONS:
        if errors := precondition(run):
            refuse_rebuild(errors)
    rows = read_json(run.file("write", run.state["round"]))["tests"]
    projected = _projected(run, rows)
    if errors := provenance_errors(run, projected) or audit_errors(run, rows, projected):
        refuse_rebuild(errors)
    with tempfile.TemporaryDirectory(prefix="lt-rebuild-") as scratch:
        sources = regenerated_stubs(projected, Path(scratch) / "stubs")
        # Why a scratch folder: a check the guard did not watch deletes the folder's red records,
        # the only evidence this step rests on.
        if errors := lt_kept.red_at_kept_stubs(run.project, Path(scratch), run.state, projected,
                                               "rebuild-kept", sources):
            refuse_rebuild([f"{NOT_RED}: {e}" for e in errors])
        # Why saved first: a stop while keeping leaves the record beside whatever it kept, never
        # kept files without the record that tells them from originals.
        run.state["kept_rebuilt"] = _record(run, projected, sources)
        run.save()
        lt_kept.keep(run.folder, run.project, rows, sources)
    return f"Kept files rebuilt from red evidence in {(run.folder / KEPT).as_posix()}."


def refuse_rebuild(errors: list[str]) -> NoReturn:
    """A refusal: nothing was written, and each line names its code."""
    raise GateError("rebuild-kept refused:\n" + "\n".join(errors))


def _phase_errors(run: Run) -> list[str]:
    phase = run.state["phase"]
    return [] if phase == "DONE" else [f"{NOT_DONE}: the run is in {phase}"]


def _kept_errors(run: Run) -> list[str]:
    """Any kept path, file or folder: the rebuild never overwrites."""
    kept = run.folder / KEPT
    return [f"{KEPT_EXISTS}: {kept.as_posix()}"] if kept.exists() else []


PRECONDITIONS = (_phase_errors, _kept_errors)  # checked in order, before anything is read


def _projected(run: Run, rows: list[dict]) -> list[dict]:
    """The accepted rows projected; a run older than seam resources cannot be (a refusal)."""
    try:
        return project_rows(rows, run.evaluation())
    except UndeterminedSeamResources as exc:
        refuse_rebuild([f"{UNPROJECTABLE}: {exc}"])


def provenance_errors(run: Run, projected: list[dict]) -> list[str]:
    """The contract is the accepted rows projected, and each test's red record proves its files."""
    if errors := _contract_errors(run, projected):
        return errors
    lean = LeanRun(run.project, run.folder, run.state, projected)
    return [e for row in projected for e in _row_errors(lean, row)]


def _contract_errors(run: Run, projected: list[dict]) -> list[str]:
    if read_json(run.folder / CONTRACT_FILE)["tests"] == projected:
        return []
    return [f"{CONTRACT_DRIFT}: {CONTRACT_FILE} is not the accepted rows projected"]


def _row_errors(lean: LeanRun, row: dict) -> list[str]:
    """The first of ROW_CHECKS that fails for the row: a later one reads what an earlier proves."""
    for check in ROW_CHECKS:
        if errors := check(lean, row):
            return errors
    return []


def _red_record(lean: LeanRun, row: dict) -> dict:
    path = red_record_path(lean, row["id"])
    return read_json(path) if path.is_file() else {}


def _record_errors(lean: LeanRun, row: dict) -> list[str]:
    """The row has a red record of a red outcome."""
    red = _red_record(lean, row).get("outcome") == "red"
    return [] if red else [f"{NO_RED_RECORD}: {row['id']}: {red_record_path(lean, row['id'])}"]


def _test_file_errors(lean: LeanRun, row: dict) -> list[str]:
    present = (lean.project / row["test_file"]).is_file()
    return [] if present else [f"{TEST_FILE_MISSING}: {row['id']}: {row['test_file']}"]


def _digests(lean: LeanRun, row: dict) -> tuple[dict, dict]:
    """The red record's digests and the current ones; a missing side is `{}`, so every digest it
    lacks differs (fails closed: red_digests is None without a test file)."""
    recorded = _red_record(lean, row).get("digests") or {}
    return recorded, red_digests(lean, row["id"]) or {}


def _file_digest_errors(lean: LeanRun, row: dict) -> list[str]:
    """Each test file, conftest and support module whose sha256 is not its red record's."""
    recorded, now = _digests(lean, row)
    test_file, conftests, support, _ = PROVEN_DIGESTS
    files = {row["test_file"]: (recorded.get(test_file), now.get(test_file))}
    for kind in (conftests, support):
        was, is_now = recorded.get(kind) or {}, now.get(kind) or {}
        files |= {rel: (was.get(rel), is_now.get(rel)) for rel in was.keys() | is_now.keys()}
    return [f"{CHANGED}: {row['id']}: {rel} differs from its red record"
            for rel, (was, current) in sorted(files.items()) if was != current]


def _entry_digest_errors(lean: LeanRun, row: dict) -> list[str]:
    recorded, now = _digests(lean, row)
    entry = PROVEN_DIGESTS[-1]
    same = recorded.get(entry) == now.get(entry)
    return [] if same else [f"{CHANGED}: {row['id']}: its contract entry differs from its record"]


ROW_CHECKS = (_record_errors, _test_file_errors, _file_digest_errors, _entry_digest_errors)


def audit_errors(run: Run, rows: list[dict], projected: list[dict]) -> list[str]:
    """The first of AUDIT_CHECKS that fails. Why a second record: a red record can be edited as
    easily as the test it vouches for; the audit's target_sha256, checked when the audit was
    accepted (lt_run.advance_audit), is the record a forger must also rewrite (verifier M1)."""
    for check in AUDIT_CHECKS:
        if errors := check(run, rows, projected):
            return errors
    return []


def _accepted_audit(run: Run) -> tuple[Path, dict]:
    """The final round's tests audit and its document (`{}` when there is no file)."""
    path = run.file("audit", run.state["round"])
    return path, read_json(path) if path.is_file() else {}


def _audit_clean_errors(run: Run, rows: list[dict], projected: list[dict]) -> list[str]:
    """The final round has a CLEAN audit of that round: the one DONE accepted."""
    path, doc = _accepted_audit(run)
    if doc.get("verdict") == "CLEAN" and doc.get("round") == run.state["round"]:
        return []
    return [f"{AUDIT_UNPROVEN}: no CLEAN audit accepted the final round: {_rel(run, path)}"]


def _audit_digest_errors(run: Run, rows: list[dict], projected: list[dict]) -> list[str]:
    """The audit's target_sha256 is the tests digest of the files now, each stub as recorded."""
    path, doc = _accepted_audit(run)
    now = tests_digest(run.project, run.file("write", run.state["round"]),
                       run.folder / run.state["evaluation"], rows, _accepted_stubs(run, projected))
    if doc.get("target_sha256") == now:
        return []
    return [f"{AUDIT_UNPROVEN}: the tests differ from what {_rel(run, path)} accepted, or a "
            "stub was CRLF or held several digests when red-checked (unprovable)"]


AUDIT_CHECKS = (_audit_clean_errors, _audit_digest_errors)


def _accepted_stubs(run: Run, projected: list[dict]) -> dict[str, str]:
    """Each stub file's digest as the red records hold it. Why joined: a stub with more than one
    recorded digest cannot be the one file the audit saw, and a joined value matches no digest."""
    return {rel: "+".join(digests) for rel, digests in _recorded_stubs(run, projected).items()}


def _recorded_stubs(run: Run, projected: list[dict]) -> dict[str, list[str]]:
    """Per stub file, every digest the rows' red records hold for it, sorted."""
    lean = LeanRun(run.project, run.folder, run.state, projected)
    recorded = [read_json(red_record_path(lean, row["id"]))["digests"].get("stubs", {})
                for row in projected]
    return {rel: sorted({d[rel] for d in recorded if rel in d})
            for rel in lt_kept.stub_paths(projected)}


def _rel(run: Run, path: Path) -> str:
    return path.relative_to(run.folder).as_posix()


def regenerated_stubs(projected: list[dict], root: Path) -> dict[str, Path]:
    """Each stub file of the rows, written under `root` as STUB_HEADER and, per symbol (a class
    before its methods), its signature with `raise NotImplementedError` (a class: `pass`, its
    stub methods nested in it); returns where each was written."""
    sources = {}
    for rel in lt_kept.stub_paths(projected):
        stubs = {(s["symbol"].count("."), s["symbol"]): s["signature"] for r in projected
                 for s in r["stubs"] if s["path"] == rel}
        module = ast.parse(STUB_HEADER)
        for (_, symbol), signature in sorted(stubs.items()):
            _place(module, symbol.split("."), signature)
        sources[rel] = root / rel
        sources[rel].parent.mkdir(parents=True, exist_ok=True)
        sources[rel].write_text(ast.unparse(module) + "\n", encoding="utf-8")
    return sources


def _place(scope: ast.Module | ast.ClassDef, path: list[str], signature: str) -> None:
    """Put the stub of `signature` at `path` in `scope`, inside its class (a bare one when the
    class is no stub of its own)."""
    if len(path) == 1:
        body = "pass" if signature.lstrip().startswith("class") else "raise NotImplementedError"
        scope.body.append(ast.parse(f"{signature.strip().rstrip(':')}:\n    {body}").body[0])
        return
    owner = next((n for n in scope.body if isinstance(n, ast.ClassDef) and n.name == path[0]), None)
    if owner is None:
        owner = ast.parse(f"class {path[0]}:\n    pass").body[0]
        scope.body.append(owner)
    _place(owner, path[1:], signature)


def _record(run: Run, projected: list[dict], sources: dict[str, Path]) -> dict:
    """Where the rebuilt kept files came from: per test its red record, the audit that accepted
    them, per stub both digests."""
    lean = LeanRun(run.project, run.folder, run.state, projected)
    records = {row["id"]: red_record_path(lean, row["id"]) for row in projected}
    audit, recorded = _accepted_audit(run)[0], _recorded_stubs(run, projected)
    return {"at": datetime.now(UTC).isoformat(timespec="seconds"), "from": "red evidence",
            "tool": {"script": Path(__file__).name, "sha256": text_sha256(Path(__file__))},
            "tests": {tid: {"red_record": _rel(run, path), "sha256": sha256_file(path)}
                      for tid, path in records.items()},
            "audit": {"path": _rel(run, audit), "sha256": sha256_file(audit)},
            "stubs": {rel: {"recorded": recorded.get(rel, []), "rebuilt": sha256_file(source)}
                      for rel, source in sources.items()}}
