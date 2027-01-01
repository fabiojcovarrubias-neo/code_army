"""The baseline mechanisms: which repeat copies the runner lets overlap, the code digest, workers."""

from __future__ import annotations

import os
import threading
import time
from types import SimpleNamespace

import ptm_backend
import ptm_baseline
import ptm_copies
import ptm_load
import pytest
from conftest import REAL_BATCH_COUNT, make_project
from ptm_baseline import code_files, source_roots, worker_count

# the real reading: conftest's autouse one_suite_batch replaces only ptm_baseline's name for it
REAL_CPU_READING = ptm_load.cpu_reading
HOLD = 0.15  # seconds a recorded run stays active, so a forbidden overlap would be seen


class OverlapRecorder:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.active: set[str] = set()
        self.snapshots: list[frozenset[str]] = []

    def __call__(self, copy_id: str) -> list[str]:
        with self.lock:
            self.active.add(copy_id)
            self.snapshots.append(frozenset(self.active))
        time.sleep(HOLD)
        with self.lock:
            self.active.discard(copy_id)
        return []

    def overlapped(self, a: str, b: str) -> bool:
        return any(a in s and b in s for s in self.snapshots)


@pytest.fixture
def run_copies(tmp_path, monkeypatch):
    """The tests' copies through what per_test_runs asks of the runner: its items with their conflicts, on the
    real scheduler; only the process is the recorder's. Returns the ids of the copies that did not finish."""
    run = SimpleNamespace(folder=tmp_path, project=tmp_path, state={"python": "python"})
    monkeypatch.setattr(ptm_copies, "copy_seed", lambda _run, number: number)
    monkeypatch.setattr(ptm_copies, "order_args", lambda _run, _number: ())
    monkeypatch.setattr(ptm_copies, "measured_command", lambda *_args: ["python"])

    def through_the_runner(tests: list[dict], recorder: OverlapRecorder, workers: int) -> list[str]:
        def recorded(_project, source, item, _stop, _record):
            recorder(item.id)
            return ptm_backend.Result(source, item.id, item.kind, item.seed, "exited", 0, 0.0, "")

        monkeypatch.setattr(ptm_backend, "_execute", recorded)
        copies = ptm_copies._copies(run, [dict(t, test_file="tests/t.py", test_name="t") for t in tests])
        backend = ptm_backend.LocalBackend(tmp_path, tmp_path / "store", workers, identify=lambda _project: "same")
        results = backend.run("same", [copy.item for copy in copies])
        return [copy.item.id for copy, result in zip(copies, results) if result is None or result.status != "exited"]

    return through_the_runner


def parallel(**fields) -> dict:
    return {"forces": {"parallel": {"resources": [], "isolation": "tmp_dir", "serial_with": [], **fields}}}


def test_copies_of_one_test_and_of_its_serial_partners_never_overlap(run_copies):
    tests = [dict(id="T1", **parallel(serial_with=["T2"])), dict(id="T2", **parallel(serial_with=["T1"])),
             dict(id="T3", **parallel())]
    recorder = OverlapRecorder()
    assert run_copies(tests, recorder, 8) == []
    copies = {t: [f"{t}#{n}" for n in (1, 2, 3)] for t in ("T1", "T2", "T3")}
    for a in copies["T1"] + copies["T2"]:
        for b in copies["T1"] + copies["T2"]:
            assert a == b or not recorder.overlapped(a, b)
    assert all(not recorder.overlapped(a, b) for a in copies["T3"] for b in copies["T3"] if a != b)
    assert any(recorder.overlapped(c, d) for c in copies["T3"] for d in copies["T1"] + copies["T2"])


def test_a_test_without_a_determination_runs_alone(run_copies):
    tests = [{"id": "T1", "forces": {}}, dict(id="T2", **parallel())]
    recorder = OverlapRecorder()
    run_copies(tests, recorder, 8)
    assert all(len(s) == 1 for s in recorder.snapshots if any(c.startswith("T1#") for c in s))


def state_free(**fields) -> dict:
    return {"forces": {"parallel": {"resources": [], "isolation": "none", "serial_with": [], **fields}}}


def lean(test: dict, determined: bool) -> dict:
    """A lean-tests/1 row (it carries `rules`, and no `added_by`), determined by its evaluation or not."""
    row = dict(test, rules=["R1"])
    if determined:
        row["forces"]["parallel"]["determined_by"] = "evaluation r1"
    return row


def most_copies_at_once(recorder: OverlapRecorder, test_id: str) -> int:
    return max(sum(c.startswith(f"{test_id}#") for c in s) for s in recorder.snapshots)


def test_copies_of_a_state_free_test_overlap(run_copies):
    recorder = OverlapRecorder()
    assert run_copies([dict(id="T1", **state_free())], recorder, 8) == []
    assert most_copies_at_once(recorder, "T1") >= 2


@pytest.mark.parametrize("t1", [
    dict(id="T1", **state_free(isolation="tmp_dir")),
    dict(id="T1", **state_free(resources=["db"])),
    dict(id="T1", **state_free(serial_with=["T2"])),
    lean(dict(id="T1", **state_free()), determined=False),
], ids=["tmp_dir", "a resource", "a serial partner", "undetermined lean"])
def test_copies_of_a_test_that_is_not_state_free_never_overlap(t1, run_copies):
    recorder = OverlapRecorder()
    run_copies([t1], recorder, 8)
    assert most_copies_at_once(recorder, "T1") == 1


def test_an_undetermined_lean_test_runs_alone(run_copies):
    tests = [lean(dict(id="T1", **state_free()), determined=False), dict(id="T2", **state_free())]
    recorder = OverlapRecorder()
    run_copies(tests, recorder, 8)
    assert all(len(s) == 1 for s in recorder.snapshots if any(c.startswith("T1#") for c in s))
    assert most_copies_at_once(recorder, "T2") >= 2  # the rule holds T1 back, not the whole pool


def test_a_determined_lean_test_with_no_resource_overlaps_its_copies(run_copies):
    recorder = OverlapRecorder()
    run_copies([lean(dict(id="T1", **state_free()), determined=True)], recorder, 8)
    assert most_copies_at_once(recorder, "T1") >= 2


def test_workers_have_no_fixed_ceiling(monkeypatch):
    monkeypatch.setattr(ptm_baseline.os, "cpu_count", lambda: 64)
    monkeypatch.setattr(ptm_baseline, "available_memory", lambda: 2**40)
    assert worker_count(100, 2**20) == 64


def test_a_safe_mutation_group_may_use_every_cpu(monkeypatch):
    """Discriminates only on a machine with more than 8 CPUs (the old ceiling)."""
    import os
    from types import SimpleNamespace

    import ptm_mutation
    from ptm_gremlins import Group

    monkeypatch.setattr(ptm_baseline, "available_memory", lambda: 2**40)
    run = SimpleNamespace(state={"memory_per_worker": 2**20})
    assert ptm_mutation.workers_for(run, Group("safe-in", {})) == os.cpu_count()


def test_the_code_digest_covers_the_stub_package_but_not_tests_hidden_or_vendored_files(tmp_path):
    project = make_project(tmp_path, {
        "src/billing/__init__.py": "", "src/billing/split.py": "x = 1\n", "src/billing/money/__init__.py": "",
        "src/billing/money/round.py": "y = 2\n", "src/billing/test_inline.py": "",
        "src/billing/.cache/gen.py": "", "src/billing/site-packages/dep.py": "", "src/other.py": "",
        "tests/test_split.py": "", "tests/helpers.py": "", "loose.py": "", ".venv/lib/x.py": "",
        "src/billing/money/fixtures/data.py": ""})
    test_roots = ["tests", "src/billing/money/fixtures"]
    files = {p.relative_to(project).as_posix()
             for p in code_files(project, {"src/billing/money/round.py"}, test_roots)}
    assert files == {"src/billing/__init__.py", "src/billing/split.py", "src/billing/money/__init__.py",
                     "src/billing/money/round.py"}
    assert source_roots(project, {"loose.py"}) == [project / "loose.py"]
    assert code_files(project, {"loose.py"}, []) == [project / "loose.py"]


def test_workers_never_exceed_what_memory_allows_and_never_fall_below_one(monkeypatch):
    monkeypatch.setattr(ptm_baseline, "available_memory", lambda: 3 * 2**30)
    assert worker_count(jobs=40, memory_per_worker=1 * 2**30) == 3
    assert worker_count(jobs=40, memory_per_worker=8 * 2**30) == 1
    assert worker_count(jobs=2, memory_per_worker=2**20) == 2


def unmeasurable_memory(monkeypatch) -> None:
    """A POSIX platform without `SC_AVPHYS_PAGES` (macOS): `os.sysconf` rejects the name with ValueError."""
    from types import SimpleNamespace

    import tf_tests_phase

    def sysconf(name: str) -> int:
        if name == "SC_AVPHYS_PAGES":
            raise ValueError("unrecognized configuration name")
        return 4096

    monkeypatch.setattr(tf_tests_phase, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(tf_tests_phase.os, "sysconf", sysconf, raising=False)


def test_unmeasurable_memory_sizes_workers_from_cpus_alone_with_a_notice(monkeypatch, capsys):
    from tf_tests_phase import MEMORY_UNMEASURED

    unmeasurable_memory(monkeypatch)
    monkeypatch.setattr(ptm_baseline.os, "cpu_count", lambda: 6)
    assert worker_count(100, 2**20) == 6
    assert MEMORY_UNMEASURED in capsys.readouterr().out
    assert worker_count(2, 2**20) == 2


def test_available_memory_is_read_from_the_system():
    assert 2**28 < ptm_baseline.available_memory() < 2**44


def test_per_test_runs_record_each_tests_slowest_plain_run(tmp_path, monkeypatch):
    """A mutant's limit is sized from plain seconds (WP-mut M1.1): BASELINE times every copy's pytest
    process and keeps each test's slowest copy, the contended run a mutant's own run resembles."""
    from conftest import ptm_state
    from runner_items import watch_copies
    from test_ptm_run import ADULT, TOTAL, baseline, init, project_with

    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    lock, durations, arrivals = threading.Lock(), [], []

    def plain_t1(command) -> bool:
        return "coverage" not in command and any(a.endswith("::test_adult") for a in command)

    def second_copy_of_t1_is_slow(command, _env):
        """T1 is state-free, so its copies may overlap (ISSUES C3); arrivals are counted under the lock, so
        exactly one call is the second to arrive and is slowed."""
        if not plain_t1(command):
            return
        with lock:  # counted as a call starts, not ends: copies that overlap must not both be first
            arrivals.append(command)
            arrival = len(arrivals)
        if arrival == 2:
            time.sleep(2)

    def timed(command, _env, started):
        if plain_t1(command):
            with lock:
                durations.append(time.monotonic() - started)

    watch_copies(monkeypatch, start=second_copy_of_t1_is_slow, end=timed)
    baseline(project)
    plain = ptm_state(project)["plain_seconds"]
    assert set(plain) == {"T1", "T2"}
    durations.sort()
    assert len(durations) == 2 and plain["T1"] >= 2.0
    # the slowest copy (3 decimals kept), never the first copy nor the mean of the three
    assert plain["T1"] >= round(durations[-1], 3) - 0.001 and durations[-1] > durations[0]


# ---------------------------------------------------------------- suite batches: load, count, plan


AMPLE = 2**40  # free memory no batch count reaches


def needs_cpus(count: int) -> None:
    """batch_count sizes through size_workers, which reads this machine's CPU count."""
    if (os.cpu_count() or 1) < count:
        pytest.skip(f"needs {count} CPUs")


def test_batch_count_grows_with_free_cpus():
    batch_count = REAL_BATCH_COUNT  # conftest injects N = 1 elsewhere

    needs_cpus(4)
    assert [batch_count(10, 2**20, AMPLE, 4, busy) for busy in (3.9, 2.0, 0.0)] == [2, 2, 4]  # floor 2: schema D22


def test_batch_count_shrinks_under_load_and_memory(capsys):
    batch_count = REAL_BATCH_COUNT  # conftest injects N = 1 elsewhere
    from ptm_load import LOAD_UNMEASURED

    needs_cpus(4)
    assert batch_count(10, 2**20, AMPLE, 4, 2.0) == 2
    assert batch_count(10, 2**20, AMPLE, 4, 1.0) == 3  # idle CPUs, not busy ones
    assert batch_count(10, 2**20, int(1.5 * 2**20), 4, 0.0) == 2  # floor 2: schema D22
    capsys.readouterr()
    assert batch_count(10, 2**20, AMPLE, 4, None) == 4
    assert LOAD_UNMEASURED not in capsys.readouterr().out  # pure: its caller, suite_plan, gives the notice


def test_batch_count_never_exceeds_the_parallel_safe_tests():
    batch_count = REAL_BATCH_COUNT  # conftest injects N = 1 elsewhere

    needs_cpus(4)
    assert batch_count(3, 2**20, AMPLE, 4, 0.0) == 3
    assert batch_count(0, 2**20, AMPLE, 4, 0.0) == 1
    assert batch_count(1, 2**20, AMPLE, 4, 0.0) == 1


def test_a_busy_machine_reduces_the_batches_linearly_to_two():
    """Schema D22, ruled 2026-12-15: two or more parallel-safe tests never run in one batch."""
    batch_count = REAL_BATCH_COUNT  # conftest injects N = 1 elsewhere

    needs_cpus(8)
    assert [batch_count(10, 2**20, AMPLE, 8, busy) for busy in (0.0, 2.0, 4.0, 6.0, 8.0)] == [8, 6, 4, 2, 2]
    assert batch_count(2, 2**20, AMPLE, 8, 8.0) == 2
    assert batch_count(1, 2**20, AMPLE, 8, 8.0) == 1  # one parallel-safe test is no sequence


def test_busy_cpus_from_windows_and_linux_counters():
    from ptm_load import busy_cpus

    # GetSystemTimes deltas measured on a saturated 16-CPU machine over 0.5 s (kernel includes idle)
    assert busy_cpus((0, 0, 0), (156250, 23281250, 57812500), 16, "windows") == pytest.approx(15.97, abs=0.01)
    # mostly idle: 6 of 10 ticks idle on one CPU, so 0.4 busy (counting idle twice would give 0.625)
    assert busy_cpus((0, 0, 0), (6, 8, 2), 1, "windows") == pytest.approx(0.4)
    saturated = busy_cpus((0, 0, 0), (0, 8, 2), 4, "windows")  # no idle time at all
    assert saturated == 4.0 and isinstance(saturated, float)
    # /proc/stat: user nice system idle iowait irq softirq steal; idle and iowait are not busy
    before, after = (100, 0, 100, 800, 0, 0, 0, 0), (200, 0, 200, 1400, 200, 0, 0, 0)
    assert busy_cpus(before, after, 4, "linux") == pytest.approx(0.8)
    assert 0 <= busy_cpus(before, before, 4, "linux") <= 4


def test_cpu_reading_on_this_platform(monkeypatch):
    from ptm_load import LOAD_SAMPLE_SECONDS

    cpus, busy = REAL_CPU_READING()
    assert cpus == os.cpu_count() and isinstance(busy, float) and 0 <= busy <= cpus
    real_sleep, slept = time.sleep, []
    monkeypatch.setattr(ptm_load.time, "sleep", lambda s: (slept.append(s), real_sleep(s)))
    REAL_CPU_READING()
    assert slept == [LOAD_SAMPLE_SECONDS] and LOAD_SAMPLE_SECONDS > 0


def plan_run(monkeypatch, free_cpus: int):
    """A run whose machine has `free_cpus` CPUs idle and ample memory."""
    from types import SimpleNamespace

    cpus = os.cpu_count() or 1
    monkeypatch.setattr(ptm_baseline, "cpu_reading", lambda: (cpus, float(cpus - free_cpus)))
    monkeypatch.setattr(ptm_baseline, "available_memory", lambda: AMPLE)
    monkeypatch.setattr(ptm_baseline, "batch_count", REAL_BATCH_COUNT)
    return SimpleNamespace(state={"memory_per_worker": 2**20})


def test_suite_plan_assignment_is_deterministic_round_robin(monkeypatch):
    from ptm_baseline import suite_plan

    needs_cpus(4)
    run = plan_run(monkeypatch, 3)
    tests = [dict(id=f"T{n}", **parallel()) for n in range(1, 8)] + [
        dict(id=f"T{n}", **parallel(resources=["db"])) for n in (8, 9)]
    plan = suite_plan(run, tests)
    assert plan["batches"] == [["T1", "T4", "T7"], ["T2", "T5"], ["T3", "T6"]]
    assert plan["serial"] == ["T8", "T9"]
    assert suite_plan(run, tests) == plan
    assert plan["inputs"]["batches"] == 3 and plan["inputs"]["parallel_safe"] == 7 and plan["inputs"]["serial"] == 2


def test_suite_plan_uses_the_existing_classifier(monkeypatch):
    from ptm_baseline import suite_plan
    from ptm_gremlins import group_key

    needs_cpus(4)
    run = plan_run(monkeypatch, 4)
    tests = [lean(dict(id="T1", **state_free()), determined=False), dict(id="T2", **state_free(resources=["db"])),
             dict(id="T3", **parallel()), dict(id="T4", **state_free())]
    plan = suite_plan(run, tests)
    assert plan["serial"] == [t["id"] for t in tests if group_key(t).startswith("serial")] == ["T1", "T2"]
    assert sorted(i for batch in plan["batches"] for i in batch) == ["T3", "T4"]


def test_suite_plan_gives_the_notice_when_the_load_cannot_be_read(monkeypatch, capsys):
    from ptm_baseline import suite_plan
    from ptm_load import LOAD_UNMEASURED

    run = plan_run(monkeypatch, 1)
    monkeypatch.setattr(ptm_baseline, "cpu_reading", lambda: (os.cpu_count() or 1, None))
    suite_plan(run, [dict(id="T1", **parallel()), dict(id="T2", **parallel())])
    assert LOAD_UNMEASURED in capsys.readouterr().out


def test_plain_seconds_are_the_slowest_unmeasured_copy(tmp_path, monkeypatch):
    """Slice 1b: copy 1 runs under coverage, so a test's plain seconds are the max over copies 2-3 alone. The
    runner is a boundary: each copy's result carries its scripted duration, so the check is an equality."""
    from dataclasses import replace

    import ptm_copies
    from conftest import ptm_state
    from test_ptm_run import ADULT, TOTAL, baseline, init, project_with

    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    durations = {("T1", 1): 100.0, ("T1", 2): 20.0, ("T1", 3): 30.0,
                 ("T2", 1): 7.0, ("T2", 2): 50.0, ("T2", 3): 40.0}
    real = ptm_copies.LocalBackend.run

    def scripted(backend, source, items):
        return [replace(result, duration_s=durations[test_id, int(copy)])
                for result in real(backend, source, items) for test_id, copy in [result.id.split("#")]]

    monkeypatch.setattr(ptm_copies.LocalBackend, "run", scripted)
    baseline(project)
    assert ptm_state(project)["plain_seconds"] == {"T1": 30.0, "T2": 50.0}


def test_lines_are_kept_only_from_a_measurement_of_every_file_the_test_depends_on(tmp_path):
    """BUILD_SPEC_4 C1, schema D23: mark_unmeasured keeps an artifact's lines only while every file it was
    published on, a dependency helper outside the test's folder included, is unchanged."""
    import ptm_depmap

    project, folder = tmp_path / "p", tmp_path / "run"
    for rel, text in {"tests/unit/test_a.py": "def test_a():\n    pass\n", "tests/helpers.py": "X = 1\n",
                      "src/calc/core.py": "Y = 2\n"}.items():
        (project / rel).parent.mkdir(parents=True, exist_ok=True)
        (project / rel).write_text(text, encoding="utf-8")
    test = {"id": "T1", "test_file": "tests/unit/test_a.py", "test_name": "test_a"}
    staged = folder / "staged"
    folder.mkdir()
    staged.write_bytes(b"data")
    files = ["tests/unit/test_a.py", "tests/helpers.py", "src/calc/core.py"]
    ptm_depmap.publish_artifact(folder, project, test, staged, [files[0], files[2]])  # the helper not named
    ptm_depmap.record_artifact_lines(folder, test, {"src/calc/core.py": [1]})
    ptm_depmap.mark_unmeasured(folder, project, test, files)
    assert ptm_depmap.read_depmap(folder)["tests"]["T1"]["lines"] is None
    staged.write_bytes(b"data")
    ptm_depmap.publish_artifact(folder, project, test, staged, files)
    ptm_depmap.record_artifact_lines(folder, test, {"src/calc/core.py": [1]})
    ptm_depmap.mark_unmeasured(folder, project, test, files)
    assert ptm_depmap.read_depmap(folder)["tests"]["T1"]["lines"] == {"src/calc/core.py": [1]}
    (project / "tests" / "helpers.py").write_text("X = 2\n", encoding="utf-8")
    ptm_depmap.mark_unmeasured(folder, project, test, files)
    assert ptm_depmap.read_depmap(folder)["tests"]["T1"]["lines"] is None


def test_corrupt_coverage_data_from_a_passing_copy_is_an_environment_failure(tmp_path):
    """SESSION_RULINGS §8.4: corrupt coverage data from a passing measured copy is environmental, never a
    verdict. The file is not a coverage database at all."""
    data = tmp_path / ".coverage.x"
    data.write_bytes(b"not a coverage database " * 64)
    test = {"id": "T1", "test_file": "tests/test_a.py", "test_name": "test_a"}
    with pytest.raises(ptm_baseline.EnvironmentFailure):
        ptm_baseline.check_measurement(test, data)


def test_coverage_data_of_another_context_from_a_passing_copy_is_an_environment_failure(tmp_path):
    """SESSION_RULINGS §9: a passing copy's data that holds only another context's lines is not this test's
    measurement: environmental, never empty lines (a data file with no context at all is)."""
    import sqlite3
    from contextlib import closing

    data = tmp_path / ".coverage.x"
    with closing(sqlite3.connect(data)) as db:
        db.execute("create table context (id integer primary key, context text)")
        db.execute("insert into context (context) values ('PTM_TEST_other|tests/test_a.py::test_a')")
        db.commit()
    test = {"id": "T1", "test_file": "tests/test_a.py", "test_name": "test_a"}
    with pytest.raises(ptm_baseline.EnvironmentFailure):
        ptm_baseline.check_measurement(test, data)
