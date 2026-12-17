"""MUTATION through the run's own commands, with real pytest-gremlins 1.15.1 sessions.

Interruptions are produced at the subprocess boundary: a session cut short by its timeout, and a
coordinator that dies after Gremlins finished but before the session was recorded.
"""

from __future__ import annotations

import json
import subprocess
from unittest import mock

import ptm_gremlins
import ptm_mutation
import ptm_run
import pytest
from conftest import (
    collected_order,
    cut_launches,
    edit_state,
    flag,
    kill_logs,
    ptm_cli,
    ptm_state,
    runs_log,
    session_processes,
    set_case_seconds,
)
from test_ptm_run import ADULT, TOTAL, baseline, init, project_with, run_folder

SEED = {"src/calc/seed.py": "def seed():\n    return 1 + 1\n",
        "tests/test_seed.py": (
            "import pytest\nfrom calc.seed import seed\n\n\n@pytest.fixture\ndef base():\n"
            "    if seed() != 2:\n        raise RuntimeError('fixture setup broke')\n    return 5\n\n\n"
            "def test_seed(base):\n    assert base == 5\n")}
SEEDED = {"file": "tests/test_seed.py", "name": "test_seed",
          "stubs": [("src/calc/seed.py", "seed", "def seed()")], "no_kill_reason": "only a fixture calls it"}


def mutation_run(tmp_path, monkeypatch, files=None, tests=(ADULT, TOTAL)):
    project, contract = project_with(tmp_path, files or {}, list(tests), monkeypatch)
    init(project, contract)
    baseline(project)
    assert ptm_state(project)["phase"] == "MUTATION"
    return project


def mutants(project) -> dict[str, dict]:
    doc = json.loads((run_folder(project) / "mutants.json").read_text(encoding="utf-8"))
    return {m["id"]: m for m in doc["mutants"]}


def test_one_group_is_one_session_classified_into_mutants_json(tmp_path, monkeypatch):
    project = mutation_run(tmp_path, monkeypatch)
    code, out = ptm_cli("advance")
    assert code == 0, out
    code, out = ptm_cli("advance")
    assert code == 0 and ptm_state(project)["phase"] == "COMPARISON"
    rows = mutants(project)
    assert (run_folder(project) / "gremlins" / "session-1.json").is_file()
    to_none = [m for m in rows.values() if m["description"] == "return value to None"]
    assert {tuple(m["killed_by"]) for m in to_none} == {("T1",), ("T2",)}
    assert all(m["class"] in ("killed", "survived") for m in rows.values())
    assert ptm_state(project)["cache_cleared"] is True


def test_a_test_with_a_resource_runs_in_its_own_serial_group(tmp_path, monkeypatch):
    serial = dict(TOTAL, in_process=False,
                  forces={"PARALLEL": {"resources": ["a database"], "isolation": "tmp_dir"}})
    project = mutation_run(tmp_path, monkeypatch, tests=(ADULT, serial))
    real_popen, commands = subprocess.Popen, []

    def recorder(command, *args, **kwargs):
        if "--gremlins" in command:  # a session's process, not a probe
            commands.append(command)
        return real_popen(command, *args, **kwargs)

    monkeypatch.setattr(ptm_gremlins.subprocess, "Popen", recorder)
    for _ in range(3):
        assert ptm_cli("advance")[0] == 0
    safe, unsafe = commands  # the sessions group_session really ran, in group order
    assert "--gremlin-workers=1" in unsafe and "--gremlin-no-coverage-filter" in unsafe
    assert "--gremlin-no-coverage-filter" not in safe
    folder = run_folder(project) / "gremlins"
    assert {p.name for p in folder.glob("classes-*.json")} == {"classes-safe-in.json", "classes-serial-out.json"}
    assert {p.name for p in (folder / "killlog").iterdir()} == {"safe-in", "serial-out"}
    totals = [m for m in mutants(project).values() if m["line"] == 6 and m["class"] == "killed"]
    assert totals and all(m["killed_by"] == ["T2"] for m in totals)
    assert all(m["groups"]["safe-in"]["class"] == "survived" for m in totals)  # vacuous there (F17)
    assert all(m["groups"]["serial-out"]["covering"] is None for m in totals)  # out of process: unknown


def seeded_run(tmp_path, monkeypatch):
    project = mutation_run(tmp_path, monkeypatch, SEED, tests=(ADULT, SEEDED))
    return project


def error_rows(report: dict) -> list[dict]:
    return [r for r in report["results"] if r["status"] == "error"]


def test_a_genuine_error_is_served_from_the_cache_unless_an_interruption_poisoned_it(tmp_path, monkeypatch):
    project = seeded_run(tmp_path, monkeypatch)
    assert ptm_cli("advance")[0] == 0
    run = ptm_run.Run(run_folder(project))
    group = ptm_gremlins.groups_of(run.tests())[0]
    first = json.loads((run_folder(project) / "gremlins" / "session-1.json").read_text(encoding="utf-8"))
    assert error_rows(first) and all("selected_tests" in r for r in error_rows(first))
    run.state["purge_pending"] = False
    _, quiet = ptm_mutation.group_session(run, group, run.tests())
    assert error_rows(quiet) and all("selected_tests" not in r for r in error_rows(quiet))  # no purge (C4)
    run.state["purge_pending"] = True
    _, purged = ptm_mutation.group_session(run, group, run.tests())
    assert error_rows(purged) and all("selected_tests" in r for r in error_rows(purged))


def test_a_session_whose_invocation_died_is_rerun_purged_and_counted(tmp_path, monkeypatch):
    project = seeded_run(tmp_path, monkeypatch)
    real_session = ptm_mutation.run_session

    def dies_after(*args, **kwargs):
        real_session(*args, **kwargs)
        raise KeyboardInterrupt  # the tool call is cancelled before the session is recorded

    monkeypatch.setattr(ptm_mutation, "run_session", dies_after)
    with pytest.raises(KeyboardInterrupt):
        ptm_cli("advance")
    assert ptm_state(project)["session_running"] == {"group": "safe-in", "session": 1}
    monkeypatch.setattr(ptm_mutation, "run_session", real_session)
    code, out = ptm_cli("advance")
    assert code == 0, out
    state = ptm_state(project)
    assert state["failures"] == {"MUTATION": 1} and "session_running" not in state and state["session"] == 2
    report = json.loads((run_folder(project) / "gremlins" / "session-2.json").read_text(encoding="utf-8"))
    assert error_rows(report) and all("selected_tests" in r for r in error_rows(report))  # purged, rerun


def test_a_session_cut_short_is_a_refused_attempt_and_the_next_one_purges(tmp_path, monkeypatch):
    """The session is made silent (a test that blocks), not merely fast, so the short idle limit
    cuts it every time rather than by a race."""

    block = tmp_path / "block.flag"
    project = mutation_run(tmp_path, monkeypatch, blocking_files(block))
    block.write_text("", encoding="utf-8")
    monkeypatch.setattr(ptm_mutation, "session_idle_limit", lambda limit: 5)
    code, out = ptm_cli("advance")
    assert code == 1 and "was interrupted" in out
    kept = (run_folder(project) / "gremlins" / "session-1.out").read_text(encoding="utf-8")
    assert kept.rstrip().endswith("no progress")  # the partial output is kept, the cut noted last
    state = ptm_state(project)
    assert state["failures"] == {"MUTATION": 1} and state["purge_pending"] is True
    assert "session_running" not in state


def test_a_session_whose_process_tree_cannot_be_ended_blocks_the_run(tmp_path, monkeypatch):
    """A rerun beside a session still running after its tree kill would share its files and cache."""
    project = mutation_run(tmp_path, monkeypatch)
    unkillable = ptm_gremlins.SessionKillFailure("session process 4242 did not end")
    monkeypatch.setattr(ptm_mutation, "run_session", mock.Mock(side_effect=unkillable))
    assert ptm_cli("advance")[0] == 1
    state = ptm_state(project)
    assert state["phase"] == "BLOCKED" and "4242" in state["blocked"]


def test_a_test_that_fails_under_gremlins_sends_the_run_back_to_baseline(tmp_path, monkeypatch):
    fragile = {"tests/test_total.py": ("import os\nfrom calc.core import total\n\n\ndef test_total():\n"
                                       "    assert not os.environ.get('PTM_KILL_LOG')\n    assert total(2, 3) == 5\n")}
    project = mutation_run(tmp_path, monkeypatch, fragile)
    code, out = ptm_cli("advance")
    assert code == 0 and ptm_state(project)["phase"] == "BASELINE"
    assert "skipped mutation testing" in out and (run_folder(project) / "gremlins" / "session-1.out").is_file()
    from ptm_loop import FAILURE_CAP

    for _ in range(FAILURE_CAP - 1):  # each skip is a refused attempt: the loop ends at the cap
        baseline(project)
        code, out = ptm_cli("advance")
    assert code == 1 and ptm_state(project)["phase"] == "BLOCKED"


def test_only_a_mutant_parallel_safe_group_gets_more_than_one_worker_and_out_of_process_drops_the_filter(
        tmp_path, monkeypatch):
    out_of_process = dict(TOTAL, in_process=False, forces={"PARALLEL": {"serial_with": []}})
    project = mutation_run(tmp_path, monkeypatch, tests=(ADULT, out_of_process))
    run = ptm_run.Run(run_folder(project))
    groups = {g.key: g for g in ptm_gremlins.groups_of(run.tests())}
    assert set(groups) == {"safe-in", "safe-out"}
    serial = ptm_gremlins.Group("serial-in", groups["safe-in"].nodes)
    assert ptm_mutation.workers_for(run, serial) == 1
    assert ptm_mutation.workers_for(run, groups["safe-in"]) > 1
    limits = {"mutant_limit": 30, "coverage_limit": 120}
    out_command = ptm_gremlins.session_command("py", project, groups["safe-out"], "src/calc/core.py", 2, False,
                                               **limits)
    in_command = ptm_gremlins.session_command("py", project, groups["safe-in"], "src/calc/core.py", 2, False,
                                              **limits)
    assert "--gremlin-no-coverage-filter" in out_command and "--gremlin-no-coverage-filter" not in in_command


def test_a_code_change_during_mutation_is_refused_and_a_new_pass_on_new_code_empties_the_stores(
        tmp_path, monkeypatch):
    serial = dict(TOTAL, forces={"PARALLEL": {"resources": ["a database"], "isolation": "tmp_dir"}})
    project = mutation_run(tmp_path, monkeypatch, tests=(ADULT, serial))
    assert ptm_cli("advance")[0] == 0  # the first group's session
    core = project / "src" / "calc" / "core.py"
    core.write_text(core.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    code, out = ptm_cli("advance")
    assert code == 1 and "digest changed during MUTATION" in out
    run = ptm_run.Run(run_folder(project))
    store = run_folder(project) / "gremlins" / "killlog"
    assert any(store.iterdir())
    run.state.update(mutation=None, mutation_code="digest of earlier code",
                     improvement={"core_0000_g001": {"verdict": "equivalent", "reason": "old code"}},
                     improvement_items=["core_0000_g001"])
    ptm_mutation.enter_mutation(run)
    assert not store.exists()  # ids of earlier code may name other mutants now (F16)
    assert "improvement" not in run.state and "improvement_items" not in run.state


def test_the_suite_checkpoint_limit_scales_with_the_last_measured_suite(tmp_path, monkeypatch):
    import ptm_baseline

    project = mutation_run(tmp_path, monkeypatch)
    run = ptm_run.Run(run_folder(project))
    assert ptm_baseline.checkpoint_timeout(run) == 1800  # a fast suite keeps the floor
    report = run_folder(project) / "suite.xml"
    cases = report.read_text(encoding="utf-8").count("<testcase ")
    text = report.read_text(encoding="utf-8")
    import re

    report.write_text(re.sub(r'time="[0-9.]+"', f'time="{1000 / cases}"', text), encoding="utf-8")
    assert ptm_baseline.checkpoint_timeout(run) == 2500  # 2.5 x 1000 s of measured cases


# ---------------------------------------------------------------- WP-mut: measured session limits (M1, M2)


def test_the_mutant_limit_is_two_and_a_half_times_the_groups_plain_seconds(tmp_path, monkeypatch):
    project = mutation_run(tmp_path, monkeypatch)
    edit_state(project, plain_seconds={"T1": 20, "T2": 30})
    set_case_seconds(project, 100)  # coverage-inflated seconds never size the mutant limit
    launched = cut_launches(monkeypatch)
    ptm_cli("advance")
    assert flag(launched[0]["command"], "mutant-timeout") == "125"


def test_the_limit_never_falls_below_gremlins_30s(tmp_path, monkeypatch):
    project = mutation_run(tmp_path, monkeypatch)
    edit_state(project, plain_seconds={"T1": 1, "T2": 2})
    launched = cut_launches(monkeypatch)
    ptm_cli("advance")
    assert flag(launched[0]["command"], "mutant-timeout") == "30"


def test_a_group_test_without_a_plain_measurement_is_refused_before_any_session_starts(tmp_path, monkeypatch):
    project = mutation_run(tmp_path, monkeypatch)
    plain = ptm_state(project)["plain_seconds"]
    edit_state(project, plain_seconds={"T1": plain["T1"]})
    gremlins_started = session_processes(monkeypatch)
    code, out = ptm_cli("advance")  # no exception may escape the run's own command
    state = ptm_state(project)
    assert code == 1 and "T2" in out and gremlins_started == []
    assert "session_running" not in state and state["failures"] == {"MUTATION": 1}
    assert state["phase"] == "BASELINE"
    record = baseline(project)  # the next advance measures T2 again, and only T2
    assert record["tests"]["T2"]["outcomes"] == ["passed"] * 3 and record["tests"]["T1"]["outcomes"] == []
    assert "T2" in ptm_state(project)["plain_seconds"]


SLOW_FILES = {
    "src/slow/__init__.py": "",
    "src/slow/core.py": "def is_big(x):\n    return x > 10\n",
    "tests/test_slow.py": ("import time\nfrom slow.core import is_big\n\n\n"
                           "def test_big_numbers_are_big():\n    time.sleep(3)\n    assert is_big(50)\n"),
}
SLOW = {"file": "tests/test_slow.py", "name": "test_big_numbers_are_big",
        "stubs": [("src/slow/core.py", "is_big", "def is_big(x)")]}


def test_a_slow_survivor_is_recorded_survived_with_the_measured_limit(tmp_path, monkeypatch):
    """R1: a survivor whose passing run outlasts half the limit is `error` to Gremlins (verdicts.py
    headroom 0.5). The floor is lowered here so that only the measured seconds decide the limit."""

    monkeypatch.setattr(ptm_mutation, "GREMLINS_MUTANT_TIMEOUT", 1)
    project = mutation_run(tmp_path, monkeypatch, SLOW_FILES, tests=(SLOW,))
    for _ in range(2):
        code, out = ptm_cli("advance")
        assert code == 0, out
    assert ptm_state(project)["phase"] == "COMPARISON"
    rows = list(mutants(project).values())
    assert not [m for m in rows if m["class"] == "invalid"], rows
    assert any(m["class"] == "survived" and ">=" in m["description"] for m in rows), rows


def test_an_in_process_session_sizes_its_prescan_from_coverage_seconds_and_shards_it(tmp_path, monkeypatch):
    """Replaces the draft's test_a_session_sizes_its_mutant_timeout_and_prescan_from_the_suite_checkpoint:
    the pre-scan runs under coverage, so it is sized from coverage seconds, the mutant limit from plain,
    and it is sharded over the session's own workers (1 for a group that is not mutant-parallel-safe)."""
    project = mutation_run(tmp_path / "safe", monkeypatch)
    edit_state(project, plain_seconds={"T1": 20, "T2": 30})
    set_case_seconds(project, 100)
    launched = cut_launches(monkeypatch)
    ptm_cli("advance")
    safe = launched[0]["command"]
    assert flag(safe, "mutant-timeout") == "125" and flag(safe, "coverage-timeout") == "500"
    assert flag(safe, "prescan-workers") == flag(safe, "workers")

    serial = dict(TOTAL, forces={"PARALLEL": {"resources": ["a database"], "isolation": "tmp_dir"}})
    project = mutation_run(tmp_path / "serial", monkeypatch, tests=(ADULT, serial))
    launched.clear()
    ptm_cli("advance")
    unsafe = next(c["command"] for c in launched if "tests/test_total.py::test_total" in c["command"])
    assert flag(unsafe, "workers") == "1" and flag(unsafe, "prescan-workers") == "1"

    group = ptm_gremlins.Group("safe-out", {"tests/test_total.py::test_total": "T2"}, in_process=False)
    out_command = ptm_gremlins.session_command("py", project, group, "src/calc/core.py", 2, False,
                                               mutant_limit=75, coverage_limit=250)
    assert "--gremlin-no-coverage-filter" in out_command
    assert flag(out_command, "coverage-timeout") is None and flag(out_command, "prescan-workers") is None


def test_with_the_prescan_each_mutant_runs_only_its_covering_tests(tmp_path, monkeypatch):
    project = mutation_run(tmp_path, monkeypatch)
    code, out = ptm_cli("advance")
    assert code == 0, out
    report = json.loads((run_folder(project) / "gremlins" / "session-1.json").read_text(encoding="utf-8"))
    lines = {row["gremlin_id"]: row["line_number"] for row in report["results"]}
    logs = kill_logs(project)
    assert logs and set(logs) <= set(lines)
    for gremlin, log in logs.items():  # is_adult on line 2 (test_adult), total on line 6 (test_total)
        expected = "tests/test_adult.py::test_adult" if lines[gremlin] == 2 else "tests/test_total.py::test_total"
        assert log["selected"] == [expected], (gremlin, log["selected"])


def test_a_prescan_that_gremlins_disables_is_reported_not_silent(tmp_path, monkeypatch):
    project = mutation_run(tmp_path, monkeypatch)
    monkeypatch.setattr(ptm_mutation, "PRESCAN_TIMEOUT_FLOOR", 1)
    set_case_seconds(project, 0.01)
    code, out = ptm_cli("advance")
    assert code == 0, out
    sessions = [line for line in runs_log(project) if line.get("kind") == "session"]
    assert sessions and sessions[-1]["prescan"] == "disabled"
    assert "pre-scan" in out and "disabled" in out


# ---------------------------------------------------------------- WP-mut: sessions survive interruption (M3)


def blocking_files(flag_file) -> dict[str, str]:
    """test_total sleeps 600 s, printing nothing, while `flag_file` exists: a silent session."""
    return {"tests/test_total.py": (
        "import time\nfrom pathlib import Path\nfrom calc.core import total\n\n\n"
        f"def test_total():\n    if Path({str(flag_file)!r}).exists():\n        time.sleep(600)\n"
        "    assert total(2, 3) == 5\n")}


def test_every_session_keeps_its_output_in_its_own_file(tmp_path, monkeypatch):
    block = tmp_path / "block.flag"
    project = mutation_run(tmp_path, monkeypatch, blocking_files(block))
    block.write_text("", encoding="utf-8")
    monkeypatch.setattr(ptm_mutation, "session_idle_limit", lambda limit: 5)
    code, out = ptm_cli("advance")
    assert code == 1 and "was interrupted" in out
    block.unlink()
    monkeypatch.undo()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    real_progress, sizes = ptm_gremlins._progress, []

    def progress_spy(store, output):
        if output.name == "session-2.out":
            sizes.append(output.stat().st_size if output.is_file() else -1)
        return real_progress(store, output)

    monkeypatch.setattr(ptm_gremlins, "_progress", progress_spy)
    code, out = ptm_cli("advance")
    assert code == 0, out
    folder = run_folder(project) / "gremlins"
    assert "no progress" in (folder / "session-1.out").read_text(encoding="utf-8")
    assert "mutation report" in (folder / "session-2.out").read_text(encoding="utf-8").lower()
    assert max(sizes) > 0 and len(set(sizes)) > 1  # the file existed and grew while Gremlins ran


@pytest.mark.timeout(900)  # three real sessions with a hung mutant: above pytest.ini's 300 s
def test_verdicts_finished_before_a_cut_are_served_from_the_cache_on_the_rerun(tmp_path, monkeypatch):
    """A cut after the pool finished (Progress n/n) while a hung mutant holds Gremlins' serial
    confirmation phase: the pool's verdicts were flushed (plugin.py `_collect_pooled_results`), so
    the rerun serves them from the cache, unchanged, as an uninterrupted session classes them."""
    import re
    import time

    hang = {"src/calc/core.py": CORE_WITH_LOOP, "tests/test_count.py": COUNT_TEST}
    reference = mutation_run(tmp_path / "reference", monkeypatch, hang, tests=(ADULT, TOTAL, COUNT))
    for _ in range(2):
        assert ptm_cli("advance")[0] == 0
    expected = {(m["line"], m["description"]): m["class"] for m in mutants(reference).values()}

    project = mutation_run(tmp_path / "cut", monkeypatch, hang, tests=(ADULT, TOTAL, COUNT))
    tick = iter(range(10**9))

    def frozen_after_the_pool(store, output):
        text = output.read_text(encoding="utf-8", errors="replace") if output.is_file() else ""
        done = re.findall(r"Progress (\d+)/(\d+)", text)
        if done and done[-1][0] == done[-1][1]:
            return (0.0, 0)  # nothing changes from here: the idle limit cuts the session
        return (float(next(tick)), 0)

    monkeypatch.setattr(ptm_gremlins, "_progress", frozen_after_the_pool)
    monkeypatch.setattr(ptm_mutation, "session_idle_limit", lambda limit: 8)
    code, out = ptm_cli("advance")
    assert code == 1 and "was interrupted" in out
    assert ptm_state(project)["failures"] == {"MUTATION": 1}
    store = run_folder(project) / "gremlins" / "killlog" / "safe-in"
    before = {p.stem: p.stat().st_mtime for p in store.glob("*.json")}
    assert before
    monkeypatch.undo()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    time.sleep(1)  # a rewritten log would carry a later mtime
    for _ in range(2):
        code, out = ptm_cli("advance")
        assert code == 0, out
    rerun = {r["gremlin_id"]: r for r in json.loads(
        (run_folder(project) / "gremlins" / "session-2.json").read_text(encoding="utf-8"))["results"]}
    rows = mutants(project)
    for gremlin, mtime in before.items():
        assert "selected_tests" not in rerun[gremlin], gremlin  # a cache hit, not a rerun
        assert (store / f"{gremlin}.json").stat().st_mtime == mtime
        assert rows[gremlin]["class"] == expected[(rows[gremlin]["line"], rows[gremlin]["description"])]


CORE_WITH_LOOP = ("def is_adult(age):\n    return age >= 18\n\n\ndef total(a, b):\n    return a + b\n\n\n"
                  "def count(n):\n    i = 0\n    while i < n:\n        i = i + 1\n    return i\n")  # `+ to -` hangs
COUNT_TEST = "from calc.core import count\n\n\ndef test_count():\n    assert count(3) == 3\n"
COUNT = {"file": "tests/test_count.py", "name": "test_count",
         "stubs": [("src/calc/core.py", "count", "def count(n)")]}


# ---------------------------------------------------------------- WP-mut: pinned test order (M4)


SIX = {"tests/test_six.py": "".join(f"from calc.core import is_adult\n\n\ndef test_six_{n}():\n"
                                    f"    assert is_adult({18 + n}) is True\n\n\n" for n in range(6))}
SIX_TESTS = tuple({"file": "tests/test_six.py", "name": f"test_six_{n}", "stubs": [("src/calc/core.py",
                   "is_adult", "def is_adult(age)")]} for n in range(6))


def test_mutation_records_one_seed_and_every_gremlin_runs_its_tests_in_that_order(tmp_path, monkeypatch):
    project = mutation_run(tmp_path, monkeypatch, SIX, tests=SIX_TESTS)
    code, out = ptm_cli("advance")
    assert code == 0, out
    order = ptm_state(project)["test_order"]
    assert order["plugin"] == "randomly" and isinstance(order["seed"], int)
    logs = [log for log in kill_logs(project).values() if len(log["selected"]) > 1]
    assert logs
    for log in logs:
        assert log["selected"] == collected_order(project, log["selected"], order["seed"])
    sessions = [line for line in runs_log(project) if line.get("kind") == "session"]
    assert sessions[-1]["test_order"] == order


def test_without_pytest_randomly_the_session_disables_it_harmlessly(tmp_path, monkeypatch):
    from conftest import PYPROJECT

    no_randomly = {"pyproject.toml": PYPROJECT + 'addopts = "-p no:randomly"\n'}
    project = mutation_run(tmp_path, monkeypatch, no_randomly)
    started = session_processes(monkeypatch)
    code, out = ptm_cli("advance")
    assert code == 0, out
    assert ptm_state(project)["test_order"] == {"plugin": None, "seed": None}
    addopts = [kwargs["env"]["PYTEST_ADDOPTS"] for _, kwargs in started]
    assert addopts and all("-p no:randomly" in a and "--randomly-seed" not in a for a in addopts)
    assert (run_folder(project) / "gremlins" / "session-1.json").is_file()


def test_the_seed_is_fixed_for_the_pass_and_reused_by_every_session(tmp_path, monkeypatch):
    project = mutation_run(tmp_path, monkeypatch)
    launched = cut_launches(monkeypatch)
    for _ in range(2):  # the first session, cut, then its retry
        assert ptm_cli("advance")[0] == 1
    run = ptm_run.Run(run_folder(project))
    recorded = run.state["test_order"]
    assert recorded["seed"] == int(run.state["code_sha256"][:8], 16)
    group = ptm_gremlins.groups_of(run.tests())[0]
    subset = ptm_gremlins.Group(group.key, dict(list(group.nodes.items())[:1]), group.in_process)
    ptm_mutation.launch_sessions(run, [ptm_mutation.Launch(subset, "src/calc/core.py",
                                                           ptm_mutation.store_of(run, "safe-in-targeted"), False)])
    assert [launch["test_order"] for launch in launched] == [recorded] * 3
    run.state.update(code_sha256="f" * 64, mutation=None)
    ptm_mutation.enter_mutation(run)
    assert run.state["test_order"] == {"plugin": "randomly", "seed": int("f" * 8, 16)}
