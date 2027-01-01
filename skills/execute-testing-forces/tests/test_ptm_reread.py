"""A run at DONE re-reads a changed source test contract (CODE_COMMANDER_CONTRACT_V3.2 §3.6.3
item 9). Each test drives `ptm_run.py resume` on a real run folder: one run is driven through real
Gremlins sessions to its own DONE once, and restored before each test at the same path (a run
records absolute paths). The source is edited as a scoped deploy run would leave it.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import ptm_baseline
import pytest
from conftest import edit_state, ptm_cli, ptm_state
from ptm_improve import proving_test
from ptm_run import Run
from test_ptm_cc_flow import run_to_done
from test_ptm_diagnosis import FIXED, audit, check, diagnose, diagnosis, red_run, write
from test_ptm_improve import DESIGN, EDGE, improving, round_file, triage
from test_ptm_run import ADULT, TOTAL, baseline, init, project_with, run_folder
from tf_loop import sha256_file

# test_edge exists from the start, in T1's file, but no contract entry names it yet.
FILES = {"tests/test_adult.py": ("from calc.core import is_adult\n\n\ndef test_adult():\n    assert is_adult(30) is True\n"
                                 "\n\ndef test_edge():\n    assert is_adult(18) is True\n    assert is_adult(17) is False\n"),
         "src/calc/other.py": "def other(x):\n    return x + 1\n",
         "src/apart.py": "def apart(x):\n    return x\n",
         "tests/test_total.py": "from calc.core import total\n\n\ndef test_total():\n    assert total(2, 0) == 2\n"}


@pytest.fixture(scope="module")
def done_template(tmp_path_factory):
    """A project driven once to the run's own DONE, and its snapshot."""
    folder = tmp_path_factory.mktemp("done")
    with pytest.MonkeyPatch.context() as patch:
        cpus = os.cpu_count() or 1
        patch.setattr(ptm_baseline, "cpu_reading", lambda: (cpus, float(cpus)))  # as conftest pins it
        project, contract = project_with(folder, FILES, [ADULT, TOTAL], patch)
        assert init(project, contract)[0] == 0
        baseline(project)
        run_to_done(project)
    shutil.copytree(project, folder / "snapshot")
    return project, folder / "snapshot"


@pytest.fixture
def done(done_template, monkeypatch):
    project, snapshot = done_template
    shutil.rmtree(project)
    shutil.copytree(snapshot, project)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    return project


def source_of(project: Path) -> Path:
    return Path(ptm_state(project)["contract_source"])


def edit_source(project: Path, change) -> dict:
    """The source contract after `change(doc)`, as its owner would leave it."""
    doc = json.loads(source_of(project).read_text(encoding="utf-8"))
    change(doc)
    source_of(project).write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return doc


def entry(doc: dict, test_id: str) -> dict:
    return next(t for t in doc["tests"] if t["id"] == test_id)


def edge_entry(doc: dict, test_id: str = "T3") -> dict:
    """A contract entry for test_edge, which tests/test_adult.py already holds."""
    return dict(entry(doc, "T1"), id=test_id, test_name="test_edge", title="eighteen is the boundary")


def copy_of(project: Path) -> dict:
    return json.loads((run_folder(project) / "contract.json").read_text(encoding="utf-8"))


def files_of(project: Path) -> tuple[bytes, bytes]:
    return tuple((run_folder(project) / name).read_bytes() for name in ("state.json", "contract.json"))


def resumed(project: Path) -> dict:
    code, out = ptm_cli("resume")
    assert code == 0 and ptm_state(project)["phase"] == "BASELINE", out
    return copy_of(project)


def refused(project: Path) -> str:
    """`resume` refused, with the state and the run's contract byte-identical."""
    before = files_of(project)
    code, out = ptm_cli("resume")
    assert code == 1 and files_of(project) == before, out
    return out


def strengthen(project: Path, test_id: str, outcome: str) -> None:
    """The run's own copy as ptm_improve.accept leaves it after an accepted `strengthen`."""
    run = Run(run_folder(project))
    contract = run.contract
    kept = next(t for t in contract["tests"] if t["id"] == test_id)
    kept["then"] = kept["then"] + [outcome]
    run.save_contract(contract)


def add_improvement(project: Path, gremlin: str = "g1") -> dict:
    """The accepted improvement test T3 in the run's copy: ptm_improve's own entry for an audited design."""
    run = Run(run_folder(project))
    write(run.folder / "design" / gremlin / "r1.json", DESIGN | {"round": 1, "mutant": gremlin})
    run.state["improvement"] = {gremlin: {
        "verdict": "weak_assertion", "design": f"design/{gremlin}/r1.json", "test": "T3",
        "verdict_after": "accepted", "proof": {"covers": [gremlin], "kept": [gremlin]}}}
    (project / "tests" / "test_edge.py").write_text(EDGE, encoding="utf-8")
    contract, added = run.contract, proving_test(run, gremlin)
    contract["added_tests"].append(added)
    run.save_contract(contract)
    run.save()
    return added


def written_back(doc: dict, added: dict) -> dict:
    """The source's entry of an improvement test: the deploy run's own wording of the same test."""
    return dict(entry(doc, "T1"), id=added["id"], test_file=added["test_file"], test_name=added["test_name"],
                title="the deploy run's own title")


def advance_until(project: Path, phase: str) -> None:
    while ptm_state(project)["phase"] != phase:
        code, out = ptm_cli("advance")
        assert code == 0, out


def mutants(project: Path) -> dict[str, dict]:
    return {m["id"]: m for m in json.loads((run_folder(project) / "mutants.json").read_text(encoding="utf-8"))["mutants"]}


def rerun_mutants(project: Path, session: int | None = None) -> set[str]:
    """The mutants a session (default the last) really ran: a row the Gremlins cache served has no
    `selected_tests`."""
    report = run_folder(project) / "gremlins" / f"session-{session or ptm_state(project)['session']}.json"
    return {r["gremlin_id"] for r in json.loads(report.read_text(encoding="utf-8"))["results"] if "selected_tests" in r}


def ran(record: dict) -> set[str]:
    return {test_id for test_id, result in record["tests"].items() if result["outcomes"]}


# ---------------------------------------------------------------- when a run at DONE resumes


def test_an_unchanged_source_is_refused_at_done_as_before(done):
    assert "built-pieces" in refused(done)


BAD_SOURCES = {
    "missing": lambda path, doc: path.unlink(),
    "not JSON": lambda path, doc: path.write_text("{", encoding="utf-8"),
    "another schema": lambda path, doc: path.write_text(json.dumps(doc | {"schema": "testing-forces/0"}), encoding="utf-8"),
    "no test": lambda path, doc: path.write_text(json.dumps(doc | {"tests": []}), encoding="utf-8"),
    "a missing field": lambda path, doc: path.write_text(json.dumps(doc | {"tests": [
        {k: v for k, v in t.items() if k != "stubs"} for t in doc["tests"]]}), encoding="utf-8"),
    "one id twice": lambda path, doc: path.write_text(
        json.dumps(doc | {"tests": [*doc["tests"], doc["tests"][0]]}), encoding="utf-8"),
    "no id": lambda path, doc: path.write_text(json.dumps(doc | {"tests": [
        {k: v for k, v in t.items() if k != "id"} for t in doc["tests"]]}), encoding="utf-8"),
    "a pin not installed": lambda path, doc: path.write_text(
        json.dumps(doc | {"test_deps": {"no_such_package_x": "1.0"}}), encoding="utf-8"),
}


@pytest.mark.parametrize("bad", BAD_SOURCES)
def test_a_bad_or_missing_source_is_refused_with_the_run_untouched(done, bad):
    source = source_of(done)
    BAD_SOURCES[bad](source, json.loads(source.read_text(encoding="utf-8")))
    out = refused(done)
    assert {"missing": "test_contract.json", "not JSON": "not readable JSON", "another schema": "schema must be",
            "no test": "lists no test", "a missing field": "missing stubs", "one id twice": "T1",
            "no id": "id of its own", "a pin not installed": "no_such_package_x"}[bad] in out


def test_a_run_folder_that_kept_no_source_is_refused_on_a_changed_source(done):
    """A folder made before item 9: without the source as last read, no strengthened test could be told
    from a changed one."""
    shutil.rmtree(run_folder(done) / "sources", ignore_errors=True)
    edit_source(done, lambda doc: entry(doc, "T2").update(title="new"))
    assert "new run" in refused(done)


# ---------------------------------------------------------------- the merge


def test_a_changed_source_replaces_its_changed_entries_and_keeps_the_strengthened_ones(done):
    strengthen(done, "T1", "18 is an adult")
    added = add_improvement(done)
    edit_state(done, improved_tests=["T1", "T2"])

    def change(doc):
        entry(doc, "T2").update(risk="high", then=["2 and 0 make 2"])
        doc["tests"].insert(0, edge_entry(doc, "T4"))
        doc["component"]["name"] = "renamed"

    before = copy_of(done)
    doc = edit_source(done, change)
    merged = resumed(done)
    assert merged == doc | {"tests": [entry(doc, "T4"), entry(before, "T1"), entry(doc, "T2")],
                            "added_tests": [added], "source_sha256": sha256_file(source_of(done))}
    assert "18 is an adult" in entry(merged, "T1")["then"] and entry(merged, "T2")["risk"] == "high"
    state = ptm_state(done)
    assert state["contract_sha256"] == sha256_file(source_of(done)) and state["improved_tests"] == ["T1"]
    assert ran(baseline(done)) == {"T2", "T3", "T4"}  # T3 never ran in this folder; T1 is unaffected


def test_each_source_is_compared_with_the_one_the_run_last_read(done):
    """T1 is strengthened after its own change was read: the next change, T2's, must not undo it."""
    edit_source(done, lambda doc: entry(doc, "T1").update(title="new"))
    resumed(done)
    strengthen(done, "T1", "18 is an adult")
    edit_state(done, phase="DONE")
    edit_source(done, lambda doc: entry(doc, "T2").update(title="new"))
    merged = resumed(done)
    assert "18 is an adult" in entry(merged, "T1")["then"] and entry(merged, "T2")["title"] == "new"
    edit_state(done, phase="DONE")
    refused(done)  # read once: the same digest is no change


def test_an_entry_gone_from_the_source_is_dropped(done):
    edit_source(done, lambda doc: doc["tests"].remove(entry(doc, "T1")))
    merged = resumed(done)
    assert [t["id"] for t in merged["tests"]] == ["T2"]
    record = baseline(done)
    assert set(record["tests"]) == {"T2"} and ran(record) == set()


def test_a_source_changed_only_outside_its_tests_reruns_no_test(done):
    edit_source(done, lambda doc: doc["component"].update(name="renamed"))
    assert resumed(done)["component"]["name"] == "renamed"
    assert ran(baseline(done)) == set()


def test_a_new_function_in_an_existing_test_file_reruns_that_file_alone(done):
    """D25's stated limit: the dependency map does not know the new test yet, so its function counts as a
    change of T1's file (T1 reruns, the safe direction); T2, in another file, does not."""
    with (done / "tests" / "test_adult.py").open("a", encoding="utf-8") as test_file:
        test_file.write("\n\ndef test_forty():\n    assert is_adult(40) is True\n")
    edit_source(done, lambda doc: doc["tests"].append(dict(edge_entry(doc), test_name="test_forty")))
    resumed(done)
    assert ran(baseline(done)) == {"T1", "T3"}


def test_an_entry_over_a_code_root_new_to_the_run_reruns_every_test(done):
    """D25's stated limit: the production code is the packages the stubs name, so a new root counts as a
    production file added (D15, owner decision 2), though no file changed."""
    stub = {"path": "src/apart.py", "symbol": "apart", "signature": "def apart(x)"}
    edit_source(done, lambda doc: doc["tests"].append(edge_entry(doc) | {"stubs": [stub], "expected_kills": []}))
    resumed(done)
    assert ran(baseline(done)) == {"T1", "T2", "T3"}


def test_an_improvement_test_written_back_appears_once_until_the_source_changes_it(done):
    added = add_improvement(done)
    doc = edit_source(done, lambda doc: doc["tests"].append(written_back(doc, added)))
    edit_state(done, green=ptm_state(done)["green"] | {"T3": "its key"})
    merged = resumed(done)
    assert [t["id"] for t in merged["tests"]] == ["T1", "T2"] and merged["added_tests"] == [added]
    state = ptm_state(done)
    assert state["green"]["T3"] == "its key" and "g1" in state["improvement"]  # the same test: not stale
    edit_state(done, phase="DONE")
    doc = edit_source(done, lambda doc: entry(doc, "T3").update(then=["18 is an adult"]))
    merged = resumed(done)
    assert merged["tests"][2] == entry(doc, "T3") and merged["added_tests"] == []
    state = ptm_state(done)
    assert "T3" not in state["green"] and "g1" not in state["improvement"]
    edit_state(done, phase="DONE")
    edit_source(done, lambda doc: doc["tests"].remove(entry(doc, "T3")))
    assert [t["id"] for t in resumed(done)["tests"]] == ["T1", "T2"]


def test_an_improvement_test_written_back_and_then_removed_from_the_source_is_dropped(done):
    added = add_improvement(done)
    edit_source(done, lambda doc: doc["tests"].append(written_back(doc, added)))
    resumed(done)
    edit_state(done, phase="DONE")
    edit_source(done, lambda doc: doc["tests"].remove(entry(doc, "T3")))
    assert resumed(done)["added_tests"] == []


@pytest.mark.parametrize("other", [{"test_name": "test_other"}, {"test_file": "tests/test_other.py"}])
def test_a_different_test_under_an_improvement_tests_id_is_refused_by_name(done, other):
    added = add_improvement(done)
    edit_source(done, lambda doc: doc["tests"].append(written_back(doc, added) | other))
    assert "T3" in refused(done)


def test_a_new_test_over_an_unbuilt_stub_is_left_out_in_built_pieces_mode(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {"src/calc/later.py": "def later(x):\n    raise NotImplementedError\n"},
                                     [ADULT, TOTAL], monkeypatch)
    assert ptm_cli("init", "r1", "--contract", str(contract), "--python", sys.executable, "--built-pieces")[0] == 0
    edit_state(project, phase="DONE")
    refused(project)  # nothing left out, nothing newly built, the source unchanged
    stub = {"path": "src/calc/later.py", "symbol": "later", "signature": "def later(x)"}
    edit_source(project, lambda doc: doc["tests"].append(dict(edge_entry(doc), test_name="test_later", stubs=[stub])))
    resumed(project)
    assert ptm_state(project)["left_out"] == ["T3"]


# ---------------------------------------------------------------- no stale evidence of a changed test


def test_a_changed_entry_reruns_its_test_and_its_mutants_and_reopens_their_closures(done):
    """No file changes, so the Gremlins cache and every digest of a file would still serve the old verdicts."""
    rows, closed = mutants(done), ptm_state(done)["improvement"]
    of_t1 = {g for g, m in rows.items() if "T1" in m["covering"]}
    assert of_t1 & closed.keys() and closed.keys() - of_t1  # both tests left survivors, all closed
    edit_source(done, lambda doc: entry(doc, "T1").update(then=["an adult is 18 or older"]))
    resumed(done)
    assert ran(baseline(done)) == {"T1"}
    advance_until(done, "COMPARISON")
    assert rerun_mutants(done) == of_t1
    advance_until(done, "IMPROVEMENT")
    assert ptm_cli("advance")[0] == 0
    state = ptm_state(done)
    assert state["item"] in of_t1 and state["failures"] == {}
    assert {g for g in state["improvement"] if state["improvement"][g].get("verdict")} == closed.keys() - of_t1


def test_a_changed_out_of_process_test_reruns_every_mutant(done):
    """Its covering set is unknown, so any mutant may be one of its kills; an unaffected out-of-process
    test, or an entry that does not say (in process, as everywhere), widens nothing."""
    of_t2 = {g for g, m in mutants(done).items() if m["covering"] == ["T2"]}

    def reread(test_id, change) -> dict:
        edit_state(done, phase="DONE")
        edit_source(done, lambda doc: change(entry(doc, test_id)))
        resumed(done)
        return ptm_state(done)["reread"]

    assert reread("T2", lambda t: t.pop("in_process")) == {"tests": ["T2"], "out_of_process": False}
    assert reread("T1", lambda t: t.update(in_process=False)) == {"tests": ["T1"], "out_of_process": True}
    assert reread("T2", lambda t: t.update(title="new")) == {"tests": ["T2"], "out_of_process": False}
    assert reread("T1", lambda t: t.update(title="new")) == {"tests": ["T1"], "out_of_process": True}
    baseline(done)
    advance_until(done, "COMPARISON")
    lines = (run_folder(done) / "evidence" / "runs.jsonl").read_text(encoding="utf-8").splitlines()
    session = [r["session"] for r in map(json.loads, lines) if r["kind"] == "session" and r["group"] == "safe-in"][-1]
    assert of_t2 and of_t2 <= rerun_mutants(done, session)


def test_a_new_test_in_an_unchanged_file_gets_its_kills(done):
    """T1's file already held test_edge: its cached survivors were judged without it."""
    survivors = {g for g, m in mutants(done).items() if m["class"] == "survived" and m["covering"] == ["T1"]}
    edit_source(done, lambda doc: doc["tests"].append(edge_entry(doc)))
    resumed(done)
    assert ran(baseline(done)) == {"T3"}
    advance_until(done, "IMPROVEMENT")
    killed = {g for g, m in mutants(done).items() if m["class"] == "killed" and "T3" in m["killed_by"]}
    state = ptm_state(done)
    assert killed & survivors and not killed & state["improvement"].keys() and state["failures"] == {}


def test_a_dropped_test_leaves_no_kill_behind(done):
    of_t1 = {g for g, m in mutants(done).items() if "T1" in m["covering"]}
    edit_source(done, lambda doc: doc["tests"].remove(entry(doc, "T1")))
    resumed(done)
    assert ran(baseline(done)) == set()
    advance_until(done, "IMPROVEMENT")
    rows, state = mutants(done), ptm_state(done)
    assert of_t1 and all((rows[g]["class"], rows[g]["killed_by"]) == ("survived", []) for g in of_t1)
    assert state["failures"] == {} and not of_t1 & state["improvement"].keys()


def test_an_improvement_of_a_file_no_longer_mutated_is_forgotten_and_its_test_kept(done):
    """T1 and T2 move to another unit, so no session mutates core.py any more; cc_contract.md renders every
    improvement the state holds from its mutant's row."""
    gremlin = next(g for g, m in mutants(done).items() if m["file"] == "src/calc/core.py")
    added = add_improvement(done, gremlin)
    stub = {"path": "src/calc/other.py", "symbol": "other", "signature": "def other(x)"}
    edit_source(done, lambda doc: [t.update(stubs=[stub], expected_kills=[]) for t in doc["tests"]])
    resumed(done)
    baseline(done)
    advance_until(done, "IMPROVEMENT")
    assert ptm_cli("advance")[0] == 0
    item = ptm_state(done)["item"]
    assert mutants(done)[item]["file"] == "src/calc/other.py"
    assert triage(done, "weak_assertion", test="T1")[0] == 0
    code, out = round_file(done, "design", DESIGN | {"mutant": item, "test_name": "test_other",
                                                     "test_file": "tests/test_other.py"})
    assert code == 0, out
    assert f"Phase IMPROVE-{item}" in (run_folder(done) / "cc_contract.md").read_text(encoding="utf-8")
    assert copy_of(done)["added_tests"] == [added]


def test_a_green_check_record_of_an_earlier_entry_is_not_adopted_when_the_entry_returns(tmp_path, monkeypatch):
    """T1's record names its old entry; the source changes T1 and then changes it back."""
    project = red_run(tmp_path, monkeypatch)
    diagnose(project, diagnosis())
    (project / "tests" / "test_adult.py").write_text(FIXED, encoding="utf-8")
    assert ptm_cli("advance")[0] == 0 and check(project, 1)[0] == 0
    baseline(project)
    run_to_done(project)
    old = source_of(project).read_bytes()
    for text in (None, old):
        edit_state(project, phase="DONE")
        edit_source(project, lambda doc: entry(doc, "T1").update(title="new")) if text is None \
            else source_of(project).write_bytes(text)
        resumed(project)
    record = baseline(project)
    assert ran(record) == {"T1"} and record["reused_runs"] == {}


def test_a_dropped_test_that_was_fixed_does_not_break_the_next_fix_phase(tmp_path, monkeypatch):
    """cc_contract.md renders every fix the state holds, from the run's own contract entries."""
    project = red_run(tmp_path, monkeypatch)
    diagnose(project, diagnosis())
    (project / "tests" / "test_adult.py").write_text(FIXED, encoding="utf-8")
    assert ptm_cli("advance")[0] == 0 and check(project, 1)[0] == 0
    edit_state(project, phase="DONE")
    edit_source(project, lambda doc: doc["tests"].remove(entry(doc, "T1")))
    resumed(project)
    (project / "tests" / "test_total.py").write_text(
        "from calc.core import total\n\n\ndef test_total():\n    assert total(2, 3) == 6\n", encoding="utf-8")
    baseline(project)
    doc = diagnosis(test="T2")
    audit(write(run_folder(project) / "diagnosis" / "T2" / "r1.json", doc), 1)
    code, out = ptm_cli("advance")
    text = (run_folder(project) / "cc_contract.md").read_text(encoding="utf-8")
    assert code == 0 and "FIX-T2" in text and "FIX-T1" not in text, out


def accept_item(project: Path, design: dict, test_id: str, test_file: str, text: str) -> str:
    """The current item closed by the designed test, written, done, checked and accepted."""
    item = ptm_state(project)["item"]
    assert triage(project, "weak_assertion", test="T1")[0] == 0
    code, out = round_file(project, "design", design | {"mutant": item})
    assert code == 0, out
    (project / test_file).write_text(text, encoding="utf-8")
    code, out = ptm_cli("advance")
    assert code == 0, out
    code, out = round_file(project, "checks", {"test": test_id, "test_file_sha256": sha256_file(project / test_file),
                                               "verdict": "MATCH", "findings": []})
    assert code == 0, out
    return item


def test_a_reread_keeps_what_the_run_itself_improved(tmp_path, monkeypatch):
    """§10 "Contract re-read" on real evidence: T1 strengthened and T3 added by IMPROVEMENT, T3 then written
    back to the source as the repair-one-test step does, and only T2 changed."""
    project = improving(tmp_path, monkeypatch)
    assert ptm_cli("advance")[0] == 0
    strengthened = accept_item(
        project, {"action": "strengthen", "strengthen": "T1", "added_then": ["18 is an adult"],
                  "killed_by": "assert is_adult(18) is True"}, "T1", "tests/test_adult.py",
        "from calc.core import is_adult\n\n\ndef test_adult():\n    assert is_adult(30) is True\n"
        "    assert is_adult(18) is True\n")
    new = accept_item(project, DESIGN, "T3", "tests/test_edge.py", EDGE)
    run_to_done(project)
    added = copy_of(project)["added_tests"]
    of_t2 = {g for g, m in mutants(project).items() if "T2" in m["covering"]}

    def reread(change) -> set[str]:
        """What the next session reruns after `change` is re-read; the improvements stay, only T2 runs."""
        edit_source(project, change)
        merged = resumed(project)
        assert [t["id"] for t in merged["tests"]] == ["T1", "T2"] and merged["added_tests"] == added
        assert "18 is an adult" in entry(merged, "T1")["then"]
        assert ptm_state(project)["reread"]["tests"] == ["T2"]
        assert ran(baseline(project)) == {"T2"}
        advance_until(project, "COMPARISON")
        return rerun_mutants(project)

    def write_back(doc):
        doc["tests"].append(written_back(doc, added[0]))
        entry(doc, "T2").update(then=["2 and 3 make 5"])

    # Gremlins keys its cache on the text of the covering tests' files: no cached session has seen the
    # files as the improvements left them, so their mutants rerun once too. The second time only T2's do.
    assert of_t2 and of_t2 <= reread(write_back)
    run_to_done(project)
    assert reread(lambda doc: entry(doc, "T2").update(then=["2 and 3 make five"])) == of_t2
    run_to_done(project)
    report = json.loads((run_folder(project) / "report.json").read_text(encoding="utf-8"))
    assert {(i["item"], i["test"]) for i in report["improvements"]} == {(strengthened, "T1"), (new, "T3")}


# ---------------------------------------------------------------- the run-start probe (CC3-37)


def test_the_capability_is_what_the_resume_code_does(monkeypatch):
    import ptm_run

    parser = ptm_run.build_parser()
    assert ptm_run.capabilities(parser)["built_pieces"]["resume_on_changed_contract"] is True
    monkeypatch.setattr(ptm_run, "source_changed", lambda run: False)  # a resume blind to the source
    assert ptm_run.capabilities(parser)["built_pieces"]["resume_on_changed_contract"] is False
