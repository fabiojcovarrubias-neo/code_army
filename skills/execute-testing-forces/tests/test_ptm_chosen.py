"""Which mutants a run plants (schema D26): none by default, every one with `--mutants all`, and with an
audited list exactly those, in focused and `--full` runs; a list that was not audited or does not match the
code is refused, and a run with one ends only when a test the list expects catches each mutant."""

from __future__ import annotations

import json
import re
import sys

import pytest
from conftest import ptm_cli, ptm_state
from ptm_baseline import production_files
from ptm_checkpoint import stale_tests
from ptm_chosen import (
    _gremlins_of,
    chosen_items,
    chosen_report,
    chosen_summary,
    planted_errors,
    take_chosen,
    uncaught,
)
from ptm_run import Run
from test_ptm_run import ADULT, TOTAL, project_with, run_folder
from tf_loop import GateError, read_json, sha256_file

LIMITS = "src/calc/limits.py"  # no test entry names it
CORE = "src/calc/core.py"
FILES = {LIMITS: "def at_least(a, b):\n    return a >= b\n",
         CORE: "from calc.limits import at_least\n\n\ndef is_adult(age):\n    return at_least(age, 18)\n\n\n"
               "def total(a, b):\n    return a + b + 0\n"}
ADULT_RULE = {"file": LIMITS, "line": 2, "change": ">= to <", "behavior": "an adult is let in", "tests": ["T1"]}
SUM_RULE = {"file": CORE, "line": 9, "change": "+ to -", "nth": 1, "behavior": "the price is the sum", "tests": ["T2"]}
SURVIVOR = dict(ADULT_RULE, change=">= to >")  # no test tries the age 18


def approve(project, mutants: list[dict], files=(LIMITS, CORE), **audit) -> str:
    path = project.parent / "critical.json"
    path.write_text(json.dumps({"files": {f: sha256_file(project / f) for f in files}, "mutants": mutants}),
                    encoding="utf-8")
    tests = ("tests/test_adult.py", "tests/test_total.py")
    path.with_name("critical.audit.json").write_text(json.dumps({
        "list_sha256": sha256_file(path), "verdict": "PASS", "critical_or_major": [],
        "test_files": {t: sha256_file(project / t) for t in tests}, **audit}), encoding="utf-8")
    return str(path)


def start(tmp_path, monkeypatch, mutants, **audit):
    project, contract = project_with(tmp_path, FILES, [ADULT, TOTAL], monkeypatch)
    return project, ptm_cli("init", "r1", "--contract", str(contract), "--python", sys.executable,
                            "--mutants", approve(project, mutants, **audit))


def start_unlisted(tmp_path, monkeypatch, *options):
    project, contract = project_with(tmp_path, FILES, [ADULT, TOTAL], monkeypatch)
    code, out = ptm_cli("init", "r1", "--contract", str(contract), "--python", sys.executable, *options)
    assert code == 0, out
    return project


def report_of_run(project) -> dict:
    return json.loads((run_folder(project) / "report.json").read_text(encoding="utf-8"))


def advance_until(project, phase: str, *options: str) -> str:
    for _ in range(12):
        code, out = ptm_cli(*options, "advance")
        assert code == 0, out
        if ptm_state(project)["phase"] == phase:
            return out
    raise AssertionError(out)


@pytest.mark.parametrize("options", [(), ("--full",)], ids=["focused", "full"])
def test_exactly_the_approved_mutants_are_planted_and_the_report_says_what_is_not_proven(
        tmp_path, monkeypatch, options):
    project, (code, out) = start(tmp_path, monkeypatch, [ADULT_RULE])
    assert code == 0, out
    out = advance_until(project, "DONE", *options)
    assert "Only the 1 approved critical mutants were planted" in out and "not proven with mutants: T2." in out
    sessions = [json.loads(p.read_text(encoding="utf-8"))["results"]
                for p in (run_folder(project) / "gremlins").glob("session-*.json")]
    assert sessions and all([(r["line_number"], r["description"]) for r in rows] == [(2, ">= to <")] for rows in sessions)
    report = json.loads((run_folder(project) / "report.json").read_text(encoding="utf-8"))
    assert report["mutation"]["killed"] == 1 and report["chosen_mutants"]["audited_not_proven_with_mutants"] == ["T2"]


@pytest.mark.parametrize("options", [(), ("--full",)], ids=["focused", "full"])
def test_a_run_without_a_list_plants_no_mutant_and_its_report_says_so(tmp_path, monkeypatch, options):
    project = start_unlisted(tmp_path, monkeypatch)
    out = advance_until(project, "DONE", *options)
    assert "No mutant was planted" in out and "were audited" not in out
    assert ptm_state(project)["session"] == 0
    assert report_of_run(project)["chosen_mutants"] == {"list": "none", "mutants": []}


def test_all_plants_every_mutant(tmp_path, monkeypatch):
    project = start_unlisted(tmp_path, monkeypatch, "--mutants", "all")
    advance_until(project, "COMPARISON")
    run = Run(run_folder(project))
    planted = [(m["line"], m["description"]) for m in read_json(run.folder / "mutants.json")["mutants"]]
    made = [(line, change) for _, line, change in _gremlins_of(run, [CORE])[CORE]]
    assert made and sorted(planted) == sorted(made)
    assert chosen_report(run, []) is None


def test_a_run_started_before_the_default_changed_still_plants_every_mutant(tmp_path, monkeypatch):
    run = Run(run_folder(start_unlisted(tmp_path, monkeypatch)))
    assert run.state["chosen"] == []
    run.state["mutants_file"] = None
    take_chosen(run)
    assert run.state["chosen"] is None
    run.state["chosen"] = []
    del run.state["mutants_file"]
    take_chosen(run)
    assert run.state["chosen"] is None


@pytest.mark.parametrize("options", [(), ("--full",)], ids=["focused", "full"])
def test_a_list_without_a_mutant_runs_the_tests_and_no_session(tmp_path, monkeypatch, options):
    project, (code, out) = start(tmp_path, monkeypatch, [])
    assert code == 0, out
    advance_until(project, "DONE", *options)
    assert ptm_state(project)["session"] == 0


@pytest.mark.parametrize(("mutant", "audit", "why"), [
    (ADULT_RULE, {"list_sha256": "0" * 64}, "another version of the list"),
    (ADULT_RULE, {"verdict": "REVISE"}, "did not pass"),
    (ADULT_RULE, {"critical_or_major": ["a missing rule"]}, "did not pass"),
    (ADULT_RULE, {"test_files": {}}, "does not cover this test file"),
    (ADULT_RULE, {"test_files": {"tests/test_adult.py": "0" * 64, "tests/test_total.py": "0" * 64}}, "audited version"),
    (dict(ADULT_RULE, line=1), {}, "no such mutant"),
    ({k: v for k, v in SUM_RULE.items() if k != "nth"}, {}, "`nth`"),
    (dict(ADULT_RULE, tests=["T9"]), {}, "no test T9"),
    (dict(ADULT_RULE, behavior=""), {}, "none of them empty")])
def test_a_list_that_was_not_audited_or_does_not_match_is_refused(tmp_path, monkeypatch, mutant, audit, why):
    project, (code, out) = start(tmp_path, monkeypatch, [mutant], **audit)
    assert code == 1 and why in out and ptm_state(project)["phase"] == "INIT"


def test_the_list_is_refused_once_a_listed_file_changes(tmp_path, monkeypatch):
    project, (code, out) = start(tmp_path, monkeypatch, [ADULT_RULE])
    assert code == 0, out
    advance_until(project, "MUTATION")
    (project / LIMITS).write_text(FILES[LIMITS] + "# edited\n", encoding="utf-8")
    with pytest.raises(GateError, match=re.escape(LIMITS)):
        take_chosen(Run(run_folder(project)))
    assert ptm_cli("advance")[0] == 1 and ptm_state(project)["session"] == 0


@pytest.mark.parametrize("phase", ["MUTATION", "FINAL"])
def test_a_listed_file_outside_the_tested_packages_cannot_change_unnoticed(tmp_path, monkeypatch, phase):
    rate = "src/billing/rate.py"
    files = {"src/billing/__init__.py": "", rate: FILES[LIMITS],
             CORE: FILES[CORE].replace("calc.limits", "billing.rate")}
    project, contract = project_with(tmp_path, files, [ADULT, TOTAL], monkeypatch)
    listed = approve(project, [dict(ADULT_RULE, file=rate)], files=(rate,))
    code, out = ptm_cli("init", "r1", "--contract", str(contract), "--python", sys.executable, "--mutants", listed)
    assert code == 0, out
    advance_until(project, phase)
    (project / rate).write_text(FILES[LIMITS].replace(">=", ">"), encoding="utf-8")
    assert ptm_cli("advance")[0] == 1 and not (run_folder(project) / "report.json").exists()
    run = Run(run_folder(project))
    assert {t["id"] for t in stale_tests(run, run.tests())} == {"T1"}  # the green test that runs it, not the other


def test_the_code_digest_covers_a_listed_file_among_the_tests(tmp_path, monkeypatch):
    project, (code, out) = start(tmp_path, monkeypatch, [ADULT_RULE])
    assert code == 0, out
    run = Run(run_folder(project))
    run.state["testpaths"].append("src/calc")
    assert project / LIMITS in production_files(run)
    run.state["chosen"] = None  # with `all` nothing among the tests is production code, a stub's file included
    assert production_files(run) == []


def test_the_run_does_not_end_while_an_approved_mutant_survives(tmp_path, monkeypatch):
    project, (code, out) = start(tmp_path, monkeypatch, [SURVIVOR])
    assert code == 0, out
    advance_until(project, "IMPROVEMENT")
    run = Run(run_folder(project))
    item, = run.state["improvement_items"]
    run.state["improvement"] = {item: {"verdict": "equivalent", "reason": "closed without a test"}}
    run.save()
    for _ in range(6):
        code, out = ptm_cli("advance")
        if code:
            break
    assert "cannot finish" in out and ptm_state(project)["phase"] == "FINAL"
    assert not (run_folder(project) / "report.json").exists()


def test_only_an_expected_test_or_one_written_for_it_counts_as_catching_a_mutant(tmp_path, monkeypatch):
    project, (code, out) = start(tmp_path, monkeypatch, [ADULT_RULE, SUM_RULE])
    assert code == 0, out
    run = Run(run_folder(project))
    first, second = run.state["chosen"]

    def rows(**changed):
        return [{"id": m["id"], "line": m["line"], "description": m["change"], "class": "killed",
                 "killed_by": m["tests"]} | (changed if m is first else {}) for m in (first, second)]

    assert uncaught(run, rows()) == [] and chosen_items(run, rows()) == []
    assert len(uncaught(run, rows(killed_by=["T2"]))) == 1
    assert chosen_items(run, rows(killed_by=["T2"])) == [f"{first['id']}@T1"]
    assert chosen_items(run, rows(**{"class": "survived", "killed_by": []})) == [first["id"]]
    with pytest.raises(GateError, match="without a verdict"):
        chosen_items(run, rows(**{"class": "timeout", "killed_by": []}))
    run.state["improved_tests"] = ["T3"]  # added or strengthened by this run, for any listed mutant
    assert uncaught(run, rows(killed_by=["T3"])) == []

    assert planted_errors(run, rows(), whole=True) == []
    assert planted_errors(run, rows()[:1], whole=True) and not planted_errors(run, rows()[:1], whole=False)
    assert planted_errors(run, rows(line=3), whole=False)

    run.state.update(built_pieces=True, left_out=["T2"])
    take_chosen(run)
    assert [m["id"] for m in run.state["chosen"]] == [first["id"]] and run.state["chosen_waiting"] == [SUM_RULE]
    assert "Not planted yet" in "\n".join(chosen_summary({"chosen_mutants": chosen_report(run, [])}))
