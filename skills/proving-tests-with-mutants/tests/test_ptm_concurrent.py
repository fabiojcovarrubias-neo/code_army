"""Every group's Gremlins session at once, on a split worker budget, each in its own root and store;
and the report's account of what ran and what was reused.

Real pytest-gremlins sessions on real projects. The project's own `conftest.py` stamps when each
Gremlins main session starts and ends, independently of the runner.
"""

from __future__ import annotations

import json
from pathlib import Path

from conftest import ptm_cli, ptm_state
from test_ptm_affected import final_ready, finish
from test_ptm_mutation import mutation_run
from test_ptm_run import ADULT, TOTAL, run_folder

TIMED = ("import os, time\n\n\ndef _log(session, what):\n"
         "    if getattr(session.config.option, 'gremlins', False) and not os.environ.get('ACTIVE_GREMLIN'):\n"
         "        with open(os.path.join(os.path.dirname(__file__), 'sessions.log'), 'a') as log:\n"
         "            log.write(f'{what} {time.time()} {os.getcwd()}\\n')\n\n\n"
         "def pytest_sessionstart(session):\n    _log(session, 'start')\n\n\n"
         "def pytest_sessionfinish(session):\n    _log(session, 'end')\n")
SERIAL = dict(TOTAL, in_process=False, forces={"PARALLEL": {"resources": ["a database"], "isolation": "tmp_dir"}})


def windows(project: Path) -> list[tuple[float, float]]:
    """Each Gremlins main session's (start, end), in start order, from the project and its mirrors."""
    logs = [project / "sessions.log", *(run_folder(project) / "gremlins" / "mirror").glob("*/sessions.log")]
    starts, ends = [], []
    lines = {line for log in logs if log.is_file() for line in log.read_text(encoding="utf-8").splitlines()}
    for line in lines:  # a mirror copies the project's log as it was: the same line twice is one event
        what, stamp = line.split()[:2]
        (starts if what == "start" else ends).append(float(stamp))
    return sorted(zip(sorted(starts), sorted(ends)))


def test_every_group_runs_at_once_on_a_split_budget_in_its_own_root_and_store(tmp_path, monkeypatch):
    # long enough for the serial session to start beside it
    slow_adult = ("import time\nfrom calc.core import is_adult\n\n\ndef test_adult():\n    time.sleep(2)\n"
                  "    assert is_adult(30) is True\n")
    project = mutation_run(tmp_path, monkeypatch, {"conftest.py": TIMED, "tests/test_adult.py": slow_adult},
                           tests=(ADULT, SERIAL))
    code, out = ptm_cli("advance")
    assert code == 0, out
    assert ptm_state(project)["mutation"]["done"] == ["safe-in", "serial-out"]  # one advance, both groups
    (first_start, first_end), (second_start, _) = windows(project)
    assert second_start < first_end  # the two sessions overlapped
    entries = [json.loads(line) for line in
               (run_folder(project) / "evidence" / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
    workers = {e["group"]: e["workers"] for e in entries if e["kind"] == "session"}
    assert workers["serial-out"] == 1 and workers["safe-in"] >= 1
    folder = run_folder(project) / "gremlins"
    assert (folder / "mirror" / "serial-out" / "src" / "calc" / "core.py").is_file()
    assert not (folder / "mirror" / "safe-in").exists()  # the run's first group runs in the project
    assert {p.name for p in (folder / "killlog").iterdir()} == {"safe-in", "serial-out"}
    nodes = {"safe-in": "tests/test_adult.py::test_adult", "serial-out": "tests/test_total.py::test_total"}
    for group, node in nodes.items():  # each store holds only its own group's executions
        logs = [json.loads(p.read_text(encoding="utf-8")) for p in (folder / "killlog" / group).glob("*.json")]
        assert any(log["selected"] for log in logs) and all(set(log["selected"]) <= {node} for log in logs)
    assert ptm_cli("advance")[0] == 0 and ptm_state(project)["phase"] == "COMPARISON"


def test_the_report_counts_what_ran_and_what_was_reused(tmp_path, monkeypatch):
    project = final_ready(tmp_path, monkeypatch)
    finish(project)
    runs = json.loads((run_folder(project) / "report.json").read_text(encoding="utf-8"))["runs"]
    assert runs["by_phase"]["MUTATION"]["sessions"] == 1
    assert runs["by_phase"]["FINAL"]["sessions"] == 0 and runs["by_phase"]["FINAL"]["reused"] >= 1
    assert runs["by_phase"]["BASELINE"]["tests_run"] == 2
    session = runs["sessions"][0]
    assert session["phase"] == "MUTATION" and session["workers"] >= 1 and session["seconds"] > 0
