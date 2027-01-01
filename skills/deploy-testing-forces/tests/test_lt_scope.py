"""A scoped deploy run (Code Commander contract v3.2 §3.6.1 "Changing entries", §3.6.3 item 7;
references/schema.md "Scoped deploy run"): `init --scope <DONE run> --entries <ids>` starts a run
over those entries alone, through the normal evaluation, writing and audit, which rewrites or adds
only those entries of the DONE run's `test_contract.json` and their tests and leaves every other
entry and test unchanged. The DONE run is reached through the production clean path; its unit has
since been replaced by the real code, so the scoped run's red checks run at the kept stubs."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest
from conftest import (
    accept_evaluation,
    audit,
    digest_now,
    init_run,
    lt_cli,
    make_split_project,
    reach_done,
    split_evaluation,
    split_write,
    state_of,
    write_files,
    write_json,
)

CONTRACT = "test_contract.json"
SPLIT = "src/billing/split.py"
REAL_CODE = (
    "def split_bill(total_cents, people):\n"
    "    if type(total_cents) is not int or type(people) is not int:\n"
    "        raise TypeError('whole cents and people')\n"
    "    if people < 1 or total_cents < 0:\n"
    "        raise ValueError('out of domain')\n"
    "    base, extra = divmod(total_cents, people)\n"
    "    return [base + 1] * extra + [base] * (people - extra)\n"
)
TYPES = "tests/test_split_types.py"
PROPERTIES = "tests/test_split_properties.py"
# T4 rewritten by the scoped run: its table gains a row, its then a clause.
TYPES_REWRITTEN = (
    "import pytest\n\nfrom billing.split import split_bill\n\n\n"
    '@pytest.mark.parametrize("total, people", '
    '[(1.5, 2), ("1", 2), (True, 2), (10, 2.0), (10, False), (None, 2)])\n'
    "def test_non_int_raises_type_error(total, people):\n    with pytest.raises(TypeError):\n"
    "        split_bill(total, people)\n"
)
NEW_TEST = "tests/test_split_more.py"
NEW_TEST_SOURCE = (
    "from billing.split import split_bill\n\n\n"
    "def test_one_person_gets_the_whole_total():\n    assert split_bill(25, 1) == [25]\n"
)


@pytest.fixture(scope="module")
def done_project(tmp_path_factory):
    """One project brought to DONE through the production clean path, copied for each test."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        folder = init_run(make_split_project(tmp_path_factory.mktemp("done") / "p"), monkeypatch)
        reach_done(folder)
    return folder.parents[1]


@pytest.fixture
def parent(done_project, tmp_path, monkeypatch):
    """A copy of the DONE run whose unit the builder has since replaced by the real code."""
    project = tmp_path / "p"
    shutil.copytree(done_project, project)
    folder = project / ".lean_tests" / "r1"
    write_json(folder / "state.json", dict(state_of(folder), project=project.as_posix()))
    write_files(project, {SPLIT: REAL_CODE})
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    return folder


def start(parent: Path, entries: str, run_id: str = "s1", spec: str = "spec.md") -> tuple[int, str]:
    project = parent.parents[1]
    return lt_cli("init", run_id, "--spec", str(project / spec), "--python", sys.executable,
                  "--scope", str(parent), "--entries", entries)


def parent_files(parent: Path) -> dict[str, bytes]:
    """The DONE run's files a merge writes: its contract, state and kept files."""
    return {p.relative_to(parent).as_posix(): p.read_bytes() for p in sorted(parent.rglob("*"))
            if p.is_file() and (p.name in (CONTRACT, "state.json") or "kept" in p.parts)}


def improve_parent(parent: Path) -> None:
    """The DONE run accepts a suite improvement T5 for R4 (beyond R4's budget, by design)."""
    design = parent.parent / "improve.md"
    design.write_text("one person pays all", encoding="utf-8")
    assert lt_cli("--run", str(parent), "repair-test", "T5", "--design", str(design),
                  "--improve")[0] == 0
    write_files(parent.parents[1], {NEW_TEST: NEW_TEST_SOURCE})
    row = dict(rows("T4")[0], id="T5", rules=["R4"], kind="example", test_file=NEW_TEST,
               test_name="test_one_person_gets_the_whole_total", then=["returns [25]"])
    write_json(parent / "repair" / "r1.json", {
        "round": 1, "icaa_outcome": "VERIFIED_LOCAL", "icaa_open": [], "icaa_audits": 1,
        "evaluation_defects": [], "tests": [row]})
    code, out = lt_cli("--run", str(parent), "advance")
    assert code == 0, out


def scoped(parent: Path, entries: str) -> Path:
    code, out = start(parent, entries)
    assert code == 0, out
    return parent.parent / "s1"


def contract_of(folder: Path) -> dict:
    return json.loads((folder / CONTRACT).read_text(encoding="utf-8"))


def rows(*ids: str) -> list[dict]:
    return [r for r in split_write()["tests"] if r["id"] in ids]


def t4_rewritten() -> dict:
    row = rows("T4")[0]
    return dict(row, then=["raises TypeError", "also for None"])


def t5_added() -> dict:
    row = dict(rows("T4")[0], id="T5", rules=["R7"], kind="example", test_file=NEW_TEST,
               test_name="test_one_person_gets_the_whole_total", then=["returns [25]"])
    return row


def with_r7() -> dict:
    """The scoped evaluation of a contract that gained a seventh, still uncovered rule."""
    evaluation = split_evaluation()
    evaluation["rules"].append(dict(evaluation["rules"][-1], id="R7", statement="spec rule 7",
                                    source="spec rule 7, quoted"))
    return evaluation


def write_round(folder: Path, test_rows: list[dict]) -> tuple[int, str]:
    doc = dict(split_write(), tests=test_rows)
    write_json(folder / "write" / "r1.json", doc)
    return lt_cli("--run", str(folder), "advance")


def to_done(folder: Path, test_rows: list[dict], evaluation: dict | None = None) -> tuple[int, str]:
    accept_evaluation(folder, evaluation)
    code, out = write_round(folder, test_rows)
    assert code == 0 and state_of(folder)["phase"] == "AUDIT", out
    write_json(folder / "audit" / "r1.audit.json", audit(target=digest_now(folder)))
    return lt_cli("--run", str(folder), "advance")


# ---------------------------------------------------------------- start


def test_init_records_the_scope_it_was_given(parent):
    folder = scoped(parent, "T4,T5")
    scope = state_of(folder)["scope"]
    assert scope["entries"] == ["T4", "T5"] and Path(scope["parent"]) == parent


@pytest.mark.parametrize(("entries", "why"), [
    ("", "entries"), ("T4,T4", "T4"), ("X1", "X1"),
], ids=["none", "repeated", "not-an-id"])
def test_init_refuses_a_bad_entry_list_and_creates_nothing(parent, entries, why):
    code, out = start(parent, entries)
    assert code == 1 and why in out, out
    assert not (parent.parent / "s1").exists()


def test_init_refuses_a_cut_id_another_spec_or_a_run_without_kept_stubs(parent):
    project = parent.parents[1]
    write_json(parent / "state.json", dict(state_of(parent), cut=["T9"]))
    assert start(parent, "T9")[0] == 1
    write_files(project, {"other.md": "# Another spec\n"})
    code, out = start(parent, "T4", spec="other.md")
    assert code == 1 and "spec" in out, out
    (parent / "kept" / "rows.json").unlink()
    code, out = start(parent, "T4")
    assert code == 1 and "keeps" in out and not (parent.parent / "s1").exists(), out


def test_init_refuses_a_parent_that_is_not_done(tmp_path, monkeypatch):
    folder = init_run(make_split_project(tmp_path / "p"), monkeypatch)
    code, out = start(folder, "T4")
    assert code == 1 and "DONE" in out and not (folder.parent / "s1").exists(), out


# ---------------------------------------------------------------- write


def test_the_write_round_must_hold_exactly_the_scoped_entries(parent):
    folder = scoped(parent, "T4")
    accept_evaluation(folder)
    code, out = write_round(folder, rows("T3", "T4"))
    assert code == 1 and "T3" in out and "scope" in out, out


def test_a_rule_left_uncovered_by_the_scope_and_the_rest_is_refused(parent):
    """The scoped evaluation gains R7; no scoped row and no untouched entry covers it."""
    folder = scoped(parent, "T4")
    accept_evaluation(folder, with_r7())
    code, out = write_round(folder, [t4_rewritten()])
    assert code == 1 and "R7" in out and "no test covers" in out, out


def test_an_untouched_entry_claiming_a_changed_boundary_is_refused(parent):
    """T3 claims BD1; a fresh evaluation that gives BD1 other arguments changes what T3 means."""
    folder = scoped(parent, "T4")
    evaluation = split_evaluation()
    evaluation["boundaries"][0]["args"] = {"total_cents": 11, "people": 0}
    accept_evaluation(folder, evaluation)
    code, out = write_round(folder, [t4_rewritten()])
    assert code == 1 and "T3" in out and "BD1" in out, out


def test_a_scoped_row_in_a_production_module_is_refused(parent):
    """A scoped row's test_file is a test file: never production code, a stub or a conftest."""
    folder = scoped(parent, "T4")
    accept_evaluation(folder)
    code, out = write_round(folder, [dict(t4_rewritten(), test_file=SPLIT)])
    assert code == 1 and SPLIT in out and "test file" in out, out


def test_a_scoped_row_in_an_existing_test_file_outside_the_contract_is_refused(parent):
    """Another component's test file is no file of this contract: a scoped row may not take it."""
    write_files(parent.parents[1], {"tests/test_other.py": "def test_other():\n    assert True\n"})
    folder = scoped(parent, "T5")
    accept_evaluation(folder)
    other = dict(t5_added(), rules=["R1"], test_file="tests/test_other.py")
    code, out = write_round(folder, [other])
    assert code == 1 and "tests/test_other.py" in out and "neither a new" in out, out


def test_a_scoped_run_may_rewrite_an_improvement_beyond_its_budget(parent):
    """The DONE run's improvement T5 for R4 is beyond R4's budget by design; rewriting it keeps
    that status."""
    improve_parent(parent)
    folder = scoped(parent, "T5")
    accept_evaluation(folder)
    rewritten = dict(t5_added(), rules=["R4"], then=["returns [25] for one person"])
    code, out = write_round(folder, [rewritten])
    assert code == 0 and state_of(folder)["phase"] == "AUDIT", out


def test_scoped_rows_stay_within_their_rules_budgets(parent):
    """R4's budget of one is T3's; a scoped T5 for R4 exceeds it (only an improvement may)."""
    folder = scoped(parent, "T5")
    write_files(parent.parents[1], {NEW_TEST: NEW_TEST_SOURCE})
    accept_evaluation(folder)
    code, out = write_round(folder, [dict(t5_added(), rules=["R4"])])
    assert code == 1 and "R4" in out and "budget" in out, out


def test_a_scoped_write_counts_the_done_runs_improvements_for_coverage_only(parent):
    improve_parent(parent)
    folder = scoped(parent, "T4")
    write_files(parent.parents[1], {TYPES: TYPES_REWRITTEN})
    accept_evaluation(folder)
    code, out = write_round(folder, [t4_rewritten()])
    assert code == 0 and state_of(folder)["phase"] == "AUDIT", out


def test_an_untouched_entry_citing_a_changed_rule_is_refused(parent):
    folder = scoped(parent, "T4")
    evaluation = split_evaluation()
    evaluation["rules"][0]["statement"] = "spec rule 1, amended"
    accept_evaluation(folder, evaluation)
    code, out = write_round(folder, [t4_rewritten()])
    assert code == 1 and "T1" in out and "R1" in out, out


# ---------------------------------------------------------------- DONE and the merge


def test_a_scoped_run_rewrites_only_its_entry_at_its_kept_stub(parent):
    project = parent.parents[1]
    before = contract_of(parent)
    others = {rel: (project / rel).read_bytes()
              for rel in (PROPERTIES, "tests/test_split_rejections.py")}
    folder = scoped(parent, "T4")
    write_files(project, {TYPES: TYPES_REWRITTEN})
    code, out = to_done(folder, [t4_rewritten()])
    assert code == 0 and state_of(folder)["phase"] == "DONE", out
    after = contract_of(parent)
    assert [t for t in after["tests"] if t["id"] != "T4"] == \
        [t for t in before["tests"] if t["id"] != "T4"]
    t4 = next(t for t in after["tests"] if t["id"] == "T4")
    assert t4["then"] == ["raises TypeError", "also for None"]
    assert {rel: (project / rel).read_bytes() for rel in others} == others
    assert (project / SPLIT).read_text(encoding="utf-8") == REAL_CODE
    kept = json.loads((parent / "kept" / "expectations.json").read_text(encoding="utf-8"))
    assert any("None, 2" in row for row in kept["T4"]["table_rows"])
    assert json.loads((folder / "scope" / CONTRACT.replace(".json", ".before.json")).read_text(
        encoding="utf-8")) == before
    assert state_of(parent)["evaluation"] == "evaluation/scoped-s1.json"
    assert (parent / "evaluation" / "scoped-s1.json").is_file()
    assert (folder / "kept" / "rows.json").is_file()  # the scoped run keeps its own stubs too
    assert (project / ".lean_tests" / "current").read_text(encoding="utf-8") == parent.name
    design = project / "fix.md"
    design.write_text("drive by keyword", encoding="utf-8")
    code, out = lt_cli("--run", str(folder), "repair-test", "T4", "--design", str(design))
    assert code == 1 and "merged" in out, out  # the DONE run owns the merged entries
    code, out = start(parent=folder, entries="T4", run_id="s2")
    assert code == 1 and "merged" in out, out


def test_a_scoped_run_adds_a_new_entry(parent):
    before = contract_of(parent)
    folder = scoped(parent, "T5")
    write_files(parent.parents[1], {NEW_TEST: NEW_TEST_SOURCE})
    code, out = to_done(folder, [t5_added()], with_r7())
    assert code == 0, out
    after = contract_of(parent)
    assert after["tests"][:-1] == before["tests"] and after["tests"][-1]["id"] == "T5"
    assert "R7" in {r["id"] for r in after["rules"]}


@pytest.mark.parametrize("edit", ["sibling-constant", "production-code", "done-run",
                                  "new-conftest"])
def test_a_change_outside_the_scope_during_the_run_blocks_the_merge(parent, edit):
    """A constant beside an untouched test, the real code, or the DONE run itself changed while
    the scoped run worked: DONE would no longer leave every other entry and test unchanged."""
    project = parent.parents[1]
    folder = scoped(parent, "T4")
    write_files(project, {TYPES: TYPES_REWRITTEN})
    if edit == "sibling-constant":
        write_files(project, {PROPERTIES: (project / PROPERTIES).read_text(encoding="utf-8")
                              + "\n\nLIMIT = 99\n"})
    elif edit == "new-conftest":
        write_files(project, {"tests/more/conftest.py": "import pytest\n"})
    elif edit == "production-code":
        write_files(project, {SPLIT: REAL_CODE + "# edited\n"})
    else:
        write_json(parent / CONTRACT, dict(contract_of(parent), note="changed meanwhile"))
    before = parent_files(parent)
    code, out = to_done(folder, [t4_rewritten()])
    why = {"sibling-constant": "LIMIT", "production-code": SPLIT, "done-run": "DONE run",
           "new-conftest": "tests/more/conftest.py"}[edit]
    assert code == 1 and why in out and state_of(folder)["phase"] == "BLOCKED", out
    assert parent_files(parent) == before


def test_an_untouched_test_changed_during_the_run_blocks_the_merge(parent):
    project = parent.parents[1]
    before = parent_files(parent)
    folder = scoped(parent, "T4")
    write_files(project, {TYPES: TYPES_REWRITTEN})
    weakened = (project / PROPERTIES).read_text(encoding="utf-8").replace(
        "assert max(shares) - min(shares) <= 1", "assert max(shares) - min(shares) <= 99")
    write_files(project, {PROPERTIES: weakened})
    code, out = to_done(folder, [t4_rewritten()])
    assert code == 1 and "T2" in out and state_of(folder)["phase"] == "BLOCKED", out
    assert parent_files(parent) == before and not (folder / CONTRACT).exists()


def test_capabilities_name_the_scoped_run_and_its_options_dispatch(parent):
    caps = json.loads(lt_cli("capabilities")[1])["scoped_deploy"]
    assert caps["command"] == "init" and set(caps["options"]) == {"--scope", "--entries"}
    code, out = start(parent, "T4", run_id="probe")
    assert code == 0 and state_of(parent.parent / "probe")["scope"]["entries"] == ["T4"], out
