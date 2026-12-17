"""A checkpoint's choices, through the run's own commands on real projects with real pytest runs: the
suite beside the per-test runs (ISSUES C3), reused green-check records (C4), runs kept from a refused
checkpoint, the suite's limit and slowest case (R5), and the pinned, recorded order of every BASELINE
pytest command (R3)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import ptm_baseline
import ptm_checkpoint
import pytest
from conftest import PYPROJECT, REAL_BATCH_COUNT, collected_order, edit_state, ptm_cli, ptm_state, runs_log
from test_ptm_baseline import unmeasurable_memory
from test_ptm_run import ADULT, STUBS, TOTAL, baseline, init, project_with, run_folder


class CommandSpy:
    """Every test launch with its command, explicit child env, start and end times, told apart by that env
    alone (the human's ruling of 2026-12-15, never by command-line tokens): a suite process is one whose env
    carries PTM_SUITE_NODES; every other launch given an explicit env is a per-test copy (copy 1 under
    coverage, copies 2-3 through testing-forces' run_pytest_node), recorded with its node and the options
    after its junit report. A command given no env (coverage combine and json, probes) is no test launch."""

    def __init__(self, monkeypatch) -> None:
        self.lock = threading.Lock()
        self.per_test: list[dict] = []
        self.suites: list[dict] = []
        self.combines: list[list[str]] = []
        real_run = ptm_baseline.subprocess.run

        def run(command, *args, **kwargs):
            env = kwargs.get("env")
            if env is None:
                if "combine" in command:
                    with self.lock:
                        self.combines.append(list(command))
                return real_run(command, *args, **kwargs)
            started = time.monotonic()
            try:
                return real_run(command, *args, **kwargs)
            finally:
                entry = {"command": list(command), "env": dict(env), "start": started, "end": time.monotonic()}
                with self.lock:
                    if "PTM_SUITE_NODES" in env:
                        self.suites.append(dict(entry, nodes=env["PTM_SUITE_NODES"]))
                    else:
                        self.per_test.append(dict(entry, node=command[command.index("pytest") + 1],
                                                  extra=after_report(command)))

        monkeypatch.setattr(ptm_baseline.subprocess, "run", run)

    def runs_of(self, name: str) -> list[dict]:
        return [c for c in self.per_test if c["node"].endswith(f"::{name}")]


def after_report(command: list[str]) -> list[str]:
    """A per-test command's own options: what follows its `--junitxml` (tf_code_checks.pytest_node_command)."""
    at = next(i for i, a in enumerate(command) if a.startswith("--junitxml="))
    return list(command[at + 1:])


def seeds_in(options: list[str]) -> list[int]:
    return [int(o.split("=", 1)[1]) for o in options if o.startswith("--randomly-seed=")]


# ---------------------------------------------------------------- R3: the pinned order


def test_every_baseline_command_pins_a_recorded_order(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    state = ptm_state(project)
    base = int(state["contract_sha256"][:8], 16)
    assert state["checkpoint_order"] == {"plugin": "randomly", "seed": base}
    spy = CommandSpy(monkeypatch)
    record = baseline(project)
    copy_seeds = [(base + n) % 2**32 for n in (1, 2, 3)]
    for name in ("test_adult", "test_total"):  # copy 1, the measured copy, included
        assert sorted(s for c in spy.runs_of(name) for s in seeds_in(c["extra"])) == copy_seeds
    assert len(spy.suites) == ptm_state(project)["suite_batches"]["batches"] == 2
    for suite in spy.suites:  # every batch: the base seed and the complete ordered contract-file manifest
        assert seeds_in(suite["command"]) == [base]
        assert suite["command"][-2:] == ["tests/test_adult.py", "tests/test_total.py"]
    assert record["order"] == {"plugin": "randomly", "suite_seed": base, "copy_seeds": copy_seeds}
    assert len(set(copy_seeds)) == 3
    code, out = ptm_cli("green-check", "T1")
    assert code == 0, out
    green = json.loads((run_folder(project) / "evidence" / "green" / "T1.json").read_text(encoding="utf-8"))
    assert green["order"]["copy_seeds"] == copy_seeds


def test_without_pytest_randomly_every_baseline_command_disables_it(tmp_path, monkeypatch):
    """The human's correction 1 (2026-12-15): two stale tests, a third reused from its green record, two
    suite batches; each count is asserted on its own, not only the total."""
    disabled = PYPROJECT + 'addopts = "-p no:randomly"\n'
    project, contract = project_with(tmp_path, {"pyproject.toml": disabled, **FOUR}, [ADULT, TOTAL, T3], monkeypatch)
    init(project, contract)
    assert ptm_state(project)["checkpoint_order"] == {"plugin": None, "seed": None}
    assert green_check(project, "T3")["outcome"] == "pass"
    spy = CommandSpy(monkeypatch)
    record = baseline(project)
    assert record["reused_runs"] == {"T3": "evidence/green/T3.json"}
    assert len(spy.runs_of("test_adult")) == 3 and len(spy.runs_of("test_total")) == 3
    assert spy.runs_of("test_t3") == []
    assert [n for s in spy.suites for n in nodes_of(s)].count("tests/test_t3.py::test_t3") == 1
    assert len(spy.suites) == 2
    commands = [c["extra"] for c in spy.per_test] + [s["command"] for s in spy.suites]
    assert len(commands) == 8
    for options in commands:
        assert "no:randomly" in options and not seeds_in(options)
    assert record["order"] == {"plugin": None, "suite_seed": None, "copy_seeds": [None] * 3}
    assert record["tests"]["T1"]["verdict"] == "green"


def test_the_suite_runs_in_the_order_its_recorded_seed_gives(tmp_path, monkeypatch):
    names = [f"test_case_{n}" for n in range(1, 7)]
    files = {f"tests/{name}.py": f"from calc.core import is_adult\n\n\ndef {name}():\n    assert is_adult(30)\n"
             for name in names}
    tests = [{"file": f"tests/{name}.py", "name": name, "stubs": [STUBS["adult"]]} for name in names]
    project, contract = project_with(tmp_path, files, tests, monkeypatch)
    init(project, contract)
    spy = CommandSpy(monkeypatch)
    record = baseline(project)
    seed, batched = record["order"]["suite_seed"], []
    assert len(spy.suites) >= 2
    for suite in spy.suites:  # each batch: the stable seeded-order projection of its own tests
        report = ET.parse(Path(suite["nodes"]).with_name("suite.xml")).getroot()
        ran = [f"{c.get('classname').replace('.', '/')}.py::{c.get('name')}" for c in report.iter("testcase")]
        assert ran == [n for n in collected_order(project, sorted(files), seed) if n in nodes_of(suite)]
        batched += nodes_of(suite)
    assert sorted(batched) == sorted(f"tests/{name}.py::{name}" for name in names)  # every test exactly once
    assert re.fullmatch(r"\d+", str(record["order"]["suite_seed"]))


# ---------------------------------------------------------------- C3: the suite beside the per-test runs


def two_workers(project, monkeypatch) -> None:
    """Memory for exactly two pytest processes, so W is 2 whatever the CPUs."""
    memory = ptm_state(project)["memory_per_worker"]
    monkeypatch.setattr(ptm_baseline, "available_memory", lambda: 2 * memory)


def recorded_batch_count(monkeypatch) -> list[tuple[tuple, int]]:
    """The real, unmodified batch_count wrapped by a recorder that calls it through (never a pin): each
    call's arguments and result, in call order (the human's "Inputs accepted", 2026-12-15)."""
    real, calls = REAL_BATCH_COUNT, []
    assert real.__module__ == "ptm_baseline" and real.__name__ == "batch_count"

    def recorder(*args):
        result = real(*args)
        calls.append((args, result))
        return result

    monkeypatch.setattr(ptm_baseline, "batch_count", recorder)
    return calls


def most_at_once(intervals: list[tuple[float, float]]) -> int:
    events = sorted([(start, 1) for start, _ in intervals] + [(end, -1) for _, end in intervals])
    active = widest = 0
    for _, step in events:
        active += step
        widest = max(widest, active)
    return widest


def test_the_suite_runs_beside_the_per_test_runs_when_every_test_is_state_free(tmp_path, monkeypatch):
    """The human's correction 2 (2026-12-15): the exact inputs with which the unmodified scheduler gives
    W = 2 and N = 1, asserted before the beside branch runs and then read back from the state it wrote."""
    import ptm_run

    project, contract = project_with(tmp_path, {}, [ADULT], monkeypatch)
    init(project, contract)
    two_workers(project, monkeypatch)
    memory = ptm_state(project)["memory_per_worker"]
    cpus, busy = ptm_baseline.cpu_reading()  # conftest's saturated reading: (cpus, cpus), so 1 idle CPU
    run = ptm_run.Run(run_folder(project))
    assert ptm_checkpoint.beside_workers(run, run.tests(), run.tests()) == 2  # W = 2, so the cap W // 2 = 1
    assert REAL_BATCH_COUNT(1, memory, 2 * memory, cpus, busy, 1) == 1  # N = 1 before the branch runs
    calls = recorded_batch_count(monkeypatch)
    spy = CommandSpy(monkeypatch)
    record = baseline(project)
    assert calls == [((1, memory, 2 * memory, cpus, busy, 1), 1)]  # N = 1 from the unmodified formula
    assert record["tests"]["T1"]["verdict"] == "green"
    assert ptm_state(project)["suite_batches"] == {
        "batches": 1, "cpus": cpus, "busy_cpus": round(busy, 2), "free_memory": 2 * memory,
        "memory_per_worker": memory, "parallel_safe": 1, "serial": 0}
    [suite] = spy.suites
    # beside: some per-test run is under way while the suite runs (both start at once, so none lies wholly
    # inside the suite's interval); run after it, no per-test run would overlap the suite at all
    assert any(c["start"] < suite["end"] and suite["start"] < c["end"] for c in spy.per_test)
    assert most_at_once([(c["start"], c["end"]) for c in spy.per_test + spy.suites]) <= 2


def test_the_suite_waits_for_the_per_test_runs_when_a_test_is_not_state_free(tmp_path, monkeypatch):
    shared = dict(TOTAL, forces={"PARALLEL": {"resources": ["db"]}})
    project, contract = project_with(tmp_path, {}, [ADULT, shared], monkeypatch)
    init(project, contract)
    two_workers(project, monkeypatch)
    spy = CommandSpy(monkeypatch)
    baseline(project)
    [suite] = spy.suites
    assert len(spy.per_test) == 6
    assert all(c["end"] <= suite["start"] for c in spy.per_test)


# ---------------------------------------------------------------- C4: green-check records reused


def green_check(project, test_id: str = "T1") -> dict:
    ptm_cli("green-check", test_id)
    return json.loads((run_folder(project) / "evidence" / "green" / f"{test_id}.json").read_text(encoding="utf-8"))


def advance_counting(project, monkeypatch, *flags: str) -> tuple[CommandSpy, str]:
    spy = CommandSpy(monkeypatch)
    code, out = ptm_cli(*flags, "advance")
    assert code == 0, out
    return spy, out


def last_record(project) -> dict:
    checkpoint = ptm_state(project)["checkpoint"]
    return json.loads((run_folder(project) / "runs" / f"checkpoint-{checkpoint}.json").read_text(encoding="utf-8"))


def test_baseline_reuses_a_green_check_record_made_on_the_same_code(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    assert green_check(project)["outcome"] == "pass"
    spy, _ = advance_counting(project, monkeypatch)
    assert spy.runs_of("test_adult") == [] and len(spy.runs_of("test_total")) == 3
    record = last_record(project)
    assert record["tests"]["T1"] == {"outcomes": ["passed"] * 3, "suite": "passed", "verdict": "green"}
    assert record["reused_runs"] == {"T1": "evidence/green/T1.json"}
    state = ptm_state(project)
    assert "T1" in state["green"] and "T1" in state["plain_seconds"]
    assert any(line.get("kind") == "green-check" and line.get("item") == "T1" and line.get("ran") is False
               and line.get("why") == "checkpoint: record valid" for line in runs_log(project))


# core.py (a stub file, in T1's dependency key) takes its limit from rates.py, which no stub names: before a
# checkpoint maps T1, only the code digest sees a change to rates.py (review_1 M1).
HELPED = {"src/calc/core.py": ("from calc.rates import LIMIT\n\n\ndef is_adult(age):\n    return age >= LIMIT\n\n\n"
                               "def total(a, b):\n    return a + b\n"),
          "src/calc/rates.py": "LIMIT = 18\n"}
EDITED = pytest.mark.parametrize("edited", ["src/calc/core.py", "src/calc/rates.py"], ids=["stub", "outside-deps"])


def change(project, edited: str) -> None:
    path = project / edited
    path.write_text(path.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8")


@EDITED
def test_a_green_check_record_of_other_code_is_not_reused(tmp_path, monkeypatch, edited):
    project, contract = project_with(tmp_path, HELPED, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    assert green_check(project)["outcome"] == "pass"
    change(project, edited)
    spy, _ = advance_counting(project, monkeypatch)
    assert len(spy.runs_of("test_adult")) == 3
    assert last_record(project)["reused_runs"] == {}


def test_the_green_record_and_the_checkpoint_record_whether_memory_was_measured(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    unmeasurable_memory(monkeypatch)
    assert green_check(project)["memory_measured"] is False
    advance_counting(project, monkeypatch)
    checkpoints = [line for line in runs_log(project) if line.get("kind") == "checkpoint"]
    assert checkpoints[-1]["memory_measured"] is False


def test_a_failing_green_check_record_is_not_reused(tmp_path, monkeypatch):
    wrong = {"tests/test_adult.py": "from calc.core import is_adult\n\n\ndef test_adult():\n"
                                    "    assert is_adult(3) is True\n"}
    project, contract = project_with(tmp_path, wrong, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    assert green_check(project)["outcome"] == "fail"
    spy, _ = advance_counting(project, monkeypatch)
    assert len(spy.runs_of("test_adult")) == 3


def test_a_green_record_without_plain_seconds_is_run_again(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    green_check(project)
    plain = ptm_state(project)["plain_seconds"]
    del plain["T1"]
    edit_state(project, plain_seconds=plain)
    spy, _ = advance_counting(project, monkeypatch)
    assert len(spy.runs_of("test_adult")) == 3
    assert "T1" in ptm_state(project)["plain_seconds"]


def test_full_reuses_no_green_record(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    green_check(project)
    spy, _ = advance_counting(project, monkeypatch, "--full")
    assert len(spy.runs_of("test_adult")) == 3


def test_a_green_record_without_a_recorded_order_is_not_reused(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    record = green_check(project)
    del record["order"]
    (run_folder(project) / "evidence" / "green" / "T1.json").write_text(json.dumps(record), encoding="utf-8")
    spy, _ = advance_counting(project, monkeypatch)
    assert len(spy.runs_of("test_adult")) == 3


# ---------------------------------------------------------------- R5: kept runs, limits, the margin


STOPS = {"tests/test_total.py": (
    "import pathlib, pytest\n\n\ndef test_total():\n    import os\n"
    "    if os.environ.get('PTM_SUITE_NODES') and pathlib.Path('STOP').exists():\n"
    "        pytest.exit('stopped in the suite')\n")}


def pending(project) -> dict:
    return json.loads((run_folder(project) / "runs" / "checkpoint-pending.json").read_text(encoding="utf-8"))


def stopped_suite(tmp_path, monkeypatch, files: dict[str, str] | None = None):
    project, contract = project_with(tmp_path, STOPS | (files or {}), [ADULT, TOTAL], monkeypatch)
    (project / "STOP").write_text("", encoding="utf-8")
    init(project, contract)
    code, out = ptm_cli("advance")
    assert code == 1 and "did not run its tests" in out
    assert ptm_state(project)["failures"] == {"BASELINE": 1}
    assert set(pending(project)["tests"]) == {"T1", "T2"}
    (project / "STOP").unlink()
    return project


def test_a_failed_suite_keeps_the_finished_per_test_runs(tmp_path, monkeypatch):
    project = stopped_suite(tmp_path, monkeypatch)
    spy, _ = advance_counting(project, monkeypatch)
    assert spy.per_test == []
    record = last_record(project)
    assert all(record["tests"][t]["outcomes"] == ["passed"] * 3 for t in ("T1", "T2"))
    assert record["reused_runs"] == {"T1": "runs/checkpoint-pending.json", "T2": "runs/checkpoint-pending.json"}
    assert not (run_folder(project) / "runs" / "checkpoint-pending.json").exists()


@EDITED
def test_kept_runs_of_other_code_are_run_again(tmp_path, monkeypatch, edited):
    project = stopped_suite(tmp_path, monkeypatch, HELPED)
    change(project, edited)
    spy, _ = advance_counting(project, monkeypatch)
    assert len(spy.per_test) == 6


def test_runs_kept_while_the_code_changed_are_kept_under_the_digests_they_ran_on(tmp_path, monkeypatch):
    """The code changes during the per-test runs, then the suite is refused: the kept runs ran on the old
    code, so the retry runs every test again rather than reusing them on the new code."""
    project, contract = project_with(tmp_path, STOPS, [ADULT, TOTAL], monkeypatch)
    (project / "STOP").write_text("", encoding="utf-8")
    init(project, contract)
    real, core = ptm_baseline.run_pytest_node, project / "src" / "calc" / "core.py"

    def edit_once(python, root, node, *args, **kwargs):
        if not core.read_text(encoding="utf-8").endswith("# changed\n"):
            core.write_text(core.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8")
        return real(python, root, node, *args, **kwargs)

    monkeypatch.setattr(ptm_baseline, "run_pytest_node", edit_once)
    code, out = ptm_cli("advance")
    assert code == 1 and set(pending(project)["tests"]) == {"T1", "T2"}
    (project / "STOP").unlink()
    monkeypatch.setattr(ptm_baseline, "run_pytest_node", real)
    spy, _ = advance_counting(project, monkeypatch)
    assert len(spy.runs_of("test_adult")) == 3 and len(spy.runs_of("test_total")) == 3


def test_a_refused_checkpoint_carries_over_the_runs_it_reused(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, STOPS, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    assert green_check(project)["outcome"] == "pass"
    (project / "STOP").write_text("", encoding="utf-8")
    spy = CommandSpy(monkeypatch)
    code, _ = ptm_cli("advance")
    assert code == 1 and spy.runs_of("test_adult") == []
    assert pending(project)["tests"]["T1"]["outcomes"] == ["passed"] * 3


def test_a_per_test_failure_keeps_the_other_tests_runs(tmp_path, monkeypatch):
    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    real, cut = ptm_baseline.run_pytest_node, {"on": True}

    def total_times_out(python, root, node, *args, **kwargs):
        if cut["on"] and node.endswith("::test_total"):
            raise subprocess.TimeoutExpired(node, 1)
        return real(python, root, node, *args, **kwargs)

    monkeypatch.setattr(ptm_baseline, "run_pytest_node", total_times_out)
    code, out = ptm_cli("advance")
    assert code == 1 and "did not finish" in out
    assert set(pending(project)["tests"]) == {"T1"}
    cut["on"] = False
    spy, _ = advance_counting(project, monkeypatch)
    assert spy.runs_of("test_adult") == [] and len(spy.runs_of("test_total")) == 3


def test_a_case_that_reaches_the_projects_pytest_timeout_is_named(tmp_path, monkeypatch):
    slow = {"pyproject.toml": PYPROJECT + 'timeout = 2\ntimeout_method = "thread"\n',
            "tests/test_total.py": (
                "import time\nfrom calc.core import total\n\n\ndef test_total():\n    import os\n"
                "    if os.environ.get('PTM_SUITE_NODES'):\n        time.sleep(5)\n"
                "    assert total(2, 3) == 5\n")}
    project, contract = project_with(tmp_path, slow, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    code, out = ptm_cli("advance")
    assert code == 1 and "pytest-timeout" in out and "are kept in" in out
    assert set(pending(project)["tests"]) == {"T1", "T2"}


def test_a_suite_that_reached_its_limit_raises_the_next_limit(tmp_path, monkeypatch):
    import ptm_run

    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    real, cut = ptm_baseline.subprocess.run, {"on": True}

    def suite_times_out(command, *args, **kwargs):
        if cut["on"] and "coverage" in command and "pytest" in command:
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        return real(command, *args, **kwargs)

    monkeypatch.setattr(ptm_baseline.subprocess, "run", suite_times_out)
    code, out = ptm_cli("advance")
    assert code == 1 and "did not finish within 1800s" in out
    assert ptm_baseline.checkpoint_timeout(ptm_run.Run(run_folder(project))) == 4500
    cut["on"] = False
    advance_counting(project, monkeypatch)
    assert "suite_limit_hit" not in ptm_state(project)


def test_the_checkpoint_records_its_slowest_case(tmp_path, monkeypatch):
    timed = {"tests/test_adult.py": ("import time\nimport pytest\nfrom calc.core import is_adult\n\n\n"
                                     "@pytest.mark.parametrize('age', [20, 30, 40])\ndef test_adult(age):\n"
                                     "    time.sleep(0.3)\n    assert is_adult(age) is True\n"),
             "tests/test_total.py": ("import time\nfrom calc.core import total\n\n\ndef test_total():\n"
                                     "    time.sleep(0.6)\n    assert total(2, 3) == 5\n")}
    project, contract = project_with(tmp_path, timed, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    record = baseline(project)
    cases = [(c.get("name"), float(c.get("time")))
             for c in ET.parse(run_folder(project) / "suite.xml").getroot().iter("testcase")]
    name, seconds = max(cases, key=lambda case: case[1])
    assert name == "test_total"  # one case of 0.6 s outweighs each 0.3 s case, though not their sum
    assert record["slowest_case"] == {"test": "T2", "seconds": seconds}



# ---------------------------------------------------------------- the suite in concurrent batches


def idle_machine(monkeypatch, project, free_cpus: int | None = None, workers: int = 4) -> int:
    """Every CPU idle (or only `free_cpus` of them) and memory for `workers` pytest processes."""
    cpus = os.cpu_count() or 1
    if cpus < 4:
        pytest.skip("needs 4 CPUs for three suite batches")
    memory = ptm_state(project)["memory_per_worker"]
    busy = 0.0 if free_cpus is None else float(cpus - free_cpus)
    monkeypatch.setattr(ptm_baseline, "cpu_reading", lambda: (cpus, busy))
    monkeypatch.setattr(ptm_baseline, "available_memory", lambda: workers * memory)
    monkeypatch.setattr(ptm_baseline, "batch_count", REAL_BATCH_COUNT)
    return cpus


SLOW_IN_SUITE = ("import pathlib, time\nimport pytest\nfrom calc.core import is_adult, total\n\n\ndef {name}():\n"
                 "    import os\n    if os.environ.get('PTM_SUITE_NODES'):\n"
                 "        if pathlib.Path('STOP_{name}').exists():\n            pytest.exit('stopped in the suite')\n"
                 "        time.sleep({seconds})\n    assert {call}\n")
CALLS = ["is_adult(30)", "total(2, 3) == 5", "is_adult(30) and total(1, 1) == 2"]
NOT_STATE_FREE = {"PARALLEL": {"isolation": "tmp_dir"}}  # parallel-safe, but the suite waits for the per-test runs
SERIAL = {"PARALLEL": {"resources": ["db"]}}


def suite_project(tmp_path, monkeypatch, count: int, seconds: float = 0.0, forces: dict | None = None,
                  serial: int = 0):
    """Tests test_s1..test_sN (T1..TN), each sleeping `seconds` only under the suite's coverage (and stopping
    the suite when its STOP_<name> file exists); the last `serial` of them hold a resource."""
    files, tests = {}, []
    for k in range(1, count + 1):
        name = f"test_s{k}"
        files[f"tests/{name}.py"] = SLOW_IN_SUITE.format(name=name, seconds=seconds, call=CALLS[(k - 1) % 3])
        chosen = SERIAL if k > count - serial else forces
        tests.append({"file": f"tests/{name}.py", "name": name, "stubs": [STUBS["adult"]],
                      **({"forces": chosen} if chosen else {})})
    project, contract = project_with(tmp_path, files, tests, monkeypatch)
    code, out = init(project, contract)
    assert code == 0, out
    return project


def nodes_of(suite: dict) -> list[str]:
    return Path(suite["nodes"]).read_text(encoding="utf-8").split()


def overlap(a: dict, b: dict) -> bool:
    return a["start"] < b["end"] and b["start"] < a["end"]


def checkpoint_again(project, monkeypatch) -> tuple[CommandSpy, str]:
    """A `--full` BASELINE checkpoint of a run whose first checkpoint finished."""
    edit_state(project, phase="BASELINE", item=None, round=0)
    return advance_counting(project, monkeypatch, "--full")


def test_suite_batches_run_at_once(tmp_path, monkeypatch):
    """Every pair of batch intervals overlaps: one instant has all three running, which no sequence can give.
    Spec §4.2 amended with human approval ("Drop the 2.5 s time limit!! Its stupid", 2026-12-15): its "wall
    time < 2.5 s" clause is dropped, a load-dependent bound (10-13 s measured on a saturated machine)."""
    project = suite_project(tmp_path, monkeypatch, 3, seconds=1.0, forces=NOT_STATE_FREE)
    idle_machine(monkeypatch, project)
    spy = CommandSpy(monkeypatch)
    record = baseline(project)
    assert {r["verdict"] for r in record["tests"].values()} == {"green"}
    assert len(spy.suites) == 3
    assert max(s["start"] for s in spy.suites) < min(s["end"] for s in spy.suites)


def test_serial_tests_run_alone_after_the_batches(tmp_path, monkeypatch):
    project = suite_project(tmp_path, monkeypatch, 3, seconds=0.5, forces=NOT_STATE_FREE, serial=1)
    idle_machine(monkeypatch, project)
    spy = CommandSpy(monkeypatch)
    record = baseline(project)
    assert {r["verdict"] for r in record["tests"].values()} == {"green"}
    assert len(spy.suites) == 3
    [alone] = [s for s in spy.suites if nodes_of(s) == ["tests/test_s3.py::test_s3"]]
    assert not any(overlap(alone, other) for other in spy.suites + spy.per_test if other is not alone)
    assert sorted(nodes_of(s) for s in spy.suites if s is not alone) == [["tests/test_s1.py::test_s1"],
                                                                        ["tests/test_s2.py::test_s2"]]


def test_each_batch_runs_the_base_seed_order(tmp_path, monkeypatch):
    project = suite_project(tmp_path, monkeypatch, 6, forces=NOT_STATE_FREE)
    idle_machine(monkeypatch, project, workers=3)
    spy = CommandSpy(monkeypatch)
    record = baseline(project)
    base = record["order"]["suite_seed"]
    assert len(spy.suites) == 3 and [seeds_in(s["command"]) for s in spy.suites] == [[base]] * 3
    files = sorted(f"tests/test_s{k}.py" for k in range(1, 7))
    for suite in spy.suites:
        report = ET.parse(Path(suite["nodes"]).with_name("suite.xml")).getroot()
        ran = [f"{c.get('classname').replace('.', '/')}.py::{c.get('name')}" for c in report.iter("testcase")]
        assert ran == [n for n in collected_order(project, files, base) if n in nodes_of(suite)]


def test_a_failed_batch_leaves_no_suite_report(tmp_path, monkeypatch):
    project = suite_project(tmp_path, monkeypatch, 3, forces=NOT_STATE_FREE, serial=1)
    (project / "STOP_test_s1").write_text("", encoding="utf-8")
    idle_machine(monkeypatch, project)
    spy = CommandSpy(monkeypatch)
    code, out = ptm_cli("advance")
    assert code == 1 and "did not run its tests" in out
    assert not (run_folder(project) / "suite.xml").exists() and not (run_folder(project) / "coverage.data").exists()
    assert ptm_state(project)["failures"] == {"BASELINE": 1}
    assert len(spy.suites) == 2 and "tests/test_s3.py::test_s3" not in [n for s in spy.suites for n in nodes_of(s)]


def test_a_failed_single_suite_process_leaves_no_suite_report(tmp_path, monkeypatch):
    """N = 1 from the real, unmodified batch_count (the human's correction 4, 2026-12-15): one parallel-safe
    test and one serial test, the inputs shown and the count asserted first. pytest still writes its report
    and coverage its data when the session stops early, and neither may stay in the run folder."""
    project = suite_project(tmp_path, monkeypatch, 2, forces=NOT_STATE_FREE, serial=1)
    (project / "STOP_test_s1").write_text("", encoding="utf-8")
    memory = ptm_state(project)["memory_per_worker"]
    monkeypatch.setattr(ptm_baseline, "available_memory", lambda: 4 * memory)
    cpus, busy = ptm_baseline.cpu_reading()  # conftest's saturated reading: (cpus, cpus)
    assert REAL_BATCH_COUNT(1, memory, 4 * memory, cpus, busy, None) == 1  # N = 1 before the cleanup runs
    calls = recorded_batch_count(monkeypatch)
    spy = CommandSpy(monkeypatch)
    code, out = ptm_cli("advance")
    assert calls == [((1, memory, 4 * memory, cpus, busy, None), 1)]  # N = 1 from the unmodified formula
    assert ptm_state(project)["suite_batches"] == {
        "batches": 1, "cpus": cpus, "busy_cpus": round(busy, 2), "free_memory": 4 * memory,
        "memory_per_worker": memory, "parallel_safe": 1, "serial": 1}
    assert code == 1 and "did not run its tests" in out and len(spy.suites) == 1
    assert not (run_folder(project) / "suite.xml").exists() and not (run_folder(project) / "coverage.data").exists()


def test_a_failed_serial_process_leaves_no_suite_report(tmp_path, monkeypatch):
    """Every batch runs its tests, then the serial process does not: suite.xml and coverage.data stay absent."""
    project = suite_project(tmp_path, monkeypatch, 3, forces=NOT_STATE_FREE, serial=1)
    (project / "STOP_test_s3").write_text("", encoding="utf-8")
    idle_machine(monkeypatch, project)
    spy = CommandSpy(monkeypatch)
    code, out = ptm_cli("advance")
    assert code == 1 and "did not run its tests" in out
    assert len(spy.suites) == 3 and ptm_state(project)["failures"] == {"BASELINE": 1}
    assert not (run_folder(project) / "suite.xml").exists() and not (run_folder(project) / "coverage.data").exists()


def batch_of(command, kwargs, name: str = "test_s2") -> bool:
    """Whether a suite command is the batch that runs only `name`."""
    nodes = (kwargs.get("env") or {}).get("PTM_SUITE_NODES")
    return ("pytest" in command and nodes is not None
            and Path(nodes).read_text(encoding="utf-8").split() == [f"tests/{name}.py::{name}"])


def test_a_batch_timeout_is_a_suite_timeout(tmp_path, monkeypatch):
    import ptm_run

    project = suite_project(tmp_path, monkeypatch, 2, forces=NOT_STATE_FREE)
    idle_machine(monkeypatch, project)
    real = ptm_baseline.subprocess.run

    def t1_stops_and_t2_times_out(command, *args, **kwargs):
        if batch_of(command, kwargs, "test_s1"):  # batch 1, first in batch order, does not run its tests
            return subprocess.CompletedProcess(command, 2, "interrupted\n", "")
        if batch_of(command, kwargs):
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        return real(command, *args, **kwargs)

    monkeypatch.setattr(ptm_baseline.subprocess, "run", t1_stops_and_t2_times_out)
    code, out = ptm_cli("advance")
    assert code == 1 and "did not finish within 1800s" in out
    assert ptm_state(project)["suite_limit_hit"] == 1800
    assert ptm_baseline.checkpoint_timeout(ptm_run.Run(run_folder(project))) == 4500
    assert not (run_folder(project) / "suite.xml").exists()


def test_pytest_timeout_hint_comes_from_the_failing_batch(tmp_path, monkeypatch):
    project = suite_project(tmp_path, monkeypatch, 2, forces=NOT_STATE_FREE)
    idle_machine(monkeypatch, project)
    real = ptm_baseline.subprocess.run

    def t2_hits_pytest_timeout(command, *args, **kwargs):
        if batch_of(command, kwargs):  # pytest-timeout's thread method: the mark, exit 1, no report
            return subprocess.CompletedProcess(command, 1, "++++++ Timeout ++++++\n", "")
        return real(command, *args, **kwargs)

    monkeypatch.setattr(ptm_baseline.subprocess, "run", t2_hits_pytest_timeout)
    code, out = ptm_cli("advance")
    assert code == 1 and "did not run its tests" in out and "pytest-timeout" in out


def test_batch_count_is_recomputed_and_recorded_each_checkpoint(tmp_path, monkeypatch):
    project = suite_project(tmp_path, monkeypatch, 3, forces=NOT_STATE_FREE)
    cpus = idle_machine(monkeypatch, project)
    baseline(project)
    memory = ptm_state(project)["memory_per_worker"]
    assert ptm_state(project)["suite_batches"] == {
        "batches": 3, "cpus": cpus, "busy_cpus": 0.0, "free_memory": 4 * memory, "memory_per_worker": memory,
        "parallel_safe": 3, "serial": 0}
    assert [line["suite_batches"] for line in runs_log(project) if line.get("kind") == "checkpoint"] == [3]
    idle_machine(monkeypatch, project, free_cpus=1)
    spy, _ = checkpoint_again(project, monkeypatch)
    assert ptm_state(project)["suite_batches"]["batches"] == 2 and len(spy.suites) == 2  # D22's floor


def test_beside_mode_splits_the_slots(tmp_path, monkeypatch):
    project = suite_project(tmp_path, monkeypatch, 2, seconds=1.5)  # every test state-free: the suite runs beside
    idle_machine(monkeypatch, project, workers=4)
    spy = CommandSpy(monkeypatch)
    record = baseline(project)
    assert {r["verdict"] for r in record["tests"].values()} == {"green"}
    assert len(spy.suites) == 2
    assert most_at_once([(c["start"], c["end"]) for c in spy.per_test + spy.suites]) <= 4
    assert any(overlap(c, s) for c in spy.per_test for s in spy.suites)


def test_too_few_slots_to_share_keep_the_batch_floor(tmp_path, monkeypatch):
    """Three slots cannot hold two suite batches beside the per-test runs: the suite runs after them, still in
    two batches (schema D22's floor)."""
    project = suite_project(tmp_path, monkeypatch, 2, seconds=0.5)  # every test state-free
    idle_machine(monkeypatch, project, workers=3)
    spy = CommandSpy(monkeypatch)
    record = baseline(project)
    assert {r["verdict"] for r in record["tests"].values()} == {"green"}
    assert len(spy.suites) == 2 and ptm_state(project)["suite_batches"]["batches"] == 2
    assert not any(overlap(c, s) for c in spy.per_test for s in spy.suites)


def test_an_undetermined_contract_keeps_one_suite_process(tmp_path, monkeypatch):
    from conftest import make_project
    from test_ptm_lean import CALC, CALC_TESTS, calc_lean_contract
    from tf_run import write_json

    project = make_project(tmp_path / "p", {"src/calc/__init__.py": "", "src/calc/core.py": CALC,
                                           "spec.md": "# Spec\n", **CALC_TESTS})
    contract = calc_lean_contract()
    for test in contract["tests"]:  # a lean contract made before the evaluation recorded `determined_by`
        del test["forces"]["parallel"]["determined_by"]
    write_json(project / "test_contract.json", contract)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    code, out = init(project, project / "test_contract.json")
    assert code == 0, out
    idle_machine(monkeypatch, project)
    spy = CommandSpy(monkeypatch)
    baseline(project)
    folder = run_folder(project)
    [suite] = spy.suites
    assert f"--data-file={folder / 'coverage.data'}" in suite["command"]
    assert f"--junitxml={folder / 'suite.xml'}" in suite["command"]
    assert suite["command"][-2:] == ["tests/test_adult.py", "tests/test_total.py"]
    assert not (folder / "suite_batches").exists()


def test_a_run_folder_without_suite_batches_state_advances(tmp_path, monkeypatch):
    project = suite_project(tmp_path, monkeypatch, 2)
    baseline(project)
    path = run_folder(project) / "state.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    del state["suite_batches"]  # a run folder written before the key existed
    path.write_text(json.dumps(state), encoding="utf-8")
    checkpoint_again(project, monkeypatch)
    assert last_record(project)["tests"]["T1"]["verdict"] == "green" and "suite_batches" in ptm_state(project)


@pytest.mark.parametrize("beside", [False, True], ids=["plan-after-the-runs", "plan-before-the-runs"])
def test_an_unreadable_cpu_load_is_a_refused_checkpoint_that_keeps_the_runs(tmp_path, monkeypatch, beside):
    project = suite_project(tmp_path, monkeypatch, 2, forces=None if beside else NOT_STATE_FREE)
    idle_machine(monkeypatch, project)  # memory for W = 4: state-free tests run the suite beside the runs

    def counters_fail():
        raise OSError("GetSystemTimes failed")

    monkeypatch.setattr(ptm_baseline, "cpu_reading", counters_fail)
    spy = CommandSpy(monkeypatch)
    code, _ = ptm_cli("advance")
    assert code == 1 and spy.suites == []
    assert ptm_state(project)["failures"] == {"BASELINE": 1}
    assert set(pending(project)["tests"]) == {"T1", "T2"}


LAZY = "def {name}():\n    from calc.core import is_adult\n    from calc.lazy import ADULT_AGE\n\n    assert is_adult(ADULT_AGE)\n"
LAZY_MODULE = "from calc import rates\n\nADULT_AGE = rates.AGE\n"  # its line 3 runs after a nested import



def test_a_tests_attribution_is_the_same_for_every_batch_count(tmp_path, monkeypatch):
    """Imports inside test bodies: a module's import lines are each importer's own (schema D23, per-test
    isolated attribution; import-time lines stay in deps, SESSION_RULINGS §8.2). Fresh projects measured
    with the suite in 2 and in 3 batches give every test the same deps and lines (the human's correction 3,
    2026-12-15): the three importers have the lazy module's lines and deps, T4, which imports nothing
    lazily, has neither (inclusion and exclusion, RULINGS §4). A third fresh project, the importers alone,
    keeps D15's check: rates.py, in their deps, changes at module level and every test is stale."""
    import ptm_run

    names = ["test_l1", "test_l2", "test_l3"]
    files = {f"tests/{n}.py": LAZY.format(name=n) for n in names}
    files |= {"src/calc/lazy.py": LAZY_MODULE, "src/calc/rates.py": "AGE = 30\n",
              "tests/test_l4.py": "from calc.core import is_adult\n\n\ndef test_l4():\n    assert is_adult(30)\n"}
    tests = [{"file": f"tests/{n}.py", "name": n, "stubs": [STUBS["adult"]], "forces": NOT_STATE_FREE}
             for n in [*names, "test_l4"]]

    def measured(root, chosen: list[dict], batches: int):
        """A fresh project's first checkpoint: every test measured afresh, the suite in `batches` batches."""
        project, contract = project_with(root, files, chosen, monkeypatch)
        assert init(project, contract)[0] == 0
        idle_machine(monkeypatch, project, free_cpus=batches, workers=16)  # N from the idle CPUs
        baseline(project)
        assert ptm_state(project)["suite_batches"]["batches"] == batches
        run = ptm_run.Run(run_folder(project))
        return project, (ptm_state(project)["deps"], ptm_baseline.reached_lines(run, ptm_baseline.code_digest(run)))

    _, seen_2 = measured(tmp_path / "n2", tests, 2)
    _, seen_3 = measured(tmp_path / "n3", tests, 3)
    deps, lines = seen_2
    assert all("src/calc/core.py" in deps[t] and lines[t].get("src/calc/core.py") for t in ("T1", "T2", "T3"))
    assert all(lines[t].get("src/calc/lazy.py") and "src/calc/lazy.py" in deps[t] for t in ("T1", "T2", "T3"))
    assert not lines["T4"].get("src/calc/lazy.py") and "src/calc/lazy.py" not in deps["T4"]
    assert seen_3 == seen_2
    assert "src/calc/rates.py" in deps["T1"] and "src/calc/rates.py" not in deps["T4"]
    project, _ = measured(tmp_path / "d15", tests[:3], 2)
    (project / "src/calc/rates.py").write_text("AGE = 31\n", encoding="utf-8")  # a module-level change
    run = ptm_run.Run(run_folder(project))
    assert [t["id"] for t in ptm_checkpoint.stale_tests(run, run.tests())] == ["T1", "T2", "T3"]  # D15


# ---------------------------------------------------------------- per-test isolated attribution (schema D23)


def token_of(node: str) -> str:
    """The static coverage context of one test's copy-1 measurement (schema D23)."""
    import hashlib

    return "PTM_TEST_" + hashlib.sha256(node.encode()).hexdigest()


def test_copy_one_runs_under_coverage_with_the_tests_own_context(tmp_path, monkeypatch):
    """Slice 1a: copy 1 is the measured copy, coverage outermost around testing-forces' per-test pytest
    command; copies 2-3 carry no coverage; no per-test env carries the suite's node list, even when the
    parent's environment does."""
    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    state = ptm_state(project)
    base = int(state["contract_sha256"][:8], 16)
    monkeypatch.setenv("PTM_SUITE_NODES", str(tmp_path / "a-parent-marker.txt"))
    spy = CommandSpy(monkeypatch)
    baseline(project)
    for node in ("tests/test_adult.py::test_adult", "tests/test_total.py::test_total"):
        runs = spy.runs_of(node.split("::")[1])
        measured = [c for c in runs if "coverage" in c["command"]]
        assert len(runs) == 3 and len(measured) == 1
        [first] = measured
        command = first["command"]
        assert command[:4] == [state["python"], "-m", "coverage", "run"]
        assert f"--rcfile={run_folder(project) / 'coverage.rc'}" in command
        assert f"--context={token_of(node)}" in command
        assert any(a.startswith("--data-file=") for a in command[4:command.index("pytest")])
        assert command[command.index("pytest") - 1:command.index("pytest") + 2] == ["-m", "pytest", node]
        assert seeds_in(first["extra"]) == [base + 1]
        assert sorted(seeds_in(c["extra"]) for c in runs if c is not first) == [[base + 2], [base + 3]]
    assert spy.per_test and all("PTM_SUITE_NODES" not in c["env"] for c in spy.per_test)


def test_a_measured_copy_that_wrote_no_data_is_a_refused_checkpoint(tmp_path, monkeypatch):
    """Slice 1c: copy 1 of T2 passes but its coverage data is gone: never an outcome without its measurement.
    The checkpoint is refused and counted, T1's finished runs are kept, and T2 is not green."""
    project, contract = project_with(tmp_path, {}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    real = ptm_baseline.subprocess.run

    def total_loses_its_data(command, *args, **kwargs):
        done = real(command, *args, **kwargs)
        env = kwargs.get("env") or {}
        data = next((a.split("=", 1)[1] for a in command if a.startswith("--data-file=")), None)
        if data and "PTM_SUITE_NODES" not in env and "tests/test_total.py::test_total" in command:
            Path(data).unlink(missing_ok=True)
        return done

    monkeypatch.setattr(ptm_baseline.subprocess, "run", total_loses_its_data)
    code, _ = ptm_cli("advance")
    state = ptm_state(project)
    assert code == 1 and state["failures"] == {"BASELINE": 1}
    assert set(pending(project)["tests"]) == {"T1"}
    assert "T2" not in state.get("green", {}) and not (run_folder(project) / "runs" / "checkpoint-1.json").exists()


RED_WHEN_MEASURED = ("import os\nfrom calc.core import total\n\n\ndef test_total():\n"
                     "    assert not (os.environ.get('COVERAGE_RUN') and not os.environ.get('PTM_SUITE_NODES'))\n"
                     "    assert total(1, 2) == 3\n")


def test_a_measured_copy_that_failed_is_a_verdict_not_a_refusal(tmp_path, monkeypatch):
    """D23: copy 1 of T2 fails (under coverage only) and leaves no data: the copy's red outcome is the test's
    verdict, so the checkpoint is written with T2 not green, nothing is refused, and no artifact is published."""
    project, contract = project_with(tmp_path, {"tests/test_total.py": RED_WHEN_MEASURED}, [ADULT, TOTAL], monkeypatch)
    init(project, contract)
    real = ptm_baseline.subprocess.run

    def total_loses_its_data(command, *args, **kwargs):
        done = real(command, *args, **kwargs)
        env = kwargs.get("env") or {}
        data = next((a.split("=", 1)[1] for a in command if a.startswith("--data-file=")), None)
        if data and "PTM_SUITE_NODES" not in env and "tests/test_total.py::test_total" in command:
            Path(data).unlink(missing_ok=True)
        return done

    monkeypatch.setattr(ptm_baseline.subprocess, "run", total_loses_its_data)
    ptm_cli("advance")
    assert "BASELINE" not in (ptm_state(project).get("failures") or {})
    record = last_record(project)
    assert record["tests"]["T2"]["outcomes"][0] != "passed" and record["tests"]["T2"]["verdict"] != "green"
    assert not artifact_of(project, "tests/test_total.py", "test_total").exists()
    assert artifact_of(project, "tests/test_adult.py", "test_adult").is_file()


FOUR = {"tests/test_t3.py": "from calc.core import total\n\n\ndef test_t3():\n    assert total(1, 2) == 3\n",
        "tests/test_t4.py": "from calc.core import is_adult\n\n\ndef test_t4():\n    assert is_adult(40)\n"}
T3 = {"file": "tests/test_t3.py", "name": "test_t3", "stubs": [STUBS["total"]]}
T4 = {"file": "tests/test_t4.py", "name": "test_t4", "stubs": [STUBS["adult"]]}


def lines_now(project) -> dict:
    import ptm_run

    run = ptm_run.Run(run_folder(project))
    return ptm_baseline.reached_lines(run, ptm_baseline.code_digest(run))


def test_coverage_holds_every_valid_isolated_measurement(tmp_path, monkeypatch):
    """Slice 2a: after a second BASELINE, T1 (not stale) keeps its earlier measurement, T2 (adopted from a
    green-check record) has the lines its green-check measured, T3 (stale) is measured afresh, and T4 (made
    green by record_green after its test changed, with no run) has no lines: its artifact is of another
    version of its test. Every contract test has a key."""
    import ptm_diagnosis
    import ptm_run

    project, contract = project_with(tmp_path, FOUR, [ADULT, TOTAL, T3, T4], monkeypatch)
    init(project, contract)
    baseline(project)
    first = lines_now(project)
    for rel in ("tests/test_total.py", "tests/test_t3.py", "tests/test_t4.py"):
        change(project, rel)  # a trailing comment: each test's lines are unchanged
    edit_state(project, phase="BASELINE", item=None, round=0)
    assert green_check(project, "T2")["outcome"] == "pass"
    ptm_diagnosis.record_green(ptm_run.Run(run_folder(project)), "T4")
    spy, _ = advance_counting(project, monkeypatch)
    assert last_record(project)["reused_runs"] == {"T2": "evidence/green/T2.json"}
    assert [len(spy.runs_of(n)) for n in ("test_adult", "test_total", "test_t3", "test_t4")] == [0, 0, 3, 0]
    now = lines_now(project)
    assert set(now) == {"T1", "T2", "T3", "T4"}
    assert now["T1"] == first["T1"] and now["T1"].get("src/calc/core.py")
    assert now["T2"] == first["T2"] and now["T2"].get("src/calc/core.py")
    assert now["T3"] == first["T3"] and now["T3"].get("src/calc/core.py")
    assert now["T4"] is None


ATTRIBUTION = {
    "src/calc/boot.py": "def boot():\n    return True\n",
    "src/calc/session.py": "def open_session():\n    return {'open': True}\n",
    "src/calc/cached.py": "import functools\n\n\n@functools.cache\ndef table():\n    return {'limit': 18}\n",
    "src/calc/lazy.py": "VALUE = 30\n",
    "src/calc/builder.py": "def cases():\n    return [1, 2]\n",
    "src/calc/module_fx.py": "def make():\n    return 3\n",
    "tests/conftest.py": ("import pytest\nfrom calc.boot import boot\n\nBOOTED = boot()\n\n\n"
                          "@pytest.fixture(scope='session')\ndef session():\n"
                          "    from calc.session import open_session\n\n    return open_session()\n"),
    "tests/test_session.py": ("def test_s1(session):\n    assert session['open']\n\n\n"
                              "def test_s2(session):\n    assert session['open']\n"),
    "tests/test_cache.py": ("def test_c1():\n    from calc.cached import table\n\n    assert table()['limit'] == 18\n\n\n"
                            "def test_c2():\n    from calc.cached import table\n\n    assert table()['limit'] > 0\n"),
    "tests/test_lazy.py": ("from calc.core import is_adult\n\n\ndef test_lazy():\n    from calc.lazy import VALUE\n\n"
                           "    assert is_adult(VALUE)\n"),
    "tests/test_param.py": ("import pytest\nfrom calc.builder import cases\n\n\n@pytest.mark.parametrize('n', cases())\n"
                            "def test_param(n):\n    assert n > 0\n"),
    "tests/test_mod.py": ("import pytest\nfrom calc.core import is_adult\n\n\n@pytest.fixture(scope='module')\ndef made():\n"
                          "    from calc.module_fx import make\n\n    return make()\n\n\n"
                          "def test_m1(made):\n    assert made == 3\n\n\ndef test_plain():\n    assert is_adult(30)\n"),
}
ATTRIBUTED = [("tests/test_session.py", "test_s1"), ("tests/test_session.py", "test_s2"),
              ("tests/test_cache.py", "test_c1"), ("tests/test_cache.py", "test_c2"),
              ("tests/test_lazy.py", "test_lazy"), ("tests/test_param.py", "test_param"),
              ("tests/test_mod.py", "test_m1"), ("tests/test_mod.py", "test_plain")]
# T1 s1, T2 s2, T3 c1, T4 c2, T5 lazy, T6 param, T7 m1, T8 plain: who runs each helper file's lines
USERS = {"src/calc/boot.py": {f"T{n}" for n in range(1, 9)}, "src/calc/session.py": {"T1", "T2"},
         "src/calc/cached.py": {"T3", "T4"}, "src/calc/lazy.py": {"T5"}, "src/calc/builder.py": {"T6"},
         "src/calc/module_fx.py": {"T7"}}


def measured_at(tmp_path, monkeypatch, batches: int) -> tuple[dict, dict, dict]:
    """A fresh project measured by its first, full checkpoint with the suite in `batches` batches, every test's
    three copies run in this checkpoint (review_4 m1, W14): state deps, reached lines and every context
    label coverage.json holds."""
    tests = [{"file": f, "name": n, "stubs": [STUBS["adult"]]} for f, n in ATTRIBUTED]
    project, contract = project_with(tmp_path / f"n{batches}", ATTRIBUTION, tests, monkeypatch)
    assert init(project, contract)[0] == 0
    idle_machine(monkeypatch, project, free_cpus=batches, workers=16)  # N from the idle CPUs
    spy = CommandSpy(monkeypatch)
    record = baseline(project)
    assert {r["verdict"] for r in record["tests"].values()} == {"green"}
    assert len(spy.suites) == ptm_state(project)["suite_batches"]["batches"] == batches
    assert sorted(c["node"] for c in spy.per_test) == sorted(f"{f}::{n}" for f, n in ATTRIBUTED for _ in range(3))
    report = json.loads((run_folder(project) / "coverage.json").read_text(encoding="utf-8"))
    labels = {label for entry in report["files"].values() for names in entry["contexts"].values() for label in names}
    return ptm_state(project)["deps"], lines_now(project), labels


def test_each_tests_attribution_is_its_own_isolated_run_for_every_batch_count(tmp_path, monkeypatch):
    """Slice 2b (replaces TC:511, the human's correction 3): two fresh projects, the suite in 2 and in 3
    batches; every test's deps and lines are equal, each helper's lines (a session fixture, a module
    fixture, a cache, a lazy import, a parametrize builder, a conftest import-time call) belong to exactly
    the tests that use them, and coverage.json holds only the tests' own measurements, no suite data."""
    deps_2, lines_2, labels_2 = measured_at(tmp_path, monkeypatch, 2)
    deps_3, lines_3, labels_3 = measured_at(tmp_path, monkeypatch, 3)
    assert deps_2 == deps_3 and lines_2 == lines_3
    for rel, users in USERS.items():
        assert {t for t, lines in lines_2.items() if lines.get(rel)} == users, rel
        assert {t for t, files in deps_2.items() if rel in files} == users, rel
    assert all(label.startswith("PTM_TEST_") for label in labels_2 | labels_3)


ONE_FILE = "import os\nimport time\nfrom calc.core import is_adult\n" + "".join(
    f"\n\ndef test_f{k}():\n    if os.environ.get('PTM_SUITE_NODES'):\n        time.sleep(0.5)\n    assert is_adult(30)\n"
    for k in range(1, 5))


def test_every_batch_is_given_every_contract_file_and_runs_only_its_own_nodes(tmp_path, monkeypatch):
    """Slice 4b: four parallel-safe tests of one file and a fifth in another, the suite in 2 batches: the two
    processes overlap (start and end times only), each is given both contract files, and each runs exactly
    its own round-robin nodes."""
    files = {"tests/test_four.py": ONE_FILE,
             "tests/test_five.py": "from calc.core import is_adult\n\n\ndef test_f5():\n    assert is_adult(30)\n"}
    tests = [{"file": "tests/test_four.py", "name": f"test_f{k}", "stubs": [STUBS["adult"]], "forces": NOT_STATE_FREE}
             for k in range(1, 5)] + [{"file": "tests/test_five.py", "name": "test_f5", "stubs": [STUBS["adult"]],
                                       "forces": NOT_STATE_FREE}]
    project, contract = project_with(tmp_path, files, tests, monkeypatch)
    assert init(project, contract)[0] == 0
    idle_machine(monkeypatch, project, free_cpus=2, workers=16)  # N = 2 from the idle CPUs
    spy = CommandSpy(monkeypatch)
    record = baseline(project)
    assert {r["verdict"] for r in record["tests"].values()} == {"green"}
    assert len(spy.suites) == 2 and overlap(*spy.suites)
    node = {f"T{k}": f"tests/test_four.py::test_f{k}" for k in range(1, 5)} | {"T5": "tests/test_five.py::test_f5"}
    assert sorted(nodes_of(s) for s in spy.suites) == [[node["T1"], node["T3"], node["T5"]], [node["T2"], node["T4"]]]
    for suite in spy.suites:
        assert suite["command"][-2:] == ["tests/test_five.py", "tests/test_four.py"]
        report = ET.parse(Path(suite["nodes"]).with_name("suite.xml")).getroot()
        ran = [f"{c.get('classname').replace('.', '/')}.py::{c.get('name')}" for c in report.iter("testcase")]
        assert sorted(ran) == sorted(nodes_of(suite))


def test_a_measurement_is_stale_once_a_test_support_module_changes(tmp_path, monkeypatch):
    """ICAA CP(1) MAJOR 1: an artifact is current only on the test's current digests, its support modules
    included (BUILD_SPEC_4 C1): a helper edited after the measurement makes the artifact stale."""
    import ptm_depmap
    import ptm_run

    project, contract = project_with(tmp_path, {"tests/helper.py": "AGE = 30\n"}, [ADULT], monkeypatch)
    init(project, contract)
    baseline(project)
    run = ptm_run.Run(run_folder(project))
    [test] = run.tests()
    assert ptm_depmap.current_artifact(run.folder, run.project, test) is not None
    (project / "tests" / "helper.py").write_text("AGE = 31\n", encoding="utf-8")
    assert ptm_depmap.current_artifact(run.folder, run.project, test) is None


def artifact_of(project, test_file: str, test_name: str) -> Path:
    import hashlib

    key = hashlib.sha256(f"{test_file}::{test_name}".encode()).hexdigest()
    return run_folder(project) / "measure" / "per-test" / f".coverage.{key}"


def test_a_stale_test_is_measured_afresh_even_when_its_artifact_exists(tmp_path, monkeypatch):
    """Registrar gap W15 (IMPLEMENTATION_PROTOCOL P5.0a): same-project `--full` checkpoints with the suite in
    2 and then 3 batches, every test's artifact already published: at each N each test's copy 1 is a
    coverage command writing a new staging file, and a new artifact replaces the old one."""
    import ptm_run

    project, contract = project_with(tmp_path, FOUR, [ADULT, TOTAL, T3], monkeypatch)
    init(project, contract)
    baseline(project)
    run = ptm_run.Run(run_folder(project))
    artifacts = {t["id"]: artifact_of(project, t["test_file"], t["test_name"]) for t in run.tests()}
    for batches in (2, 3):
        aged = {}
        for test_id, artifact in artifacts.items():
            assert artifact.is_file(), test_id
            aged[test_id] = artifact.stat().st_mtime_ns - 10**9
            os.utime(artifact, ns=(aged[test_id], aged[test_id]))
        idle_machine(monkeypatch, project, free_cpus=batches, workers=16)
        spy = CommandSpy(monkeypatch)
        edit_state(project, phase="BASELINE", item=None, round=0)
        assert ptm_cli("--full", "advance")[0] == 0
        assert ptm_state(project)["suite_batches"]["batches"] == batches
        for test in run.tests():
            [measured] = [c for c in spy.runs_of(test["test_name"]) if "coverage" in c["command"]]
            data = next(a.split("=", 1)[1] for a in measured["command"] if a.startswith("--data-file="))
            assert Path(data).parent == run_folder(project) / "measure" / "staging", test["id"]
            assert artifacts[test["id"]].stat().st_mtime_ns > aged[test["id"]], test["id"]


def test_the_combine_keeps_and_names_exactly_the_current_artifacts(tmp_path, monkeypatch):
    """Registrar §9 (i)-(iv): two batches; the one combine runs with --keep over exactly the current per-test
    artifacts in contract order, every artifact still exists after it, every coverage.json label is a test's
    own, and every suite batch's data lies under measure/suite/<k>."""
    import ptm_baseline as baseline_module
    import ptm_run

    project, contract = project_with(tmp_path, FOUR, [ADULT, TOTAL, T3], monkeypatch)
    init(project, contract)
    idle_machine(monkeypatch, project, free_cpus=2, workers=16)
    spy = CommandSpy(monkeypatch)
    baseline(project)
    run = ptm_run.Run(run_folder(project))
    expected = [str(artifact_of(project, t["test_file"], t["test_name"])) for t in run.tests()]
    [combine] = spy.combines
    assert "--keep" in combine and combine[-len(expected):] == expected
    assert not [a for a in combine[combine.index("combine") + 1:-len(expected)] if not a.startswith("--")]
    assert all(Path(p).is_file() for p in expected)
    tokens = {baseline_module.artifact_context(t) for t in run.tests()}
    report = json.loads((run_folder(project) / "coverage.json").read_text(encoding="utf-8"))
    labels = {label for entry in report["files"].values() for names in entry["contexts"].values() for label in names}
    assert {label.split("|", 1)[0] for label in labels} <= tokens | {""}
    assert len(spy.suites) == 2
    for suite in spy.suites:
        data = Path(next(a.split("=", 1)[1] for a in suite["command"] if a.startswith("--data-file=")))
        assert data.parent.parent == run_folder(project) / "measure" / "suite"


def test_a_per_test_run_never_inherits_the_suite_marker(tmp_path, monkeypatch):
    """Registrar W26: with PTM_SUITE_NODES in this process's own env, no per-test copy is given it."""
    project, contract = project_with(tmp_path, {}, [ADULT], monkeypatch)
    init(project, contract)
    marker = tmp_path / "nodes.txt"
    marker.write_text("tests/test_adult.py::test_adult\n", encoding="utf-8")
    monkeypatch.setenv("PTM_SUITE_NODES", str(marker))
    spy = CommandSpy(monkeypatch)
    real_run = ptm_baseline.subprocess.run
    launched: list[dict] = []

    def explicit_env(command, *args, **kwargs):
        if "pytest" in command and kwargs.get("env") is None:
            launched.append({"command": list(command)})
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(ptm_baseline.subprocess, "run", explicit_env)
    baseline(project)
    assert not launched  # every pytest launch is given an explicit env, never the inherited one
    assert len(spy.runs_of("test_adult")) == 3 and all("PTM_SUITE_NODES" not in c["env"] for c in spy.per_test)


def test_an_empty_per_test_set_gives_an_empty_report(tmp_path, monkeypatch):
    """Registrar §9 (v): a checkpoint's coverage.json present, then every test reused from a green record and
    no artifact left: the next checkpoint is written, its coverage.json replaces the old one with no files,
    the stamp matches it, and no test has measured lines."""
    import shutil

    import ptm_run

    project, contract = project_with(tmp_path, {}, [ADULT], monkeypatch)
    init(project, contract)
    baseline(project)
    report = run_folder(project) / "coverage.json"
    assert json.loads(report.read_text(encoding="utf-8"))["files"]
    test_file = project / "tests" / "test_adult.py"
    test_file.write_text(test_file.read_text(encoding="utf-8") + "# stale\n", encoding="utf-8")
    edit_state(project, phase="BASELINE", item=None, round=0)
    assert green_check(project, "T1")["outcome"] == "pass"
    shutil.rmtree(run_folder(project) / "measure" / "per-test")
    code, out = ptm_cli("advance")
    assert code == 0, out
    assert last_record(project)["reused_runs"] == {"T1": "evidence/green/T1.json"}
    assert json.loads(report.read_text(encoding="utf-8"))["files"] == {}
    assert ptm_state(project)["coverage"]["sha256"] == ptm_baseline.sha256_file(report)
    run = ptm_run.Run(run_folder(project))
    assert ptm_baseline.reached_lines(run, ptm_baseline.code_digest(run)) == {"T1": None}


def test_a_change_to_a_production_file_no_test_imports_makes_every_test_stale(tmp_path, monkeypatch):
    """Review_4 M1, schema D15: a production file in no test's deps (no test imports it, so no dependency key
    names it) changes at module level: the recorded production digests see it and every test is stale."""
    import ptm_run

    project, contract = project_with(tmp_path, {"src/calc/unused.py": "LIMIT = 1\n"}, [ADULT, TOTAL], monkeypatch)
    assert init(project, contract)[0] == 0
    baseline(project)
    assert not any("src/calc/unused.py" in files for files in ptm_state(project)["deps"].values())
    run = ptm_run.Run(run_folder(project))
    assert ptm_checkpoint.stale_tests(run, run.tests()) == []
    (project / "src/calc/unused.py").write_text("LIMIT = 2\n", encoding="utf-8")
    assert [t["id"] for t in ptm_checkpoint.stale_tests(run, run.tests())] == ["T1", "T2"]


LAZY_SPLIT = "from calc import rates\n\nADULT_AGE = rates.AGE\n\n\ndef adult_age():\n    return ADULT_AGE\n"


def test_a_lazily_imported_modules_execution_is_never_a_test_time_line(tmp_path, monkeypatch):
    """Review_4 M2, SESSION_RULINGS §8.2: in copy 1, ptm_imports records a module's execution (imported inside
    the test body, a nested import before its last line) outside the test's test-time label. The test-time
    lines unmutated_lines reads hold only the body the test called; the deps' lines keep every line."""
    import ptm_run

    files = {"src/calc/lazy.py": LAZY_SPLIT, "src/calc/rates.py": "AGE = 30\n",
             "tests/test_lazy.py": "def test_lazy():\n    from calc.lazy import adult_age\n\n    assert adult_age() == 30\n"}
    project, contract = project_with(tmp_path, files, [{"file": "tests/test_lazy.py", "name": "test_lazy",
                                                        "stubs": [STUBS["adult"]]}], monkeypatch)
    assert init(project, contract)[0] == 0
    baseline(project)
    run = ptm_run.Run(run_folder(project))
    every = ptm_baseline.reached_lines(run, ptm_baseline.code_digest(run))["T1"]
    test_time = ptm_baseline.reached_lines(run, ptm_baseline.code_digest(run), test_time=True)["T1"]
    assert every["src/calc/lazy.py"] == {1, 3, 6, 7} and every["src/calc/rates.py"] == {1}
    assert test_time["src/calc/lazy.py"] == {7} and "src/calc/rates.py" not in test_time


def test_a_passing_test_that_runs_no_measured_line_is_green_with_no_lines(tmp_path, monkeypatch):
    """Review_4 m5, audit 3 §(d)2, SESSION_RULINGS §9: a test outside every coverage root that touches no
    source file leaves a valid measurement with no line. That is no line, never a missing artifact: the
    checkpoint is not refused, the test is green and its reached lines are empty."""
    import ptm_run

    outside = {"file": "checks/test_outside.py", "name": "test_outside", "stubs": [STUBS["adult"]]}
    project, contract = project_with(tmp_path, {"checks/test_outside.py": "def test_outside():\n    assert True\n"},
                                     [ADULT, outside], monkeypatch)
    assert init(project, contract)[0] == 0
    record = baseline(project)
    assert record["tests"]["T2"]["verdict"] == "green" and "BASELINE" not in ptm_state(project).get("failures", {})
    assert ptm_state(project)["deps"]["T2"] == ["checks/test_outside.py"]  # measured: never the widened default
    run = ptm_run.Run(run_folder(project))
    assert ptm_baseline.reached_lines(run, ptm_baseline.code_digest(run))["T2"] == {}
