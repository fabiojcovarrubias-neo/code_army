"""Tests of the red-check evidence records: each red check runs once per state of its files.

They drive `tf_run.main` on a real run folder through test_tf_run.py's helpers. The pytest runs are
observed independently of the runner: a `conftest.py` in the project root appends one line per real
pytest session to `pytest_runs.log`, so a reused record is a run that never happened.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import test_tf_run  # noqa: E402
import tf_run  # noqa: E402
from test_tf_run import (  # noqa: E402
    IMPORT,
    PLAN,
    RED_BODY,
    accept,
    audit,
    design,
    run_cli,
    state,
    to_design,
    to_tests_phase,
    write,
    write_stub,
    write_test,
)

project = test_tf_run.project
run_folder = test_tf_run.run_folder

SKILL = Path(__file__).resolve().parents[1]
OBSERVER = ("import os\n\n\ndef pytest_sessionstart(session):\n"
            "    with open(os.path.join(os.path.dirname(__file__), 'pytest_runs.log'), 'a') as log:\n"
            "        log.write(' '.join(session.config.args) + '\\n')\n")
MORE_BODY = IMPORT + "def test_more():\n    assert cart.total([1]) == 1\n"


def pytest_runs(project: Path, node: str) -> int:
    """How many real pytest sessions ran `node`, as the project's own conftest saw them."""
    log = project / "pytest_runs.log"
    lines = log.read_text(encoding="utf-8").splitlines() if log.is_file() else []
    return sum(1 for line in lines if node in line)


def record(run_folder: Path, test_id: str) -> dict:
    return json.loads((run_folder / "evidence" / "red" / f"{test_id}.json").read_text(encoding="utf-8"))


def at_t1(project: Path, run_folder: Path) -> None:
    to_tests_phase(run_folder)
    (project / "conftest.py").write_text(OBSERVER, encoding="utf-8")
    write_stub(project, "def total(lines):\n    raise NotImplementedError\n")
    assert run_cli("advance")[0] == 0  # STUBS


def check_file(project: Path, run_folder: Path, test_id: str, test_file: str) -> None:
    round_no = state(run_folder)["round"]
    doc = {"round": round_no, "test": test_id, "verdict": "MATCH", "findings": [],
           "test_file_sha256": tf_run.sha256_file(project / test_file)}
    audit(run_folder, write(run_folder / f"checks/{test_id}/r{round_no}.json", doc), round_no, targets=True)


def test_the_gate_runs_the_red_check_once_and_advance_reuses_its_record(project, run_folder):
    at_t1(project, run_folder)
    write_test(project, RED_BODY)
    code, out = run_cli("red-check", "T1")  # code-commander's exit gate
    assert code == 0, out
    code, out = run_cli("red-check", "T1")  # its completion audit re-executes the gate
    assert code == 0 and "evidence/red/T1.json" in out, out
    assert run_cli("advance")[0] == 0 and state(run_folder)["red"].get("T1")
    assert pytest_runs(project, "tests/test_cart.py::test_total") == 1


def test_the_record_holds_its_digests_selection_outcome_exception_and_timing(project, run_folder):
    at_t1(project, run_folder)
    write_test(project, RED_BODY)
    assert run_cli("advance")[0] == 0
    doc = record(run_folder, "T1")
    assert doc["item"] == "T1" and doc["outcome"] == "red" and doc["errors"] == []
    assert doc["selected"] == ["tests/test_cart.py::test_total"]
    assert doc["exception"] == "NotImplementedError" and "NotImplementedError" in doc["output"]
    assert doc["digests"]["test_file"] == tf_run.sha256_file(project / "tests/test_cart.py")
    assert doc["digests"]["stubs"] == {"src/cart.py": tf_run.sha256_file(project / "src/cart.py")}
    assert set(doc["digests"]) >= {"red_key", "contract_entry"}
    assert "pytest" in doc["command"] and doc["workers"] == 1 and doc["seconds"] >= 0


def test_a_recorded_failure_is_reused_too_until_the_test_changes(project, run_folder):
    at_t1(project, run_folder)
    write_test(project, "def test_total():\n    assert True\n")
    first = run_cli("red-check", "T1")
    again = run_cli("red-check", "T1")
    assert first[0] == again[0] == 1 and "passes" in again[1]
    assert record(run_folder, "T1")["outcome"] == "not_red"
    assert pytest_runs(project, "tests/test_cart.py::test_total") == 1
    write_test(project, RED_BODY)  # the fix makes the record stale
    assert run_cli("advance")[0] == 0
    assert pytest_runs(project, "tests/test_cart.py::test_total") == 2


def test_a_changed_stub_file_makes_the_record_stale(project, run_folder):
    at_t1(project, run_folder)
    write_test(project, RED_BODY)
    assert run_cli("red-check", "T1")[0] == run_cli("red-check", "T1")[0] == 0
    assert pytest_runs(project, "tests/test_cart.py::test_total") == 1
    write_stub(project, "def total(lines):\n    \"\"\"The sum.\"\"\"\n    raise NotImplementedError\n")
    assert run_cli("red-check", "T1")[0] == 0
    assert pytest_runs(project, "tests/test_cart.py::test_total") == 2


def two_tests_to_their_last_check(project: Path, run_folder: Path) -> None:
    """T1 in tests/test_cart.py accepted; T2 in tests/test_more.py red; T1's file then edited."""
    to_design(run_folder, plans=(PLAN, PLAN))
    accept(run_folder, design("T1"), "design/T1/r1.json")
    accept(run_folder, design("T2", test_file="tests/test_more.py", test_name="test_more"), "design/T2/r1.json")
    (project / "conftest.py").write_text(OBSERVER, encoding="utf-8")
    write_stub(project, "def total(lines):\n    raise NotImplementedError\n")
    assert run_cli("advance")[0] == 0
    write_test(project, RED_BODY)
    assert run_cli("advance")[0] == 0
    check_file(project, run_folder, "T1", "tests/test_cart.py")
    assert run_cli("advance")[0] == 0
    (project / "tests/test_more.py").write_text(MORE_BODY, encoding="utf-8")
    assert run_cli("advance")[0] == 0
    write_test(project, RED_BODY + "\n# a later phase rewrote this shared file\n")
    check_file(project, run_folder, "T2", "tests/test_more.py")


def test_the_final_gate_reruns_only_the_tests_whose_record_is_stale(project, run_folder):
    two_tests_to_their_last_check(project, run_folder)
    code, out = run_cli("advance")
    assert code == 0 and state(run_folder)["phase"] == "DONE", out
    assert pytest_runs(project, "tests/test_cart.py::test_total") == 2
    assert pytest_runs(project, "tests/test_more.py::test_more") == 1
    gate = json.loads((run_folder / "evidence" / "final-gate.json").read_text(encoding="utf-8"))
    assert gate["selected"] == ["T1"] and gate["reused"] == ["T2"] and gate["workers"] >= 1
    assert "1 of 2" in out


def test_the_full_flag_reruns_every_test_in_the_final_gate(project, run_folder):
    two_tests_to_their_last_check(project, run_folder)
    code, out = run_cli("--full", "advance")
    assert code == 0 and state(run_folder)["phase"] == "DONE", out
    assert pytest_runs(project, "tests/test_cart.py::test_total") == 2
    assert pytest_runs(project, "tests/test_more.py::test_more") == 2
    gate = json.loads((run_folder / "evidence" / "final-gate.json").read_text(encoding="utf-8"))
    assert gate["selected"] == ["T1", "T2"] and gate["reused"] == []


def test_every_run_and_reuse_is_logged_with_its_reason(project, run_folder):
    at_t1(project, run_folder)
    write_test(project, RED_BODY)
    run_cli("red-check", "T1")
    run_cli("advance")
    lines = (run_folder / "evidence" / "runs.jsonl").read_text(encoding="utf-8").splitlines()
    entries = [json.loads(line) for line in lines]
    assert [(e["item"], e["ran"]) for e in entries] == [("T1", True), ("T1", False)]
    assert all(e["kind"] == "red-check" and e["why"] for e in entries)


def doc_text(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def test_the_code_commander_contract_says_the_gate_runs_once_and_agents_run_no_tests(project, run_folder):
    to_tests_phase(run_folder)
    contract = doc_text(run_folder / "cc_contract.md")
    assert "records its result" in contract and "evidence/red/" in contract
    assert "Never run pytest yourself" in contract
    assert "never run another phase's exit gate" in contract


def test_the_checker_and_its_auditor_read_the_record_and_run_nothing():
    agents = SKILL.parents[1] / "agents"
    check_test = doc_text(agents / "tf-evaluator.md").split("## Task `check-test`", 1)[1]
    assert "evidence/red/<TF_ITEM>.json" in check_test
    for name in ("tf-evaluator.md", "tf-auditor.md", "tf-author.md"):
        assert "Never run pytest, pytest-gremlins or a copy of the code" in doc_text(agents / name)
    assert "evidence/red/" in doc_text(agents / "tf-auditor.md")


def test_a_red_check_before_the_test_has_a_design_is_a_refusal_not_a_crash(run_folder):
    to_design(run_folder)
    code, out = run_cli("red-check", "T1")
    assert code == 1 and "no design yet" in out
    assert not (run_folder / "evidence" / "red" / "T1.json").exists()


def test_a_red_check_that_could_not_finish_is_never_recorded(project, run_folder, monkeypatch):
    import tf_code_checks

    at_t1(project, run_folder)
    sleeper = "import time\n\ndef test_total():\n    time.sleep(30)\n    assert cart.total([2, 3]) == 5\n"
    write_test(project, IMPORT + sleeper)
    monkeypatch.setattr(tf_code_checks, "RED_TIMEOUT", 3)
    for _ in range(2):
        code, out = run_cli("red-check", "T1")
        assert code == 1 and "did not finish" in out
    assert not (run_folder / "evidence" / "red" / "T1.json").exists()
    assert pytest_runs(project, "tests/test_cart.py::test_total") == 2


def test_a_changed_conftest_on_the_tests_path_makes_its_record_stale(project, run_folder):
    at_t1(project, run_folder)
    write_test(project, RED_BODY)
    assert run_cli("red-check", "T1")[0] == 0
    (project / "tests" / "conftest.py").write_text("import pytest\n", encoding="utf-8")
    assert run_cli("red-check", "T1")[0] == 0
    assert pytest_runs(project, "tests/test_cart.py::test_total") == 2


def test_a_changed_support_module_beside_the_test_makes_its_record_stale(project, run_folder):
    at_t1(project, run_folder)
    (project / "tests").mkdir(exist_ok=True)
    (project / "tests" / "factories.py").write_text("LINES = [2, 3]\n", encoding="utf-8")
    write_test(project, RED_BODY)
    assert run_cli("red-check", "T1")[0] == run_cli("red-check", "T1")[0] == 0
    (project / "tests" / "factories.py").write_text("LINES = [3, 2]\n", encoding="utf-8")
    assert run_cli("red-check", "T1")[0] == 0
    assert pytest_runs(project, "tests/test_cart.py::test_total") == 2
