"""INIT and BASELINE through the run's own commands, on real projects with real pytest runs.

Each contract is written by pass 1's own merge (conftest.pass1_contract); each test runs in its
own real pytest process, and the suite checkpoint under real coverage.
"""

from __future__ import annotations

import json
import os
import sys

import pytest
from conftest import make_project, pass1_contract, ptm_cli, ptm_state

CORE = "def is_adult(age):\n    return age >= 18\n\n\ndef total(a, b):\n    return a + b\n"
STUBS = {"adult": ("src/calc/core.py", "is_adult", "def is_adult(age)"),
         "total": ("src/calc/core.py", "total", "def total(a, b)")}
TESTS = {
    "tests/test_adult.py": "from calc.core import is_adult\n\n\ndef test_adult():\n    assert is_adult(30) is True\n",
    "tests/test_total.py": ("from calc.core import total\nfrom tests.factories import pair\n\n\n"
                            "def test_total():\n    assert total(*pair()) == 5\n"),
    "tests/factories.py": "def pair():\n    return 2, 3\n",
    "tests/__init__.py": "",
}
ADULT = {"file": "tests/test_adult.py", "name": "test_adult", "stubs": [STUBS["adult"]]}
TOTAL = {"file": "tests/test_total.py", "name": "test_total", "stubs": [STUBS["total"]]}


def project_with(tmp_path, files: dict[str, str], tests: list[dict], monkeypatch):
    project = make_project(tmp_path / "p", {"src/calc/__init__.py": "", "src/calc/core.py": CORE,
                                            **TESTS, **files})
    contract = pass1_contract(project, tests, monkeypatch)
    return project, contract


def init(project, contract, run_id: str = "r1", python: str = sys.executable) -> tuple[int, str]:
    return ptm_cli("init", run_id, "--contract", str(contract), "--python", python, "--mutants", "all")


def run_folder(project, run_id: str = "r1"):
    return project / ".proving_tests" / run_id


@pytest.fixture
def ready(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    code, out = init(project, contract)
    assert code == 0, out
    return project


# ---------------------------------------------------------------- INIT


def test_init_records_the_contract_copy_memory_and_code_digest(ready):
    state = ptm_state(ready)
    assert state["phase"] == "BASELINE"
    assert state["memory_per_worker"] >= 200 * 2**20
    assert len(state["code_sha256"]) == 64
    copy = json.loads((run_folder(ready) / "contract.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in copy["tests"]] == ["T1", "T2"] and copy["added_tests"] == []
    assert len(copy["source_sha256"]) == 64


def test_a_stub_left_unimplemented_waits_for_the_builder(tmp_path, monkeypatch):
    stubbed = CORE.replace("    return age >= 18", "    raise NotImplementedError")
    project, contract = project_with(tmp_path, {"src/calc/core.py": stubbed}, [ADULT, TOTAL], monkeypatch)
    code, out = init(project, contract)
    assert code == 0 and "WAITING_BUILDER" in out
    defects = json.loads((run_folder(project) / "defects.json").read_text(encoding="utf-8"))["defects"]
    assert [(d["test"], d["stub"]) for d in defects] == [("T1", "src/calc/core.py::is_adult")]


def test_a_changed_signature_waits_for_the_builder(tmp_path, monkeypatch):
    changed = CORE.replace("def total(a, b):", "def total(a, b, c=0):")
    project, contract = project_with(tmp_path, {"src/calc/core.py": changed}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    assert ptm_state(project)["phase"] == "WAITING_BUILDER"
    defects = json.loads((run_folder(project) / "defects.json").read_text(encoding="utf-8"))["defects"]
    assert [d["stub"] for d in defects] == ["src/calc/core.py::total"]


def test_init_refuses_a_contract_of_another_schema(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {}, [ADULT], monkeypatch)
    doc = json.loads(contract.read_text(encoding="utf-8"))
    contract.write_text(json.dumps(dict(doc, schema="testing-forces/0")), encoding="utf-8")
    code, out = init(project, contract)
    assert code == 1 and "testing-forces/1" in out
    assert not run_folder(project).exists()


def test_init_refuses_an_interpreter_without_pytest_gremlins(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {}, [ADULT], monkeypatch)
    code, out = init(project, contract, python=sys._base_executable)
    assert code == 1 and "pytest_gremlins" in out


def test_init_resolves_a_relative_interpreter_against_the_working_directory(tmp_path, monkeypatch):
    """2026-12-16: `--python .venv/Scripts/python.exe` from the project was refused as unable to
    import pytest. A relative path is resolved where it was typed, and recorded absolute, since
    sessions later run in other folders (mirrors)."""
    project, contract = project_with(tmp_path, {}, [ADULT], monkeypatch)
    monkeypatch.chdir(project)
    relative = os.path.relpath(sys.executable, project).replace("\\", "/")
    code, out = init(project, contract, python=relative)
    assert code == 0, out
    assert ptm_state(project)["python"] == os.path.abspath(sys.executable)


def test_init_names_an_interpreter_that_does_not_exist(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {}, [ADULT], monkeypatch)
    code, out = init(project, contract, python=str(tmp_path / "no-python.exe"))
    assert code == 1 and "not found" in out, out
    assert not run_folder(project).exists()


def test_init_records_the_default_improvement_scope_risk(ready):
    assert ptm_state(ready)["improvement_scope"] == "risk"


def test_init_records_the_improvement_scope_all(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {}, [ADULT], monkeypatch)
    code, out = ptm_cli("init", "r1", "--contract", str(contract), "--python", sys.executable,
                        "--improvement-scope", "all")
    assert code == 0, out
    state = ptm_state(project)
    assert state["phase"] == "BASELINE" and state["improvement_scope"] == "all"


@pytest.mark.parametrize("scope", ["everything", "ALL"])
def test_init_refuses_an_unknown_improvement_scope(tmp_path, monkeypatch, scope):
    project, contract = project_with(tmp_path, {}, [ADULT], monkeypatch)
    with pytest.raises(SystemExit) as exit_:
        ptm_cli("init", "r1", "--contract", str(contract), "--python", sys.executable,
                "--improvement-scope", scope)
    assert exit_.value.code == 2
    assert not run_folder(project).exists()


# ---------------------------------------------------------------- BASELINE


def baseline(project) -> dict:
    code, out = ptm_cli("advance")
    assert code == 0, out
    state = ptm_state(project)
    return json.loads((run_folder(project) / "runs" / f"checkpoint-{state['checkpoint']}.json")
                      .read_text(encoding="utf-8"))


def test_every_green_test_runs_three_times_and_the_run_moves_to_mutation(ready):
    record = baseline(ready)
    assert record["tests"]["T1"] == {"outcomes": ["passed"] * 3, "suite": "passed", "verdict": "green"}
    assert record["tests"]["T2"]["verdict"] == "green"
    state = ptm_state(ready)
    assert state["phase"] == "MUTATION" and set(state["green"]) == {"T1", "T2"}


def test_a_test_helper_and_the_code_it_runs_enter_the_dependency_key(ready):
    baseline(ready)
    deps = ptm_state(ready)["deps"]
    assert "tests/factories.py" in deps["T2"] and "src/calc/core.py" in deps["T2"]
    assert "tests/factories.py" not in deps["T1"]


def test_only_tests_whose_dependencies_changed_are_selected_again(ready):
    import ptm_checkpoint
    import ptm_run

    baseline(ready)
    run = ptm_run.Run(run_folder(ready))
    assert ptm_checkpoint.stale_tests(run, run.tests()) == []
    helper = ready / "tests" / "factories.py"
    helper.write_text(helper.read_text(encoding="utf-8") + "# edited\n", encoding="utf-8")
    assert [t["id"] for t in ptm_checkpoint.stale_tests(run, run.tests())] == ["T2"]


def test_a_red_test_goes_to_diagnosis_and_is_not_green(tmp_path, monkeypatch):
    wrong = {"tests/test_adult.py": "from calc.core import is_adult\n\n\ndef test_adult():\n"
                                    "    assert is_adult(3) is True\n"}
    project, contract = project_with(tmp_path, wrong, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    record = baseline(project)
    assert record["tests"]["T1"]["verdict"] == "red" and record["tests"]["T1"]["outcomes"] == ["failed"] * 3
    state = ptm_state(project)
    assert state["phase"] == "DIAGNOSIS" and state["item"] == "T1" and state["diagnose"] == ["T1"]
    assert "T1" not in state["green"] and "T2" in state["green"]


def test_a_test_that_passes_only_sometimes_is_flaky(tmp_path, monkeypatch):
    flaky = {"tests/test_adult.py": (
        "from pathlib import Path\nfrom calc.core import is_adult\n\n\ndef test_adult():\n"
        "    mark = Path(__file__).with_name('ran_once')\n    first = not mark.exists()\n"
        "    mark.touch()\n    assert is_adult(30) is first\n")}
    project, contract = project_with(tmp_path, flaky, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    (project / "tests" / "ran_once").unlink(missing_ok=True)  # init's memory run touched it
    record = baseline(project)
    assert record["tests"]["T1"]["verdict"] == "flaky"


def test_a_test_that_fails_only_in_the_suite_is_flaky(tmp_path, monkeypatch):
    # Red only under the suite's coverage: the suite's order is pinned to a seed from the contract digest
    # (ISSUES R3), so a fixture that needs test_adult to run first in the suite is red for some contracts
    # and never for others (this one runs test_total first).
    order = {"tests/test_total.py": (
        "import os\nfrom calc.core import total\n\n\ndef test_total():\n"
        "    assert total(2, 3) == (6 if os.environ.get('PTM_SUITE_NODES') else 5)\n")}
    project, contract = project_with(tmp_path, order, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    record = baseline(project)
    assert record["tests"]["T2"] == {"outcomes": ["passed"] * 3, "suite": "failed", "verdict": "flaky"}


def test_a_node_that_does_not_exist_is_missing(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {}, [ADULT, dict(TOTAL, name="test_gone")], monkeypatch)
    init(project, contract)
    record = baseline(project)
    assert record["tests"]["T2"]["verdict"] == "missing"
    assert record["tests"]["T1"] == {"outcomes": ["passed"] * 3, "suite": "passed", "verdict": "green"}


def test_a_run_that_crashes_the_interpreter_is_a_refused_attempt_not_a_verdict(tmp_path, monkeypatch):
    crash = {"tests/test_total.py": "import os\n\n\ndef test_total():\n    os._exit(3)\n"}
    project, contract = project_with(tmp_path, crash, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    code, out = ptm_cli("advance")
    assert code == 1 and "wrote no report" in out
    state = ptm_state(project)
    assert state["phase"] == "BASELINE" and state["failures"] == {"BASELINE": 1}


def test_the_dependency_map_needs_no_coverage_module_in_the_skills_own_interpreter(ready, monkeypatch):
    monkeypatch.setitem(sys.modules, "coverage", None)  # python3.12 -I has no coverage
    baseline(ready)
    deps = ptm_state(ready)["deps"]
    assert "tests/factories.py" in deps["T2"] and "src/calc/core.py" in deps["T2"]


def test_a_project_under_a_folder_with_a_pytest_config_is_judged_from_the_project_root(tmp_path, monkeypatch):
    """Without --rootdir, pytest would take the ancestor holding pytest.ini as its rootdir."""
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    project = tmp_path / "p"
    for rel, text in {"calc/__init__.py": "", "calc/core.py": CORE,
                      "tests/test_adult.py": TESTS["tests/test_adult.py"]}.items():
        (project / rel).parent.mkdir(parents=True, exist_ok=True)
        (project / rel).write_text(text, encoding="utf-8")
    adult = dict(ADULT, stubs=[("calc/core.py", "is_adult", "def is_adult(age)")])
    contract = pass1_contract(project, [adult], monkeypatch)
    init(project, contract)
    record = baseline(project)
    assert record["tests"]["T1"] == {"outcomes": ["passed"] * 3, "suite": "passed", "verdict": "green"}


def test_a_suite_checkpoint_that_stops_early_is_a_refused_attempt(tmp_path, monkeypatch):
    stops = {"tests/test_total.py": (
        "import pytest\n\n\ndef test_total():\n    import os\n"
        "    if os.environ.get('PTM_SUITE_NODES'):\n        pytest.exit('stopped in the suite')\n")}
    project, contract = project_with(tmp_path, stops, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    code, out = ptm_cli("advance")
    assert code == 1 and "did not run its tests" in out
    assert ptm_state(project)["failures"] == {"BASELINE": 1}


def test_a_file_that_fails_to_collect_only_in_the_suite_leaves_the_other_tests_judged(tmp_path, monkeypatch):
    same = {"tests/a/test_same.py": "def test_same():\n    assert True\n",
            "tests/b/test_same.py": "def test_same():\n    assert True\n",
            "tests/__init__.py": None}
    project, contract = project_with(tmp_path, {k: v for k, v in same.items() if v}, [
        ADULT, {"file": "tests/a/test_same.py", "name": "test_same", "stubs": [STUBS["adult"]]},
        {"file": "tests/b/test_same.py", "name": "test_same", "stubs": [STUBS["adult"]]}], monkeypatch)
    (project / "tests" / "__init__.py").unlink()
    (project / "tests" / "test_total.py").unlink()
    init(project, contract)
    record = baseline(project)
    assert record["tests"]["T1"]["verdict"] == "green"
    assert record["tests"]["T3"]["outcomes"] == ["passed"] * 3 and record["tests"]["T3"]["verdict"] != "green"


def test_init_blocks_when_pytest_testpaths_cover_every_production_file(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    (project / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\npythonpath = ["src"]\ntestpaths = ["tests", "src"]\n', encoding="utf-8")
    code, out = init(project, contract)
    state = ptm_state(project)
    assert code == 1 and state["phase"] == "BLOCKED" and "code digest would prove nothing" in state["blocked"]


def test_a_failed_init_measurement_is_a_counted_refusal_that_advance_retries(tmp_path, monkeypatch):
    crash = {"tests/test_adult.py": "import os\n\n\ndef test_adult():\n    os._exit(3)\n"}
    project, contract = project_with(tmp_path, crash, [ADULT, TOTAL], monkeypatch)
    code, out = init(project, contract)
    assert code == 1 and "INIT measurement could not run" in out
    assert ptm_state(project)["phase"] == "INIT" and ptm_state(project)["failures"] == {"INIT": 1}
    (project / "tests" / "test_adult.py").write_text(TESTS["tests/test_adult.py"], encoding="utf-8")
    code, out = ptm_cli("advance")
    assert code == 0, out
    assert ptm_state(project)["phase"] == "BASELINE"


def test_failure_cap_refused_attempts_block_the_run_and_a_blocked_run_refuses_advance(tmp_path, monkeypatch):
    from ptm_loop import FAILURE_CAP

    crash = {"tests/test_adult.py": "import os\n\n\ndef test_adult():\n    os._exit(3)\n"}
    project, contract = project_with(tmp_path, crash, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    for attempt in range(2, FAILURE_CAP + 1):
        code, out = ptm_cli("advance")
        assert code == 1
        assert ptm_state(project)["phase"] == ("BLOCKED" if attempt == FAILURE_CAP else "INIT")
    assert "INIT was refused" in ptm_state(project)["blocked"]
    assert ptm_cli("advance")[0] == 1


def test_a_stub_defect_still_there_after_many_returns_keeps_waiting_for_the_builder(tmp_path, monkeypatch):
    """CODE_COMMANDER_CONTRACT_V3.2 §3.6.3 item 3: no builder-return limit ends a test's 8-round cycle, so
    returns past two cycles still wait for the builder, each one counted."""
    stubbed = CORE.replace("    return age >= 18", "    raise NotImplementedError")
    project, contract = project_with(tmp_path, {"src/calc/core.py": stubbed}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    for _ in range(17):
        code, out = ptm_cli("resume")
        assert code == 0 and ptm_state(project)["phase"] == "WAITING_BUILDER", out
    assert ptm_state(project)["builder_returns"] == {"T1": 17}



@pytest.mark.parametrize("batches", [2, 3], ids=["N2", "N3"])
def test_a_file_that_fails_to_collect_only_in_the_suite_is_seen_in_every_batch(tmp_path, monkeypatch, batches):
    """Slice 4a: the same-basename case above with the suite in 2 and in 3 batches. Every batch is given every
    contract file, so the clash shows in whichever batch runs T3, wherever round-robin put the other file."""
    from test_ptm_checkpoint import CommandSpy, idle_machine

    same = {"tests/a/test_same.py": "def test_same():\n    assert True\n",
            "tests/b/test_same.py": "def test_same():\n    assert True\n"}
    project, contract = project_with(tmp_path, same, [
        ADULT, {"file": "tests/a/test_same.py", "name": "test_same", "stubs": [STUBS["adult"]]},
        {"file": "tests/b/test_same.py", "name": "test_same", "stubs": [STUBS["adult"]]}], monkeypatch)
    (project / "tests" / "__init__.py").unlink()
    (project / "tests" / "test_total.py").unlink()
    init(project, contract)
    idle_machine(monkeypatch, project, workers=batches)
    spy = CommandSpy(monkeypatch)
    record = baseline(project)
    assert len(spy.suites) == ptm_state(project)["suite_batches"]["batches"] == batches
    assert record["tests"]["T1"]["verdict"] == "green"
    assert record["tests"]["T3"]["outcomes"] == ["passed"] * 3 and record["tests"]["T3"]["verdict"] != "green"
