"""The affected set: after a change only the tests and mutants it can affect run again.

Driven through the run's own commands on real projects with real pytest and pytest-gremlins runs.
Runs are observed independently of the runner by the project's own `conftest.py`
(test_ptm_evidence.OBSERVER), which logs every real pytest session.
"""

from __future__ import annotations

import json

import ptm_checkpoint
import ptm_run
import pytest
from conftest import ptm_cli, ptm_state
from test_ptm_diagnosis import diagnose, diagnosis
from test_ptm_evidence import OBSERVER, repeats, sessions
from test_ptm_improve import WEAK_ADULT, close_every_item
from test_ptm_mutation import mutation_run
from test_ptm_run import ADULT, CORE, STUBS, TOTAL, baseline, init, project_with, run_folder

ADULT_NODE, TOTAL_NODE = "tests/test_adult.py::test_adult", "tests/test_total.py::test_total"
BOTH = {"tests/test_both.py": ("from calc.core import is_adult, total\n\n\ndef test_a():\n"
                               "    assert is_adult(30) is True\n\n\ndef test_b():\n    assert total(2, 3) == 5\n")}
TEST_A = {"file": "tests/test_both.py", "name": "test_a", "stubs": [STUBS["adult"]]}
TEST_B = {"file": "tests/test_both.py", "name": "test_b", "stubs": [STUBS["total"]]}


def stale_ids(project) -> list[str]:
    run = ptm_run.Run(run_folder(project))
    return [t["id"] for t in ptm_checkpoint.stale_tests(run, run.tests())]


def baselined(tmp_path, monkeypatch, files: dict, tests: list[dict]):
    project, contract = project_with(tmp_path, dict(files, **{"conftest.py": OBSERVER}), tests, monkeypatch)
    init(project, contract)
    baseline(project)
    return project


def test_a_change_to_one_test_function_selects_only_that_test(tmp_path, monkeypatch):
    project = baselined(tmp_path, monkeypatch, BOTH, [TEST_A, TEST_B])
    both = project / "tests" / "test_both.py"
    both.write_text(BOTH["tests/test_both.py"].replace("total(2, 3) == 5", "total(3, 3) == 6"), encoding="utf-8")
    assert stale_ids(project) == ["T2"]


def test_a_changed_helper_in_a_test_file_selects_every_test_of_that_file(tmp_path, monkeypatch):
    helper = {"tests/test_both.py": BOTH["tests/test_both.py"] + "\n\ndef pair():\n    return 2, 3\n"}
    project = baselined(tmp_path, monkeypatch, helper, [TEST_A, TEST_B])
    both = project / "tests" / "test_both.py"
    both.write_text(helper["tests/test_both.py"].replace("return 2, 3", "return 3, 2"), encoding="utf-8")
    assert stale_ids(project) == ["T1", "T2"]


def test_a_test_the_rule_cannot_find_is_selected_by_any_change_to_its_file(tmp_path, monkeypatch):
    nested = {"tests/test_nest.py": ("from calc.core import is_adult, total\n\n\nclass TestOuter:\n"
                                     "    class TestInner:\n        def test_c(self):\n"
                                     "            assert is_adult(30) is True\n\n\n"
                                     "def test_d():\n    assert total(2, 3) == 5\n")}
    inner = {"file": "tests/test_nest.py", "name": "TestOuter::TestInner::test_c", "stubs": [STUBS["adult"]]}
    outer = {"file": "tests/test_nest.py", "name": "test_d", "stubs": [STUBS["total"]]}
    project = baselined(tmp_path, monkeypatch, nested, [inner, outer])
    nest = project / "tests" / "test_nest.py"
    nest.write_text(nested["tests/test_nest.py"].replace("total(2, 3) == 5", "total(3, 3) == 6"), encoding="utf-8")
    assert stale_ids(project) == ["T1", "T2"]  # T1's digest cannot be taken: it is never trusted


def test_a_module_level_change_to_a_test_file_widens_to_its_tests(tmp_path, monkeypatch):
    project = baselined(tmp_path, monkeypatch, BOTH, [TEST_A, TEST_B])
    both = project / "tests" / "test_both.py"
    both.write_text("import os\n" + BOTH["tests/test_both.py"], encoding="utf-8")
    assert stale_ids(project) == ["T1", "T2"]


def test_a_production_line_change_selects_only_the_tests_that_ran_it(tmp_path, monkeypatch):
    project = baselined(tmp_path, monkeypatch, {}, [ADULT, TOTAL])
    core = project / "src" / "calc" / "core.py"
    core.write_text(CORE.replace("return a + b", "return b + a"), encoding="utf-8")
    assert stale_ids(project) == ["T2"]


def test_a_module_level_production_change_widens_to_every_test(tmp_path, monkeypatch):
    project = baselined(tmp_path, monkeypatch, {}, [ADULT, TOTAL])
    core = project / "src" / "calc" / "core.py"
    core.write_text("LIMIT = 18\n\n\n" + CORE, encoding="utf-8")
    assert stale_ids(project) == ["T1", "T2"]


@pytest.mark.parametrize("header", ["def total(a, b=0):", "@(lambda f: f)\ndef total(a, b):"],
                         ids=["default_value", "decorator"])
def test_a_change_on_a_def_line_alone_widens_to_every_test(tmp_path, monkeypatch, header):
    """SESSION_RULINGS §7-§8.3: def and decorator lines run at import for every importer, so a change there
    (a default value, a decorator) can reach every caller: every test is selected, the body unchanged."""
    project = baselined(tmp_path, monkeypatch, {}, [ADULT, TOTAL])
    core = project / "src" / "calc" / "core.py"
    core.write_text(CORE.replace("def total(a, b):", header), encoding="utf-8")
    assert stale_ids(project) == ["T1", "T2"]


def test_an_out_of_process_test_is_selected_by_any_production_change(tmp_path, monkeypatch):
    project = baselined(tmp_path, monkeypatch, {}, [ADULT, dict(TOTAL, in_process=False)])
    core = project / "src" / "calc" / "core.py"
    core.write_text(CORE.replace("return age >= 18", "return 18 <= age"), encoding="utf-8")
    assert stale_ids(project) == ["T1", "T2"]


def test_after_the_builders_fix_only_the_affected_and_failed_tests_rerun(tmp_path, monkeypatch):
    buggy = CORE.replace(">= 18", "> 18")
    fixed_test = ("from calc.core import is_adult\n\n\ndef test_adult():\n    assert is_adult(18) is True\n")
    project = baselined(tmp_path, monkeypatch, {"src/calc/core.py": buggy, "tests/test_adult.py": fixed_test},
                        [ADULT, TOTAL])
    assert diagnose(project, diagnosis("CODE_DEFECT"))[0] == 0
    total_runs = repeats(project, TOTAL_NODE)
    (project / "src" / "calc" / "core.py").write_text(CORE, encoding="utf-8")
    assert ptm_cli("resume")[0] == 0
    assert ptm_cli("advance")[0] == 0 and ptm_state(project)["phase"] == "MUTATION"
    assert repeats(project, TOTAL_NODE) == total_runs  # T2 never ran is_adult: its green still holds
    assert repeats(project, ADULT_NODE) >= 3


def final_ready(tmp_path, monkeypatch, files=None):
    project = mutation_run(tmp_path, monkeypatch, dict(files or WEAK_ADULT, **{"conftest.py": OBSERVER}),
                           tests=(ADULT, TOTAL))
    while ptm_state(project)["phase"] in ("MUTATION", "COMPARISON"):
        assert ptm_cli("advance")[0] == 0
    close_every_item(project)
    return project


def finish(project, *flags: str) -> str:
    out = ""
    while ptm_state(project)["phase"] == "FINAL":
        code, out = ptm_cli(*flags, "advance")
        assert code == 0, out
    return out


def mutants(project, name: str) -> dict[str, dict]:
    doc = json.loads((run_folder(project) / name).read_text(encoding="utf-8"))
    return {m["id"]: (m["class"], m["killed_by"]) for m in doc["mutants"]}


def test_final_with_nothing_changed_runs_no_test_and_no_session(tmp_path, monkeypatch):
    project = final_ready(tmp_path, monkeypatch)
    log_before = len(sessions(project, "plain")) + len(sessions(project, "main"))
    session_before = ptm_state(project)["session"]
    finish(project)
    assert ptm_state(project)["phase"] == "DONE" and ptm_state(project)["session"] == session_before
    assert len(sessions(project, "plain")) + len(sessions(project, "main")) == log_before
    assert mutants(project, "mutants-final.json") == mutants(project, "mutants.json")
    report = json.loads((run_folder(project) / "report.json").read_text(encoding="utf-8"))
    assert report["final_checkpoint"]["kind"] == "final"


def test_final_reruns_only_the_mutants_a_changed_test_covers(tmp_path, monkeypatch):
    project = final_ready(tmp_path, monkeypatch)
    weaker = "from calc.core import total\n\n\ndef test_total():\n    assert total(2, 0) == 2\n"
    (project / "tests" / "test_total.py").write_text(weaker, encoding="utf-8")
    main_before, adult_before = len(sessions(project, "main")), repeats(project, ADULT_NODE)
    finish(project)
    proofs = sessions(project, "main")[main_before:]
    assert len(proofs) == 1 and TOTAL_NODE in proofs[0] and ADULT_NODE not in proofs[0]
    assert repeats(project, ADULT_NODE) == adult_before  # the final checkpoint kept T1's green
    final, accepted = mutants(project, "mutants-final.json"), mutants(project, "mutants.json")
    adult_rows = [g for g, row in accepted.items() if row[1] == ["T1"]]
    assert adult_rows and all(final[g] == accepted[g] for g in adult_rows)


def test_a_targeted_final_gives_the_verdicts_of_a_full_final(tmp_path, monkeypatch):
    weaker = "from calc.core import total\n\n\ndef test_total():\n    assert total(2, 0) == 2\n"
    verdicts = []
    for name, flags in (("targeted", ()), ("full", ("--full",))):
        project = final_ready(tmp_path / name, monkeypatch)
        (project / "tests" / "test_total.py").write_text(weaker, encoding="utf-8")
        finish(project, *flags)
        # a gremlin id's prefix hashes the project path; its `gNNN` counter is the mutation itself
        verdicts.append({g.rsplit("_", 1)[1]: v for g, v in mutants(project, "mutants-final.json").items()})
        report = json.loads((run_folder(project) / "report.json").read_text(encoding="utf-8"))
        verdicts.append({k: report["mutation"][k] for k in ("killed", "survived", "score")})
    assert verdicts[0] == verdicts[2] and verdicts[1] == verdicts[3]


def test_a_group_an_accepted_test_creates_is_classified_whole_in_final(tmp_path, monkeypatch):
    """The accepted test needs a resource, so it forms the group `serial-in`, which runs in a mirror:
    its proof keeps only its target, and FINAL must classify every mutant there, as `--full` would."""
    from test_ptm_improve import DESIGN, EDGE, improving, round_file, triage

    project = improving(tmp_path, monkeypatch)
    ptm_cli("advance")
    items = ptm_state(project)["improvement_items"]
    triage(project, "unspecified")
    triage(project, "weak_assertion", test="T1")
    locked = {"resources": ["a lock file"], "isolation": "none", "serial_with": []}
    assert round_file(project, "design", DESIGN | {"mutant": items[1], "parallel": locked})[0] == 0
    edge = project / "tests" / "test_edge.py"
    edge.write_text(EDGE, encoding="utf-8")
    code, out = ptm_cli("advance")
    assert code == 0 and ptm_state(project)["step"] == "check", out
    from tf_loop import sha256_file

    code, out = round_file(project, "checks", {"test": "T3", "test_file_sha256": sha256_file(edge),
                                               "verdict": "MATCH", "findings": []})
    assert code == 0, out
    close_every_item(project)
    finish(project)
    final = json.loads((run_folder(project) / "mutants-final.json").read_text(encoding="utf-8"))["mutants"]
    serial = json.loads((run_folder(project) / "gremlins" / "classes-final-serial-in.json").read_text(encoding="utf-8"))
    assert len(serial["rows"]) == len(final) and serial["session"] is not None
    assert all(set(m["groups"]) == {"safe-in", "serial-in"} for m in final)  # one row per mutant, ids mapped
    assert items[1] in {m["id"] for m in final if "T3" in m["killed_by"]}


def test_a_changed_fixture_named_like_a_test_selects_the_tests_of_its_file(tmp_path, monkeypatch):
    fixture = {"tests/test_both.py": ("import pytest\nfrom calc.core import is_adult, total\n\n\n@pytest.fixture\n"
                                      "def test_numbers():\n    return 2, 3\n\n\ndef test_a():\n"
                                      "    assert is_adult(30) is True\n\n\ndef test_b(test_numbers):\n"
                                      "    assert total(*test_numbers) == 5\n")}
    project = baselined(tmp_path, monkeypatch, fixture, [TEST_A, TEST_B])
    both = project / "tests" / "test_both.py"
    both.write_text(fixture["tests/test_both.py"].replace("return 2, 3", "return 3, 2"), encoding="utf-8")
    assert stale_ids(project) == ["T1", "T2"]


def test_an_item_the_accepted_test_covers_is_rechecked_before_it_opens(tmp_path, monkeypatch):
    """T3 kills an `is_adult` survivor and also the `+ to -` survivor of `total`, whose earlier covering
    test T2 its proof did not select: that row is rechecked before its item opens, and closes."""
    from test_ptm_improve import DESIGN, EDGE, round_file, triage
    from tf_loop import sha256_file

    weak_total = {"tests/test_total.py": "from calc.core import total\n\n\ndef test_total():\n    assert total(2, 0) == 2\n"}
    project = mutation_run(tmp_path, monkeypatch, dict(WEAK_ADULT, **weak_total), tests=(ADULT, TOTAL))
    while ptm_state(project)["phase"] in ("MUTATION", "COMPARISON"):
        assert ptm_cli("advance")[0] == 0
    ptm_cli("advance")
    items = ptm_state(project)["improvement_items"]
    plus = next(m["id"] for m in json.loads((run_folder(project) / "mutants.json").read_text(encoding="utf-8"))["mutants"]
                if m["description"] == "+ to -")
    assert plus in items
    triage(project, "unspecified")
    triage(project, "weak_assertion", test="T1")
    edge_plus = EDGE.replace("from calc.core import is_adult", "from calc.core import is_adult, total") + \
        "    assert total(2, 3) == 5\n"
    assert round_file(project, "design", DESIGN | {"mutant": items[1]})[0] == 0
    edge = project / "tests" / "test_edge.py"
    edge.write_text(edge_plus, encoding="utf-8")
    assert ptm_cli("advance")[0] == 0
    code, out = round_file(project, "checks", {"test": "T3", "test_file_sha256": sha256_file(edge),
                                               "verdict": "MATCH", "findings": []})
    assert code == 0, out
    state = ptm_state(project)
    assert state["improvement"][plus]["verdict"] == "killed_before_its_turn"
    row = next(m for m in json.loads((run_folder(project) / "mutants.json").read_text(encoding="utf-8"))["mutants"]
               if m["id"] == plus)
    assert "T3" in row["killed_by"]
