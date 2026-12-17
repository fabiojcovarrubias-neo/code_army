"""Tests of the final gate's concurrent red checks: overlap where FORCES PARALLEL allows it, never
where it forbids it.

Each contract is built through the run's own commands (test_tf_run's helpers); the red check is
replaced at its seam (`tf_tests_phase.red_check`, or the `check` callable of `run_red_checks`) by a
recorder of which runs overlap, so concurrency is proven by a barrier and by recorded overlaps, not
by wall-clock timing.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import tf_run  # noqa: E402
import tf_tests_phase  # noqa: E402
from test_tf_run import (  # noqa: E402
    FORCES_FIELDS,
    FORCES_ITEMS,
    PLAN,
    accept,
    design,
    forces,
    to_forces,
    write_stub,
)

HOLD = 0.2  # seconds a recorded run stays active, so a forbidden overlap would be seen


def contract_run(run_folder: Path, parallel: dict[str, dict]) -> tf_run.Run:
    """A run in TESTS whose contract has one test per key, each with its PARALLEL fields."""
    ids = list(parallel)
    to_forces(run_folder, plans=(PLAN,) * len(ids))
    for item in FORCES_ITEMS[:-1]:
        accept(run_folder, forces(item, ids), f"forces/{item}/r1.json")
    entries = [dict(FORCES_FIELDS["PARALLEL"], test=t, **fields) for t, fields in parallel.items()]
    parallel_doc = {"round": 1, "item": "PARALLEL", "tests": entries}
    accept(run_folder, parallel_doc, "forces/PARALLEL/r1.json")
    for n, test_id in enumerate(ids):
        test_design = design(test_id, test_name=f"test_total_{n}")
        accept(run_folder, test_design, f"design/{test_id}/r1.json")
    return tf_run.Run(run_folder)


class OverlapRecorder:
    """A red check that records, at each start, the set of runs active together."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.active: set[str] = set()
        self.snapshots: list[frozenset[str]] = []

    def __call__(self, test_id: str) -> list[str]:
        with self.lock:
            self.active.add(test_id)
            self.snapshots.append(frozenset(self.active))
        time.sleep(HOLD)
        with self.lock:
            self.active.discard(test_id)
        return []

    def overlapped(self, a: str, b: str) -> bool:
        return any({a, b} <= s for s in self.snapshots)


def test_independent_red_checks_run_at_the_same_time(run_folder):
    run = contract_run(run_folder, {t: {"isolation": "tmp_dir"} for t in ("T1", "T2", "T3")})
    barrier = threading.Barrier(3, timeout=10)  # breaks unless all three runs are active at once

    def check(test_id: str) -> list[str]:
        barrier.wait()
        return []

    assert tf_tests_phase.run_red_checks(run.contract["tests"], check, workers=3) == []


def test_serial_with_pairs_never_overlap(run_folder):
    run = contract_run(run_folder, {"T1": {"serial_with": ["T2"]}, "T2": {"serial_with": ["T1"]},
                                    "T3": {}})
    recorder = OverlapRecorder()
    tf_tests_phase.run_red_checks(run.contract["tests"], recorder, workers=3)
    assert not recorder.overlapped("T1", "T2")
    # and the gate does run concurrently
    assert recorder.overlapped("T1", "T3") or recorder.overlapped("T2", "T3")


def test_a_test_without_a_parallel_determination_runs_alone(run_folder):
    run = contract_run(run_folder, {t: {} for t in ("T1", "T2", "T3")})
    tests = run.contract["tests"]
    del tests[1]["forces"]["parallel"]  # as in a contract written before FORCES PARALLEL existed
    recorder = OverlapRecorder()
    tf_tests_phase.run_red_checks(tests, recorder, workers=3)
    assert not recorder.overlapped("T2", "T1") and not recorder.overlapped("T2", "T3")
    assert recorder.overlapped("T1", "T3")


def test_an_unisolated_test_touching_a_shared_resource_runs_alone(run_folder):
    run = contract_run(run_folder, {"T1": {}, "T2": {"resources": ["the orders table"]}, "T3": {}})
    recorder = OverlapRecorder()
    tf_tests_phase.run_red_checks(run.contract["tests"], recorder, workers=3)
    assert not recorder.overlapped("T2", "T1") and not recorder.overlapped("T2", "T3")
    assert recorder.overlapped("T1", "T3")


@pytest.mark.parametrize("isolation", ["own_process", "tmp_dir"])
def test_an_isolated_test_with_resources_runs_beside_others(run_folder, isolation):
    isolated = {"isolation": isolation, "resources": ["the env var CART"]}
    run = contract_run(run_folder, {"T1": isolated, "T2": {}})
    recorder = OverlapRecorder()
    tf_tests_phase.run_red_checks(run.contract["tests"], recorder, workers=2)
    assert recorder.overlapped("T1", "T2")


def test_the_gate_reports_in_contract_order_whatever_order_runs_finish(project, run_folder,
                                                                         monkeypatch):
    run = contract_run(run_folder, {t: {} for t in ("T1", "T2", "T3")})
    write_stub(project, "def total(lines):\n    raise NotImplementedError\n")
    calls: list[str] = []
    others_done = threading.Event()
    lock = threading.Lock()

    def stub_check(gate_run, only=None):
        calls.append("stubs")
        return []

    def red_check(gate_run, test_id):
        with lock:
            calls.append(f"start {test_id}")
        if test_id == "T1":
            others_done.wait(10)
        with lock:
            calls.append(f"end {test_id}")
            if {"end T2", "end T3"} <= set(calls):
                others_done.set()
        return [f"{test_id}: broken"]

    monkeypatch.setattr(tf_tests_phase, "stub_check", stub_check)
    monkeypatch.setattr(tf_tests_phase, "red_check", red_check)
    monkeypatch.setattr(tf_tests_phase.os, "cpu_count", lambda: 4)
    with pytest.raises(tf_run.GateError):
        tf_tests_phase._final_gate(run)
    assert calls[0] == "stubs"  # the stub check runs before any red check
    assert [c for c in calls if c.startswith("end")][-1] == "end T1"  # T1 finished last
    blocked = json.loads((run_folder / "state.json").read_text(encoding="utf-8"))["blocked"]
    assert blocked.index("T1: broken") < blocked.index("T2: broken") < blocked.index("T3: broken")


AMPLE = 2**40  # 1 TiB free: memory allows any worker count these rows ask for
RED_CHECK = 200 * 2**20


# Replaces test_the_worker_count_follows_the_cpu_count_up_to_the_cap: the user's ruling of
# 2026-12-14 (ISSUES C5) sizes workers from CPU and memory only, with no fixed ceiling.
@pytest.mark.parametrize("cpus, tests, memory, workers", [
    (64, 100, AMPLE, 64),
    (64, 100, 5 * RED_CHECK, 5),
    (None, 100, AMPLE, 1),
    (2, 100, AMPLE, 2),
    (64, 3, AMPLE, 3),
    (64, 0, AMPLE, 1),
    (64, 100, 0, 1),
])
def test_the_worker_count_follows_the_cpu_count_and_memory(monkeypatch, cpus, tests, memory, workers):
    monkeypatch.setattr(tf_tests_phase.os, "cpu_count", lambda: cpus)
    monkeypatch.setattr(tf_tests_phase, "available_memory", lambda: memory)
    assert tf_tests_phase.red_workers(tests) == workers


def unmeasurable_memory(monkeypatch, error: type[Exception] = ValueError) -> None:
    """A POSIX platform without `SC_AVPHYS_PAGES` (macOS): `os.sysconf` rejects the name, as CPython
    does with ValueError for a name the platform does not define."""
    def sysconf(name: str) -> int:
        if name == "SC_AVPHYS_PAGES":
            raise error("unrecognized configuration name")
        return 4096

    monkeypatch.setattr(tf_tests_phase, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(tf_tests_phase.os, "sysconf", sysconf, raising=False)


def test_unmeasurable_memory_sizes_the_workers_from_cpus_alone_with_a_notice(monkeypatch, capsys):
    unmeasurable_memory(monkeypatch)
    monkeypatch.setattr(tf_tests_phase.os, "cpu_count", lambda: 6)
    assert tf_tests_phase.available_memory() is None
    capsys.readouterr()
    assert tf_tests_phase.red_workers(100) == 6
    assert tf_tests_phase.MEMORY_UNMEASURED in capsys.readouterr().out
    assert tf_tests_phase.red_workers(2) == 2


def test_another_failure_to_read_memory_is_not_taken_for_an_unmeasurable_platform(monkeypatch):
    unmeasurable_memory(monkeypatch, error=OSError)
    with pytest.raises(OSError):
        tf_tests_phase.red_workers(4)


@pytest.mark.parametrize("measurable", [True, False])
def test_the_final_gate_records_whether_memory_was_measured(project, run_folder, monkeypatch, measurable):
    run = contract_run(run_folder, {t: {} for t in ("T1", "T2")})
    write_stub(project, "def total(lines):\n    raise NotImplementedError\n")
    monkeypatch.setattr(tf_tests_phase, "stub_check", lambda gate_run, only=None: [])
    monkeypatch.setattr(tf_tests_phase, "red_check", lambda gate_run, test_id: [])
    if not measurable:
        unmeasurable_memory(monkeypatch)
    tf_tests_phase._final_gate(run)
    gate = json.loads((run_folder / "evidence" / "final-gate.json").read_text(encoding="utf-8"))
    assert gate["memory_measured"] is measurable
