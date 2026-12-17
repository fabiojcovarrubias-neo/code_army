"""The gate's reuse of testing-forces (design §6.5 pinning test) and its evidence: a red record is
reused while its files hold and rerun when a stub file changes."""

from __future__ import annotations

import inspect
import json
from functools import partial

import pytest
import tf_code_checks
import tf_formats
import tf_tests_phase
from conftest import make_split_project, split_evaluation, split_write, write_files
from lt_contract import project_rows
from lt_gate import LeanRun, red_checker, run_gate


def params(function) -> list[str]:
    return list(inspect.signature(function).parameters)


@pytest.mark.parametrize("function, expected", [
    (tf_tests_phase.red_check_once, ["run", "test_id"]),
    (tf_tests_phase.run_red_checks, ["tests", "check", "workers"]),
    (tf_tests_phase.red_digests, ["run", "test_id"]),
    (tf_tests_phase.recorded_red, ["run", "test_id"]),
    (tf_tests_phase.red_workers, ["test_count"]),
    (tf_tests_phase._conftests, ["project", "test_file"]),
    (tf_tests_phase.support_files, ["project", "test_file"]),
    (tf_code_checks.stub_check, ["run", "only"]),
    (tf_code_checks._find_symbol, ["tree", "symbol"]),
    (tf_code_checks._parse_def, ["signature"]),
    (tf_code_checks._signature_params, ["signature"]),
    (tf_formats._require, ["obj", "where", "fields"]),
    (tf_formats._strings, ["values", "where"]),
    (tf_formats._stub_conflicts, ["doc", "contract"]),
    (tf_formats._node_conflicts, ["doc", "contract"]),
])
def test_the_reused_testing_forces_names_keep_their_shape(function, expected):
    assert params(function) == expected


def test_the_red_checker_is_red_check_once_bound_to_the_lean_run(tmp_path):
    run = LeanRun(tmp_path, tmp_path / "run", {"python": "python"}, [])
    checker = red_checker(run)
    assert isinstance(checker, partial) and checker.func is tf_tests_phase.red_check_once
    assert checker.args == (run,) and not checker.keywords


def test_the_lean_run_exposes_only_what_the_reused_functions_read(tmp_path):
    rows = project_rows(split_write()["tests"], split_evaluation())
    run = LeanRun(tmp_path, tmp_path / "run", {"python": "python"}, rows, full=True)
    assert run.contract == {"tests": rows} and run.test("T2") is rows[1]
    assert (run.project, run.folder, run.full, run.state["python"]) == (tmp_path, tmp_path / "run", True,  # noqa: E501
                                                                        "python")
    assert all("parallel" in r["forces"] for r in run.contract["tests"])


@pytest.fixture
def gated(tmp_path):
    import subprocess
    import sys

    project = make_split_project(tmp_path / "p")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=project, capture_output=True, text=True).stdout.strip()  # noqa: E501
    state = {"python": sys.executable, "base_commit": base}
    folder = project / ".lean_tests" / "r1"
    return project, folder, state


def ran_by_test(folder) -> dict[str, list[bool]]:
    """What the red checks really did, per test, from the run log the reused functions write."""
    lines = (folder / "evidence" / "runs.jsonl").read_text(encoding="utf-8").splitlines()
    found: dict[str, list[bool]] = {}
    for entry in map(json.loads, lines):
        if entry.get("kind") == "red-check":
            found.setdefault(entry["item"], []).append(entry["ran"])
    return found


def test_a_gate_reruns_a_test_only_after_its_stub_file_changes(gated):
    project, folder, state = gated
    evaluation, rows = split_evaluation(), split_write()["tests"]
    first = run_gate(project, folder, state, evaluation, rows, "gate-r1")
    assert first["errors"] == [] and sorted(first["selected"]) == ["T1", "T2", "T3", "T4"]
    again = run_gate(project, folder, state, evaluation, rows, "final-gate")
    assert again["selected"] == [] and sorted(again["reused"]) == ["T1", "T2", "T3", "T4"]
    assert ran_by_test(folder) == {t: [True, False] for t in ("T1", "T2", "T3", "T4")}
    write_files(project, {"src/billing/split.py": "def split_bill(total_cents, people):\n"
                                                  '    """Split."""\n    raise NotImplementedError\n'})  # noqa: E501
    third = run_gate(project, folder, state, evaluation, rows, "final-gate")
    assert sorted(third["selected"]) == ["T1", "T2", "T3", "T4"] and third["errors"] == []
    assert ran_by_test(folder) == {t: [True, False, True] for t in ("T1", "T2", "T3", "T4")}
    evidence = json.loads((folder / "evidence" / "final-gate.json").read_text(encoding="utf-8"))
    assert evidence["selected"] == third["selected"]


def test_a_source_check_failure_stops_the_gate_before_any_red_check(gated):
    project, folder, state = gated
    write_files(project, {"tests/conftest.py": ""})
    result = run_gate(project, folder, state, split_evaluation(), split_write()["tests"], "gate-r1")
    assert result["errors"] and result["selected"] == []
    assert not (folder / "evidence" / "red").exists()


def scheduled_intervals(monkeypatch, project, folder, state, evaluation) -> list[tuple]:
    """Each red check's (test id, start, end) when the gate's own projected rows go through the
    real testing-forces scheduler with four workers; the checks themselves only sleep."""
    import threading
    import time

    import lt_gate

    intervals, lock = [], threading.Lock()

    def check(test_id: str) -> list[str]:
        started = time.monotonic()
        time.sleep(0.3)
        with lock:
            intervals.append((test_id, started, time.monotonic()))
        return []

    monkeypatch.setattr(lt_gate, "run_red_checks",
                        lambda tests, _checker, _workers: tf_tests_phase.run_red_checks(
                            tests, check, 4))
    run_gate(project, folder, state, evaluation, split_write()["tests"], "gate-r1")
    return intervals


def overlapping(intervals: list[tuple]) -> list[tuple[str, str]]:
    return [(a[0], b[0]) for i, a in enumerate(intervals) for b in intervals[i + 1:]
            if a[1] < b[2] and b[1] < a[2]]


def test_the_gate_runs_a_seam_resource_test_alone(gated, monkeypatch):
    project, folder, state = gated
    state_free = scheduled_intervals(monkeypatch, project, folder, state, split_evaluation())
    assert len(state_free) == 4 and overlapping(state_free)  # the oracle can see an overlap
    evaluation = split_evaluation()
    evaluation["seams"][0]["resources"] = ["ledger file"]
    shared = scheduled_intervals(monkeypatch, project, folder / "shared", state, evaluation)
    assert len(shared) == 4 and overlapping(shared) == []


def test_the_gate_refuses_an_evaluation_without_seam_resources(gated):
    project, folder, state = gated
    evaluation = split_evaluation()
    del evaluation["seams"][0]["resources"]
    result = run_gate(project, folder, state, evaluation, split_write()["tests"], "gate-r1")
    assert any(evaluation["seams"][0]["name"] in e for e in result["errors"])
    assert result["selected"] == [] and not (folder / "evidence" / "red").exists()
