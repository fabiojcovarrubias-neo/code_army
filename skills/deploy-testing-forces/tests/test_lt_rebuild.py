"""The one-time rebuild of a DONE run's kept files from its red evidence (references/schema.md
"Repair one test", "Kept at DONE"): `rebuild-kept` refuses a run that is not DONE, one that
already keeps anything and one missing a red record; it trusts the current tests only when every
file and entry each red record names still has its recorded sha256; and it keeps stubs
regenerated from the contract's signatures only once every test is red at them. The mutants of
test_lt_rebuild_mutants.py remove each refusal and are killed here.

The DONE run is reached through the production clean path, once per module; each test copies it,
drops its kept files (what a run made before the skill kept them holds) and replaces its stub by
the real code, as the builder does."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys

import pytest
from conftest import (
    STUB_SOURCE,
    accept_evaluation,
    init_run,
    lt_cli,
    make_split_project,
    pre_r4_done,
    reach_done,
    sha256,
    state_of,
    write_files,
    write_json,
)
from lt_contract import project_rows
from test_lt_scope import PROPERTIES, SPLIT
from test_lt_split import ruling
from test_lt_split_run import copy_done

KEPT = "kept"
WEAKENED = ("assert sum(split_bill(total, people)) == total",
            "assert sum(split_bill(total, people)) >= 0")
SUPPORT = "tests/split_cases.py"  # a support module beside the tests (every one is digested)
REJECTIONS = "tests/test_split_rejections.py"
DROPPED_CASE = (", (0, 3, [0, 0, 0])])", "])")
ALWAYS_TRUE = ("assert sum(split_bill(total, people)) == total",
               "assert sum(split_bill(total, people)) == total or True")


@pytest.fixture(scope="module")
def done_project(tmp_path_factory):
    with pytest.MonkeyPatch.context() as monkeypatch:
        project = make_split_project(tmp_path_factory.mktemp("done") / "p")
        # Why bytes: the author's files are LF (the Write tool); a red record digests a stub's
        # bytes and the audit its text, so only an LF stub is provable once the code replaced it.
        (project / SPLIT).write_bytes(STUB_SOURCE.encode())
        folder = init_run(project, monkeypatch)
        reach_done(folder)
    return folder.parents[1]


@pytest.fixture
def old(done_project, tmp_path, monkeypatch):
    """The DONE run as an older version of the skill left it: no kept files."""
    folder = copy_done(done_project, tmp_path, monkeypatch)
    shutil.rmtree(folder / KEPT)
    return folder


def rebuild(folder) -> tuple[int, str]:
    return lt_cli("--run", str(folder), "rebuild-kept")


def refused(folder, code: str, *named: str) -> str:
    """A refusal: exit 1, its `code` and every `named` path in it, nothing kept, recorded or
    changed."""
    before, kept = state_of(folder), sorted((folder / KEPT).rglob("*"))
    exit_code, out = rebuild(folder)
    assert exit_code == 1 and all(n in out for n in (code, *named)), out
    assert state_of(folder) == before and "kept_rebuilt" not in before
    assert sorted((folder / KEPT).rglob("*")) == kept and (kept or not (folder / KEPT).exists())
    return out


def contract_of(folder) -> dict:
    return json.loads((folder / "test_contract.json").read_text(encoding="utf-8"))


def forge_red_records(folder, digest: str, forged: dict[str, str]) -> None:
    """Set one digest of the red records `forged` names (test id -> value): the forger's step that
    makes each record vouch for the weakened files (the verifier's forged_red_record cases)."""
    for tid, value in forged.items():
        path = folder / "evidence" / "red" / f"{tid}.json"
        record = json.loads(path.read_text(encoding="utf-8"))
        record["digests"][digest] = value
        write_json(path, record)


def forge_test_file(folder, rel: str, weakening: tuple[str, str]) -> None:
    """Weaken a test file, then forge the red records of its tests to the weakened file."""
    project = folder.parents[1]
    write_files(project, {rel: (project / rel).read_text(encoding="utf-8").replace(*weakening)})
    tests = [entry["id"] for entry in contract_of(folder)["tests"] if entry["test_file"] == rel]
    forge_red_records(folder, "test_file", dict.fromkeys(tests, sha256(project / rel)))


# ---------------------------------------------------------------- the accepted path


def test_the_rebuild_keeps_what_done_kept_and_records_where_it_came_from(old, done_project):
    code, out = rebuild(old)
    assert code == 0, out
    original = done_project / ".lean_tests" / "r1" / KEPT
    for name in ("rows.json", "expectations.json"):  # what DONE itself kept, from the same tests
        assert json.loads((old / KEPT / name).read_text(encoding="utf-8")) == json.loads(
            (original / name).read_text(encoding="utf-8"))
    stub = (old / KEPT / "stubs" / SPLIT).read_text(encoding="utf-8")
    assert "def split_bill(total_cents, people):\n    raise NotImplementedError\n" in stub
    state = state_of(old)
    record = state["kept_rebuilt"]
    assert state["phase"] == "DONE" and record["from"] == "red evidence" and record["at"]
    assert record["tool"]["sha256"]
    ids = [t["id"] for t in contract_of(old)["tests"]]
    assert sorted(record["tests"]) == sorted(ids)
    for tid in ids:
        assert record["tests"][tid] == {
            "red_record": f"evidence/red/{tid}.json",
            "sha256": sha256(old / "evidence" / "red" / f"{tid}.json")}
    recorded = json.loads((old / "evidence/red/T1.json").read_text(encoding="utf-8"))
    assert record["stubs"] == {SPLIT: {"recorded": [recorded["digests"]["stubs"][SPLIT]],
                                       "rebuilt": sha256(old / KEPT / "stubs" / SPLIT)}}
    assert record["stubs"][SPLIT]["recorded"] != [record["stubs"][SPLIT]["rebuilt"]]


def test_the_rebuild_records_the_audit_that_accepted_the_final_round(old):
    assert rebuild(old)[0] == 0
    path = old / "audit" / "r1.audit.json"
    assert state_of(old)["kept_rebuilt"]["audit"] == {"path": "audit/r1.audit.json",
                                                     "sha256": sha256(path)}


def test_kept_files_are_never_written_before_the_rebuild_is_recorded(old, monkeypatch):
    """A stop while keeping leaves the record without kept files, never kept files unmarked."""
    import lt_kept

    def stopped(folder, *_):
        (folder / KEPT).mkdir()
        assert "kept_rebuilt" in state_of(folder), "kept files written before the record"
        raise KeyboardInterrupt

    monkeypatch.setattr(lt_kept, "keep", stopped)
    with pytest.raises(KeyboardInterrupt):
        rebuild(old)


def test_after_a_rebuild_a_scoped_split_starts(old):
    assert rebuild(old)[0] == 0
    project = old.parents[1]
    path = write_json(project / "ruling.json", ruling())
    code, out = lt_cli("init", "s1", "--spec", str(project / "spec.md"), "--python",
                       sys.executable, "--scope", str(old), "--entries", "T3", "--split", str(path))
    assert code == 0, out
    assert state_of(old.parent / "s1")["scope"]["split"]["source"] == "T3"


def test_a_test_weakened_before_the_rebuild_is_refused_and_no_scoped_run_starts(old):
    project = old.parents[1]
    text = (project / PROPERTIES).read_text(encoding="utf-8")
    write_files(project, {PROPERTIES: text.replace(*WEAKENED)})
    refused(old, "REBUILD_CHANGED", PROPERTIES)
    assert not (old / KEPT).exists()
    code, out = lt_cli("init", "s1", "--spec", str(project / "spec.md"), "--python",
                       sys.executable, "--scope", str(old), "--entries", "T1")
    assert code == 1 and not (old.parent / "s1").exists(), out


def test_a_split_before_the_rebuild_is_refused_naming_rebuild_kept(old):
    project = old.parents[1]
    path = write_json(project / "ruling.json", ruling())
    code, out = lt_cli("init", "s1", "--spec", str(project / "spec.md"), "--python",
                       sys.executable, "--scope", str(old), "--entries", "T3", "--split", str(path))
    assert code == 1 and "rebuild-kept" in out and not (old.parent / "s1").exists(), out


# ---------------------------------------------------------------- forged red records
# Each forgery rewrites the red records to match a weakened file; only the accepted audit's
# target_sha256, which the forger did not rewrite, still tells (verifier finding M1).


def test_a_dropped_case_with_forged_red_records_is_refused(old):
    forge_test_file(old, REJECTIONS, DROPPED_CASE)
    refused(old, "REBUILD_AUDIT_UNPROVEN", "audit/r1.audit.json")


def test_an_always_true_assertion_with_forged_red_records_is_refused(old):
    forge_test_file(old, PROPERTIES, ALWAYS_TRUE)
    refused(old, "REBUILD_AUDIT_UNPROVEN", "audit/r1.audit.json")


def test_an_entry_changed_with_its_row_and_forged_red_records_is_refused(old):
    write = json.loads((old / "write" / "r1.json").read_text(encoding="utf-8"))
    write["tests"][0]["then"] = ["anything at all"]
    write_json(old / "write" / "r1.json", write)
    evaluation = json.loads((old / state_of(old)["evaluation"]).read_text(encoding="utf-8"))
    projected = project_rows(write["tests"], evaluation)
    write_json(old / "test_contract.json", dict(contract_of(old), tests=projected))
    forge_red_records(old, "contract_entry", {
        row["id"]: hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
        for row in projected})
    refused(old, "REBUILD_AUDIT_UNPROVEN", "audit/r1.audit.json")


def test_a_run_whose_stub_was_crlf_when_red_checked_is_refused(tmp_path, monkeypatch):
    """A genuine run, but its red records digest the stub's CRLF bytes and the audit its text:
    the stub cannot be proven once the code replaced it, so the rebuild fails closed."""
    project = make_split_project(tmp_path / "p")
    (project / SPLIT).write_bytes(STUB_SOURCE.replace("\n", "\r\n").encode())
    folder = init_run(project, monkeypatch)
    reach_done(folder)
    shutil.rmtree(folder / KEPT)
    refused(folder, "REBUILD_AUDIT_UNPROVEN", "audit/r1.audit.json", "CRLF")


@pytest.mark.parametrize("audit", ["missing", "issues"])
def test_a_final_round_with_no_clean_audit_is_refused(old, audit):
    path = old / "audit" / "r1.audit.json"
    if audit == "missing":
        path.unlink()
    else:
        write_json(path, dict(json.loads(path.read_text(encoding="utf-8")), verdict="ISSUES"))
    refused(old, "REBUILD_AUDIT_UNPROVEN", "audit/r1.audit.json")


# ---------------------------------------------------------------- refusals


def test_a_run_that_is_not_done_is_refused(old):
    """Blocked after DONE, through the CLI: every other precondition still holds."""
    code, out = lt_cli("--run", str(old), "block", "a human stop")
    assert code == 1 and state_of(old)["phase"] == "BLOCKED", out
    refused(old, "REBUILD_NOT_DONE")


def test_a_run_that_never_reached_done_is_refused(tmp_path, monkeypatch):
    folder = init_run(make_split_project(tmp_path / "p"), monkeypatch)
    accept_evaluation(folder)
    refused(folder, "REBUILD_NOT_DONE")


@pytest.mark.parametrize("kept", ["rows.json", "stubs"], ids=["kept-file", "kept-folder"])
def test_a_run_holding_any_kept_file_or_folder_is_refused(old, kept):
    target = old / KEPT / kept
    if kept == "stubs":
        target.mkdir(parents=True)
    else:
        write_json(target, {"rows": []})
    refused(old, "REBUILD_KEPT_EXISTS", KEPT)
    assert sorted(p.name for p in (old / KEPT).iterdir()) == [kept]


def test_the_original_kept_files_are_never_overwritten(done_project, tmp_path, monkeypatch):
    folder = copy_done(done_project, tmp_path, monkeypatch)
    before = {p: p.read_bytes() for p in (folder / KEPT).rglob("*") if p.is_file()}
    refused(folder, "REBUILD_KEPT_EXISTS", KEPT)
    assert {p: p.read_bytes() for p in (folder / KEPT).rglob("*") if p.is_file()} == before


def test_a_missing_red_record_is_refused(old):
    (old / "evidence" / "red" / "T2.json").unlink()
    refused(old, "REBUILD_NO_RED_RECORD", "T2")


def test_a_red_record_that_is_not_red_is_refused(old):
    path = old / "evidence" / "red" / "T2.json"
    write_json(path, dict(json.loads(path.read_text(encoding="utf-8")), outcome="not_red"))
    refused(old, "REBUILD_NO_RED_RECORD", "T2")


def test_a_deleted_test_file_is_refused_by_its_provenance(old):
    (old.parents[1] / PROPERTIES).unlink()
    refused(old, "REBUILD_TEST_FILE_MISSING", PROPERTIES)


def test_a_red_record_lacking_a_digest_is_refused(old):
    """A record of another layout cannot prove what it does not digest."""
    path = old / "evidence" / "red" / "T1.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    del record["digests"]["contract_entry"]
    write_json(path, record)
    refused(old, "REBUILD_CHANGED", "T1")


def test_a_changed_conftest_is_refused(old):
    conftest = old.parents[1] / "tests" / "conftest.py"
    conftest.write_text(conftest.read_text(encoding="utf-8") + "\nWEAK = True\n", encoding="utf-8")
    refused(old, "REBUILD_CHANGED", "tests/conftest.py")


def test_a_support_module_added_beside_the_tests_is_refused(old):
    write_files(old.parents[1], {SUPPORT: "CASES = []\n"})
    refused(old, "REBUILD_CHANGED", SUPPORT)


def test_an_entry_changed_with_its_accepted_row_is_refused(old):
    """The write round and the contract still agree, but not with what the red check measured."""
    write = json.loads((old / "write" / "r1.json").read_text(encoding="utf-8"))
    write["tests"][0]["then"] = ["anything at all"]
    write_json(old / "write" / "r1.json", write)
    evaluation = json.loads((old / state_of(old)["evaluation"]).read_text(encoding="utf-8"))
    write_json(old / "test_contract.json",
               dict(contract_of(old), tests=project_rows(write["tests"], evaluation)))
    refused(old, "REBUILD_CHANGED", "T1")


def test_a_contract_that_is_not_the_accepted_rows_projected_is_refused(old):
    contract = contract_of(old)
    contract["tests"][0]["then"] = ["anything at all"]
    write_json(old / "test_contract.json", contract)
    refused(old, "REBUILD_CONTRACT_DRIFT", "test_contract.json")


def test_stubs_the_tests_are_not_red_at_are_refused(old):
    """The real package now imports a name the stub regenerated from its signature lacks."""
    write_files(old.parents[1], {"src/billing/__init__.py": "from billing.split import RATE\n"})
    write_files(old.parents[1], {SPLIT: "RATE = 1\n" + (old.parents[1] / SPLIT).read_text(
        encoding="utf-8")})
    refused(old, "REBUILD_NOT_RED")


def test_a_run_whose_seams_have_no_resources_is_refused(tmp_path, monkeypatch):
    """A run older still: before seam resources (an old shape), its rows cannot be projected."""
    folder = init_run(make_split_project(tmp_path / "p"), monkeypatch)
    pre_r4_done(folder)
    shutil.rmtree(folder / KEPT)
    refused(folder, "REBUILD_UNPROJECTABLE")
