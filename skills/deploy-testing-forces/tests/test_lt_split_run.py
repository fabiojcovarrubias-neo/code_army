"""A split through the CLI (references/schema.md "Scoped deploy run", "A split"; Code Commander
contract v3.2 §3.6.1 "Changing entries"): `init --scope --entries T3 --split <ruling>` records the
approval, starts at WRITE on the DONE run's own evaluation, refuses a write round that does not
move T3 unchanged with the DONE contract untouched, checks the move again on the final files at
the merge, and at DONE replaces T3's entry in place by the new ones, recording the approval in the
DONE run. Nothing else is widened: the round still holds exactly the scope's entries."""

from __future__ import annotations

import json
import shutil
import sys

import pytest
from conftest import (
    TEST_FILES,
    audit,
    digest_now,
    init_run,
    lt_cli,
    make_split_project,
    reach_done,
    sha256,
    split_write,
    state_of,
    write_files,
    write_json,
)
from test_lt_scope import REAL_CODE, SPLIT
from test_lt_split import ACCEPTED, BODY, SOURCE_FILE, ruling, split_rows, split_source

CONTRACT = "test_contract.json"
WIDE_CASE = "(7, 2, [4, 3])"  # a case of T3 holding no boundary value: no boundary check sees it


@pytest.fixture(scope="module")
def done_project(tmp_path_factory):
    with pytest.MonkeyPatch.context() as monkeypatch:
        folder = init_run(make_split_project(tmp_path_factory.mktemp("done") / "p"), monkeypatch)
        reach_done(folder)
    return folder.parents[1]


@pytest.fixture(scope="module")
def wide_done_project(tmp_path_factory):
    """A DONE run whose T3 also holds WIDE_CASE."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        project = make_split_project(tmp_path_factory.mktemp("wide") / "p")
        write_files(project, {SOURCE_FILE: TEST_FILES[SOURCE_FILE].replace(
            "(0, 3, [0, 0, 0])]", f"(0, 3, [0, 0, 0]), {WIDE_CASE}]")})
        folder = init_run(project, monkeypatch)
        reach_done(folder)
    return folder.parents[1]


@pytest.fixture
def parent(done_project, tmp_path, monkeypatch):
    return copy_done(done_project, tmp_path, monkeypatch)


@pytest.fixture
def wide_parent(wide_done_project, tmp_path, monkeypatch):
    return copy_done(wide_done_project, tmp_path, monkeypatch)


def copy_done(done_project, tmp_path, monkeypatch):
    """A copy of the DONE run whose unit the builder has since replaced by the real code."""
    project = tmp_path / "p"
    shutil.copytree(done_project, project)
    folder = project / ".lean_tests" / "r1"
    write_json(folder / "state.json", dict(state_of(folder), project=project.as_posix()))
    write_files(project, {SPLIT: REAL_CODE})
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    return folder


def start(parent, doc: dict | None = None, *extra: str) -> tuple[int, str]:
    project = parent.parents[1]
    path = write_json(project / "ruling.json", doc or ruling())
    return lt_cli("init", "s1", "--spec", str(project / "spec.md"), "--python", sys.executable,
                  "--scope", str(parent), "--entries", "T3", "--split", str(path), *extra)


def write_round(folder, rows: list[dict]) -> tuple[int, str]:
    write_json(folder / "write" / "r1.json", dict(split_write(), tests=rows))
    return lt_cli("--run", str(folder), "advance")


def to_done(folder, source: str) -> tuple[int, str]:
    """The author's moved-unchanged round on `source`, a clean audit, then DONE's advance."""
    write_files(folder.parents[1], {SOURCE_FILE: source})
    code, out = write_round(folder, split_rows())
    assert code == 0 and state_of(folder)["phase"] == "AUDIT", out
    write_json(folder / "audit" / "r1.audit.json", audit(target=digest_now(folder)))
    return lt_cli("--run", str(folder), "advance")


def test_init_records_the_split_and_starts_writing_on_the_done_runs_evaluation(parent):
    code, out = start(parent)
    folder = parent.parent / "s1"
    assert code == 0, out
    state = state_of(folder)
    split = state["scope"]["split"]
    assert split["ruling"] == ruling() and split["approval"] == ruling()["approval"]
    assert split["sha256"] == sha256(parent.parents[1] / "ruling.json")
    assert state["scope"]["entries"] == ["T5", "T6"] and split["source"] == "T3"
    assert state["phase"] == "WRITE"
    assert json.loads((folder / state["evaluation"]).read_text(encoding="utf-8")) == json.loads(
        (parent / state_of(parent)["evaluation"]).read_text(encoding="utf-8"))
    code, out = lt_cli("--run", str(folder), "status")
    assert code == 0 and "lt-author" in out and "write-tests" in out, out


@pytest.mark.parametrize("approval", [{"quote": "", "message_id": "m", "time": "t"}, None],
                         ids=["empty-quote", "missing"])
def test_init_without_the_approval_refuses_and_creates_nothing(parent, approval):
    code, out = start(parent, ruling(approval=approval))
    assert code == 1 and "SPLIT_APPROVAL" in out and not (parent.parent / "s1").exists(), out


def test_split_needs_a_scope(parent):
    project = parent.parents[1]
    path = write_json(project / "ruling.json", ruling())
    code, out = lt_cli("init", "s1", "--spec", str(project / "spec.md"), "--python",
                       sys.executable, "--split", str(path))
    assert code == 1 and "--scope" in out and not (parent.parent / "s1").exists(), out


def test_a_split_moved_unchanged_replaces_the_source_entry_in_place_at_done(parent):
    before = json.loads((parent / CONTRACT).read_text(encoding="utf-8"))
    assert start(parent)[0] == 0
    folder = parent.parent / "s1"
    code, out = to_done(folder, split_source())
    assert code == 0 and state_of(folder)["phase"] == "DONE", out
    after = json.loads((parent / CONTRACT).read_text(encoding="utf-8"))
    assert [t["id"] for t in after["tests"]] == ["T1", "T2", "T5", "T6", "T4"]
    old = {t["id"]: t for t in before["tests"]}
    assert all(t == old[t["id"]] for t in after["tests"] if t["id"] in old)
    assert {k: v for k, v in after.items() if k != "tests"} == \
        {k: v for k, v in before.items() if k != "tests"}
    kept = json.loads((parent / "kept" / "rows.json").read_text(encoding="utf-8"))["rows"]
    assert [r["id"] for r in kept] == ["T1", "T2", "T5", "T6", "T4"]
    expectations = json.loads((parent / "kept" / "expectations.json").read_text(encoding="utf-8"))
    assert "T3" not in expectations and {"T5", "T6"} <= expectations.keys()
    assert "T3" in state_of(parent)["cut"]  # a removed id is never reused
    assert state_of(parent)["splits"] == [{"source": "T3", "approval": ruling()["approval"],
                                           "sha256": sha256(parent.parents[1] / "ruling.json")}]


@pytest.mark.parametrize(("source", "rows", "code"), [
    (split_source("(10, 0, ValueError)", ACCEPTED), None, "SPLIT_LOST"),
    (split_source(), split_rows(then=["changed"]), "SPLIT_THEN"),
], ids=["dropped-case", "altered-then"])
def test_a_write_round_that_does_not_move_the_source_unchanged_is_refused(parent, source, rows,
                                                                          code):
    before = (parent / CONTRACT).read_bytes()
    assert start(parent)[0] == 0
    folder = parent.parent / "s1"
    write_files(parent.parents[1], {SOURCE_FILE: source})
    out_code, out = write_round(folder, rows or split_rows())
    assert out_code == 1 and code in out and state_of(folder)["phase"] == "WRITE", out
    assert (parent / CONTRACT).read_bytes() == before


WIDE = split_source(second=f"{ACCEPTED}, {WIDE_CASE}")  # T3 of the wide run moved unchanged


@pytest.mark.parametrize(("edited", "code"), [
    (split_source(second=f"{ACCEPTED}, {WIDE_CASE}",
                  second_body=BODY.replace("== expected", "is not None")), "SPLIT_ASSERTION"),
    (split_source(), "SPLIT_LOST"),
], ids=["altered-assertion", "dropped-case"])
def test_an_edit_to_a_moved_test_after_the_write_round_blocks_at_merge(wide_parent, edited, code):
    """The write round accepted the move; an edit before DONE (T6 weakened, or WIDE_CASE
    dropped) is refused by the same check at the merge, the DONE run left as it was."""
    files = [wide_parent / CONTRACT, wide_parent / "kept" / "expectations.json"]
    before = [f.read_bytes() for f in files]
    t5, t6 = ruling()["tests"]
    wide = ruling(tests=[t5, dict(t6, cases=[*t6["cases"], WIDE_CASE])])
    assert start(wide_parent, wide)[0] == 0
    folder, project = wide_parent.parent / "s1", wide_parent.parents[1]
    write_files(project, {SOURCE_FILE: WIDE})
    out_code, out = write_round(folder, split_rows())
    assert out_code == 0 and state_of(folder)["phase"] == "AUDIT", out
    write_files(project, {SOURCE_FILE: edited})
    write_json(folder / "audit" / "r1.audit.json", audit(target=digest_now(folder)))
    out_code, out = lt_cli("--run", str(folder), "advance")
    assert out_code == 1 and code in out and state_of(folder)["phase"] == "BLOCKED", out
    assert [f.read_bytes() for f in files] == before


def test_a_module_level_change_in_the_sources_file_blocks_the_merge(parent):
    """The source's file stays watched: the moved tests may not lean on a changed constant."""
    before = (parent / CONTRACT).read_bytes()
    assert start(parent)[0] == 0
    folder = parent.parent / "s1"
    code, out = to_done(folder, split_source() + "\n\nLIMIT = 99\n")
    assert code == 1 and "LIMIT" in out and state_of(folder)["phase"] == "BLOCKED", out
    assert (parent / CONTRACT).read_bytes() == before


def test_a_merge_changing_more_than_the_source_entry_blocks(parent):
    """A spec reworded since the DONE run would change the contract's provenance: (d) refuses."""
    write_files(parent.parents[1], {"spec.md": "# Bill splitting\nSix rules, reworded.\n"})
    before = (parent / CONTRACT).read_bytes()
    assert start(parent)[0] == 0
    folder = parent.parent / "s1"
    code, out = to_done(folder, split_source())
    assert code == 1 and "SPLIT_CONTRACT" in out and state_of(folder)["phase"] == "BLOCKED", out
    assert (parent / CONTRACT).read_bytes() == before


def test_a_split_round_still_holds_exactly_the_scoped_entries(parent):
    """No other route is widened: a split round that also rewrites T4 is refused."""
    assert start(parent)[0] == 0
    folder = parent.parent / "s1"
    write_files(parent.parents[1], {SOURCE_FILE: split_source()})
    t4 = next(r for r in split_write()["tests"] if r["id"] == "T4")
    code, out = write_round(folder, [*split_rows(), dict(t4, then=["changed"])])
    assert code == 1 and "scope" in out and "T4" in out, out


def test_capabilities_name_the_split_option(parent):
    caps = json.loads(lt_cli("capabilities")[1])["scoped_deploy"]
    assert "--split" in caps["split"]
