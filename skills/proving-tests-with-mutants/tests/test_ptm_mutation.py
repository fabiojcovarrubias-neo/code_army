"""MUTATION through the run's own commands, with real pytest-gremlins 1.15.1 sessions.

Interruptions are produced at the subprocess boundary: a session cut short by its timeout, and a
coordinator that dies after Gremlins finished but before the session was recorded.
"""

from __future__ import annotations

import json
import subprocess

import ptm_gremlins
import pytest
from conftest import ptm_cli, ptm_state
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
    real_run, commands = subprocess.run, []

    def recorder(command, *args, **kwargs):
        commands.append(command)
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(ptm_gremlins.subprocess, "run", recorder)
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
    import ptm_mutation
    import ptm_run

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
    real_run = subprocess.run

    def dies_after(*args, **kwargs):
        real_run(*args, **kwargs)
        raise KeyboardInterrupt  # the tool call is cancelled before the session is recorded

    monkeypatch.setattr(ptm_gremlins.subprocess, "run", dies_after)
    with pytest.raises(KeyboardInterrupt):
        ptm_cli("advance")
    assert ptm_state(project)["session_running"] == {"group": "safe-in", "session": 1}
    monkeypatch.setattr(ptm_gremlins.subprocess, "run", real_run)
    code, out = ptm_cli("advance")
    assert code == 0, out
    state = ptm_state(project)
    assert state["failures"] == {"MUTATION": 1} and "session_running" not in state and state["session"] == 2
    report = json.loads((run_folder(project) / "gremlins" / "session-2.json").read_text(encoding="utf-8"))
    assert error_rows(report) and all("selected_tests" in r for r in error_rows(report))  # purged, rerun


def test_a_session_cut_short_is_a_refused_attempt_and_the_next_one_purges(tmp_path, monkeypatch):
    project = mutation_run(tmp_path, monkeypatch)
    monkeypatch.setattr(ptm_gremlins, "SESSION_TIMEOUT", 1)
    code, out = ptm_cli("advance")
    assert code == 1 and "was interrupted" in out
    state = ptm_state(project)
    assert state["failures"] == {"MUTATION": 1} and state["purge_pending"] is True
    assert "session_running" not in state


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
    import ptm_mutation
    import ptm_run

    out_of_process = dict(TOTAL, in_process=False, forces={"PARALLEL": {"serial_with": []}})
    project = mutation_run(tmp_path, monkeypatch, tests=(ADULT, out_of_process))
    run = ptm_run.Run(run_folder(project))
    groups = {g.key: g for g in ptm_gremlins.groups_of(run.tests())}
    assert set(groups) == {"safe-in", "safe-out"}
    serial = ptm_gremlins.Group("serial-in", groups["safe-in"].nodes)
    assert ptm_mutation.workers_for(run, serial) == 1
    assert ptm_mutation.workers_for(run, groups["safe-in"]) > 1
    out_command = ptm_gremlins.session_command("py", project, groups["safe-out"], "src/calc/core.py", 2, False)
    in_command = ptm_gremlins.session_command("py", project, groups["safe-in"], "src/calc/core.py", 2, False)
    assert "--gremlin-no-coverage-filter" in out_command and "--gremlin-no-coverage-filter" not in in_command


def test_a_code_change_during_mutation_is_refused_and_a_new_pass_on_new_code_empties_the_stores(
        tmp_path, monkeypatch):
    import ptm_mutation
    import ptm_run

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
