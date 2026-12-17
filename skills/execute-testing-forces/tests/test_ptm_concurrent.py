"""Every group's Gremlins session at once, on a split worker budget, each in its own root and store;
and the report's account of what ran and what was reused.

Real pytest-gremlins sessions on real projects. The project's own `conftest.py` stamps when each
Gremlins main session starts and ends, independently of the runner.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import ptm_concurrent
import ptm_mutation
import pytest
from ptm_concurrent import MAX_PATH, extended, long_paths_enabled
from conftest import ptm_cli, ptm_state
from test_ptm_affected import final_ready, finish
from test_ptm_mutation import mutation_run
from test_ptm_run import ADULT, TESTS, TOTAL, run_folder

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


def registry_long_paths() -> int | None:
    """The machine's LongPathsEnabled read here, independently of the code under test; None outside
    Windows. Absent means 0, Windows' default."""
    if os.name != "nt":
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as key:
            return winreg.QueryValueEx(key, "LongPathsEnabled")[0]
    except FileNotFoundError:
        return 0


SHORT_PATHS = pytest.mark.skipif(registry_long_paths() != 0,
                                 reason="observable only where Windows' MAX_PATH binds (LongPathsEnabled 0)")


def planning_file(project: Path, length: int = 255) -> str:
    """A project file under `.planning/` whose own path is `length` characters long, its folder within
    CreateDirectory's 248: within MAX_PATH in the project, beyond it once copied into a group's mirror."""
    room = 240 - len(str(project / ".planning")) - 1
    assert room > 40, f"{project} leaves no room for a deep file; run with a shorter --basetemp"
    segments = [s for s in (("d" * 90)[: min(90, room - n)] for n in range(0, room, 91)) if s]
    folder = "/".join([".planning", *segments])
    name = "doc" + "n" * (length - len(str(project / folder)) - 1 - len("doc.md")) + ".md"
    return f"{folder}/{name}"


@SHORT_PATHS
def test_a_mirror_copies_project_files_whose_mirrored_path_exceeds_max_path(tmp_path, monkeypatch):
    """WC-2 2026-12-16: a serial group's mirror crashed copying `.planning/` files whose mirror paths
    ran past 260 characters. The session runs, and a re-sync empties and re-copies the full mirror."""
    deep = planning_file(tmp_path / "p")
    project = mutation_run(tmp_path, monkeypatch, {deep: "notes\n"}, tests=(ADULT, SERIAL))
    mirror = run_folder(project) / "gremlins" / "mirror" / "serial-out"
    assert len(str(project / deep)) < MAX_PATH < len(str(mirror / deep))
    code, out = ptm_cli("advance")
    assert code == 0, out
    assert ptm_state(project)["mutation"]["done"] == ["safe-in", "serial-out"]
    ptm_mutation.sync_mirror(project, mirror)  # a re-sync of a mirror holding the long path
    assert len(str(mirror / deep)) > MAX_PATH
    assert ptm_cli("advance")[0] == 0 and ptm_state(project)["phase"] == "COMPARISON"


@pytest.mark.parametrize("error", [
    shutil.Error([("src", "dst", "[WinError 3] The system cannot find the path specified")]),
    FileNotFoundError(3, "The system cannot find the path specified"),  # what mkdir, rmtree or copy2 raise
])
def test_a_mirror_that_cannot_be_built_is_an_interrupted_session_and_its_siblings_are_kept(
        tmp_path, monkeypatch, error):
    """A mirror sync failure ends only its own group's session, as an interruption: the session that
    finished beside it is classified, and the next `advance` reruns only the failed group."""
    project = mutation_run(tmp_path, monkeypatch, tests=(ADULT, SERIAL))
    real_sync, calls = ptm_mutation.sync_mirror, []

    def fails(source, mirror):
        calls.append(mirror)
        raise error

    monkeypatch.setattr(ptm_mutation, "sync_mirror", fails)
    code, out = ptm_cli("advance")
    assert len(calls) == 1 and calls[0].name == "serial-out"  # the patched seam was reached once
    assert code == 1 and "serial-out" in out and "was interrupted" in out, out
    state = ptm_state(project)
    assert state["mutation"]["done"] == ["safe-in"] and "session_running" not in state
    assert state["failures"] == {"MUTATION": 1}
    assert (run_folder(project) / "gremlins" / "classes-safe-in.json").is_file()
    monkeypatch.setattr(ptm_mutation, "sync_mirror", real_sync)
    code, out = ptm_cli("advance")
    assert code == 0, out
    assert ptm_state(project)["mutation"]["done"] == ["safe-in", "serial-out"]


@pytest.mark.skipif(os.name != "nt", reason="the extended-length form exists on Windows only")
@pytest.mark.parametrize(("given", "wanted"), [
    ("C:/tmp/a/../b", "\\\\?\\C:\\tmp\\b"),
    ("\\\\server\\share\\x", "\\\\?\\UNC\\server\\share\\x"),
    ("\\\\?\\C:\\tmp\\b", "\\\\?\\C:\\tmp\\b"),
])
def test_extended_gives_the_windows_extended_length_form(given, wanted):
    assert str(extended(Path(given))) == wanted


def test_extended_makes_a_relative_path_absolute():
    assert extended(Path("x")).name == "x" and (os.name != "nt" or str(extended(Path("x"))).startswith("\\\\?\\"))


@SHORT_PATHS
def test_a_mirror_that_puts_a_test_file_beyond_max_path_is_an_interrupted_session_that_names_it(
        tmp_path, monkeypatch):
    """The mirror builds, but its interpreter could not open the serial group's own test file: the
    session is refused before it starts, naming the file; the group in the project still runs."""
    folder = planning_file(tmp_path / "p").rsplit("/", 1)[0].replace(".planning", "tests", 1)
    deep = f"{folder}/test_deep_total.py"
    project = mutation_run(tmp_path, monkeypatch, {deep: TESTS["tests/test_total.py"]}, tests=(ADULT, dict(SERIAL, file=deep)))
    assert len(str(project / deep)) < MAX_PATH
    code, out = ptm_cli("advance")
    assert code == 1 and deep in out and "MAX_PATH" in out and "was interrupted" in out, out
    state = ptm_state(project)
    assert state["mutation"]["done"] == ["safe-in"] and state["failures"] == {"MUTATION": 1}


def test_long_paths_enabled_follows_the_machines_setting():
    assert long_paths_enabled() is (registry_long_paths() in (None, 1))


def test_a_path_of_exactly_max_path_characters_is_beyond_it(tmp_path, monkeypatch):
    """Windows' MAX_PATH counts the terminating NUL: 259 characters open, 260 do not."""
    monkeypatch.setattr(ptm_concurrent, "long_paths_enabled", lambda: False)
    base = len(os.path.abspath(tmp_path)) + 1
    fits, beyond = "f" * (MAX_PATH - 1 - base), "b" * (MAX_PATH - base)
    assert len(os.path.abspath(tmp_path / beyond)) == MAX_PATH
    assert ptm_concurrent.beyond_max_path(tmp_path, [fits, beyond]) == [beyond]
    monkeypatch.setattr(ptm_concurrent, "long_paths_enabled", lambda: True)
    assert ptm_concurrent.beyond_max_path(tmp_path, [fits, beyond]) == []
